from typing import Literal
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, Query, Request
from sqlalchemy import and_, or_, select

from app.ai import api as ai_api
from app.ai.contracts import Input
from app.ai.mcp_client import APPROVED_TASK_TOOL, CRMClient
from app.ai.runs import create_run, owned_run, run_view
from app.ai.tracing import local_trace
from app.api import envelope
from app.auth import current_user
from app.core.exceptions import fail
from app.core.permissions import crm_role, scope
from app.db import get_db, utcnow
from app.models import Approval, Customer
from app.services import CRMService
from .approvals import approval_view, decide_approval, edit_approval, get_approval
from .artifacts import edit_artifact
from .contracts import (
    SALES_INTENTS, ActionType, ApprovalConfirmation, ApprovalEdit, ApprovalRejection, ApprovalStatus, WorkflowEdit,
)
from app.schemas import Version

router = APIRouter(prefix="/api/v1", tags=["Sales workflows and approvals"])


@router.patch("/agent/runs/{identity}/draft")
def save_draft(identity: UUID, edit: WorkflowEdit, request: Request,
               actor=Depends(current_user), db=Depends(get_db)):
    return envelope(request, edit_artifact(db, actor, str(identity), request.state.request_id, edit))


@router.post("/agent/runs/{identity}/regenerate", status_code=202)
def regenerate(identity: UUID, request: Request, background: BackgroundTasks, draft: Literal["email"] | None = None,
               actor=Depends(current_user), db=Depends(get_db)):
    original = owned_run(db, actor.id, str(identity))
    if (original.intent not in SALES_INTENTS or not original.result or not original.customer_id
            or original.result_expires_at <= utcnow() or original.status not in {"completed", "awaiting_approval", "failed"}):
        fail(409, "REGENERATION_UNAVAILABLE", "此工作流无法重新生成")
    if draft and original.intent not in {"sales_followup", "email_draft"}:
        fail(422, "INVALID_DRAFT", "本次运行没有可重新生成的邮件")
    data = Input.model_validate({
        **original.result.get("_workflow_request", {}), "intent": "email_draft" if draft else original.intent,
        "query": original.result["query"], "customer_id": original.customer_id,
        "conversation_id": original.conversation_id,
    })
    cfg = ai_api.settings()
    row = create_run(db, cfg, actor, data)
    ai_api.schedule_run(request, background, db, cfg, row)
    return envelope(request, run_view(db, actor, row))


@router.get("/agent/runs/{identity}/timeline")
def timeline(identity: UUID, request: Request, actor=Depends(current_user), db=Depends(get_db)):
    run = owned_run(db, actor.id, str(identity))
    if run.customer_id:
        CRMService(db, actor, request.state.request_id).customer(run.customer_id)
    return envelope(request, {"thread_id": run.id, "items": [item for item in run.events if item["event"] != "section"]})


@router.get("/approvals")
def list_approvals(request: Request, status: ApprovalStatus | None = None, action_type: ActionType | None = None,
                   customer_id: UUID | None = None, run_id: UUID | None = None, after: UUID | None = None,
                   limit: int = Query(25, ge=1, le=100), actor=Depends(current_user), db=Depends(get_db)):
    crm_role(actor)
    query = select(Approval).join(Customer, Customer.id == Approval.customer_id).where(
        Approval.requested_by == actor.id, scope(actor),
    )
    if status == "expired":
        query = query.where(or_(Approval.status == "expired", and_(Approval.status.in_(("pending", "approved")),
                                                                  Approval.expires_at <= utcnow())))
    elif status == "approved":
        query = query.where(Approval.status.in_(("approved", "executing", "executed", "failed")))
    elif status:
        query = query.where(Approval.status == status)
        if status == "pending":
            query = query.where(Approval.expires_at > utcnow())
    for column, value in ((Approval.action_type, action_type), (Approval.customer_id, customer_id),
                          (Approval.run_id, run_id)):
        if value:
            query = query.where(column == str(value))
    if after:
        previous = get_approval(db, actor, str(after))
        query = query.where(or_(Approval.created_at < previous.created_at, and_(
            Approval.created_at == previous.created_at, Approval.id < previous.id,
        )))
    rows = db.scalars(query.order_by(Approval.created_at.desc(), Approval.id.desc()).limit(limit + 1)).all()
    return envelope(request, {"items": [approval_view(db, row) for row in rows[:limit]],
                              "next_cursor": rows[limit - 1].id if len(rows) > limit else None})


@router.get("/approvals/{identity}")
def approval_detail(identity: UUID, request: Request, actor=Depends(current_user), db=Depends(get_db)):
    return envelope(request, approval_view(db, get_approval(db, actor, str(identity)), detail=True))


@router.patch("/approvals/{identity}")
def revise_approval(identity: UUID, edit: ApprovalEdit, request: Request,
                    actor=Depends(current_user), db=Depends(get_db)):
    return envelope(request, edit_approval(db, actor, request.state.request_id, str(identity), edit))


def traced_decision(db, actor, request, identity, decision, edit, *, remote_execute=None):
    cfg = ai_api.settings()
    with local_trace(cfg.ai_trace_directory, approval_id=str(identity), user_id=actor.id,
                     workflow_type="approval_decision") as trace:
        result = decide_approval(db, actor, request.state.request_id, str(identity), decision, edit,
                                 remote_execute=remote_execute)
        trace.update(status=result["status"])
        return envelope(request, result)


@router.post("/approvals/{identity}/approve")
def approve(identity: UUID, edit: ApprovalConfirmation, request: Request,
            actor=Depends(current_user), db=Depends(get_db)):
    cfg = ai_api.settings()
    user_id, session_id = actor.id, request.state.auth_session.id

    def execute_remote(run_id, conversation_id, approval_id):
        client = CRMClient(cfg, user_id, session_id, run_id, conversation_id, approval_id=approval_id)
        return client.call("approval_executor", APPROVED_TASK_TOOL, approval_id=approval_id)

    return traced_decision(db, actor, request, identity, "approved", edit,
                           remote_execute=execute_remote if cfg.crm_mcp_url else None)


@router.post("/approvals/{identity}/reject")
def reject(identity: UUID, edit: ApprovalRejection, request: Request, actor=Depends(current_user), db=Depends(get_db)):
    return traced_decision(db, actor, request, identity, "rejected", edit)


@router.post("/approvals/{identity}/cancel")
def cancel(identity: UUID, edit: Version, request: Request, actor=Depends(current_user), db=Depends(get_db)):
    return traced_decision(db, actor, request, identity, "cancelled", edit)
