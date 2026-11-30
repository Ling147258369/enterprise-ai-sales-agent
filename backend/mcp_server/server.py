import asyncio
import logging
from collections import OrderedDict
from threading import Lock
from time import monotonic
from typing import Literal
from uuid import UUID, uuid4

import jwt
from anyio import to_thread
from jsonschema import FormatChecker, ValidationError, validate
from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.exceptions import ToolError
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import ToolAnnotations
from pydantic import BaseModel, ConfigDict, Field
from starlette.requests import Request
from starlette.responses import JSONResponse

from app.ai.crm_tools import CRMTools
from app.ai.mcp_client import APPROVED_TASK_TOOL, ENTITIES, TOOL_ALLOWLIST, ToolResult
from app.ai.runs import actor_for_job, owned_run
from app.auth import protect_write
from app.core.config import settings
from app.core.exceptions import DomainError, fail
from app.db import sessions, utcnow
from app.models import AuditLog
from app.sales.approvals import execute_approved_task

logger = logging.getLogger(__name__)


class SelectedRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["contacts", "opportunities", "activities", "tasks", "customers"]
    id: UUID


class AuthorizedMCP(FastMCP):
    async def list_tools(self):
        request = self.get_context().request_context.request
        allowed = TOOL_ALLOWLIST.get(request.state.claims["agent"], ())
        tools = [tool for tool in await super().list_tools() if tool.name in allowed]
        for tool in tools:
            tool.inputSchema["additionalProperties"] = False
        return tools

    async def call_tool(self, name, arguments):
        tool = next((tool for tool in await self.list_tools() if tool.name == name), None)
        if tool is None:
            raise ToolError("MCP_TOOL_FORBIDDEN")
        try:
            validate(arguments, tool.inputSchema, format_checker=FormatChecker())
        except ValidationError:
            raise ToolError("MCP_INVALID_ARGUMENTS") from None
        return await super().call_tool(name, arguments)


