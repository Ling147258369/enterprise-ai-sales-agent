import logging
from datetime import timedelta, timezone
from time import monotonic
from uuid import uuid4

from sqlalchemy import and_, or_, select, update

from app.auth import validate_session
from app.core.exceptions import DomainError, fail
from app.db import utcnow
from app.models import AgentRun, AuthSession, KnowledgeDocument, User
from app.services import CRMService, serialize, transaction
from app.sales.artifacts import artifact_view, save_artifact
from app.sales.contracts import SALES_INTENTS
from .crm_tools import CRMTools
from .knowledge import eligible_documents
from .mcp_client import CRMClient
from .providers import Models
from .workflow import run_workflow
from .simple_workflow import run_simple_workflow
from .tracing import annotate, capture, local_trace, safe_error_code

logger = logging.getLogger("uvicorn.error.crm")
ACTIVE = {"pending", "running"}
LIVE = ACTIVE | {"awaiting_customer"}
TERMINAL = {"completed", "failed", "cancelled"}
LEASE = timedelta(minutes=4)


def event(row, name, **payload):
    events = row.events or []
    row.events = [*events, {"id": len(events) + 1, "event": name, "data": payload,
                           "at": utcnow().replace(tzinfo=timezone.utc).isoformat()}]


def actor_for_job(db, user_id, session_id):
    actor = db.get(User, user_id, populate_existing=True)
    session = db.get(AuthSession, session_id, populate_existing=True)
    validate_session(session, actor)
    if session.user_id != actor.id:
        fail(401, "SESSION_REQUIRED", "请重新登录")
    return actor


def owned_run(db, user_id, identity, *, lock=False):
    query = select(AgentRun).where(AgentRun.id == identity, AgentRun.user_id == user_id)
    if lock:
        query = query.with_for_update()
    row = db.scalar(query.execution_options(populate_existing=True))
    if not row:
        fail(404, "NOT_FOUND", "执行记录不存在或不可访问")
    return row


def clear_expired_results(db):
    now = utcnow()
    expired = AgentRun.result_expires_at <= now
    db.execute(update(AgentRun).where(expired, AgentRun.result.is_not(None), AgentRun.status.in_(TERMINAL))
               .values(result=None))
    inactive = or_(
        and_(AgentRun.status.in_(ACTIVE), AgentRun.lease_until <= now),
        and_(AgentRun.status == "awaiting_customer", expired),
    )
    db.execute(update(AgentRun).where(inactive).values(
        status="failed", completed_at=now, error_code="RUN_EXPIRED", error_message="执行已过期，请重新发起",
        result=None,
    ))
    db.commit()


def ensure_idle(db, user_id):
    running = db.scalar(select(AgentRun.id).where(
        AgentRun.user_id == user_id, AgentRun.status.in_(ACTIVE), AgentRun.lease_until > utcnow()
    ).limit(1))
    if running:
        fail(409, "RUN_BUSY", "已有工作流正在运行，可在执行历史中查看")


