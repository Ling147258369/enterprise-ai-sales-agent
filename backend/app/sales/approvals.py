from app.ai.tracing import annotate, traced
import json
from datetime import timedelta, timezone
from hashlib import sha256
from secrets import compare_digest
from uuid import uuid4

from pydantic import ValidationError
from sqlalchemy import select

from app.core.exceptions import DomainError, fail
from app.core.permissions import crm_role, scope
from app.db import utcnow
from app.models import Activity, Approval, AuditLog, Customer, Opportunity
from app.schemas import ActivityCreate, StageChange, TaskCreate, values
from app.services import CRMService, activity_followup_text, opportunity_transition, serialize, transaction
from .checkpoints import advance_approval_graph
from .contracts import PARAMETERS


def normalize_parameters(action, raw):
    try:
        parsed = PARAMETERS[action].model_validate(raw)
    except (KeyError, ValidationError):
        fail(422, "INVALID_ACTION_PARAMETERS", "请检查可编辑字段及日期格式")
    data = parsed.model_dump(mode="json")
    for key in ("due_at", "occurred_at"):
        value = getattr(parsed, key, None)
        if value:
            data[key] = value.replace(tzinfo=timezone.utc).isoformat()
    return data


def payload_hash(row, parameters):
    data = [row.action_type, row.target_resource_id, row.expected_resource_version, parameters]
    return sha256(json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def get_approval(db, actor, identity, *, lock=False):
    crm_role(actor)
    query = select(Approval).join(Customer, Customer.id == Approval.customer_id).where(
        Approval.id == identity, Approval.requested_by == actor.id, scope(actor),
    )
    if lock:
        # All decision transactions acquire the run lock before the approval and CRM locks.
        query = query.with_for_update()
    row = db.scalar(query.execution_options(populate_existing=True))
    if not row:
        fail(404, "NOT_FOUND", "审批不存在或不可访问")
    return row


def approval_view(db, row, *, detail=False, replayed=False):
    data = serialize(row)
    data.pop("archived_at")
    data.update(approval_id=row.id, thread_id=row.run_id, payload_hash=payload_hash(row, row.pending_payload),
                replayed=replayed)
    if row.status in {"pending", "approved"} and row.expires_at <= utcnow():
        data["status"] = "expired"
    customer = db.get(Customer, row.customer_id)
    data["customer_name"] = customer.name
    opportunity_id = row.pending_payload.get("opportunity_id")
    opportunity = db.get(Opportunity, opportunity_id) if opportunity_id else None
    data["opportunity_title"] = opportunity.title if opportunity else None
    if detail:
        audits = db.scalars(select(AuditLog).where(AuditLog.approval_id == row.id)
                            .order_by(AuditLog.created_at, AuditLog.id)).all()
        data["audit"] = [serialize(item) for item in audits]
    return data


def audit(db, row, actor_id, request_id, action, *, outcome="success", **changes):
    db.add(AuditLog(
        actor_id=actor_id, entity_type="approvals", entity_id=row.id, run_id=row.run_id,
        approval_id=row.id, action=action, request_id=request_id, outcome=outcome, changes=changes,
    ))


def create_proposals(db, crm, run, context, suggestions):
    if not suggestions:
        return []
    customer_id = run.customer_id
    opportunity, activity = context.get("opportunity"), context.get("activity")
    rows = []
    for slot, item in enumerate(suggestions):
        action = item["action_type"]
        target = opportunity if action.startswith("update_opportunity_") else context["profile"]
        field = {"update_opportunity_stage": "stage", "update_opportunity_notes": "notes"}.get(action)
        before = {field: target[field]} if field else {}
        parameters = {
            **normalize_parameters(action, item["parameters"]), "customer_id": customer_id,
            "opportunity_id": opportunity["id"] if opportunity else None,
        }
        if action == "create_followup_task":
            parameters["source_activity_id"] = activity["id"] if activity else None
        refs = [{"kind": "crm" if activity else "meeting_input", "quote": item["evidence"],
                 **({"entity": "activities", "id": activity["id"], "version": activity["version"],
                     "customer_id": customer_id, "title": "来源沟通记录"} if activity else {"run_id": run.id})}]
        row = Approval(id=str(uuid4()), run_id=run.id, slot=slot, action_type=action, customer_id=customer_id,
                       target_resource_id=target["id"], expected_resource_version=target["version"],
                       proposed_payload=parameters, pending_payload=dict(parameters), before_values=before,
                       proposal_reason=item["reason"], evidence_refs=refs, requested_by=crm.actor.id,
                       status="pending", idempotency_key=str(uuid4()), expires_at=utcnow() + timedelta(hours=24))
        db.add(row)
        audit(db, row, crm.actor.id, crm.request_id, "proposed", action_type=action)
        rows.append(row.id)
    db.flush()
    return rows


def checked_action(crm, row, payload, *, complete):
    customer = crm.customer(row.customer_id, writing=True)
    if payload["customer_id"] != row.customer_id:
        fail(409, "APPROVAL_TARGET_CHANGED", "审批目标与批准内容不一致")
    action = row.action_type
    parameters = {key: value for key, value in payload.items()
                  if key not in {"customer_id", "opportunity_id", "source_activity_id"}}
    parameters = normalize_parameters(action, parameters)
    opportunity_id = payload.get("opportunity_id")
    crm.related(Opportunity, opportunity_id, customer.id)
    if action.startswith("update_opportunity_"):
        if opportunity_id != row.target_resource_id:
            fail(409, "APPROVAL_TARGET_CHANGED", "商机与审批目标不一致")
        target = crm.get("opportunities", row.target_resource_id)
    else:
        if row.target_resource_id != customer.id:
            fail(409, "APPROVAL_TARGET_CHANGED", "客户与审批目标不一致")
        target = serialize(customer)
    if target["version"] != row.expected_resource_version:
        fail(409, "VERSION_CONFLICT", "目标记录已更新，请查看最新 CRM 数据并重新生成建议")
    for reference in row.evidence_refs:
        if reference["kind"] != "crm":
            continue
        crm.related(Activity, reference["id"], customer.id)
        source = crm.get("activities", reference["id"])
        if source["version"] != reference["version"] or reference["quote"] not in activity_followup_text(source):
            fail(409, "SOURCE_CHANGED", "来源沟通记录已变更，请重新生成建议")
    if action == "create_followup_task":
        crm.related(Activity, payload.get("source_activity_id"), customer.id)
        if parameters["assignee_id"]:
            crm.access_user(parameters["assignee_id"], customer)
        if complete and (not parameters["assignee_id"] or not parameters["due_at"]):
            fail(422, "APPROVAL_INPUT_REQUIRED", "请先确认任务负责人和截止时间")
    if action == "create_activity" and complete and not parameters["occurred_at"]:
        fail(422, "APPROVAL_INPUT_REQUIRED", "请先确认沟通发生时间")
    if action == "update_opportunity_stage":
        stage = parameters["stage"]
        if stage in {"won", "lost"} or target["stage"] in {"won", "lost"}:
            if crm.actor.role != "manager":
                fail(403, "SUPERVISOR_REQUIRED", "此阶段变更须由有客户权限的主管发起并审批")
            if not parameters["reason"]:
                fail(422, "APPROVAL_INPUT_REQUIRED", "请填写重要商机阶段变更原因")
        opportunity_transition(target["stage"], stage, crm.actor.role, parameters["reason"])
    return parameters


@traced("tool", "_execute_approved")
def _execute_approved(db, crm, row):
    # Re-read the locked approval inside the execution boundary. The model never
    # obtains this entry point and no request controls its parameters or status.
    row = get_approval(db, crm.actor, row.id, lock=True)
    if (row.status != "approved" or row.reviewer_id != crm.actor.id or not row.approved_payload
            or row.approved_payload != row.pending_payload or row.expires_at <= utcnow()
            or row.reviewed_version is None or not row.idempotency_key):
        fail(409, "APPROVAL_REQUIRED", "操作需要当前用户有效批准")
    row.status = "executing"
    db.flush()
    parameters = checked_action(crm, row, row.approved_payload, complete=True)
    payload = row.approved_payload
    action = row.action_type
    if action == "create_followup_task":
        args = {**parameters, **{key: payload[key] for key in ("customer_id", "opportunity_id", "source_activity_id")}}
        change = crm._create("tasks", values(TaskCreate.model_validate(args)), approval=row)
        entity = "tasks"
    elif action == "create_activity":
        args = {**parameters, **{key: payload[key] for key in ("customer_id", "opportunity_id")}}
        change = crm._create("activities", values(ActivityCreate.model_validate(args)), approval=row)
        entity = "activities"
    else:
        args = {"version": row.expected_resource_version, **parameters}
        if action == "update_opportunity_stage":
            args = values(StageChange.model_validate(args))
        change = crm._update("opportunities", row.target_resource_id, args,
                             "stage_changed" if action == "update_opportunity_stage" else "updated", approval=row)
        entity = "opportunities"
    row.status, row.executed_at = "executed", utcnow()
    row.execution_result = {"entity": entity, "id": change["id"], "version": change["version"]}
    audit(db, row, crm.actor.id, crm.request_id, "executed", **row.execution_result)


def _set_run_status(db, run, row):
    from app.ai.runs import event

    event(run, "approval", approval_id=row.id, status=row.status, tool_name=row.action_type,
          error_code=(row.execution_result or {}).get("error_code"))
    db.flush()
    remaining = db.scalar(select(Approval.id).where(Approval.run_id == run.id, Approval.status.in_(("pending", "approved"))).limit(1))
    run.step = "wait_for_approval" if remaining else "approval_complete"
    run.status = "awaiting_approval" if remaining else "completed"
    if not remaining:
        run.completed_at = utcnow()
        event(run, "status", status=run.status)
    return bool(remaining)


def _decision_run(db, actor, identity):
    from app.ai.runs import owned_run

    preliminary = get_approval(db, actor, identity)
    run = owned_run(db, actor.id, preliminary.run_id, lock=True)
    return run, get_approval(db, actor, identity, lock=True)


def _version(row, expected):
    if row.version != expected:
        fail(409, "VERSION_CONFLICT", "审批内容已变更，请刷新预览")


def _pending(row):
    if row.status != "pending":
        fail(409, "APPROVAL_STATE_CONFLICT", "审批已处理，请刷新状态")


def _expire(db, run, row, request_id):
    row.status = "expired"
    audit(db, row, None, request_id, "expired")
    advance_approval_graph(db, run.id, row.id, lambda _: _set_run_status(db, run, row))


def edit_approval(db, actor, request_id, identity, edit):
    def save():
        run, row = _decision_run(db, actor, identity)
        _pending(row)
        if row.expires_at <= utcnow():
            _expire(db, run, row, request_id)
            return None
        _version(row, edit.version)
        parameters = normalize_parameters(row.action_type, edit.parameters)
        payload = {**row.pending_payload, **parameters}
        checked_action(CRMService(db, actor, request_id), row, payload, complete=False)
        row.pending_payload = payload
        row.updated_at = utcnow()
        audit(db, row, actor.id, request_id, "edited", previous_version=edit.version,
              payload_hash=payload_hash(row, payload))
        db.flush()
        return approval_view(db, row, detail=True)

    result = transaction(db, save)
    if result is None:
        fail(409, "APPROVAL_EXPIRED", "审批已过期，请重新生成建议")
    return result


def resume_decision(db, crm, run, row, decision):
    from app.ai.runs import event

    def execute(_):
        if decision == "approved":
            event(run, "approval", approval_id=row.id, status="executing", tool_name=row.action_type)
            try:
                with db.begin_nested():
                    _execute_approved(db, crm, row)
            except DomainError as exc:
                row.status = "failed"
                row.execution_result = {"error_code": exc.code, "message": exc.message, "http_status": exc.status}
                audit(db, row, crm.actor.id, crm.request_id, "execution_failed", outcome="failure", error_code=exc.code)
        return _set_run_status(db, run, row)

    advance_approval_graph(db, run.id, row.id, execute)
    db.flush()
    return approval_view(db, row, detail=True)


def execute_approved_task(db, actor, request_id, identity, run_id):
    def save():
        run, row = _decision_run(db, actor, identity)
        if (run.id != run_id or row.action_type != "create_followup_task" or row.reviewer_id != actor.id
                or row.status not in {"approved", "executed", "failed"}):
            fail(409, "APPROVAL_REQUIRED", "操作需要当前用户有效批准")
        if row.status != "approved":
            return approval_view(db, row, detail=True, replayed=True)
        return resume_decision(db, CRMService(db, actor, request_id), run, row, "approved")

    return transaction(db, save)


@traced("tool", "decide_approval")
def decide_approval(db, actor, request_id, identity, decision, edit, *, remote_execute=None):
    from app.ai.runs import event

    def save():
        run, row = _decision_run(db, actor, identity)
        annotate("workflow", run_id=run.id, conversation_id=run.conversation_id,
                 approval_wait_ms=max(0, (utcnow() - row.created_at).total_seconds() * 1000))
        same_approval = (decision == "approved" and row.status in {"approved", "executed", "failed"}
                         and row.reviewed_version == edit.version and row.reviewer_id == actor.id
                         and compare_digest(payload_hash(row, row.approved_payload), edit.payload_hash))
        remote_task = remote_execute and decision == "approved" and row.action_type == "create_followup_task"
        if same_approval:
            if row.status == "approved":
                if not remote_task:
                    fail(503, "MCP_NOT_CONFIGURED", "CRM 工具服务未配置，暂无法执行批准任务")
                return {"remote_run": run.id, "conversation_id": run.conversation_id}
            return approval_view(db, row, detail=True, replayed=True)
        _pending(row)
        if row.expires_at <= utcnow():
            _expire(db, run, row, request_id)
            return None
        _version(row, edit.version)
        crm = CRMService(db, actor, request_id)
        if decision == "approved":
            if not compare_digest(payload_hash(row, row.pending_payload), edit.payload_hash):
                fail(409, "APPROVAL_PAYLOAD_CHANGED", "审批内容与预览不一致，请刷新")
            try:
                checked_action(crm, row, row.pending_payload, complete=True)
            except DomainError as exc:
                if exc.code not in {"VERSION_CONFLICT", "SOURCE_CHANGED", "ARCHIVED"}:
                    raise
            row.approved_payload = dict(row.pending_payload)
        elif decision == "rejected":
            row.rejection_reason = edit.reason
        row.reviewer_id, row.reviewed_at, row.reviewed_version = actor.id, utcnow(), edit.version
        row.status = decision
        audit(db, row, actor.id, request_id, decision, payload_hash=payload_hash(row, row.pending_payload))
        event(run, "approval", approval_id=row.id, status=decision)
        db.flush()

        if remote_task:
            return {"remote_run": run.id, "conversation_id": run.conversation_id}
        return resume_decision(db, crm, run, row, decision)

    result = transaction(db, save)
    if result is None:
        fail(409, "APPROVAL_EXPIRED", "审批已过期，请重新生成建议")
    if "remote_run" in result:
        result = remote_execute(result["remote_run"], result["conversation_id"], identity)
    failure = result["execution_result"]
    if result["status"] == "failed":
        fail(failure["http_status"], failure["error_code"], failure["message"])
    return result


def expire_due_approvals(db, limit=200):
    from app.models import AgentRun

    identities = db.execute(select(Approval.id, Approval.run_id).where(
        Approval.status.in_(("pending", "approved")), Approval.expires_at <= utcnow(),
    ).order_by(Approval.expires_at).limit(limit)).all()
    db.rollback()
    expired = 0
    for identity, run_id in identities:
        def save():
            run = db.scalar(select(AgentRun).where(AgentRun.id == run_id).with_for_update())
            row = db.get(Approval, identity, with_for_update=True, populate_existing=True)
            if row and row.status in {"pending", "approved"} and row.expires_at <= utcnow():
                _expire(db, run, row, str(uuid4()))
                return 1
            return 0
        expired += transaction(db, save)
    return expired
