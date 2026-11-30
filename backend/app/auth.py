import secrets
import threading
import time
from collections import defaultdict, deque
from datetime import timedelta
from fastapi import Depends, Request
from sqlalchemy import select
from app.db import get_db, utcnow
from app.models import User, AuthSession, AuditLog
from app.core.config import settings
from app.core.exceptions import fail
from app.core.security import digest, verify, csrf_for, DUMMY_HASH
from app.services import serialize, transaction

COOKIE = "sales_session"
_attempts = defaultdict(deque)
_guard = threading.Lock()


def rate_limit(key):
    now = time.monotonic()
    with _guard:
        for stale in list(_attempts):
            if not _attempts[stale] or _attempts[stale][-1] < now - 300:
                del _attempts[stale]
        bucket = _attempts[key]
        while bucket and bucket[0] < now - 300:
            bucket.popleft()
        if len(bucket) >= 10:
            fail(429, "RATE_LIMITED", "登录尝试过多，请五分钟后重试")
        bucket.append(now)


def current_user(request: Request, db=Depends(get_db)):
    token = request.cookies.get(COOKIE)
    if not token or len(token) > 128 or len(settings().session_secret) < 32:
        fail(401, "SESSION_REQUIRED", "请重新登录")

    session_hash = digest(token)
    row = db.execute(
        select(AuthSession, User)
        .join(User, User.id == AuthSession.user_id)
        .where(AuthSession.token_hash == session_hash)
    ).one_or_none()
    if row is None:
        fail(401, "SESSION_REQUIRED", "请重新登录")
    session, user = row
    validate_session(session, user)

    if request.method not in ("GET", "HEAD", "OPTIONS"):
        csrf = request.headers.get("X-CSRF-Token", "")
        if len(csrf) != 64 or not secrets.compare_digest(digest(csrf), session.csrf_hash):
            fail(403, "CSRF_INVALID", "安全校验失败，请刷新页面")

        protect_write(db, user.id, session.id)
    request.state.auth_session = session
    return user


def protect_write(db, user_id, session_id):
    def authorize_write():
        # Lock in the same user -> session order as account administration.
        user = db.get(User, user_id, with_for_update=True, populate_existing=True)
        session = db.get(AuthSession, session_id, with_for_update=True, populate_existing=True)
        validate_session(session, user)
        if session.user_id != user.id:
            fail(401, "SESSION_REQUIRED", "请重新登录")

    db.info["authorize_write"] = authorize_write


def validate_session(session, user):
    if (
        not session
        or not user
        or not user.is_active
        or session.revoked_at is not None
        or session.expires_at <= utcnow()
        or session.session_version != user.session_version
    ):
        fail(401, "SESSION_REQUIRED", "请重新登录")


def login(payload, request, response, db):
    if len(settings().session_secret) < 32:
        fail(503, "SERVICE_UNAVAILABLE", "请在本机配置至少32字符的 SESSION_SECRET")
    if settings().app_env == "production" and not settings().cookie_secure:
        fail(503, "SERVICE_UNAVAILABLE", "生产环境必须启用安全 Cookie")
    media_type = request.headers.get("Content-Type", "").split(";", 1)[0].strip().lower()
    if media_type != "application/json" or request.headers.get("Sec-Fetch-Site") == "cross-site":
        fail(403, "CSRF_INVALID", "登录请求须来自同站点并使用 JSON")
    # No forwarded headers are trusted by this single-process development server.
    rate_limit(request.client.host if request.client else "unknown")
    token = secrets.token_urlsafe(48)
    csrf = csrf_for(token)

    def operation():
        user = db.scalar(
            select(User)
            .where(User.email == str(payload.email).strip().lower())
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        correct = verify(payload.password, user.password_hash if user else DUMMY_HASH)
        if not user or not correct or not user.is_active:
            fail(401, "INVALID_CREDENTIALS", "邮箱或密码错误")
        old_token = request.cookies.get(COOKIE)
        if old_token and len(old_token) <= 128:
            old = db.scalar(select(AuthSession).where(AuthSession.token_hash == digest(old_token)))
            if old and old.revoked_at is None:
                old.revoked_at = utcnow()
        db.add(
            AuthSession(
                user_id=user.id,
                token_hash=digest(token),
                csrf_hash=digest(csrf),
                session_version=user.session_version,
                expires_at=utcnow() + timedelta(hours=8),
            )
        )
        db.add(
            AuditLog(
                actor_id=user.id,
                entity_type="auth_sessions",
                action="login",
                request_id=request.state.request_id,
                changes={},
            )
        )
        return serialize(user)

    result = transaction(db, operation)
    response.set_cookie(
        COOKIE, token, max_age=28800, httponly=True, secure=settings().cookie_secure, samesite="lax", path="/api"
    )
    return result


def logout(request, response, db, user):
    def operation():
        request.state.auth_session.revoked_at = utcnow()
        db.add(
            AuditLog(
                actor_id=user.id,
                entity_type="auth_sessions",
                action="logout",
                request_id=request.state.request_id,
                changes={},
            )
        )
        return {"logged_out": True}

    value = transaction(db, operation)
    response.delete_cookie(COOKIE, path="/api", httponly=True, samesite="lax", secure=settings().cookie_secure)
    return value
