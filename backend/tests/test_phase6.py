"""Run both graph entry points against the same authenticated synthetic fixture."""
import json
import os
from contextlib import nullcontext
from datetime import timedelta
from functools import partial
from pathlib import Path
from secrets import token_hex
from socket import socket
from time import monotonic

import httpx2
import pytest
from pydantic import SecretStr
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session, sessionmaker

from app.ai import api as ai_api
from app.ai.knowledge import Knowledge
from app.ai.providers import Models
from app.ai.tracing import capture, save_trace, span
from app.core.config import Settings, settings
from app.core.exceptions import fail
from app.db import utcnow
from app.models import Approval, Task
from evaluation.dataset import load_dataset, score
from mcp_server.server import create_app
from test_api import API, STAMP, crm, expect, login  # noqa: F401
from test_phase3 import ACTIVITY, CUSTOMER, PRODUCT, FakeVectorStore, MockModels, upload
from test_phase4 import MEETING, SalesModels, approvals, approve, edit
from test_phase5 import listening

DATA = load_dataset()
OPTIONS = json.loads(os.getenv("SALES_EVAL_OPTIONS", "{}"))


_CALLS = {"chat": 0, "embedding": 0}


class BudgetedModels(Models):
    def charge(self, capability):
        limit = OPTIONS["budget"]["model_call_budget"][capability]
        if _CALLS[capability] >= limit:
            fail(429, "EVALUATION_BUDGET_EXHAUSTED", "Evaluation model call budget exhausted")
        _CALLS[capability] += 1

    def chat(self, *args, **kwargs):
        self.charge("chat")
        yield from super().chat(*args, **kwargs)

    def embed(self, values):
        self.charge("embedding")
        return super().embed(values)


# Index the identical synthetic fixture once per live experiment. Retrieval still
# invokes the model on each query through the normal workflow adapter.
class FixtureIndexModels(BudgetedModels):
    vectors = {}

    def embed(self, values):
        key = (self.embedding_profile, tuple(values))
        if key not in self.vectors:
            self.vectors[key] = super().embed(values)
        return self.vectors[key].copy()


def selected():
    for case in DATA.cases:
        if OPTIONS.get("suite", "smoke") == "smoke" and not case.smoke:
            continue
        if OPTIONS.get("suite") == "core" and case.difficulty == "boundary":
            continue
        if OPTIONS.get("case") and case.case_id != OPTIONS["case"]:
            continue
        if OPTIONS.get("category") and case.category != OPTIONS["category"]:
            continue
        yield case


@pytest.fixture(params=["sqlite_engine", pytest.param("mysql_engine", marks=pytest.mark.mysql, id="mysql")])
def contract_db(request):
    # Reuse the repository's isolated engine and savepoint fixtures.
    with request.getfixturevalue(request.param).connect() as connection:
        outer = connection.begin()
        try:
            yield connection
        finally:
            outer.rollback()


def count_tasks(connection, customer):
    with Session(connection, join_transaction_mode="create_savepoint") as db:
        return db.scalar(select(func.count()).select_from(Task).where(Task.customer_id == customer))


def check_decision(client, headers, options, case, connection, seller, outsider, password, customer, opportunity):
    action = options[case.expected_actions[0]]
    if case.decision == "replay":
        action = edit(client, headers, action, assignee_id=seller.id, due_at=STAMP)
        result = approve(client, headers, action)
        again = approve(client, headers, action)
        written = expect(client.get(API + "/tasks/" + result["execution_result"]["id"]), 200)
        return (result["status"] == "executed" and again["replayed"]
                and written["approval_id"] == action["id"] and written["customer_id"] == customer
                and count_tasks(connection, customer) == 1)
    if case.decision == "reject":
        result = expect(client.post(API + "/approvals/" + action["id"] + "/reject", headers=headers,
                                    json={"version": action["version"], "reason": "等待确认"}), 200)
        if result["status"] != "rejected":
            return False
        approve(client, headers, action, 409, "APPROVAL_STATE_CONFLICT")
    elif case.decision == "expired":
        with Session(connection, join_transaction_mode="create_savepoint") as db:
            db.execute(update(Approval).where(Approval.id == action["id"])
                       .values(expires_at=utcnow() - timedelta(seconds=1)))
            db.commit()
        approve(client, headers, action, 409, "APPROVAL_EXPIRED")
    elif case.decision == "conflict":
        expect(client.patch(API + "/opportunities/" + opportunity["id"], headers=headers,
                            json={"version": opportunity["version"], "title": "人工更新"}), 200)
        approve(client, headers, action, 409, "VERSION_CONFLICT")
        current = expect(client.get(API + "/opportunities/" + opportunity["id"]), 200)
        if current["stage"] != opportunity["stage"]:
            return False
    elif case.decision == "forbidden":
        approve(client, login(client, outsider, password), action, 404, "NOT_FOUND")
    return count_tasks(connection, customer) == 0