def create_app(make_session=None, cfg=None):
    cfg = cfg or settings()
    secret = cfg.crm_mcp_secret.get_secret_value()
    mcp = AuthorizedMCP(
        "Sales Copilot CRM", stateless_http=True, json_response=True,
        transport_security=TransportSecuritySettings(
            enable_dns_rebinding_protection=True,
            allowed_hosts=["127.0.0.1:*", "localhost:*", "127.0.0.1", "localhost", "testserver"],
            allowed_origins=[],
        ),
    )
    buckets = OrderedDict()
    rate_lock = Lock()

    def rate_limited(user_id):
        minute = int(monotonic() // 60)
        with rate_lock:
            current_minute, count = buckets.pop(user_id, (minute, 0))
            count = count + 1 if current_minute == minute else 1
            buckets[user_id] = (minute, count)
            if len(buckets) > 4096:
                buckets.popitem(last=False)
            return count > 120

    def authorize(request):
        auth = request.headers.get("Authorization", "")
        if len(secret) < 32 or not auth.startswith("Bearer ") or len(auth) > 2048:
            raise jwt.InvalidTokenError()
        claims = jwt.decode(auth[7:], secret, algorithms=["HS256"], audience="sales-crm-mcp",
                            options={"require": ["sub", "sid", "run", "conversation", "agent", "exp"]})
        for key in ("sub", "sid", "run", "conversation"):
            UUID(claims[key])
        if claims["agent"] not in TOOL_ALLOWLIST:
            raise jwt.InvalidTokenError()
        return claims

    def dispatch(claims, name, action, approval_id):
        request_id = str(uuid4())
        started = monotonic()
        status, code = "failed", None
        try:
            if name not in TOOL_ALLOWLIST.get(claims["agent"], ()):
                fail(403, "MCP_TOOL_FORBIDDEN", "当前智能体无权调用此工具")
            with (make_session or sessions())() as db:
                actor = actor_for_job(db, claims["sub"], claims["sid"])
                run = owned_run(db, actor.id, claims["run"])
                if run.conversation_id != claims["conversation"]:
                    fail(403, "MCP_RUN_INACTIVE", "当前执行无权调用 CRM 工具")
                if name == APPROVED_TASK_TOOL:
                    if not approval_id or approval_id != claims.get("approval"):
                        fail(403, "MCP_APPROVAL_FORBIDDEN", "执行凭据与审批不匹配")
                    protect_write(db, actor.id, claims["sid"])
                    data = execute_approved_task(db, actor, request_id, approval_id, run.id)
                    status, code = data["status"], (data["execution_result"] or {}).get("error_code")
                    return ToolResult(data=data)
                if run.status != "running" or run.lease_until is None or run.lease_until <= utcnow():
                    fail(403, "MCP_RUN_INACTIVE", "当前执行无权调用 CRM 工具")
                data = action(CRMTools(db, actor, request_id))
                db.add(AuditLog(actor_id=actor.id, entity_type="agent_runs", entity_id=run.id,
                                action="mcp_read", run_id=run.id, request_id=request_id, changes={"tool_name": name}))
                db.commit()
            status = "completed"
            return ToolResult(data=data)
        except DomainError as exc:
            code = exc.code
            return ToolResult(status=exc.status, error_code=exc.code, message=exc.message)
        except Exception:
            code = "MCP_TOOL_FAILED"
            return ToolResult(status=503, error_code=code, message="CRM 工具执行失败")
        finally:
            logger.info(
                "mcp_tool server=crm run=%s conversation=%s user=%s parent=supervisor agent=%s tool=%s "
                "status=%s duration_ms=%d error_code=%s", claims["run"], claims["conversation"], claims["sub"],
                claims["agent"], name, status, round((monotonic() - started) * 1000), code,
            )

    async def execute(name, action=None, *, approval_id=None):
        request = mcp.get_context().request_context.request
        try:
            async with asyncio.timeout(cfg.crm_mcp_timeout_seconds):
                return await to_thread.run_sync(
                    dispatch, request.state.claims, name, action, approval_id, abandon_on_cancel=True,
                )
        except TimeoutError:
            return ToolResult(status=504, error_code="MCP_TIMEOUT", message="CRM 工具执行超时")

    read = ToolAnnotations(readOnlyHint=True, destructiveHint=False, openWorldHint=False)

    @mcp.tool(annotations=read)
    async def crm_search_customers(name: str = Field(min_length=1, max_length=200)) -> ToolResult:
        """Find accessible active customers by exact company name. Returns customer IDs, names and industries."""
        return await execute("crm_search_customers", lambda crm: crm.service.match_customer_name(name))

    @mcp.tool(annotations=read)
    async def crm_get_customer_profile(customer_id: UUID) -> ToolResult:
        """Read the profile of one accessible active customer using its CRM UUID."""
        return await execute("crm_get_customer_profile", lambda crm: crm.get_customer_profile(str(customer_id)))

    @mcp.tool(annotations=read)
    async def crm_get_customer_context(customer_id: UUID, selected: SelectedRecord | None = None) -> ToolResult:
        """Read a bounded customer profile and related records. An optional record must belong to the same customer."""
        def context(crm):
            if selected and selected.kind == "customers" and selected.id != customer_id:
                fail(409, "SOURCE_CHANGED", "所选客户与业务上下文不一致")
            selection = {"context_kind": selected.kind, "context_id": str(selected.id)} if selected else None
            return crm.get_customer_context(str(customer_id), selection)

        return await execute("crm_get_customer_context", context)

    def register_entity(kind, singular):
        list_name = f"crm_list_{kind}"
        detail_name = f"crm_get_{singular}_detail"

        def page(crm, customer_id, limit, after):
            if crm.service.customer(customer_id).archived_at:
                fail(404, "NOT_FOUND", "客户不存在或不可访问")
            return crm.service.list(kind, {"customer_id": customer_id}, limit, after)

        async def records(customer_id: UUID, limit: int = Field(20, ge=1, le=50),
                          after: str | None = Field(None, max_length=2048)) -> ToolResult:
            return await execute(list_name, lambda crm: page(crm, str(customer_id), limit, after))

        def detail(crm, identity):
            row = crm.service.get(kind, str(identity))
            customer = crm.service.customer(row["customer_id"])
            if row["archived_at"] or customer.archived_at:
                fail(404, "NOT_FOUND", "业务对象不存在或不可访问")
            return row

        async def record(identity: UUID) -> ToolResult:
            return await execute(detail_name, lambda crm: detail(crm, identity))

        mcp.tool(name=list_name, annotations=read,
                 description=f"List accessible {kind} for a customer UUID. Returns records and a pagination cursor.")(records)
        mcp.tool(name=detail_name, annotations=read,
                 description=f"Read one accessible, unarchived {singular} by record UUID.")(record)

    for kind, singular in ENTITIES.items():
        register_entity(kind, singular)

    @mcp.tool(annotations=ToolAnnotations(readOnlyHint=False, idempotentHint=True, openWorldHint=False))
    async def crm_create_followup_task_after_approval(approval_id: UUID) -> ToolResult:
        """Execute a persisted human-approved follow-up task. Requires an approval-bound executor credential."""
        return await execute(APPROVED_TASK_TOOL, approval_id=str(approval_id))

    app = mcp.streamable_http_app()

    async def health(request):
        return JSONResponse({"status": "alive" if len(secret) >= 32 else "unconfigured"},
                            status_code=200 if len(secret) >= 32 else 503)

    app.add_route("/health", health)

    @app.middleware("http")
    async def authenticate(request: Request, call_next):
        if request.url.path == "/mcp":
            try:
                request.state.claims = authorize(request)
            except (jwt.InvalidTokenError, ValueError, TypeError, AttributeError):
                return JSONResponse({"error": "MCP_AUTH_REQUIRED"}, status_code=401)
            if rate_limited(request.state.claims["sub"]):
                return JSONResponse({"error": "MCP_RATE_LIMITED"}, status_code=429)
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        return response

    return app

