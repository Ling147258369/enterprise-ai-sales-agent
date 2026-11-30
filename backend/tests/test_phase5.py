import asyncio
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import timedelta
from functools import partial
from secrets import token_hex
from socket import AF_INET, SOCK_STREAM, SOL_SOCKET, SO_REUSEADDR, socket
from threading import Thread
from time import monotonic, sleep
from uuid import uuid4

import httpx
import pytest
import uvicorn
from sqlalchemy import delete, select
from sqlalchemy.orm import sessionmaker

from app.ai import runs as run_api
from app.ai.contracts import Input
from app.ai.knowledge import Knowledge
from app.ai.mcp_client import APPROVED_TASK_TOOL, READ_TOOLS, CRMClient
from app.ai.runs import create_run, execute_run
from app.core.config import Settings
from app.core.exceptions import DomainError
from app.db import utcnow
from app.models import Activity, AgentRun, Approval, AuditLog, AuthSession, Customer, Opportunity, Task, User
from app.models import KnowledgeDocument, WorkflowCheckpoint
from app.sales.approvals import decide_approval, edit_approval
from app.sales.contracts import ApprovalConfirmation, ApprovalEdit
from mcp_server.server import create_app
from test_phase3 import ACTIVITY, PRODUCT, FakeVectorStore, MockModels
from test_phase4 import MEETING, STAMP, SalesModels


@contextmanager
def listening(app, listener):
    server = uvicorn.Server(uvicorn.Config(app, log_level="warning", lifespan="on", ws="none"))
    thread = Thread(target=partial(server.run, sockets=[listener]), daemon=True)
    thread.start()
    try:
        deadline = monotonic() + 5
        while thread.is_alive() and not server.started and monotonic() < deadline:
            sleep(0.01)
        assert server.started
        yield
    finally:
        server.should_exit = True
        thread.join(timeout=6)
        assert not thread.is_alive()


def make_ids():
    return str(uuid4()), str(uuid4())


