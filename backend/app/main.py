import json
import logging
from time import perf_counter
from uuid import uuid4
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import SQLAlchemyError
from starlette.exceptions import HTTPException
from app.api import router
from app.ai.api import router as ai_router
from app.core.exceptions import DomainError
from app.sales.api import router as sales_router

logger = logging.getLogger("uvicorn.error.crm")
app = FastAPI(title="Sales Copilot AI", version="0.4.0")
app.include_router(router)
app.include_router(ai_router)
app.include_router(sales_router)


def error(request, status, code, message, details=None):
    return JSONResponse(
        status_code=status,
        content={
            "error": {"code": code, "message": message, "details": details or {}},
            "request_id": request.state.request_id,
        },
    )


@app.middleware("http")
async def request_context(request: Request, call_next):
    request.state.request_id = str(uuid4())
    start = perf_counter()
    try:
        response = await call_next(request)
    except Exception as exc:
        # Never log exception text: DB driver messages may contain credentials or business data.
        logger.error(json.dumps({"request_id": request.state.request_id, "error_type": type(exc).__name__}))
        response = error(request, 500, "INTERNAL_ERROR", "服务暂不可用")
    response.headers["X-Request-ID"] = request.state.request_id
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    route = request.scope.get("route")
    logger.info(
        json.dumps(
            {
                "request_id": request.state.request_id,
                "method": request.method,
                "route": getattr(route, "path", None),
                "status": response.status_code,
                "duration_ms": round((perf_counter() - start) * 1000, 2),
            }
        )
    )
    return response


@app.exception_handler(DomainError)
async def domain_error(request, exc):
    return error(request, exc.status, exc.code, exc.message)


@app.exception_handler(HTTPException)
async def http_error(request, exc):
    code, message = {
        404: ("NOT_FOUND", "接口不存在"),
        405: ("METHOD_NOT_ALLOWED", "接口不支持该 HTTP 方法"),
    }.get(exc.status_code, ("HTTP_ERROR", "请求失败"))
    response = error(request, exc.status_code, code, message)
    response.headers.update(exc.headers or {})
    return response


@app.exception_handler(RequestValidationError)
async def validation_error(request, exc):
    return error(
        request,
        422,
        "VALIDATION_ERROR",
        "请求参数不合法",
        {"fields": [".".join(str(x) for x in e["loc"]) for e in exc.errors()]},
    )


@app.exception_handler(SQLAlchemyError)
async def database_error(request, exc):
    return error(request, 503, "SERVICE_UNAVAILABLE", "数据库暂不可用")


@app.get("/api/v1/health")
def health(request: Request):
    return {"data": {"status": "alive", "database_checked": False}, "request_id": request.state.request_id}
