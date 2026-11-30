from app.ai.tracing import annotate, span
import asyncio
import logging
from datetime import datetime, timedelta, timezone

import httpx
import jwt
from mcp import ClientSession, types
from mcp.client.streamable_http import streamable_http_client

from app.core.exceptions import DomainError, fail
from pydantic import BaseModel, ConfigDict, Field, ValidationError

logger = logging.getLogger(__name__)
ENTITIES = {"contacts": "contact", "opportunities": "opportunity", "activities": "activity", "tasks": "task"}
READ_TOOLS = frozenset({
    "crm_search_customers", "crm_get_customer_profile", "crm_get_customer_context",
    *(f"crm_list_{kind}" for kind in ENTITIES),
    *(f"crm_get_{singular}_detail" for singular in ENTITIES.values()),
})
APPROVED_TASK_TOOL = "crm_create_followup_task_after_approval"
TOOL_ALLOWLIST = {"customer_insight": READ_TOOLS, "approval_executor": frozenset({APPROVED_TASK_TOOL})}


class ToolResult(BaseModel):
    """Structured result shared by the versioned CRM client and server."""

    model_config = ConfigDict(extra="forbid")
    data: dict | list[dict] | None = None
    status: int = Field(200, ge=200, le=599)
    error_code: str | None = None
    message: str | None = None


class CRMClient:
    def __init__(self, cfg, user_id, session_id, run_id, conversation_id, *, approval_id=None, transport=None):
        self.url = cfg.crm_mcp_url
        self.key = cfg.crm_mcp_secret.get_secret_value()
        self.timeout = cfg.crm_mcp_timeout_seconds
        self.claims = {"sub": user_id, "sid": session_id, "run": run_id, "conversation": conversation_id}
        if approval_id:
            self.claims["approval"] = approval_id
        self.transport = transport

    async def _exchange(self, agent, name, arguments):
        url = httpx.URL(self.url)
        if (url.scheme != "http" or url.host not in {"127.0.0.1", "localhost"} or url.path != "/mcp"
                or url.userinfo or url.query or url.fragment):
            fail(503, "MCP_NOT_CONFIGURED", "CRM 工具服务地址必须指向本机 MCP 端点")
        if len(self.key) < 32:
            fail(503, "MCP_NOT_CONFIGURED", "CRM 工具服务凭据未配置")
        token = jwt.encode({
            **self.claims, "aud": "sales-crm-mcp", "agent": agent,
            "exp": datetime.now(timezone.utc) + timedelta(seconds=self.timeout + 5),
        }, self.key, algorithm="HS256")
        async with asyncio.timeout(self.timeout):
            async with httpx.AsyncClient(
                headers={"Authorization": f"Bearer {token}"}, timeout=self.timeout,
                trust_env=False, follow_redirects=False, transport=self.transport,
            ) as http:
                async with streamable_http_client(self.url, http_client=http) as (read, write, _):
                    async with ClientSession(read, write) as session:
                        with span("mcp_phase", "initialize"):
                            await session.initialize()
                        annotate("mcp", connection_status="initialized")
                        if name is None:
                            return await self._discover(session, agent)
                        # The allowlist and server contract define known tools. Keep discovery
                        # available for diagnostics and for distinguishing missing tools on failure.
                        with span("mcp_phase", "execute"):
                            response = await session.send_request(
                                types.ClientRequest(types.CallToolRequest(params=types.CallToolRequestParams(
                                    name=name, arguments=arguments,
                                ))),
                                types.CallToolResult,
                            )
                        if response.isError or not isinstance(response.structuredContent, dict):
                            if name not in await self._discover(session, agent):
                                fail(503, "MCP_TOOL_UNAVAILABLE", "CRM 工具未发布")
                            fail(502, "MCP_TOOL_FAILED", "CRM 工具调用失败")
        with span("mcp_phase", "decode"):
            try:
                return ToolResult.model_validate(response.structuredContent)
            except ValidationError:
                fail(502, "MCP_TOOL_FAILED", "CRM 工具调用失败")

    async def _discover(self, session, agent):
        tools = {}
        cursor = None
        with span("mcp_phase", "discover"):
            for _ in range(5):
                page = await session.list_tools(cursor=cursor)
                tools.update((tool.name, tool) for tool in page.tools
                             if tool.name in TOOL_ALLOWLIST.get(agent, ()))
                cursor = page.nextCursor
                if not cursor:
                    break
        return tools

    def discover(self, agent):
        return self._request(agent, None, None)

    def _request(self, agent, name, arguments):
        try:
            return asyncio.run(self._exchange(agent, name, arguments))
        except DomainError:
            raise
        except Exception as exc:
            errors = [exc]
            while errors:
                error = errors.pop()
                if isinstance(error, (TimeoutError, httpx.TimeoutException)):
                    fail(504, "MCP_TIMEOUT", "CRM 工具响应超时，请重试")
                if isinstance(error, ExceptionGroup):
                    errors.extend(error.exceptions)
            logger.warning("mcp_connection_failed run=%s type=%s", self.claims["run"], type(exc).__name__)
            fail(503, "MCP_UNAVAILABLE", "CRM 工具服务暂不可用，请重试")

    def call(self, agent, tool_name, **arguments):
        with span("mcp", tool_name, mcp_server="sales-crm-mcp", connection_status="pending"):
            if tool_name not in TOOL_ALLOWLIST.get(agent, ()):
                fail(403, "MCP_TOOL_FORBIDDEN", "当前智能体无权调用此工具")
            result = self._request(agent, tool_name, arguments)
            if result.error_code and result.status >= 400 and result.message:
                fail(result.status, result.error_code, result.message)
            if result.data is None or result.status >= 400 or result.error_code:
                fail(502, "MCP_TOOL_FAILED", "CRM 工具调用失败")
            return result.data


