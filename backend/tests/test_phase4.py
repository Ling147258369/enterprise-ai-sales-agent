import json
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from functools import partial
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, event, func, select, update
from sqlalchemy.orm import Session

from app.ai import api as ai_api
from app.ai.contracts import compact_json
from app.core.config import Settings
from app.core.exceptions import DomainError
from app.db import utcnow
from app.models import AgentRun, Approval, AuditLog, Customer, Opportunity, Task, User, WorkflowCheckpoint
from app.sales.approvals import _execute_approved, create_proposals, decide_approval, expire_due_approvals, payload_hash
from app.sales.checkpoints import ApprovalCheckpoint, advance_approval_graph
from app.sales.contracts import ApprovalConfirmation
from app.services import CRMService
from test_api import API, STAMP, crm, expect, login  # noqa: F401
from test_phase3 import MockModels

MEETING = "客户要求提供私有化部署技术文档。客户预算尚未确定。客户同意进入方案沟通阶段。"
TASK = "客户要求提供私有化部署技术文档。"
STAGE = "客户同意进入方案沟通阶段。"


class SalesModels(MockModels):
    broken = False
    fail_once = False
    attempts = 0

    def chat(self, system, content, *, structured=False, max_tokens=1280):
        data = json.loads(content)
        self.usage["total_tokens"] = self.usage.get("total_tokens", 0) + 12
        if "拟定可执行" in system:
            yield compact_json({
                "primary_objective": "核实私有化部署相关需求", "secondary_objectives": [],
                "confirmation_points": ["确认部署约束"], "expected_outcome": "确认下一步计划",
                "products": [{"source_id": "FAKE", "quote": "虚构能力", "need": "部署",
                              "rationale": "虚构理由", "conditions": "待确认"}],
                "agenda": [{"topic": "需求确认", "discussion": "核对部署环境"}], "questions": ["谁是决策人？"],
                "risks": ["预算仍需确认"], "next_steps": ["准备部署资料"], "unknowns": ["参会名单"],
            })
        elif "逐字提取" in system:
            type(self).attempts += 1
            if self.broken or self.fail_once and self.attempts == 1:
                yield '{"budget":{}}'
            else:
                yield compact_json({"needs": [TASK], "next_actions": [TASK], "budget": "100 万",
                                    "open_questions": ["客户预算尚未确定。"], "attendees": ["虚构参会者"]})
        elif "生成销售跟进建议" in system:
            yield compact_json({
                "priority": "high", "recommended_timing": "尽快确认", "channel": "email",
                "discussion_points": ["核实部署约束"], "materials": ["技术文档"],
                "open_questions": ["核实预算"], "opportunity_risks": ["预算不明"],
                "recipient_ids": [item["id"] for item in data["contacts"]] + [str(uuid4())],
                "actions": [
                    {"action_type": "create_followup_task", "title": "提供部署文档", "evidence": TASK, "reason": "客户提出",
                     "due_at": STAMP, "assignee_id": data["assignable"][0]["id"]},
                    {"action_type": "update_opportunity_stage", "title": "推进到方案沟通", "evidence": STAGE,
                     "reason": "客户同意", "stage": "solution"},
                    {"action_type": "create_followup_task", "title": "无证据行动", "evidence": "不存在", "reason": "忽略"},
                    {"action_type": "update_opportunity_notes", "title": "记录客户原文", "evidence": TASK, "reason": "记录需求"},
                ],
            })
        else:
            intent = "visit_preparation" if "拜访" in data["query"] else "meeting_summary"
            yield compact_json({"intent": intent, "customer_name": "虚构销售客户"})


@pytest.fixture
def sales_setup(crm, monkeypatch):  # noqa: F811
    client, password, admin, manager, seller, _, outsider = crm
    cfg = Settings(_env_file=None, llm_model="fixture-phase4", embedding_dimension=2)
    monkeypatch.setattr(ai_api, "settings", lambda: cfg)
    monkeypatch.setattr(ai_api, "execute_run", partial(ai_api.execute_run, make_models=SalesModels))
    monkeypatch.setattr(SalesModels, "attempts", 0)
    headers = login(client, seller, password)
    customer = expect(client.post(API + "/customers", headers=headers, json={"name": "虚构销售客户"}), 201)
    opportunity = expect(client.post(API + "/opportunities", headers=headers, json={
        "customer_id": customer["id"], "title": "私有化部署",
    }), 201)
    return client, headers, customer, opportunity, password, admin, manager, seller, outsider


