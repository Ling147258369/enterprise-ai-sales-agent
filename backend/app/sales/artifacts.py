from datetime import timedelta

from sqlalchemy import select

from app.core.exceptions import DomainError, fail
from app.db import utcnow
from app.models import Approval
from app.services import CRMService, transaction
from .approvals import create_proposals
from .checkpoints import advance_approval_graph


def save_artifact(db, actor, request_id, run, state):
    from app.ai.runs import check_source, event

    context = state["context"]
    crm = CRMService(db, actor, request_id)
    crm.customer(run.customer_id, writing=True)
    knowledge = {
        key: {field: value for field, value in source.items() if field != "excerpt"}
        for key, source in state.get("knowledge", {}).items()
    }
    sources = [*context["crm"].values(), *knowledge.values()]
    for entity, key in (("activities", "activity"), ("opportunities", "opportunity")):
        related = context[key]
        if related:
            sources.append({"kind": "crm", "entity": entity, "id": related["id"], "version": related["version"]})
    if not all(check_source(db, actor, source, request_id) for source in sources):
        fail(409, "SOURCE_CHANGED", "来源内容或访问权限已变更，请重新生成")
    artifact = {
        "version": 1,
        "profile": context["profile"],
        "visit_request": (state["request"].get("visit") or {}) if run.intent == "visit_preparation" else None,
        "opportunity_id": (context["opportunity"] or {}).get("id"),
        "activity_id": (context["activity"] or {}).get("id"),
        "meeting_content": context["meeting_content"] or None,
        "crm_summary": [{"source_id": key, **source} for key, source in context["crm"].items()],
        "knowledge_sources": knowledge,
        "knowledge_insufficient": not knowledge and run.intent != "meeting_summary",
        "visit_plan": state.get("visit_plan"),
        "meeting": state.get("meeting"),
        "followup": {key: value for key, value in (state.get("followup") or {}).items()
                     if key not in {"actions", "recipient_ids", "include_meeting_invite", "email_focus"}},
        "email_draft": state.get("email_draft"),
        "approval_ids": create_proposals(db, crm, run, context, state.get("suggestions")),
    }
    if artifact["approval_ids"]:
        if not advance_approval_graph(db, run.id):
            raise RuntimeError("Approval graph must interrupt before waiting")
        run.status, run.step = "awaiting_approval", "wait_for_approval"
        run.result_expires_at = max(run.result_expires_at, utcnow() + timedelta(hours=24))
        event(run, "approval", status="pending", approval_ids=artifact["approval_ids"])
    run.result = {**run.result, "workflow": artifact}


def artifact_view(db, actor, run, workflow, request_id):
    from app.ai.runs import check_source

    if not all(check_source(db, actor, source, request_id) for source in workflow["knowledge_sources"].values()):
        return None
    crm = CRMService(db, actor, request_id)
    result = dict(workflow)
    result["crm_summary"] = [
        {**source, "stale": not check_source(db, actor, source, request_id)} for source in workflow["crm_summary"]
    ]
    if workflow["email_draft"]:
        draft = dict(workflow["email_draft"])
        recipients = []
        for identity in draft.pop("recipient_ids"):
            try:
                item = crm.get("contacts", identity)
            except DomainError:
                continue
            if item["archived_at"] or item["customer_id"] != run.customer_id:
                continue
            recipients.append({field: item[field] for field in ("id", "name", "email")})
        result["email_draft"] = {**draft, "recipients": recipients}
    result["approval_statuses"] = {
        identity: "expired" if status in {"pending", "approved"} and expires <= utcnow() else status
        for identity, status, expires in db.execute(select(Approval.id, Approval.status, Approval.expires_at)
                                                   .where(Approval.run_id == run.id)).all()
    }
    return result


def edit_artifact(db, actor, identity, request_id, edit):
    from app.ai.runs import owned_run, run_view

    def save():
        run = owned_run(db, actor.id, identity, lock=True)
        view = run_view(db, actor, run, include_result=True, request_id=request_id)
        visible = (view["result"] or {}).get("workflow")
        if not visible:
            fail(404, "NOT_FOUND", "草稿不存在、已过期或不可访问")
        artifact = dict(run.result["workflow"])
        if artifact["version"] != edit.version:
            fail(409, "VERSION_CONFLICT", "草稿已更新，请重新加载")
        if edit.visit_plan and artifact["visit_plan"]:
            plan = edit.visit_plan.model_dump(mode="json")
            for item in plan["products"]:
                source = artifact["knowledge_sources"].get(item["source_id"])
                if not source or item["quote"] not in source["text"]:
                    fail(422, "UNVERIFIED_CITATION", "产品引用必须是当前知识来源的原文")
            approved_facts = artifact["visit_plan"].get("history_facts", [])
            if any(fact not in approved_facts for fact in plan["history_facts"]):
                fail(422, "UNVERIFIED_CITATION", "历史沟通引用须保留已核对的 CRM 原文")
            artifact["visit_plan"] = plan
        elif edit.email_draft and artifact["email_draft"]:
            artifact["email_draft"] = {**artifact["email_draft"], **edit.email_draft.model_dump()}
        else:
            fail(422, "INVALID_DRAFT", "本次运行没有对应类型的草稿")
        artifact["version"] += 1
        artifact["user_edited"] = True
        run.result = {**run.result, "workflow": artifact}
        return run_view(db, actor, run, include_result=True, request_id=request_id)

    return transaction(db, save)
