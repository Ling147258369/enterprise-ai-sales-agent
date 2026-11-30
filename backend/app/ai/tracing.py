"""Local structured tracing. Call sites provide metadata only, never payloads."""
import json
import logging
import re
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone
from time import monotonic
from uuid import uuid4

from app.core.exceptions import DomainError

logger = logging.getLogger(__name__)
_current = ContextVar("sales_trace", default=None)


@contextmanager
def span(kind, name, **metadata):
    parent = _current.get()
    if parent is None and kind != "workflow":
        yield {}
        return
    identity = uuid4().hex
    rows, trace_id, parent_id = parent or ([], identity, None)
    row = {
        "trace_id": trace_id, "span_id": identity, "parent_span_id": parent_id,
        "kind": kind, "name": name, "start_time": datetime.now(timezone.utc).isoformat(),
        "status": "completed", **metadata,
    }
    rows.append(row)
    token = _current.set((rows, trace_id, identity))
    started = monotonic()
    try:
        yield row
    except BaseException as exc:
        code = exc.code if isinstance(exc, DomainError) else type(exc).__name__
        row.update(status="failed", error_code=safe_error_code(code))
        raise
    finally:
        row.update(end_time=datetime.now(timezone.utc).isoformat(), duration_ms=(monotonic() - started) * 1000)
        _current.reset(token)


@contextmanager
def capture(**metadata):
    rows = []
    token = _current.set((rows, uuid4().hex, None))
    try:
        with span("workflow", "agent_run", **metadata) as root:
            yield rows, root
    finally:
        _current.reset(token)


def annotate(kind, **fields):
    current = _current.get()
    if current is None:
        return
    rows, _, identity = current
    for row in reversed(rows):
        if row["span_id"] == identity:
            if row["kind"] == kind:
                row.update(fields)
                return
            identity = row["parent_span_id"]


def safe_error_code(code):
    if code is None:
        return None
    return code if isinstance(code, str) and re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,63}", code) else "UNKNOWN_ERROR"


@contextmanager
def local_trace(directory, **metadata):
    if directory is None:
        yield {}
        return
    rows = []
    try:
        with capture(**metadata) as (rows, root):
            yield root
    finally:
        if rows:
            try:
                save_trace(directory, rows)
            except OSError:
                logger.warning("ai_trace_export_failed trace=%s", rows[0]["trace_id"])


def save_trace(directory, rows):
    directory.mkdir(parents=True, exist_ok=True)
    with (directory / (rows[0]["trace_id"] + ".json")).open("x", encoding="utf-8") as output:
        json.dump(rows, output, ensure_ascii=False, indent=2)

def traced(kind, name):
    from functools import wraps

    def decorate(action):
        @wraps(action)
        def execute(*args, **kwargs):
            with span(kind, name):
                return action(*args, **kwargs)
        return execute
    return decorate