def start(client, headers, payload):
    result = expect(client.post(API + "/agent/runs", headers=headers, json=payload), 202)
    return expect(client.get(API + "/agent/runs/" + result["id"]), 200)


def followup(client, headers, customer, opportunity):
    return start(client, headers, {"query": "销售跟进", "intent": "sales_followup", "customer_id": customer["id"],
                                   "opportunity_id": opportunity["id"], "followup": {"meeting_content": MEETING}})


def approvals(client, run):
    data = expect(client.get(API + "/approvals", params={"run_id": run["id"]}), 200)
    return {item["action_type"]: item for item in data["items"]}


def approve(client, headers, row, status=200, code=None):
    return expect(client.post(API + "/approvals/" + row["id"] + "/approve", headers=headers,
                              json={"version": row["version"], "payload_hash": row["payload_hash"]}), status, code)


def edit(client, headers, row, **changes):
    payload = {key: value for key, value in row["pending_payload"].items()
               if key not in {"customer_id", "opportunity_id", "source_activity_id"}}
    return expect(client.patch(API + "/approvals/" + row["id"], headers=headers,
                               json={"version": row["version"], "parameters": {**payload, **changes}}), 200)


def test_visit_natural_language_safe_citations_and_saved_draft(sales_setup):
    client, headers, customer, *_ = sales_setup
    run = start(client, headers, {"query": "请准备明天对虚构销售客户的拜访"})
    assert run["status"] == "completed", run["error_code"]
    assert run["intent"] == "visit_preparation" and run["customer_id"] == customer["id"]
    outcome = run["result"]["workflow"]
    assert outcome["profile"]["name"] == customer["name"]
    assert outcome["visit_plan"]["products"] == [] and outcome["knowledge_insufficient"]
    assert outcome["approval_ids"] == []
    plan = {**outcome["visit_plan"], "primary_objective": "人工修订目标"}
    route = API + "/agent/runs/" + run["id"] + "/draft"
    saved = expect(client.patch(route, headers=headers, json={"version": 1, "visit_plan": plan}), 200)
    assert saved["result"]["workflow"]["visit_plan"]["primary_objective"] == "人工修订目标"
    expect(client.patch(route, headers=headers, json={"version": 1, "visit_plan": plan}), 409, "VERSION_CONFLICT")
    assert run["id"] in {item["id"] for item in expect(
        client.get(API + "/agent/runs", params={"intent": "visit_preparation"}), 200)["items"]}


def test_manager_sees_ai_task_written_from_completed_visit(sales_setup):
    seller_client, headers, customer, opportunity, password, _, manager, seller, _ = sales_setup
    visit = expect(seller_client.post(API + "/activities", headers=headers, json={
        "customer_id": customer["id"], "opportunity_id": opportunity["id"],
        "type": "visit", "content": "准备介绍部署流程", "occurred_at": STAMP,
    }), 201)
    path = API + "/activities/" + visit["id"] + "/status"
    visit = expect(seller_client.patch(path, headers=headers, json={
        "version": visit["version"], "status": "in_progress",
    }), 200)
    expect(seller_client.patch(path, headers=headers, json={
        "version": visit["version"], "status": "done", "content": MEETING,
    }), 200)
    run = start(seller_client, headers, {
        "query": "销售跟进", "intent": "sales_followup", "customer_id": customer["id"],
        "followup": {"activity_id": visit["id"]},
    })
    assert run["status"] == "awaiting_approval", run["error_code"]
    proposal = approvals(seller_client, run)["create_followup_task"]
    ready = edit(seller_client, headers, proposal, assignee_id=seller.id, due_at=STAMP)
    final = approve(seller_client, headers, ready)
    with TestClient(seller_client.app) as manager_client:
        login(manager_client, manager, password)
        tasks = expect(manager_client.get(API + "/tasks", params={"source_activity_id": visit["id"]}), 200)["items"]
        assert len(tasks) == 1 and tasks[0]["id"] == final["execution_result"]["id"]
        assert tasks[0]["origin"] == "ai" and tasks[0]["approval_id"] == proposal["id"]
        expect(manager_client.get(API + "/approvals/" + proposal["id"]), 404, "NOT_FOUND")


