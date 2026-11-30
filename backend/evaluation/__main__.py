"""Run isolated architecture comparisons and preserve each experiment."""
import argparse
import hashlib
import json
import os
import platform
import subprocess
import sys
from datetime import date, datetime, timezone
from importlib.metadata import version
from math import isfinite
from pathlib import Path
from uuid import uuid4

from app.ai.providers import Models
from app.core.config import settings
from evaluation.dataset import load_dataset
from evaluation.reporting import write_report

BACKEND = Path(__file__).resolve().parents[1]


def pricing(path, cfg):
    prices = json.loads(path.read_text(encoding="utf-8-sig"))
    currencies = set()
    for name, capability in (("chat", "llm"), ("embedding", "embedding")):
        rate = prices[name]
        expected = (getattr(cfg, f"{capability}_provider"), getattr(cfg, f"{capability}_model"))
        if (rate["provider"], rate["model"]) != expected:
            raise ValueError(f"{name} rate must match the active provider and model")
        if date.fromisoformat(rate["effective_date"]) > datetime.now(timezone.utc).date():
            raise ValueError(f"{name} rate is not yet effective")
        if name == "chat" and rate.get("max_input_tokens", cfg.llm_context_tokens) < cfg.llm_context_tokens:
            raise ValueError("Chat price bracket must cover the full configured input context")
        currencies.add(rate["currency"])
        for key in ("input_per_million", "output_per_million") if name == "chat" else ("input_per_million",):
            amount = rate[key]
            if isinstance(amount, bool) or not isinstance(amount, (float, int)) or not isfinite(amount) or amount < 0:
                raise ValueError(f"Invalid {name} rate")
    if len(currencies) != 1 or not all(isinstance(value, str) and value.isalpha() and len(value) == 3
                                      for value in currencies):
        raise ValueError("Rates require a common three-letter currency")
    return {key: {field: rate[field] for field in
                  ("provider", "model", "effective_date", "currency", "input_per_million", "output_per_million", "source", "max_input_tokens")
                  if field in rate} for key, rate in prices.items() if key in {"chat", "embedding"}}, currencies.pop()


def source_versions():
    origins = {
        "workflow": ["app/ai/simple_workflow.py", "app/ai/workflow.py", "app/sales/workflows.py",
                     "app/sales/approvals.py", "app/sales/checkpoints.py"],
        "agent": ["app/ai/workflow.py", "app/ai/specialists.py", "app/ai/mcp_client.py", "mcp_server/server.py"],
        "prompt": ["app/ai/workflow.py", "app/sales/workflows.py"],
        "fixtures": ["evaluation/dataset.json", "tests/test_phase3.py", "tests/test_phase4.py", "tests/test_phase6.py"],
    }
    return {label: {path: hashlib.sha256((BACKEND / path).read_bytes()).hexdigest() for path in paths}
            for label, paths in origins.items()}