def create_run(db, cfg, actor, payload):
    def save():
        ensure_idle(db, actor.id)
        recent = db.scalar(select(AgentRun.id).where(
            AgentRun.user_id == actor.id, AgentRun.created_at >= utcnow() - timedelta(minutes=1),
        ).offset(7).limit(1))
        if recent:
            fail(429, "RUN_RATE_LIMITED", "请求过于频繁，请稍后再试")
        conversation = str(payload.conversation_id) if payload.conversation_id else str(uuid4())
        if payload.conversation_id and not db.scalar(select(AgentRun.id).where(
            AgentRun.conversation_id == conversation, AgentRun.user_id == actor.id
        ).limit(1)):
            fail(404, "NOT_FOUND", "对话不存在或不可访问")
        identity = str(payload.customer_id) if payload.customer_id else None
        if payload.personal_focus and actor.role != "sales":
            fail(403, "FORBIDDEN", "仅销售人员可发起个人分析")
        if payload.knowledge_document_id and not db.scalar(eligible_documents(actor).with_only_columns(
            KnowledgeDocument.id
        ).where(KnowledgeDocument.id == str(payload.knowledge_document_id))):
            fail(404, "NOT_FOUND", "文档不存在或不可访问")
        if payload.context_kind:
            selected = CRMService(db, actor, "").sales_context(payload.context_kind, str(payload.context_id))
            if identity and identity != selected["customer_id"]:
                fail(422, "INVALID_RELATION", "所选记录不属于当前客户")
            identity = selected["customer_id"]
        if identity and payload.intent == "knowledge_qa":
            fail(422, "VALIDATION_ERROR", "产品知识问答无需指定客户")
        if actor.role == "admin" and (identity or payload.intent not in (None, "knowledge_qa")):
            fail(403, "FORBIDDEN", "当前角色无 CRM 访问权限")
        if identity:
            CRMTools(db, actor, "").get_customer_profile(identity)
        stored = payload.model_dump(mode="json", include={
            "visit", "followup", "opportunity_id", "context_kind", "context_id", "personal_focus", "knowledge_document_id"
        }, exclude_none=True)
        row = AgentRun(user_id=actor.id, conversation_id=conversation, customer_id=identity,
                       status="pending", intent=payload.intent, model_name=cfg.llm_model or None, events=[],
                       result={"query": payload.query, "sections": [], "_workflow_request": stored,
                               "_intent_explicit": payload.intent is not None},
                       lease_until=utcnow() + LEASE,
                       result_expires_at=utcnow() + timedelta(days=cfg.ai_result_retention_days))
        event(row, "status", status="pending")
        db.add(row)
        return row

    return transaction(db, save)


def select_customer(db, actor, identity, customer_id):
    def save():
        ensure_idle(db, actor.id)
        row = owned_run(db, actor.id, identity, lock=True)
        valid = row.status == "awaiting_customer" and row.result and row.result_expires_at > utcnow()
        if not valid:
            fail(409, "RUN_NOT_WAITING", "该执行当前没有等待选择客户")
        if customer_id not in {candidate["id"] for candidate in row.result.get("candidates", [])}:
            fail(404, "NOT_FOUND", "客户不存在或不可访问")
        CRMTools(db, actor, "").get_customer_profile(customer_id)
        row.customer_id, row.status, row.lease_until = customer_id, "pending", utcnow() + LEASE
        row.result = {**row.result, "sections": []}
        row.result.pop("candidates", None)
        event(row, "status", status="pending")
        return row
    return transaction(db, save)


def cancel_run(db, actor, identity):
    def save():
        row = owned_run(db, actor.id, identity, lock=True)
        if row.status not in LIVE:
            return row
        row.status, row.completed_at, row.lease_until = "cancelled", utcnow(), None
        row.duration_ms = max(0, round((row.completed_at - (row.started_at or row.created_at)).total_seconds() * 1000))
        row.result = None
        event(row, "status", status="cancelled")
        return row
    return transaction(db, save)


def check_source(db, actor, citation, request_id):
    if citation["kind"] == "knowledge":
        query = eligible_documents(actor).with_only_columns(KnowledgeDocument.id).where(
            KnowledgeDocument.id == citation["document_id"],
            KnowledgeDocument.content_version == citation["content_version"],
        )
        return db.scalar(query) is not None
    try:
        crm = CRMService(db, actor, request_id)
        item = crm.get(citation["entity"], citation["id"])
        return item["version"] == citation["version"] and not item["archived_at"]
    except DomainError:
        return False