def test_independent_approval_replay_conflict_and_audit(sales_setup, contract_db):
    client, headers, customer, opportunity, _, _, _, seller, _ = sales_setup
    contact = expect(client.post(API + "/customers/" + customer["id"] + "/contacts", headers=headers,
                                 json={"name": "虚构联系人", "email": "contact@example.com"}), 201)
    run = followup(client, headers, customer, opportunity)
    assert run["status"] == "awaiting_approval", run["error_code"]
    result = run["result"]["workflow"]
    assert result["meeting"]["budget"] is None and result["meeting"]["attendees"] == []
    assert result["meeting"]["needs"] == [TASK]
    assert [x["id"] for x in result["email_draft"]["recipients"]] == [contact["id"]]
    draft = expect(client.patch(API + "/agent/runs/" + run["id"] + "/draft", headers=headers, json={
        "version": 1, "email_draft": {"subject": "人工修改", "body": "编辑后的跟进草稿"},
    }), 200)
    assert draft["result"]["workflow"]["email_draft"]["subject"] == "人工修改"
    rows = approvals(client, run)
    assert set(rows) == {"create_followup_task", "update_opportunity_stage", "update_opportunity_notes", "create_activity"}
    task = rows["create_followup_task"]
    assert task["pending_payload"]["due_at"] is None and task["pending_payload"]["assignee_id"] is None
    with Session(contract_db, join_transaction_mode="create_savepoint") as db:
        assert db.scalar(select(func.count()).select_from(Task).where(Task.customer_id == customer["id"])) == 0
        snapshot = db.get(WorkflowCheckpoint, run["id"]).snapshot
        saver = ApprovalCheckpoint(run["id"], snapshot)
        config = {"configurable": {"thread_id": run["id"]}}
        assert saver.get_tuple(config).pending_writes
        with pytest.raises(ValueError, match="thread"):
            saver.get_tuple({"configurable": {"thread_id": str(uuid4())}})
        actor = CRMService(db, seller, str(uuid4()))
        with pytest.raises(DomainError, match="有效批准"):
            _execute_approved(db, actor, db.get(Approval, task["id"]))
    approve(client, headers, task, 422, "APPROVAL_INPUT_REQUIRED")
    ready = edit(client, headers, task, title="已核对的部署文档任务", assignee_id=seller.id, due_at=STAMP)
    assert ready["version"] > task["version"] and ready["proposed_payload"]["title"] == "提供部署文档"
    approve(client, headers, task, 409, "VERSION_CONFLICT")
    forged = {**ready, "payload_hash": "0" * 64}
    approve(client, headers, forged, 409, "APPROVAL_PAYLOAD_CHANGED")
    # Resume from persisted MySQL/SQLite data after constructing a new saver in a new HTTP request.
    final = approve(client, headers, ready)
    assert final["status"] == "executed"
    assert {event["action"] for event in final["audit"]} >= {"proposed", "edited", "approved", "created", "executed"}
    again = approve(client, headers, ready)
    assert again["replayed"] and again["execution_result"] == final["execution_result"]
    created = expect(client.get(API + "/tasks/" + final["execution_result"]["id"]), 200)
    assert created["origin"] == "ai" and created["approval_id"] == ready["id"] and created["priority"] == "medium"
    stage = rows["update_opportunity_stage"]
    reject = expect(client.post(API + "/approvals/" + stage["id"] + "/reject", headers=headers, json={
        "version": stage["version"], "reason": "等待确认",
    }), 200)
    assert reject["status"] == "rejected"
    approve(client, headers, stage, 409, "APPROVAL_STATE_CONFLICT")
    updated = expect(client.patch(API + "/opportunities/" + opportunity["id"], headers=headers,
                                  json={"version": opportunity["version"], "title": "人工已更新"}), 200)
    assert updated["stage"] == "needs_confirmed"
    notes = rows["update_opportunity_notes"]
    approve(client, headers, notes, 409, "VERSION_CONFLICT")
    assert expect(client.get(API + "/approvals/" + notes["id"]), 200)["status"] == "failed"
    activity = rows["create_activity"]
    expect(client.post(API + "/approvals/" + activity["id"] + "/cancel", headers=headers,
                       json={"version": activity["version"]}), 200)
    settled = expect(client.get(API + "/agent/runs/" + run["id"]), 200)
    assert settled["status"] == "completed"
    assert set(settled["result"]["workflow"]["approval_statuses"].values()) == {
        "executed", "rejected", "failed", "cancelled",
    }
    with Session(contract_db, join_transaction_mode="create_savepoint") as db:
        assert db.scalar(select(func.count()).select_from(Task).where(Task.approval_id == ready["id"])) == 1
        assert db.get(Opportunity, opportunity["id"]).notes is None


