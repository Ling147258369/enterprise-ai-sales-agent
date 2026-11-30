from datetime import datetime, timedelta
from secrets import token_urlsafe
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.auth import COOKIE
from app.core.security import digest, hasher
from app.db import utcnow
from app.models import Activity, AuditLog, AuthSession, Customer, Task, User

API = "/api/v1"
STAMP = "2026-12-01T09:30:04.123456+08:00"


def expect(response, status, code=None):
    body = response.json()
    error = body.get("error", {})
    assert response.status_code == status, error.get("code")
    assert str(UUID(body["request_id"])) == response.headers["X-Request-ID"]
    if status >= 400:
        assert set(body) == {"error", "request_id"}
        assert set(error) == {"code", "message", "details"}
        if code:
            assert error["code"] == code
        return error
    assert set(body) == {"data", "request_id"}
    return body["data"]


def csrf_header(client):
    me = expect(client.get(API + "/auth/me"), 200)
    return {"X-CSRF-Token": me["csrf_token"]}


def login(client, user, password):
    client.cookies.clear()
    response = client.post(API + "/auth/login", json={"email": user.email, "password": password})
    assert expect(response, 200)["id"] == user.id
    return csrf_header(client)


@pytest.fixture
def crm(contract_db, clients):
    password = token_urlsafe(24)
    encoded = hasher.hash(password)

    def user(role="sales", manager_id=None):
        return User(email=f"{uuid4().hex}@example.com", display_name=role, role=role,
                    manager_id=manager_id, password_hash=encoded)

    with Session(contract_db, join_transaction_mode="create_savepoint", expire_on_commit=False) as db:
        admin, manager, outsider = user("admin"), user("manager"), user()
        db.add_all([admin, manager, outsider])
        db.flush()
        sales = user(manager_id=manager.id)
        teammate = user(manager_id=manager.id)
        db.add_all([sales, teammate])
        db.commit()

    with clients(contract_db) as client:
        yield client, password, admin, manager, sales, teammate, outsider


def test_sales_workspace_scopes_related_records_and_personal_goals(crm):
    sales_client, password, _, manager, sales, teammate, _ = crm
    headers = login(sales_client, sales, password)
    customer = expect(sales_client.post(API + "/customers", headers=headers, json={
        "name": "个人工作空间客户", "industry": "制造",
    }), 201)
    month = (utcnow() + timedelta(hours=8)).date().replace(day=1)
    end = (month + timedelta(days=32)).replace(day=1)
    with TestClient(sales_client.app) as leader:
        leader_headers = login(leader, manager, password)
        common = {"customer_id": customer["id"]}
        deal = expect(leader.post(API + "/opportunities", headers=leader_headers, json={
            **common, "title": "主管负责的商机", "owner_id": manager.id,
        }), 201)
        private_task = expect(leader.post(API + "/tasks", headers=leader_headers, json={
            **common, "title": "主管自办", "assignee_id": manager.id, "due_at": STAMP,
        }), 201)
        task = expect(leader.post(API + "/tasks", headers=leader_headers, json={
            **common, "title": "销售待办", "assignee_id": sales.id, "due_at": STAMP,
        }), 201)
        activity = expect(leader.post(API + "/activities", headers=leader_headers, json={
            **common, "type": "call", "content": "主管记录", "occurred_at": STAMP,
        }), 201)
        for member, amount in ((sales, "180000"), (teammate, "320000")):
            expect(leader.put(API + f"/management/goals/{member.id}/{month}", headers=leader_headers,
                              json={"version": 0, "amount": amount}), 200)
        expect(leader.get(API + "/sales/summary"), 403, "FORBIDDEN")

        for kind, row in (("tasks", private_task), ("opportunities", deal), ("activities", activity)):
            expect(sales_client.get(API + f"/{kind}/{row['id']}"), 404, "NOT_FOUND")
            expect(sales_client.get(API + f"/sales/context/{kind}/{row['id']}"), 404, "NOT_FOUND")
        expect(sales_client.patch(API + f"/opportunities/{deal['id']}/stage", headers=headers,
                                 json={"version": deal["version"], "stage": "solution"}), 404, "NOT_FOUND")
        expect(sales_client.post(API + "/agent/runs", headers=headers, json={
            "query": "分析", "intent": "customer_analysis", "context_kind": "opportunities", "context_id": deal["id"],
        }), 404, "NOT_FOUND")
        assert expect(sales_client.get(API + "/activities"), 200)["items"] == []
        assert expect(sales_client.get(API + "/tasks"), 200)["items"][0]["id"] == task["id"]
        assert expect(sales_client.get(API + "/sales/summary"), 200)["task_counts"]["pending"] == 1
        context = expect(sales_client.get(API + f"/sales/context/tasks/{task['id']}"), 200)
        assert context["customer_id"] == customer["id"]
        performance = expect(sales_client.get(API + "/sales/performance", params={"start": month, "end": end}), 200)
        assert performance["goals"] == [{"month": month.isoformat(), "amount": "180000.00"}]
        expect(sales_client.put(API + f"/management/goals/{sales.id}/{month}", headers=headers,
                               json={"version": 1, "amount": "1"}), 403, "FORBIDDEN")
        path = API + f"/tasks/{task['id']}"
        task = expect(sales_client.patch(path + "/status", headers=headers,
                                       json={"version": task["version"], "status": "in_progress"}), 200)
        expect(sales_client.patch(path + "/status", headers=headers, json={
            "version": task["version"], "status": "done", "reason": "已交付方案",
        }), 200)
        assert expect(leader.get(path + "/timeline"), 200)["items"][0]["reason"] == "已交付方案"