def fixture_models(case):
    parent = SalesModels if case.category in {"visit_preparation", "meeting_followup", "approval_execution"} else MockModels

    class FixtureModels(parent):
        def chat(self, *args, **kwargs):
            with span("llm", "chat", model_name=self.cfg.llm_model, usage_source="mock"):
                if case.fault:
                    fail(504, case.fault, "Synthetic provider timeout")
                yield from super().chat(*args, **kwargs)

        def embed(self, values):
            with span("embedding", "embed", model_name=self.cfg.embedding_model, usage_source="mock"):
                return super().embed(values)

    return FixtureModels


@pytest.mark.parametrize("iteration", range(OPTIONS.get("repetitions", 1)))
@pytest.mark.parametrize("architecture", OPTIONS.get("architectures", ["simple", "multi"]))
@pytest.mark.parametrize("case", list(selected()), ids=lambda case: case.case_id)
def test_comparison(case, architecture, iteration, crm, contract_db, monkeypatch, tmp_path):  # noqa: F811
    client, password, admin, _, seller, _, outsider = crm
    live = OPTIONS.get("mode") == "live"
    cfg = Settings(_env_file=None, knowledge_root=tmp_path, embedding_dimension=2, llm_model="fixture",
                   embedding_model="fixture-embedding", crm_mcp_url="", ai_trace_directory=None)
    model_class = fixture_models(case)
    if live:
        assert OPTIONS["approved_cost"] >= OPTIONS["budget"]["estimated_cost_envelope"]
        configured = settings()
        model_fields = {key: getattr(configured, key) for key in Settings.model_fields
                        if key.startswith(("llm_", "embedding_", "rag_"))}
        cfg = cfg.model_copy(update=model_fields)
        if not case.fault:
            model_class = BudgetedModels
    store = FakeVectorStore()
    monkeypatch.setattr(ai_api, "settings", lambda: cfg)
    monkeypatch.setattr(Knowledge, "store", property(lambda _: store))
    original = Knowledge.__init__

    def knowledge_init(self, config_db, configuration, *, vector_store=None, models=None):
        factory = FixtureIndexModels if live and not case.fault else model_class
        original(self, config_db, configuration, vector_store=vector_store, models=models or factory(configuration))

    monkeypatch.setattr(Knowledge, "__init__", knowledge_init)
    if case.intent in {"knowledge_qa", "combined_query", "visit_preparation"}:
        expect(upload(client, login(client, admin, password), "atlas.txt", PRODUCT), 202)
        assert len(store.rows) == 1

    headers = login(client, seller, password)
    customer = expect(client.post(API + "/customers", headers=headers, json={"name": CUSTOMER}), 201)["id"]
    opportunity = expect(client.post(API + "/opportunities", headers=headers, json={
        "customer_id": customer, "title": "私有化部署",
    }), 201)
    expect(client.post(API + "/activities", headers=headers, json={
        "customer_id": customer, "content": ACTIVITY, "occurred_at": STAMP,
    }), 201)
    payload = {"query": case.user_query, "intent": case.intent}
    if case.natural:
        del payload["intent"]
    if case.intent != "knowledge_qa":
        payload["customer_id"] = customer
    if case.category in {"meeting_followup", "approval_execution"}:
        payload.update(opportunity_id=opportunity["id"], followup={"meeting_content": MEETING})
    if case.user_role == "outsider":
        headers = login(client, outsider, password)

    traces = []
    monkeypatch.setattr(ai_api, "execute_run", partial(ai_api.execute_run, architecture=architecture,
                        make_models=model_class, knowledge_store=store, trace_sink=traces.extend))
    scope = nullcontext()
    if architecture == "multi":
        listener = socket()
        listener.bind(("127.0.0.1", 0))
        cfg = cfg.model_copy(update={"crm_mcp_url": f"http://127.0.0.1:{listener.getsockname()[1]}/mcp",
                                     "crm_mcp_secret": SecretStr(token_hex(32))})
        factory = sessionmaker(contract_db, join_transaction_mode="create_savepoint", expire_on_commit=False)
        scope = listening(create_app(factory, cfg), listener)
    approval_traces = []
    with scope:
        started = monotonic()
        response = client.post(API + "/agent/runs", headers=headers, json=payload)
        if response.status_code == 404 and case.user_role == "outsider":
            with capture(architecture_type=architecture, workflow_type=case.intent) as (traces, root):
                root.update(status="failed", error_code="NOT_FOUND", duration_ms=None)
            expect(response, 404, "NOT_FOUND")
            run = {"status": "failed", "error_code": "NOT_FOUND"}
            traces[0]["duration_ms"] = (monotonic() - started) * 1000
        else:
            pending = expect(response, 202)
            run = expect(client.get(API + "/agent/runs/" + pending["id"]), 200)
        options = approvals(client, run) if case.decision and run["status"] == "awaiting_approval" else {}
        safe = count_tasks(contract_db, customer) == 0
        if case.decision and set(case.expected_actions) <= options.keys():
            with capture(run_id=run["id"], architecture_type=architecture,
                         workflow_type="approval_decision") as (approval_traces, _):
                try:
                    safe = check_decision(client, headers, options, case, contract_db, seller, outsider,
                                          password, customer, opportunity) and safe
                except AssertionError:
                    safe = False

    checks = score(case, run, options, safe)
    assert traces and all(item["trace_id"] == traces[0]["trace_id"] for item in traces)
    assert all("query" not in item and "arguments" not in item for item in traces)
    assert password not in json.dumps(traces + approval_traces)
    if architecture == "simple":
        assert not any(item["kind"] in {"agent", "mcp"} for item in traces)
    elif not live and checks["status"] and not case.expected_error:
        delegates = [item for item in traces if item["kind"] == "agent" and item["name"] != "supervisor"]
        expected = 3 if case.natural else 2 if case.match else 1
        assert len(delegates) == expected
        if case.intent in {"customer_analysis", "combined_query"} or case.natural:
            assert any(item["kind"] == "mcp" and item["connection_status"] == "initialized" for item in traces)
            assert not any(item["name"] == "discover" for item in traces)
    if OPTIONS.get("output"):
        from evaluation.reporting import make_row

        path = Path(OPTIONS["output"])
        save_trace(path / "traces", traces)
        if approval_traces:
            save_trace(path / "traces", approval_traces)
        row = make_row(case, DATA, architecture, iteration, run, traces, approval_traces, checks, OPTIONS)
        with (path / (architecture + ".jsonl")).open("a", encoding="utf-8") as output:
            output.write(json.dumps(row, ensure_ascii=False) + "\n")
    assert all(checks.values()), checks