def run_view(db, actor, row, *, include_result=False, request_id=""):
    data = serialize(row)
    for field in ("result", "events", "lease_until"):
        data.pop(field, None)
    if row.status in ACTIVE and row.lease_until and row.lease_until <= utcnow():
        data.update(status="failed", error_code="RUN_EXPIRED", error_message="执行中断，请重新发起")
    if row.status == "awaiting_customer" and row.result_expires_at <= utcnow():
        data.update(status="failed", error_code="RUN_EXPIRED", error_message="客户选择已过期，请重新发起")
    if row.customer_id:
        try:
            customer = CRMService(db, actor, request_id).get("customers", row.customer_id)
            if customer["archived_at"]:
                raise DomainError(404, "NOT_FOUND", "")
        except DomainError:
            data["customer_id"] = None
            if include_result:
                data["result"] = None
                data["result_unavailable"] = "客户资料访问权限已变更"
            return data
    if not include_result:
        return data
    data["agents"] = list({item["data"]["agent_name"]: item["data"]
                           for item in row.events if item["event"] == "agent"}.values())
    data["result"] = None
    if not row.result or row.result_expires_at <= utcnow() or data["error_code"] == "RUN_EXPIRED":
        return data
    result = dict(row.result)
    result.pop("_workflow_request", None)
    result.pop("_intent_explicit", None)
    if "candidates" in result:
        available = []
        for candidate in result["candidates"]:
            try:
                current = CRMTools(db, actor, request_id).get_customer_profile(candidate["id"])
                available.append({key: current[key] for key in ("id", "name", "industry", "owner")})
            except DomainError:
                continue
        result["candidates"] = available
        if not available:
            data["result_unavailable"] = "当前没有可选择的可访问客户"
    citations = [item for section in result["sections"] for item in section["citations"]]
    citations += [item for item in result.get("crm_summary", [])]
    signals = {(item["kind"], item.get("id", item.get("chunk_id"))): item for item in citations}
    if all(check_source(db, actor, item, request_id) for item in signals.values()):
        workflow = result.get("workflow")
        if workflow:
            current = artifact_view(db, actor, row, workflow, request_id)
            if current is None:
                data["result_unavailable"] = "知识来源或访问权限已变更，请重新执行"
                return data
            result["workflow"] = current
        data["result"] = result
    else:
        data["result_unavailable"] = "来源内容或访问权限已变更，请重新执行"
    return data


class StopRun(Exception):
    pass


def execute_run(make_session, cfg, user_id, session_id, identity, request_id, *,
                make_models=Models, knowledge_store=None, architecture="multi", trace_sink=None):
    if architecture not in {"simple", "multi"}:
        raise ValueError("Unknown workflow architecture")
    metadata = {"run_id": identity, "user_id": user_id, "architecture_type": architecture,
                "model_name": cfg.llm_model}
    if trace_sink is None:
        with local_trace(cfg.ai_trace_directory, **metadata) as root:
            return _execute_run(make_session, cfg, user_id, session_id, identity, request_id, make_models,
                                knowledge_store, architecture, root)
    rows = []
    try:
        with capture(**metadata) as (rows, root):
            return _execute_run(make_session, cfg, user_id, session_id, identity, request_id, make_models,
                                knowledge_store, architecture, root)
    finally:
        trace_sink(rows)