def estimate(cases, runs_per_case, cfg, prices):
    knowledge = {"knowledge_qa", "combined_query", "visit_preparation"}
    counts = {"chat": 0, "embedding": 0}
    for case in cases:
        if case.expected_error:
            continue
        counts["chat"] += runs_per_case * (4 if case.intent in {"sales_followup", "email_draft"} else
                                          3 if case.natural else 2 if case.intent == "meeting_summary" else 1)
        if case.intent in knowledge:
            counts["embedding"] += runs_per_case * 2
    chat_input = counts["chat"] * cfg.llm_context_tokens
    chat_output = counts["chat"] * 2300
    embed_input = counts["embedding"] * cfg.embedding_context_tokens
    cost = None if not prices else (
        chat_input * prices["chat"]["input_per_million"] + chat_output * prices["chat"]["output_per_million"]
        + embed_input * prices["embedding"]["input_per_million"]
    ) / 1_000_000
    return {"model_call_budget": counts, "chat_input_token_envelope": chat_input,
            "chat_output_token_envelope": chat_output, "embedding_token_envelope": embed_input,
            "estimated_cost_envelope": cost, "account_quota": "unverified"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--suite", "--dataset", choices=("smoke", "core", "all"), default="smoke")
    parser.add_argument("--architecture", choices=("simple", "multi", "both"), default="both")
    parser.add_argument("--category")
    parser.add_argument("--case")
    parser.add_argument("--repetitions", default=1, type=int, choices=range(1, 11))
    parser.add_argument("--mode", choices=("mock", "live"), default="mock")
    parser.add_argument("--database", choices=("sqlite", "mysql"), default="sqlite")
    parser.add_argument("--prices", type=Path)
    parser.add_argument("--preflight", action="store_true")
    parser.add_argument("--approved-cost", type=float)
    args = parser.parse_args()
    dataset = load_dataset()
    cases = [case for case in dataset.cases if
             (args.suite == "all" or args.suite == "smoke" and case.smoke
              or args.suite == "core" and case.difficulty != "boundary")
             and (not args.category or case.category == args.category)
             and (not args.case or case.case_id == args.case)]
    if not cases:
        parser.error("No evaluation cases selected")
    architectures = ["simple", "multi"] if args.architecture == "both" else [args.architecture]
    cfg = settings()
    prices, currency = None, None
    if args.prices:
        try:
            prices, currency = pricing(args.prices, cfg)
        except (ValueError, TypeError, KeyError, OSError) as exc:
            parser.error(f"Invalid price snapshot ({type(exc).__name__})")
    runs_per_case = len(architectures) * args.repetitions
    budget = estimate(cases, runs_per_case, cfg, prices)
    if args.mode == "live" or args.preflight:
        print(json.dumps({**budget, "currency": currency, "expected_runs": len(cases) * runs_per_case,
                          "llm_model": cfg.llm_model, "embedding_model": cfg.embedding_model,
                          "models_configured": {key: Models(cfg).configured(key) for key in ("llm", "embedding")}},
                         ensure_ascii=False, indent=2), flush=True)
    if args.preflight:
        return 0
    if args.mode == "live":
        if not prices or args.approved_cost is None or not isfinite(args.approved_cost) or (
            args.approved_cost < budget["estimated_cost_envelope"]
        ):
            parser.error("Live runs require a verified price snapshot and an approved cost covering preflight")
        if not all(Models(cfg).configured(key) for key in ("llm", "embedding")):
            parser.error("Configure the existing chat and embedding providers")
    if args.database == "mysql" and not cfg.test_database_url:
        parser.error("Configure the isolated TEST_DATABASE_URL")
    experiment_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid4().hex[:8]
    output = BACKEND.parent / "data" / "evaluation" / experiment_id
    output.mkdir(parents=True, exist_ok=False)
    try:
        commit = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=BACKEND,
                                         stderr=subprocess.DEVNULL, text=True).strip()
    except (OSError, subprocess.CalledProcessError):
        commit = None
    metadata = {
        "experiment_id": experiment_id, "output": str(output), "architectures": architectures,
        "repetitions": args.repetitions, "case": args.case, "category": args.category, "suite": args.suite,
        "mode": args.mode, "database": args.database, "dataset_version": dataset.dataset_version,
        "fixture_version": dataset.fixture_version, "expected_runs": len(cases) * runs_per_case,
        "timestamp_utc": datetime.now(timezone.utc).isoformat(), "git_commit": commit,
        "source_versions": source_versions(), "working_environment": platform.platform(),
        "dependencies": {name: version(name) for name in ("langgraph", "mcp", "langchain-openai", "pytest")},
        "prices": prices, "currency": currency, "approved_cost": args.approved_cost, "budget": budget if args.mode == "live" else None,
        "model_parameters": {key: getattr(cfg, key) for key in (
            "llm_provider", "llm_model", "llm_context_tokens", "llm_timeout_seconds", "llm_json_mode",
            "llm_stream_usage", "llm_max_tokens_parameter", "llm_enable_thinking", "embedding_provider",
            "embedding_model", "embedding_dimension", "embedding_revision", "rag_top_k", "rag_score_threshold",
        )} if args.mode == "live" else {"llm_model": "fixture", "embedding_model": "fixture-embedding",
                                        "embedding_dimension": 2, "rag_top_k": 5},
    }
    print(f"Experiment output {output}", flush=True)
    env = {**os.environ, "SALES_EVAL_OPTIONS": json.dumps(metadata)}
    command = [sys.executable, "-m", "pytest", "tests/test_phase6.py::test_comparison", "-m",
               "mysql" if args.database == "mysql" else "not mysql", "-q", "--tb=short"]
    result = subprocess.run(command, cwd=BACKEND, env=env, check=False)
    write_report(output, metadata, result.returncode)
    return result.returncode


if __name__ == "__main__":
    raise SystemExit(main())