@pytest.mark.mysql
def test_streamable_http_supervisor_and_approval_against_mysql(mysql_engine, tmp_path, monkeypatch):
    factory = sessionmaker(mysql_engine, expire_on_commit=False)
    user_id, outsider_id = make_ids()
    session_id, outsider_session_id = make_ids()
    manager_id, manager_session_id = make_ids()
    customer_id, deal_id = make_ids()
    run_ids = []
    now = utcnow()
    with factory.begin() as db:
        db.add(User(id=manager_id, email=manager_id + "@example.test", display_name="Phase 5 主管",
                    password_hash="session-only-fixture", role="manager"))
        db.flush()
        db.add_all([
            User(id=identity, email=identity + "@example.test", display_name="Phase 5 测试",
                 password_hash="session-only-fixture", role="sales",
                 manager_id=manager_id if identity == user_id else None)
            for identity in (user_id, outsider_id)
        ])
        db.flush()
        db.add_all([
            AuthSession(id=identity, user_id=user, token_hash=token_hex(32), csrf_hash=token_hex(32),
                        session_version=1, expires_at=now + timedelta(hours=2))
            for identity, user in ((session_id, user_id), (outsider_session_id, outsider_id),
                                   (manager_session_id, manager_id))
        ])
        db.add(Customer(id=customer_id, name="虚构销售客户", owner_id=user_id))
        db.flush()
        db.add(Opportunity(id=deal_id, customer_id=customer_id, owner_id=user_id, title="本地部署商机"))
        db.add(Activity(customer_id=customer_id, created_by=user_id, type="note", occurred_at=now, content=ACTIVITY))

    listener = socket(AF_INET, SOCK_STREAM)
    listener.bind(("127.0.0.1", 0))
    base = f"http://127.0.0.1:{listener.getsockname()[1]}"
    cfg = Settings(_env_file=None, llm_model="fixture-phase5", embedding_dimension=2,
                   crm_mcp_url=base + "/mcp", crm_mcp_secret=token_hex(32), crm_mcp_timeout_seconds=4,
                   knowledge_root=tmp_path, embedding_model="fixture-phase5-embedding")
    vector_store = FakeVectorStore()
    document_id = None

    def readers(run):
        identities = {user_id: session_id, outsider_id: outsider_session_id, manager_id: manager_session_id}
        return CRMClient(cfg, run.user_id, identities[run.user_id], run.id, run.conversation_id)

    def create(payload, *, owner=user_id):
        with factory() as db:
            run = create_run(db, cfg, db.get(User, owner), Input.model_validate(payload))
            run_ids.append(run.id)
            return run

    workflow = run_api.run_workflow
    workflow_errors = []

    def checked_workflow(*args, **kwargs):
        try:
            return workflow(*args, **kwargs)
        except Exception as exc:
            workflow_errors.append(exc)
            raise

    monkeypatch.setattr(run_api, "run_workflow", checked_workflow)

    def complete(payload, expected_agents, models=MockModels):
        run = create(payload)
        execute_run(factory, cfg, user_id, session_id, run.id, str(uuid4()), make_models=models, knowledge_store=vector_store)
        with factory() as db:
            result = db.get(AgentRun, run.id)
            if result.status == "failed" and workflow_errors:
                raise workflow_errors[-1]
            assert result.status in {"completed", "awaiting_approval"}, result.error_code
            steps = [event["data"] for event in result.events if event["event"] == "agent"]
            assert [event["agent_name"] for event in steps if event["status"] == "completed"] == expected_agents
            return result

    try:
        with listening(create_app(factory, cfg), listener):
            assert httpx.get(base + "/health", trust_env=False).status_code == 200
            assert httpx.post(cfg.crm_mcp_url, json={}, trust_env=False).status_code == 401

            # Exercise the real MCP wire and application supervisor before approving a write.
            query = complete({"query": "帮我查询虚构销售客户目前有哪些商机"},
                             ["customer_insight"])
            assert any(source["id"] == deal_id for source in query.result["crm_summary"])
            with factory() as db:
                knowledge = Knowledge(db, cfg, models=MockModels(cfg), vector_store=vector_store)
                document_id = knowledge.upload(
                    db.get(User, user_id), "Atlas 产品说明.txt", (PRODUCT + "\n" + deal_id).encode(), "company",
                )["id"]
                knowledge.process(document_id)
            combined = complete({"query": "客户与产品匹配", "intent": "combined_query", "customer_id": customer_id},
                                ["customer_insight", "product_knowledge"])
            assert any({source["kind"] for source in section["citations"]} == {"crm", "knowledge"}
                       for section in combined.result["sections"])
            visit = complete({"query": "分析虚构销售客户并结合产品准备拜访"},
                             ["customer_insight", "product_knowledge", "sales_workflow"], SalesModels)
            assert visit.result["workflow"]["visit_plan"]["primary_objective"]
            followup = complete({"query": "销售跟进", "intent": "sales_followup", "customer_id": customer_id,
                                 "opportunity_id": deal_id, "followup": {"meeting_content": MEETING}},
                                ["sales_workflow"], SalesModels)

            outsider = create({"query": "查询产品", "intent": "knowledge_qa"}, owner=outsider_id)
            with factory.begin() as db:
                db.get(AgentRun, outsider.id).status = "running"
            outside = readers(outsider)
            schemas = outside.discover("customer_insight")
            assert set(schemas) == READ_TOOLS
            assert all(tool.inputSchema and tool.outputSchema for tool in schemas.values())
            with pytest.raises(DomainError) as denied:
                outside.call("customer_insight", "crm_get_customer_profile", customer_id=customer_id)
            assert denied.value.status == 404
            manager = create({"query": "查询产品", "intent": "knowledge_qa"}, owner=manager_id)
            with factory.begin() as db:
                db.get(AgentRun, manager.id).status = "running"
            assert readers(manager).call("customer_insight", "crm_get_opportunity_detail", identity=deal_id)["id"] == deal_id
            invalid_session = CRMClient(cfg, manager_id, outsider_session_id, manager.id, manager.conversation_id)
            with pytest.raises(DomainError) as unauthenticated:
                invalid_session.call("customer_insight", "crm_get_customer_profile", customer_id=customer_id)
            assert unauthenticated.value.code == "SESSION_REQUIRED"
            with pytest.raises(DomainError) as refused:
                outside.call("product_knowledge", "crm_get_customer_profile", customer_id=customer_id)
            assert refused.value.code == "MCP_TOOL_FORBIDDEN"
            with pytest.raises(DomainError):
                outside.call("customer_insight", "crm_get_customer_profile", customer_id="invalid")
            with pytest.raises(DomainError):
                outside.call("customer_insight", "crm_get_customer_profile", customer_id=customer_id, user_id=user_id)

            with factory() as db:
                approval = db.scalar(select(Approval).where(Approval.run_id == followup.id,
                                                            Approval.action_type == "create_followup_task"))
                approval_id = approval.id
                parameters = {key: value for key, value in approval.pending_payload.items()
                              if key not in {"customer_id", "opportunity_id", "source_activity_id"}}
                preview = edit_approval(db, db.get(User, user_id), str(uuid4()), approval_id, ApprovalEdit(
                    version=approval.version, parameters={**parameters, "assignee_id": user_id, "due_at": STAMP},
                ))
                confirmation = ApprovalConfirmation(version=preview["version"], payload_hash=preview["payload_hash"])

            def execute(run_id, conversation_id, identity):
                client = CRMClient(cfg, user_id, session_id, run_id, conversation_id, approval_id=identity)
                return client.call("approval_executor", APPROVED_TASK_TOOL, approval_id=identity)

            with pytest.raises(DomainError) as unapproved:
                execute(followup.id, followup.conversation_id, approval_id)
            assert unapproved.value.code == "APPROVAL_REQUIRED"

        unavailable = create({"query": "客户商机", "intent": "customer_analysis", "customer_id": customer_id})
        execute_run(factory, cfg, user_id, session_id, unavailable.id, str(uuid4()), make_models=MockModels)
        with factory() as db:
            failed = db.get(AgentRun, unavailable.id)
            assert failed.error_code == "MCP_UNAVAILABLE"
            assert failed.result["sections"] == []
            assert any(event["data"].get("status") == "failed" for event in failed.events if event["event"] == "agent")

        def submit():
            with factory() as db:
                return decide_approval(db, db.get(User, user_id), str(uuid4()), approval_id, "approved",
                                       confirmation, remote_execute=execute)

        with pytest.raises(DomainError) as offline:
            submit()
        assert offline.value.code == "MCP_UNAVAILABLE"
        with factory() as db:
            assert db.get(Approval, approval_id).status == "approved"
            assert db.scalar(select(Task.id).where(Task.approval_id == approval_id)) is None

        with socket(AF_INET, SOCK_STREAM) as recovered:
            recovered.setsockopt(SOL_SOCKET, SO_REUSEADDR, 1)
            recovered.bind(("127.0.0.1", int(base.rsplit(":", 1)[1])))
            with listening(create_app(factory, cfg), recovered):
                complete({"query": "该客户目前有哪些商机", "intent": "customer_analysis", "customer_id": customer_id},
                         ["customer_insight"])
                with ThreadPoolExecutor(max_workers=2) as pool:
                    first, second = list(pool.map(lambda _: submit(), range(2)))
                assert first["status"] == second["status"] == "executed"
                assert first["execution_result"] == second["execution_result"]
                replay = execute(followup.id, followup.conversation_id, approval_id)
                assert replay["replayed"] and replay["status"] == "executed"
        with factory() as db:
            assert db.scalars(select(Task.id).where(Task.approval_id == approval_id)).all() == [
                replay["execution_result"]["id"],
            ]
            assert {"approved", "executed"} <= set(db.scalars(
                select(AuditLog.action).where(AuditLog.approval_id == approval_id),
            ))
            assert db.scalar(select(AuditLog.id).where(AuditLog.run_id == query.id, AuditLog.action == "mcp_read"))
    finally:
        listener.close()
        with factory.begin() as db:
            db.execute(delete(AuditLog).where(AuditLog.actor_id.in_((user_id, outsider_id, manager_id))))
            db.execute(delete(Task).where(Task.customer_id == customer_id))
            db.execute(delete(Approval).where(Approval.run_id.in_(run_ids)))
            db.execute(delete(WorkflowCheckpoint).where(WorkflowCheckpoint.id.in_(run_ids)))
            db.execute(delete(AgentRun).where(AgentRun.id.in_(run_ids)))
            db.execute(delete(Activity).where(Activity.customer_id == customer_id))
            db.execute(delete(Opportunity).where(Opportunity.customer_id == customer_id))
            db.execute(delete(Customer).where(Customer.id == customer_id))
            if document_id:
                db.execute(delete(KnowledgeDocument).where(KnowledgeDocument.id == document_id))
            db.execute(delete(AuthSession).where(AuthSession.user_id.in_((user_id, outsider_id, manager_id))))
            db.execute(delete(User).where(User.id.in_((user_id, outsider_id))))
            db.execute(delete(User).where(User.id == manager_id))



def test_mcp_deadline_includes_protocol_initialization():
    async def slow_transport(request):
        await asyncio.sleep(10)
        raise AssertionError("MCP deadline should cancel the transport")

    cfg = Settings(_env_file=None, crm_mcp_url="http://127.0.0.1:8765/mcp",
                   crm_mcp_secret=token_hex(32), crm_mcp_timeout_seconds=1)
    client = CRMClient(cfg, *make_ids(), *make_ids(), transport=httpx.MockTransport(slow_transport))
    started = monotonic()
    with pytest.raises(DomainError) as timeout:
        client.discover("customer_insight")
    assert timeout.value.code == "MCP_TIMEOUT"
    assert monotonic() - started < 5
