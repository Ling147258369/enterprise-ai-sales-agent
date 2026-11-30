from datetime import datetime
from decimal import Decimal
from types import SimpleNamespace
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.core.exceptions import DomainError
from app.core.permissions import admin, crm_role
from app.schemas import CustomerCreate, OpportunityCreate, TaskCreate, UserPatch, Version
from app.services import opportunity_transition, task_transition


@pytest.mark.parametrize("role", ["sales", "manager", "admin"])
def test_administrative_and_crm_roles_are_disjoint(role):
    actor = SimpleNamespace(role=role)
    allowed, denied = (admin, crm_role) if role == "admin" else (crm_role, admin)
    allowed(actor)
    with pytest.raises(DomainError) as failure:
        denied(actor)
    assert failure.value.status == 403


@pytest.mark.parametrize("source,target,role,reason,valid", [
    ("needs_confirmed", "solution", "sales", None, True),
    ("needs_confirmed", "negotiation", "manager", None, False),
    ("negotiation", "won", "sales", None, True),
    ("solution", "needs_confirmed", "sales", None, False),
    ("solution", "needs_confirmed", "sales", "需求需要重新确认", True),
    ("won", "solution", "sales", "重新进入沟通", False),
    ("won", "solution", "manager", None, False),
    ("won", "solution", "manager", "重新进入沟通", True),
    ("won", "lost", "manager", "重新进入沟通", False),
])
def test_opportunity_stage_progression(source, target, role, reason, valid):
    if valid:
        opportunity_transition(source, target, role, reason)
    else:
        with pytest.raises(DomainError) as failure:
            opportunity_transition(source, target, role, reason)
        assert (failure.value.status, failure.value.code) == (409, "INVALID_TRANSITION")


@pytest.mark.parametrize("source,target,valid", [
    ("open", "in_progress", True),
    ("in_progress", "done", True),
    ("open", "cancelled", True),
    ("open", "done", False),
    ("done", "open", False),
    ("cancelled", "in_progress", False),
])
def test_task_status_progression(source, target, valid):
    if valid:
        task_transition(source, target)
    else:
        with pytest.raises(DomainError) as failure:
            task_transition(source, target)
        assert failure.value.code == "INVALID_TRANSITION"


@pytest.mark.parametrize("amount", ["-0.01", "1.001", "10000000000000000.00", "NaN"])
def test_out_of_range_or_imprecise_amount_is_rejected(amount):
    with pytest.raises(ValidationError):
        OpportunityCreate(customer_id=uuid4(), title="采购", amount=amount)


def test_decimal_boundary_and_utc_microseconds():
    maximum = "9999999999999999.99"
    opportunity = OpportunityCreate(customer_id=uuid4(), title="采购", amount=maximum)
    assert opportunity.amount == Decimal(maximum)
    data = {"customer_id": uuid4(), "title": "沟通", "assignee_id": uuid4()}
    task = TaskCreate(**data, due_at="2026-12-01T09:30:04.000005+08:00")
    assert task.due_at == datetime(2026, 12, 1, 1, 30, 4, 5)
    with pytest.raises(ValidationError):
        TaskCreate(**data, due_at="2026-12-01T09:30:04")


@pytest.mark.parametrize(("schema", "payload"), [
    (CustomerCreate, {"name": "   "}),
    (CustomerCreate, {"name": "客户", "created_by": str(uuid4())}),
    (Version, {"version": "1"}),
    (Version, {"version": 0}),
    (UserPatch, {"version": 1, "is_active": 1}),
])
def test_invalid_crm_fields_do_not_coerce_or_override_server_properties(schema, payload):
    with pytest.raises(ValidationError):
        schema.model_validate(payload)