def test_manager_reads_shared_visit_progress_and_task_updates(crm, contract_db):
    sales_client, password, _, manager, sales, _, outsider = crm
    sales_headers = login(sales_client, sales, password)
    customer = expect(sales_client.post(API + "/customers", json={"name": "拜访客户"}, headers=sales_headers), 201)
    with Session(contract_db, join_transaction_mode="create_savepoint") as db:
        other_manager = db.get(User, outsider.id)
        other_manager.role = "manager"
        db.commit()
        db.refresh(other_manager)
        db.expunge(other_manager)
    with TestClient(sales_client.app) as manager_client, TestClient(sales_client.app) as other_client:
        manager_headers = login(manager_client, manager, password)
        login(other_client, other_manager, password)
        expect(sales_client.get(API + "/management/summary"), 403, "FORBIDDEN")
        visit = expect(sales_client.post(API + "/activities", json={
            "customer_id": customer["id"], "type": "visit", "content": "拜访计划", "occurred_at": STAMP,
        }, headers=sales_headers), 201)
        path = API + "/activities/" + visit["id"]
        assert visit["status"] == "open"
        assert expect(manager_client.get(API + "/activities", params={
            "created_by": sales.id, "status": "open",
        }), 200)["items"][0]["id"] == visit["id"]
        expect(other_client.get(path), 404, "NOT_FOUND")
        expect(other_client.get(path + "/timeline"), 404, "NOT_FOUND")
        assert expect(other_client.get(API + "/activities"), 200)["items"] == []
        assert expect(other_client.get(API + "/management/summary"), 200)["activities"] == []
        expect(manager_client.patch(path, json={
            "version": visit["version"], "content": "越权变更",
        }, headers=manager_headers), 403, "FORBIDDEN")
        started = expect(sales_client.patch(path + "/status", json={
            "version": visit["version"], "status": "in_progress",
        }, headers=sales_headers), 200)
        assert expect(manager_client.get(path), 200)["status"] == "in_progress"
        expect(sales_client.patch(path + "/status", json={
            "version": started["version"], "status": "done",
        }, headers=sales_headers), 422, "VALIDATION_ERROR")
        completed = expect(sales_client.patch(path + "/status", json={
            "version": started["version"], "status": "done", "content": "已提交的拜访纪要",
        }, headers=sales_headers), 200)
        assert expect(manager_client.get(path), 200) == completed
        assert completed["content"] == "拜访计划"
        assert completed["visit_result"] == "已提交的拜访纪要"
        assert [item["transition"]["to"] for item in expect(manager_client.get(path + "/timeline"), 200)["items"]
                if item["transition"]] == ["done", "in_progress"]
        task = expect(manager_client.post(API + "/tasks", json={
            "customer_id": customer["id"], "source_activity_id": visit["id"], "assignee_id": sales.id,
            "title": "提交资料", "due_at": STAMP,
        }, headers=manager_headers), 201)
        assert expect(sales_client.get(API + "/tasks/" + task["id"]), 200)["assignee_id"] == sales.id
        assert expect(manager_client.get(API + "/management/summary"), 200)["pending"][sales.id] == 1
        for status in ("in_progress", "done"):
            task = expect(sales_client.patch(API + "/tasks/" + task["id"] + "/status", json={
                "version": task["version"], "status": status,
            }, headers=sales_headers), 200)
        assert expect(manager_client.get(API + "/tasks", params={
            "source_activity_id": visit["id"],
        }), 200)["items"][0]["status"] == "done"
        assert sales.id not in expect(manager_client.get(API + "/management/summary"), 200)["pending"]
        local_now = utcnow() + timedelta(hours=8)
        month = local_now.date().replace(day=1).isoformat()
        year_end = f"{local_now.year + 1}-01-01"
        goal_path = API + f"/management/goals/{sales.id}/{month}"
        goal = expect(manager_client.put(goal_path, json={"version": 0, "amount": "24000.00"},
                                         headers=manager_headers), 200)
        expect(manager_client.put(goal_path, json={"version": 0, "amount": "25000.00"},
                                  headers=manager_headers), 409, "VERSION_CONFLICT")
        deal = expect(sales_client.post(API + "/opportunities", json={
            "customer_id": customer["id"], "title": "真实赢单", "amount": "12000.00",
        }, headers=sales_headers), 201)
        for stage in ("solution", "negotiation", "won"):
            deal = expect(sales_client.patch(API + "/opportunities/" + deal["id"] + "/stage", json={
                "stage": stage, "version": deal["version"],
            }, headers=sales_headers), 200)
        params = {"start": month, "end": year_end}
        performance = expect(manager_client.get(API + "/management/performance", params=params), 200)
        assert performance["goals"] == [goal]
        assert performance["closed"] == [{"date": local_now.date().isoformat(), "owner_id": sales.id,
                                          "stage": "won", "count": 1, "amount": "12000.00"}]
        opportunities = API + "/opportunities"
        assert expect(manager_client.get(opportunities, params={"min_amount": "12000", "max_amount": "12000"}),
                      200)["items"][0]["id"] == deal["id"]
        assert expect(manager_client.get(opportunities, params={"min_amount": "12001"}), 200)["items"] == []
        expect(manager_client.get(opportunities, params={"min_amount": "12000", "max_amount": "10000"}),
               422, "VALIDATION_ERROR")
        assert expect(other_client.get(API + "/management/performance", params=params), 200) == {
            "goals": [], "closed": [],
        }
    with Session(contract_db) as db:
        assert db.get(Activity, visit["id"]).visit_result == "已提交的拜访纪要"
        assert db.get(Task, task["id"]).status == "done"
        assert db.scalar(select(AuditLog.id).where(AuditLog.entity_id == visit["id"],
                                                  AuditLog.action == "status_changed"))