def _execute_run(make_session, cfg, user_id, session_id, identity, request_id, make_models,
                 knowledge_store, architecture, root):
    models = make_models(cfg)
    started = monotonic()
    with make_session() as db:
        try:
            row = owned_run(db, user_id, identity, lock=True)
            if row.status != "pending" or row.lease_until <= utcnow():
                return
            actor = actor_for_job(db, user_id, session_id)
            row.status, row.started_at, row.lease_until = "running", row.started_at or utcnow(), utcnow() + LEASE
            state = {"user_id": user_id, "conversation_id": row.conversation_id, "run_id": identity,
                     "intent": row.intent or ("knowledge_qa" if actor.role == "admin" else None),
                     "customer_id": row.customer_id, "user_query": row.result["query"],
                     "intent_explicit": row.result.get("_intent_explicit", True),
                     "workflow_request": row.result.get("_workflow_request", {})}
            root.update(conversation_id=row.conversation_id, workflow_type=state["intent"])
            event(row, "status", status="running")
            db.commit()

            def active_row():
                current = owned_run(db, user_id, identity, lock=True)
                if current.status != "running":
                    raise StopRun()
                if monotonic() - started > 210:
                    fail(504, "RUN_TIMEOUT", "工作流执行超时，请重试")
                actor_for_job(db, user_id, session_id)
                if current.customer_id:
                    CRMTools(db, actor, request_id).get_customer_profile(current.customer_id)
                selected = state["workflow_request"]
                if selected.get("context_kind"):
                    context = CRMService(db, actor, request_id).sales_context(selected["context_kind"], selected["context_id"])
                    if context["customer_id"] != current.customer_id:
                        fail(409, "SOURCE_CHANGED", "所选业务记录已变更")
                return current

            step_started = monotonic()
            retry_count = 0

            def on_step(step, retry=False, **fields):
                nonlocal step_started, retry_count
                current = active_row()
                if retry:
                    retry_count += 1
                    annotate("node", retry_count=1)
                if current.step and current.intent in SALES_INTENTS:
                    event(current, "node", node_name=current.step, duration_ms=round((monotonic() - step_started) * 1000),
                          retry_count=retry_count, workflow_type=current.intent, thread_id=identity)
                step_started = monotonic()
                current.step = step
                for key, value in fields.items():
                    setattr(current, key, value)
                event(current, "progress", step=step)
                db.commit()

            def on_section(section):
                current = active_row()
                if not all(check_source(db, actor, item, request_id) for item in section["citations"]):
                    fail(409, "SOURCE_CHANGED", "来源内容或访问权限已变更，请重新执行")
                sections = [*current.result["sections"], section]
                current.result = {**current.result, "sections": sections}
                event(current, "section", index=len(sections) - 1)
                db.commit()

            def on_context(summary, limited):
                current = active_row()
                current.result = {**current.result, "crm_summary": summary, "limited": limited}
                db.commit()

            def on_agent(agent_name, status, **metadata):
                current = active_row()
                event(current, "agent", agent_name=agent_name, status=status, **metadata)
                db.commit()
                logger.info("agent run=%s conversation=%s user=%s parent=supervisor delegated=%s status=%s metadata=%s",
                            identity, state["conversation_id"], user_id, agent_name, status, metadata)

            options = {"on_context": on_context, "knowledge_store": knowledge_store}
            workflow = run_simple_workflow
            if architecture == "multi":
                workflow = run_workflow
                options.update(on_agent=on_agent, mcp_client=(
                    CRMClient(cfg, user_id, session_id, identity, state["conversation_id"])
                    if cfg.crm_mcp_url else None
                ))
            result = workflow(state, cfg, db, actor, request_id, models, on_step, on_section, **options)
            row = active_row()
            row.status = result["execution_status"]
            row.intent = result.get("intent")
            if row.status == "awaiting_customer":
                row.result = {**row.result, "candidates": result["candidates"]}
            elif result.get("sales_result"):
                row.status = "running"
                save_artifact(db, actor, request_id, row, result["sales_result"])
                if row.status == "running":
                    row.status, row.completed_at = "completed", utcnow()
            else:
                row.result = {**row.result, "answer": result.get("answer", "")}
                row.completed_at = utcnow()
            row.lease_until = None
            event(row, "status", status=row.status)
        except StopRun:
            root.update(status="cancelled")
            db.rollback()
            return
        except Exception as exc:
            if not isinstance(exc, DomainError):
                logger.warning("ai_run_failed id=%s error_type=%s", identity, type(exc).__name__)
            db.rollback()
            row = owned_run(db, user_id, identity, lock=True)
            if row.status not in ACTIVE:
                return
            row.status, row.completed_at, row.lease_until = "failed", utcnow(), None
            row.error_code, row.error_message = (
                (exc.code, exc.message) if isinstance(exc, DomainError)
                else ("RUN_FAILED", "工作流暂不可用，请稍后重试")
            )
            row.result = {**row.result, "sections": []} if row.result else None
            event(row, "status", status="failed")
        root.update(status=row.status, workflow_type=row.intent, error_code=safe_error_code(row.error_code),
                    total_tokens=models.usage.get("total_tokens"), estimated_cost=None)
        previous = row.duration_ms or 0
        row.duration_ms = previous + round((monotonic() - started) * 1000)
        row.model_duration_ms = (row.model_duration_ms or 0) + models.call_ms
        recorded = row.token_usage or {}
        for key, value in models.usage.items():
            recorded[key] = recorded.get(key, 0) + value
        row.token_usage = recorded or None
        db.commit()
        logger.info("ai_run id=%s intent=%s status=%s duration_ms=%d error_code=%s",
                    identity, row.intent, row.status, row.duration_ms, row.error_code)
