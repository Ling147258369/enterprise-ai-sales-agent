import asyncio
import json
import logging
from time import monotonic
from typing import Literal
from uuid import UUID

from anyio import to_thread
from fastapi import APIRouter, BackgroundTasks, Depends, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import and_, or_, select
from sqlalchemy.orm import sessionmaker
from starlette.datastructures import UploadFile
from starlette.formparsers import MultiPartException, MultiPartParser

from app.api import envelope
from app.auth import current_user
from app.core.config import settings
from app.core.exceptions import DomainError, fail
from app.db import get_db, utcnow
from app.models import AgentRun, KnowledgeDocument, SalesPreference, User
from app.services import transaction
from .contracts import Input, Intent, SearchInput, Selection, unwrap_json
from .crm_tools import CRMTools
from .knowledge import Knowledge, MAX_FILE_BYTES, document_view, eligible_documents
from .providers import Models
from .runs import ACTIVE, actor_for_job, cancel_run, create_run, execute_run, owned_run, run_view, select_customer

router = APIRouter(prefix="/api/v1", tags=["Phase 3 AI"])
logger = logging.getLogger("uvicorn.error.crm")


class Version(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: int = Field(ge=1)


class BoundedMultipart(MultiPartParser):
    max_part_size = 128


def require_admin(actor):
    if actor.role != "admin":
        fail(403, "FORBIDDEN", "仅管理员可管理企业知识库和检查模型")


def safe_job(action, *args):
    try:
        action(*args)
    except Exception as exc:
        logger.error("ai_background_failure type=%s", type(exc).__name__)


def make_session(db):
    return sessionmaker(bind=db.get_bind(), expire_on_commit=False, join_transaction_mode="create_savepoint")


@router.get("/ai/config")
def config_status(request: Request, actor=Depends(current_user)):
    cfg = settings()
    model = Models(cfg)
    return envelope(request, {
        "chat_configured": model.configured("llm"),
        "embedding_configured": model.configured("embedding"),
        "knowledge_configured": bool(cfg.mongodb_url.get_secret_value()),
    })


@router.post("/ai/config/check")
def check_config(request: Request, actor=Depends(current_user), db=Depends(get_db)):
    require_admin(actor)
    db.rollback()
    cfg = settings()
    model = Models(cfg)
    outputs = {}

    def chat_ready():
        result = json.loads(unwrap_json("".join(model.chat(
            '你负责固定连通性检查。返回字段 ready 为 true 的 JSON 对象。',
            'Sales Copilot connectivity check. Return {"ready":true}.',
            structured=True, max_tokens=64,
        ))))
        return isinstance(result, dict) and result.get("ready") is True

    for capability, check in (
        ("chat", chat_ready),
        ("embedding", lambda: model.embed(["Sales Copilot connectivity check"]).shape == (1, cfg.embedding_dimension)),
    ):
        try:
            ok = check()
            outputs[capability] = {"ok": bool(ok), **({} if ok else {"code": "MODEL_OUTPUT_INVALID"})}
        except DomainError as exc:
            outputs[capability] = {"ok": False, "code": exc.code, "message": exc.message}
        except (ValueError, TypeError):
            outputs[capability] = {"ok": False, "code": "MODEL_OUTPUT_INVALID"}
    return envelope(request, {
        **outputs, "configured_chat_context_tokens": cfg.llm_context_tokens,
        "configured_embedding_context_tokens": cfg.embedding_context_tokens,
        "embedding_dimension": cfg.embedding_dimension, "tool_calling_required": False,
        "duration_ms": model.call_ms, "token_usage": model.usage or None,
    })


async def bounded_form(request):
    if request.headers.get("content-type", "").split(";")[0].strip().lower() != "multipart/form-data":
        fail(415, "UNSUPPORTED_FILE", "上传请求必须使用 multipart/form-data")
    maximum = MAX_FILE_BYTES + 64 * 1024
    declared = request.headers.get("content-length")
    if declared and declared.isdecimal() and int(declared) > maximum:
        fail(413, "UPLOAD_TOO_LARGE", "文件不能超过 10 MiB")
    over_limit = False

    async def stream():
        nonlocal over_limit
        size = 0
        async for chunk in request.stream():
            size += len(chunk)
            if size > maximum:
                over_limit = True
                raise MultiPartException("upload exceeded maximum")
            yield chunk

    try:
        return await BoundedMultipart(request.headers, stream(), max_files=1, max_fields=1).parse()
    except (MultiPartException, ValueError):
        if over_limit:
            fail(413, "UPLOAD_TOO_LARGE", "文件不能超过 10 MiB")
        fail(422, "INVALID_UPLOAD", "上传表单无效")


def process_document(factory, cfg, identity):
    with factory() as db:
        Knowledge(db, cfg).process(identity)


@router.post(
    "/documents", status_code=202,
    openapi_extra={"requestBody": {
        "required": True,
        "content": {"multipart/form-data": {"schema": {
            "type": "object",
            "required": ["file"],
            "properties": {
                "file": {"type": "string", "format": "binary"},
                "visibility": {"type": "string", "enum": ["company", "managers", "admin"], "default": "company"},
            },
        }}},
    }},
)
async def upload_document(request: Request, background: BackgroundTasks,
                          actor=Depends(current_user), db=Depends(get_db)):
    require_admin(actor)
    form = await bounded_form(request)
    try:
        file = form.get("file")
        visibility = form.get("visibility", "company")
        if not isinstance(file, UploadFile) or not isinstance(visibility, str) or visibility not in {
            "company", "managers", "admin",
        } or set(form) - {"file", "visibility"}:
            fail(422, "INVALID_UPLOAD", "请选择文件及有效的可见范围")
        content = await file.read(MAX_FILE_BYTES + 1)
        cfg = settings()
        service = Knowledge(db, cfg)
        row = await to_thread.run_sync(service.upload, actor, file.filename, content, visibility)
        background.add_task(safe_job, process_document, make_session(db), cfg, row["id"])
        return envelope(request, row)
    finally:
        await form.close()


@router.get("/documents")
def documents(request: Request, limit: int = Query(30, ge=1, le=100), after: UUID | None = None,
              q: str | None = Query(None, max_length=200),
              view: Literal["all", "favorite", "recent"] = "all",
              actor=Depends(current_user), db=Depends(get_db)):
    query = select(KnowledgeDocument) if actor.role == "admin" else eligible_documents(actor)
    if q and q.strip():
        query = query.where(KnowledgeDocument.name.contains(q.strip(), autoescape=True))
    if view != "all" and actor.role != "sales":
        fail(403, "FORBIDDEN", "仅销售人员可访问个人文档收藏")
    preferences = select(SalesPreference).where(SalesPreference.user_id == actor.id,
                                                SalesPreference.resource_kind == "document")
    pref_filter = preferences.with_only_columns(SalesPreference.resource_id)
    if view == "favorite":
        query = query.where(KnowledgeDocument.id.in_(pref_filter.where(SalesPreference.state == "favorite")))
    if view == "recent":
        latest = preferences.where(SalesPreference.last_viewed_at.is_not(None)).subquery()
        query = query.join(latest, KnowledgeDocument.id == latest.c.resource_id).order_by(latest.c.last_viewed_at.desc())
    elif after:
        query = query.where(KnowledgeDocument.id > str(after))
    rows = db.scalars(query.order_by(KnowledgeDocument.id).limit(limit + 1)).all()
    items = [document_view(row) for row in rows[:limit]]
    if actor.role == "sales" and items:
        favorites = set(db.scalars(pref_filter.where(SalesPreference.state == "favorite",
                                                      SalesPreference.resource_id.in_([item["id"] for item in items]))))
        items = [{**item, "favorite": item["id"] in favorites} for item in items]
    return envelope(request, {"items": items,
                              "next_cursor": rows[limit - 1].id if view != "recent" and len(rows) > limit else None})


@router.get("/documents/{identity}")
def document_detail(identity: UUID, request: Request, actor=Depends(current_user), db=Depends(get_db)):
    query = select(KnowledgeDocument) if actor.role == "admin" else eligible_documents(actor)
    row = db.scalar(query.where(KnowledgeDocument.id == str(identity)))
    if not row:
        fail(404, "NOT_FOUND", "文档不存在或不可访问")
    return envelope(request, document_view(row))


@router.post("/documents/{identity}/reprocess", status_code=202)
def reprocess(identity: UUID, payload: Version, request: Request, background: BackgroundTasks,
              actor=Depends(current_user), db=Depends(get_db)):
    require_admin(actor)
    cfg = settings()
    row = Knowledge(db, cfg).schedule(str(identity), payload.version)
    background.add_task(safe_job, process_document, make_session(db), cfg, str(identity))
    return envelope(request, row)


@router.post("/documents/{identity}/archive")
def archive(identity: UUID, payload: Version, request: Request, actor=Depends(current_user), db=Depends(get_db)):
    require_admin(actor)
    return envelope(request, Knowledge(db, settings()).archive(str(identity), payload.version))


@router.delete("/documents/{identity}")
def remove_document(identity: UUID, payload: Version, request: Request, actor=Depends(current_user), db=Depends(get_db)):
    require_admin(actor)
    Knowledge(db, settings()).delete(str(identity), payload.version)
    return envelope(request, {"deleted": True})


@router.get("/documents/{identity}/chunks/{chunk_id}")
def source(identity: UUID, chunk_id: UUID, request: Request, content_version: int = Query(ge=1),
           actor=Depends(current_user), db=Depends(get_db)):
    return envelope(request, Knowledge(db, settings()).source(actor, str(identity), content_version, str(chunk_id)))


@router.post("/knowledge/search")
def search(payload: SearchInput, request: Request, actor=Depends(current_user), db=Depends(get_db)):
    return envelope(request, {"items": Knowledge(db, settings()).search(actor, payload.query, payload.top_k)})


def schedule_run(request, background, db, cfg, row):
    background.add_task(safe_job, execute_run, make_session(db), cfg, row.user_id, request.state.auth_session.id,
                        row.id, request.state.request_id)


@router.post("/agent/runs", status_code=202)
def start_run(payload: Input, request: Request, background: BackgroundTasks,
              actor=Depends(current_user), db=Depends(get_db)):
    cfg = settings()
    row = create_run(db, cfg, actor, payload)
    schedule_run(request, background, db, cfg, row)
    return envelope(request, run_view(db, actor, row))


@router.get("/agent/runs")
def runs(request: Request, customer_id: UUID | None = None, conversation_id: UUID | None = None,
         limit: int = Query(25, ge=1, le=50), after: UUID | None = None,
         intent: list[Intent] | None = Query(None),
         history: Literal["active", "archived"] = "active",
         actor=Depends(current_user), db=Depends(get_db)):
    query = select(AgentRun).where(AgentRun.user_id == actor.id)
    if actor.role == "sales":
        preference = select(SalesPreference.resource_id).where(
            SalesPreference.user_id == actor.id, SalesPreference.resource_kind == "conversation",
        )
        if history == "archived":
            query = query.where(AgentRun.conversation_id.in_(preference.where(SalesPreference.state == "archived")))
        else:
            query = query.where(AgentRun.conversation_id.not_in(
                preference.where(SalesPreference.state.in_(("archived", "deleted")))))
    if customer_id:
        CRMTools(db, actor, request.state.request_id).get_customer_profile(str(customer_id))
        query = query.where(AgentRun.customer_id == str(customer_id))
    if conversation_id:
        query = query.where(AgentRun.conversation_id == str(conversation_id))
    if intent:
        query = query.where(AgentRun.intent.in_(intent))
    if after:
        previous = owned_run(db, actor.id, str(after))
        query = query.where(or_(AgentRun.created_at < previous.created_at, and_(
            AgentRun.created_at == previous.created_at, AgentRun.id < previous.id
        )))
    rows = db.scalars(query.order_by(AgentRun.created_at.desc(), AgentRun.id.desc()).limit(limit + 1)).all()
    return envelope(request, {"items": [run_view(db, actor, row) for row in rows[:limit]],
                              "next_cursor": rows[limit - 1].id if len(rows) > limit else None})


class Preference(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["view", "favorite", "unfavorite", "archive", "restore", "delete"]


@router.put("/sales/preferences/{kind}/{identity}")
def save_preference(kind: Literal["document", "conversation"], identity: UUID, payload: Preference,
                    request: Request, actor=Depends(current_user), db=Depends(get_db)):
    if actor.role != "sales":
        fail(403, "FORBIDDEN", "仅销售人员可设置个人偏好")
    identity = str(identity)

    def save():
        db.scalar(select(User.id).where(User.id == actor.id).with_for_update())
        if kind == "document":
            permitted = {"view": None, "favorite": "favorite", "unfavorite": "normal"}
            resource = eligible_documents(actor).with_only_columns(KnowledgeDocument.id).where(KnowledgeDocument.id == identity)
        else:
            permitted = {"archive": "archived", "restore": "normal", "delete": "deleted"}
            resource = select(AgentRun.id).where(AgentRun.conversation_id == identity, AgentRun.user_id == actor.id)
        if payload.action not in permitted:
            fail(422, "VALIDATION_ERROR", "此操作不适用于所选资源")
        if not db.scalar(resource.limit(1)):
            fail(404, "NOT_FOUND", "资源不存在或不可访问")
        row = db.get(SalesPreference, (actor.id, kind, identity))
        if row is None:
            row = SalesPreference(user_id=actor.id, resource_kind=kind, resource_id=identity, state="normal")
            db.add(row)
        if row.state == "deleted" and payload.action != "delete":
            fail(404, "NOT_FOUND", "资源不存在或不可访问")
        if payload.action == "view":
            row.last_viewed_at = utcnow()
        else:
            row.state = permitted[payload.action]
        return {"state": row.state}

    return envelope(request, transaction(db, save))


@router.get("/agent/runs/{identity}")
def run_detail(identity: UUID, request: Request, actor=Depends(current_user), db=Depends(get_db)):
    row = owned_run(db, actor.id, str(identity))
    return envelope(request, run_view(db, actor, row, include_result=True, request_id=request.state.request_id))


@router.post("/agent/runs/{identity}/input", status_code=202)
def input_customer(identity: UUID, payload: Selection, request: Request, background: BackgroundTasks,
                   actor=Depends(current_user), db=Depends(get_db)):
    cfg = settings()
    row = select_customer(db, actor, str(identity), str(payload.customer_id))
    schedule_run(request, background, db, cfg, row)
    return envelope(request, run_view(db, actor, row))


@router.post("/agent/runs/{identity}/cancel")
def cancel(identity: UUID, request: Request, actor=Depends(current_user), db=Depends(get_db)):
    row = cancel_run(db, actor, str(identity))
    return envelope(request, run_view(db, actor, row, include_result=True, request_id=request.state.request_id))


def sse_message(name, data, identity=None):
    sequence = f"id: {identity}\n" if identity is not None else ""
    return sequence + f"event: {name}\ndata: " + json.dumps(data, ensure_ascii=False) + "\n\n"


@router.get("/agent/runs/{identity}/events")
async def run_events(identity: UUID, request: Request, after: int = Query(0, ge=0),
                     actor=Depends(current_user), db=Depends(get_db)):
    user_id, session_id = actor.id, request.state.auth_session.id
    identity = str(identity)
    row = await to_thread.run_sync(owned_run, db, user_id, identity)
    header = request.headers.get("Last-Event-ID")
    if header:
        if not header.isascii() or not header.isdecimal() or len(header) > 9:
            fail(422, "VALIDATION_ERROR", "无效的事件游标")
        after = max(after, int(header))
    if after > len(row.events):
        fail(422, "VALIDATION_ERROR", "事件游标超出执行记录")
    factory = make_session(db)
    await to_thread.run_sync(db.rollback)

    def snapshot(cursor):
        with factory() as session:
            principal = actor_for_job(session, user_id, session_id)
            row = owned_run(session, user_id, identity)
            return [item for item in row.events if item["id"] > cursor], run_view(
                session, principal, row, include_result=True, request_id=request.state.request_id
            )

    async def stream():
        cursor = after
        last_ping = monotonic()
        try:
            while not await request.is_disconnected():
                events, view = await to_thread.run_sync(snapshot, cursor)
                for item in events:
                    cursor = item["id"]
                    data = item["data"]
                    if item["event"] == "section":
                        sections = (view["result"] or {}).get("sections", [])
                        if data["index"] >= len(sections):
                            continue
                        data = {**data, "section": sections[data["index"]]}
                    yield sse_message(item["event"], data, cursor)
                if view["status"] not in ACTIVE:
                    yield sse_message("done", view)
                    break
                if monotonic() - last_ping >= 12:
                    yield ": keep-alive\n\n"
                    last_ping = monotonic()
                await asyncio.sleep(0.55)
        except DomainError as exc:
            yield sse_message("error", {"code": exc.code, "message": exc.message})
        except Exception as exc:
            logger.error("ai_stream_failure type=%s", type(exc).__name__)
            yield sse_message("error", {"code": "STREAM_FAILED", "message": "事件连接中断，请重新连接"})

    return StreamingResponse(stream(), media_type="text/event-stream", headers={"X-Accel-Buffering": "no"})