def test_auth_csrf_logout_revocation_and_expiry(crm, contract_db):
    client, password, _, _, sales, _, _ = crm
    expect(client.get(API + "/customers"), 401, "SESSION_REQUIRED")
    expect(client.post(API + "/auth/login", json={"email": sales.email, "password": "incorrect"}), 401)
    expect(client.post(
        API + "/auth/login", json={"email": sales.email, "password": password},
        headers={"Sec-Fetch-Site": "cross-site"},
    ), 403, "CSRF_INVALID")
    response = client.post(API + "/auth/login", json={"email": sales.email, "password": password})
    data = expect(response, 200)
    assert "password_hash" not in data and "csrf_token" not in data
    cookie_options = response.headers["set-cookie"].lower()
    assert "httponly" in cookie_options and "samesite=lax" in cookie_options
    headers = csrf_header(client)
    original = client.cookies.get(COOKIE)
    with Session(contract_db, join_transaction_mode="create_savepoint") as db:
        stored = db.scalar(select(AuthSession).where(AuthSession.user_id == sales.id))
        assert stored.token_hash == digest(original)
        assert stored.token_hash != original
        assert stored.csrf_hash != next(iter(headers.values()))
    expect(client.post(API + "/customers", json={"name": "外部写入"}), 403, "CSRF_INVALID")
    expect(client.post(API + "/auth/logout", headers=headers), 200)
    expect(client.get(API + "/auth/me", headers={"Cookie": f"{COOKIE}={original}"}), 401, "SESSION_REQUIRED")
    login(client, sales, password)
    with Session(contract_db, join_transaction_mode="create_savepoint") as db:
        db.execute(update(AuthSession).where(AuthSession.token_hash == digest(client.cookies.get(COOKIE)))
                   .values(expires_at=utcnow() - timedelta(seconds=1)))
        db.commit()
    expect(client.get(API + "/auth/me"), 401, "SESSION_REQUIRED")