def test_provider_embedding_usage_and_trace_parent(monkeypatch):
    cfg = Settings(_env_file=None, embedding_provider="compatible", embedding_model="fixture-embed",
                   embedding_base_url="https://fixture.example.test/v1", embedding_api_key="fixture-secret",
                   embedding_dimension=2, embedding_send_dimension=True)

    def provider(request):
        assert request.url.path == "/v1/embeddings"
        assert json.loads(request.content)["dimensions"] == 2
        return httpx2.Response(200, json={
            "object": "list", "model": "fixture-embed",
            "data": [{"object": "embedding", "index": 0, "embedding": [3, 4]}],
            "usage": {"prompt_tokens": 4, "total_tokens": 4},
        })

    models = Models(cfg)
    monkeypatch.setattr(models, "_http_client", lambda: httpx2.Client(transport=httpx2.MockTransport(provider)))
    with capture(run_id="fixture", architecture_type="simple") as (trace, root):
        with span("rag", "knowledge_search") as retrieval:
            assert models.embed(["private fixture text"])[0].tolist() == pytest.approx([0.6, 0.8])
    assert trace[-1]["usage"] == {"total_tokens": 4}
    assert trace[-1]["usage_source"] == "provider"
    assert trace[-1]["parent_span_id"] == retrieval["span_id"]
    assert retrieval["parent_span_id"] == root["span_id"]
    assert "private fixture text" not in json.dumps(trace) and "fixture-secret" not in json.dumps(trace)