def test_scope_expiration_and_bounded_structured_retry(sales_setup, contract_db, monkeypatch):
    client, headers, customer, opportunity, password, admin, manager, seller, outsider = sales_setup
    monkeypatch.setattr(SalesModels, "fail_once", True)
    run = followup(client, headers, customer, opportunity)
    assert run["status"] == "awaiting_approval" and SalesModels.attempts == 2
    actions = approvals(client, run)
    action = actions["create_activity"]
    login(client, outsider, password)
    expect(client.get(API + "/approvals/" + action["id"]), 404)
    expect(client.get(API + "/agent/runs/" + run["id"]), 404)
    login(client, manager, password)
    expect(client.get(API + "/approvals/" + action["id"]), 404)
    login(client, admin, password)
    expect(client.get(API + "/approvals"), 403)
    headers = login(client, seller, password)
    expect(client.post(API + "/approvals/" + str(uuid4()) + "/approve", headers=headers,
                       json={"version": 1, "payload_hash": "0" * 64}), 404)
    expect(client.patch(API + "/approvals/" + action["id"], headers=headers,
                        json={"version": action["version"], "status": "approved", "parameters": {}}), 422)
    with Session(contract_db, join_transaction_mode="create_savepoint") as db:
        db.execute(update(Approval).where(Approval.run_id == run["id"]).values(expires_at=utcnow() - timedelta(seconds=1)))
        db.commit()
    assert len(expect(client.get(API + "/approvals", params={"status": "expired"}), 200)["items"]) >= len(actions)
    approve(client, headers, action, 409, "APPROVAL_EXPIRED")
    with Session(contract_db, join_transaction_mode="create_savepoint") as db:
        assert expire_due_approvals(db) == len(actions) - 1
        assert db.get(AgentRun, run["id"]).status == "completed"
        assert db.scalar(select(func.count()).select_from(AuditLog).where(AuditLog.run_id == run["id"],
                                                                         AuditLog.action == "executed")) == 0
    monkeypatch.setattr(SalesModels, "broken", True)
    failed = start(client, headers, {"query": "会议纪要", "intent": "meeting_summary",
                                    "customer_id": customer["id"], "followup": {"meeting_content": MEETING}})
    assert failed["status"] == "failed" and failed["error_code"] == "MODEL_OUTPUT_INVALID"
    assert SalesModels.attempts == 4
    assert approvals(client, failed) == {}


def test_valid_business_updates_and_offscope_execution(sales_setup, contract_db):
    client, headers, customer, opportunity, password, _, manager, seller, _ = sales_setup
    run = followup(client, headers, customer, opportunity)
    rows = approvals(client, run)
    stage = rows["update_opportunity_stage"]
    assert approve(client, headers, stage)["status"] == "executed"
    current = expect(client.get(API + "/opportunities/" + opportunity["id"]), 200)
    assert current["stage"] == "solution"
    fresh_run = followup(client, headers, customer, opportunity)
    notes = approvals(client, fresh_run)["update_opportunity_notes"]
    assert approve(client, headers, notes)["status"] == "executed"
    assert TASK in expect(client.get(API + "/opportunities/" + opportunity["id"]), 200)["notes"]
    expect(client.post(API + "/approvals/" + rows["create_activity"]["id"] + "/approve", headers=headers, json={
        "version": rows["create_activity"]["version"], "payload_hash": rows["create_activity"]["payload_hash"],
    }), 422, "APPROVAL_INPUT_REQUIRED")
    activity = edit(client, headers, rows["create_activity"], occurred_at=STAMP)
    saved = approve(client, headers, activity)
    assert expect(client.get(API + "/activities/" + saved["execution_result"]["id"]), 200)["content"] == MEETING
    task = edit(client, headers, rows["create_followup_task"], assignee_id=seller.id, due_at=STAMP)
    manager_headers = login(client, manager, password)
    expect(client.patch(API + "/customers/" + customer["id"], headers=manager_headers,
                        json={"version": customer["version"], "owner_id": manager.id}), 409, "OWNER_CONFLICT")
    # Simulate a role change before approval without bypassing the existing account audit path.
    with Session(contract_db, join_transaction_mode="create_savepoint") as db:
        db.execute(update(User).where(User.id == seller.id).values(role="admin", manager_id=None))
        db.commit()
    seller_headers = login(client, seller, password)
    approve(client, seller_headers, task, 403, "FORBIDDEN")
    with Session(contract_db, join_transaction_mode="create_savepoint") as db:
        assert db.scalar(select(Task.id).where(Task.approval_id == task["id"])) is None