def test_role_visibility_and_pagination(crm):
    client, password, admin, manager, sales, teammate, outsider = crm
    name = f"同名客户-{uuid4().hex}"
    owned = {}
    for actor in (sales, teammate, outsider):
        headers = login(client, actor, password)
        owned[actor.id] = expect(client.post(API + "/customers", json={"name": name}, headers=headers), 201)
    headers = login(client, sales, password)
    sales_page = expect(client.get(API + "/customers", params={"q": name}), 200)
    assert [row["id"] for row in sales_page["items"]] == [owned[sales.id]["id"]]
    hidden_path = API + "/customers/" + owned[teammate.id]["id"]
    hidden = expect(client.get(hidden_path), 404, "NOT_FOUND")
    missing = expect(client.get(API + f"/customers/{uuid4()}"), 404, "NOT_FOUND")
    assert hidden == missing
    assert expect(client.get(API + "/customers", params={"owner_id": teammate.id}), 200)["items"] == []
    expect(client.post(API + "/customers", json={"name": name, "owner_id": teammate.id}, headers=headers), 422)
    expect(client.get(API + "/users"), 403, "FORBIDDEN")

    login(client, manager, password)
    first_page = expect(client.get(API + "/customers", params={"q": name, "limit": 1}), 200)
    assert first_page["next_cursor"]
    next_page = expect(client.get(API + "/customers",
                                  params={"q": name, "limit": 1, "cursor": first_page["next_cursor"]}), 200)
    assert {first_page["items"][0]["id"], next_page["items"][0]["id"]} == {
        owned[sales.id]["id"], owned[teammate.id]["id"]
    }
    assert next_page["next_cursor"] is None
    expect(client.get(API + "/customers/" + owned[outsider.id]["id"]), 404, "NOT_FOUND")
    expect(client.get(API + "/customers", params={"cursor": "not-a-cursor"}), 422, "VALIDATION_ERROR")
    login(client, admin, password)
    expect(client.get(API + "/customers"), 403, "FORBIDDEN")
    expect(client.get(API + "/users"), 200)


def test_crm_write_flow_scope_and_audit(crm, contract_db):
    client, password, _, _, sales, teammate, _ = crm
    headers = login(client, sales, password)

    def send(path, body, code=201, method="POST", error=None):
        return expect(client.request(method, API + path, json=body, headers=headers), code, error)

    response = client.post(API + "/customers", json={"name": "测试客户", "summary": "内部资料"}, headers=headers)
    customer = expect(response, 201)
    customer_path = "/customers/" + customer["id"]
    other = send("/customers", {"name": "其他客户"})
    contact = send(customer_path + "/contacts", {"name": "采购负责人", "email": "contact@example.com"})
    contact_path = "/contacts/" + contact["id"]
    assert expect(client.get(API + contact_path), 200)["name"] == "采购负责人"
    contact = send(contact_path, {"version": contact["version"], "title": "采购总监"}, 200, "PATCH")

    opportunity = send("/opportunities", {"customer_id": customer["id"], "title": "平台试点", "amount": "120000.50"})
    assert opportunity["amount"] == "120000.50" and opportunity["currency"] == "CNY"
    opportunity_path = "/opportunities/" + opportunity["id"]
    send(opportunity_path + "/stage", {"version": opportunity["version"], "stage": "won"},
         409, "PATCH", "INVALID_TRANSITION")
    opportunity = send(opportunity_path + "/stage", {"version": opportunity["version"], "stage": "solution"},
                       200, "PATCH")
    assert opportunity["stage"] == "solution"

    activity_body = {"customer_id": customer["id"], "type": "meeting", "occurred_at": STAMP,
                     "opportunity_id": opportunity["id"], "content": "纪要正文不应进入审计。"}
    send("/activities", {**activity_body, "customer_id": other["id"]}, 422, error="INVALID_RELATION")
    activity = send("/activities", activity_body)
    assert datetime.fromisoformat(activity["occurred_at"].replace("Z", "+00:00")).isoformat() == (
        "2026-12-01T01:30:04.123456+00:00"
    )
    activity_path = "/activities/" + activity["id"]
    activity = send(activity_path, {"version": activity["version"], "content": "修订纪要"}, 200, "PATCH")
    assert expect(client.get(API + "/activities", params={"customer_id": customer["id"]}), 200)["items"][0]["content"] == "修订纪要"

    task_body = {"customer_id": customer["id"], "title": "安排试点沟通", "due_at": STAMP,
                 "source_activity_id": activity["id"], "assignee_id": sales.id}
    send("/tasks", {**task_body, "customer_id": other["id"]}, 422, error="INVALID_RELATION")
    send("/tasks", {**task_body, "assignee_id": teammate.id}, 422, error="INVALID_OWNER")
    send("/tasks", {**task_body, "origin": "ai_approved"}, 422, error="VALIDATION_ERROR")
    task = send("/tasks", task_body)
    assert task["origin"] == "manual"
    task_path = "/tasks/" + task["id"]
    task = send(task_path, {"version": task["version"], "title": "安排沟通并确认时间"}, 200, "PATCH")
    task = send(task_path + "/status", {"version": task["version"], "status": "in_progress"}, 200, "PATCH")
    task = send(task_path + "/status", {"version": task["version"], "status": "done"}, 200, "PATCH")
    send(task_path + "/status", {"version": task["version"], "status": "open"}, 409, "PATCH", "INVALID_TRANSITION")
    send(task_path, {"version": task["version"], "title": "终态无效修改"}, 409, "PATCH", "INVALID_TRANSITION")
    expect(client.get(API + task_path), 200)

    saved = send(customer_path, {"version": customer["version"], "industry": "科技"}, 200, "PATCH")
    send(customer_path, {"version": customer["version"], "industry": "旧写入"}, 409, "PATCH", "VERSION_CONFLICT")
    send(customer_path, {"version": saved["version"], "name": None}, 422, "PATCH", "VALIDATION_ERROR")
    archived_contact = send(contact_path, {"version": contact["version"]}, 200, "DELETE")
    assert archived_contact["id"] == contact["id"] and archived_contact["archived_at"]
    contacts = expect(client.get(API + customer_path + "/contacts"), 200)
    assert contacts["items"] == []
    archived = send(customer_path, {"version": saved["version"]}, 200, "DELETE")
    assert archived["archived_at"]
    assert archived["version"] == saved["version"] + 1
    blocked = client.post(API + customer_path + "/contacts", json={"name": "后续记录"}, headers=headers)
    assert blocked.status_code in (404, 409)
    assert customer["id"] not in {item["id"] for item in expect(client.get(API + "/customers"), 200)["items"]}

    with Session(contract_db, join_transaction_mode="create_savepoint") as db:
        stored = db.get(Customer, customer["id"])
        assert stored.archived_at and stored.industry == "科技"
        audit = db.scalar(select(AuditLog).where(AuditLog.request_id == response.headers["X-Request-ID"]))
        assert audit.entity_id == customer["id"] and audit.actor_id == sales.id
        assert audit.action == "created"
        activity_audits = db.scalars(select(AuditLog).where(AuditLog.entity_id == activity["id"])).all()
        assert activity_audits
        assert all("纪要正文" not in str(row.changes) and "修订纪要" not in str(row.changes) for row in activity_audits)