@pytest.mark.mysql
def test_committed_mysql_concurrent_approval_and_audit_rollback(mysql_engine):
    user_id, customer_id, run_id, request_id = (str(uuid4()) for _ in range(4))
    with Session(mysql_engine) as db, db.begin():
        actor = User(id=user_id, email=user_id + "@example.com", display_name="虚构并发测试",
                     password_hash="test-actor-not-used-for-login", role="sales")
        customer = Customer(id=customer_id, owner_id=user_id, name="虚构并发测试")
        run = AgentRun(id=run_id, user_id=user_id, customer_id=customer_id, conversation_id=str(uuid4()),
                       intent="sales_followup", status="awaiting_approval", events=[])
        db.add(actor)
        db.flush()
        db.add(customer)
        db.flush()
        db.add(run)
        db.flush()
        crm_service = CRMService(db, actor, request_id)
        approval_id, = create_proposals(db, crm_service, run, {
            "profile": {"id": customer_id, "version": 1},
        }, [{
            "action_type": "create_followup_task", "evidence": TASK, "reason": "虚构测试",
            "parameters": {"title": "会后跟进", "assignee_id": user_id, "due_at": STAMP},
        }])
        row = db.get(Approval, approval_id)
        confirmation = ApprovalConfirmation(version=row.version, payload_hash=payload_hash(row, row.pending_payload))
        assert advance_approval_graph(db, run_id)

    def submit():
        with Session(mysql_engine, expire_on_commit=False) as db:
            actor = db.get(User, user_id)
            return decide_approval(db, actor, request_id, approval_id, "approved", confirmation)

    def reject_audit(_mapper, _connection, target):
        if target.approval_id == approval_id and target.action == "executed":
            raise RuntimeError("Injected audit failure")

    try:
        event.listen(AuditLog, "before_insert", reject_audit)
        try:
            with pytest.raises(RuntimeError, match="Injected audit failure"):
                submit()
        finally:
            event.remove(AuditLog, "before_insert", reject_audit)
        with Session(mysql_engine) as db:
            assert db.get(Approval, approval_id).status == "pending"
            assert db.get(AgentRun, run_id).status == "awaiting_approval"
            assert db.scalar(select(Task.id).where(Task.approval_id == approval_id)) is None
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: submit(), range(2)))
        assert {row["replayed"] for row in results} == {True, False}
        assert results[0]["execution_result"] == results[1]["execution_result"]
        with Session(mysql_engine) as db:
            assert db.scalar(select(func.count()).select_from(Task).where(Task.approval_id == approval_id)) == 1
            assert db.scalar(select(func.count()).select_from(AuditLog).where(
                AuditLog.approval_id == approval_id, AuditLog.action == "executed",
            )) == 1
    finally:
        with Session(mysql_engine) as db, db.begin():
            db.execute(delete(Task).where(Task.approval_id == approval_id))
            db.execute(delete(AuditLog).where(AuditLog.approval_id == approval_id))
            db.execute(delete(WorkflowCheckpoint).where(WorkflowCheckpoint.id == run_id))
            db.execute(delete(Approval).where(Approval.id == approval_id))
            db.execute(delete(AgentRun).where(AgentRun.id == run_id))
            db.execute(delete(Customer).where(Customer.id == customer_id))
            db.execute(delete(User).where(User.id == user_id))