def test_admin_users_duplicate_email_and_session_invalidation(crm):
    client, password, admin, manager, _, _, _ = crm
    headers = login(client, admin, password)
    payload = {"email": f"{uuid4().hex}@example.com", "display_name": "新销售", "password": password,
               "role": "sales", "manager_id": manager.id}
    created = expect(client.post(API + "/users", json=payload, headers=headers), 201)
    assert "password_hash" not in created and "password" not in created
    expect(client.post(API + "/users", json={**payload, "email": payload["email"].upper()}, headers=headers), 409, "EMAIL_EXISTS")
    expect(client.post(API + "/auth/login", json={"email": payload["email"], "password": password}), 200)
    previous = client.cookies.get(COOKIE)
    # A separate request for the administrator leaves the target session active until disabling it.
    headers = login(client, admin, password)
    response = client.patch(API + "/users/" + created["id"], json={"version": created["version"], "is_active": False},
                            headers=headers)
    assert expect(response, 200)["is_active"] is False
    client.cookies.clear()
    expect(client.get(API + "/auth/me", headers={"Cookie": f"{COOKIE}={previous}"}), 401, "SESSION_REQUIRED")
    expect(client.post(API + "/auth/login", json={"email": payload["email"], "password": password}), 401)


def test_login_rate_limit_returns_retryable_api_error(crm):
    client, _, _, _, sales, _, _ = crm
    invalid = {"email": sales.email, "password": "incorrect"}
    for _ in range(10):
        expect(client.post(API + "/auth/login", json=invalid), 401, "INVALID_CREDENTIALS")
    expect(client.post(API + "/auth/login", json=invalid), 429, "RATE_LIMITED")


def test_customer_transfer_preserves_assignee_permissions(crm):
    client, password, _, manager, sales, teammate, outsider = crm
    headers = login(client, sales, password)
    customer = expect(client.post(API + "/customers", json={"name": "交接客户"}, headers=headers), 201)
    path = API + "/customers/" + customer["id"]
    deal = expect(client.post(
        API + "/opportunities",
        json={"customer_id": customer["id"], "title": "正在推进的商机"},
        headers=headers,
    ), 201)
    transfer = {"version": customer["version"], "owner_id": teammate.id}
    expect(client.patch(path, json=transfer, headers=headers), 403, "FORBIDDEN")

    headers = login(client, manager, password)
    expect(client.patch(path, json={**transfer, "owner_id": outsider.id}, headers=headers), 422, "INVALID_OWNER")
    expect(client.patch(path, json=transfer, headers=headers), 409, "OWNER_CONFLICT")
    assert expect(client.get(path), 200)["owner_id"] == sales.id
    expect(client.patch(
        API + "/opportunities/" + deal["id"],
        json={"version": deal["version"], "owner_id": manager.id},
        headers=headers,
    ), 200)
    assert expect(client.patch(path, json=transfer, headers=headers), 200)["owner_id"] == teammate.id

    login(client, sales, password)
    expect(client.get(path), 404, "NOT_FOUND")
    login(client, teammate, password)
    assert expect(client.get(path), 200)["owner_id"] == teammate.id

