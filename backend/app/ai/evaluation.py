"""Evaluate an explicitly configured fixture workspace through the authenticated Phase 3 API."""
import argparse
import json
import os
from datetime import datetime, timezone
from math import ceil
from pathlib import Path
from statistics import mean
from time import monotonic, sleep
from urllib.parse import urlsplit

import httpx


def score_case(case, run, hits):
    result = run.get("result") or {}
    sections = result.get("sections", [])
    matched_intent = run.get("intent") == case["intent"]
    if case.get("abstain"):
        content = (bool(result.get("answer")) or bool(sections)) and all(
            item["kind"] == "gap" for item in sections
        )
    else:
        content = any(
            case["expected_text"].rstrip("。.!?") in item["text"] and item["kind"] == "fact"
            and any(source["kind"] == case.get("expected_source", "knowledge") for source in item["citations"])
            for item in sections
        )
    if case.get("match"):
        content = content and any(
            item["kind"] in {"inference", "recommendation"}
            and {source["kind"] for source in item["citations"]} == {"crm", "knowledge"}
            for item in sections
        )
    tests = {
        "case": case["id"], "success": run.get("status") == "completed" and matched_intent and content,
        "intent_correct": matched_intent, "fixture_fact_or_abstention_correct": bool(content),
        "status": run.get("status"), "error_code": run.get("error_code"),
        "model": run.get("model_name"), "duration_ms": run.get("duration_ms"),
        "token_usage": run.get("token_usage"),
    }
    expected = set(case.get("relevant_documents", []))
    if expected and hits is not None:
        # Rank distinct document names, not chunks. Fixtures use unique names.
        ranked = list(dict.fromkeys(item["name"] for item in hits))
        correct = expected.intersection(ranked)
        tests["document_recall_at_k"] = len(correct) / len(expected)
        tests["document_precision_at_k"] = len(correct) / len(ranked) if ranked else 0
        tests["reciprocal_rank"] = next((1 / n for n, name in enumerate(ranked, 1) if name in expected), 0)
    return tests


def summarize(results):
    durations = sorted(row["duration_ms"] for row in results if row["duration_ms"] is not None)
    checks = ("success", "intent_correct", "fixture_fact_or_abstention_correct", "document_recall_at_k",
              "document_precision_at_k", "reciprocal_rank")
    averages = {key: mean(row[key] for row in results if key in row) for key in checks
                if any(key in row for row in results)}
    return {
        "cases": len(results), **averages,
        "mean_ms": round(mean(durations), 1) if durations else None,
        "p95_ms": durations[ceil(len(durations) * 0.95) - 1] if durations else None,
        "reported_total_tokens": sum((row["token_usage"] or {}).get("total_tokens", 0) for row in results)
        if any(row["token_usage"] is not None for row in results) else None,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--cases", type=Path, default=Path(__file__).parents[2] / "tests/fixtures/phase3_eval.json")
    parser.add_argument("--top-k", type=int, default=5, choices=range(1, 11))
    args = parser.parse_args()
    parts = urlsplit(args.base_url)
    if parts.scheme != "https" and not (parts.scheme == "http" and parts.hostname in {"localhost", "127.0.0.1", "::1"}):
        parser.error("Use HTTPS or a loopback test instance")
    email = os.environ.get("EVAL_LOGIN_EMAIL")
    password = os.environ.get("EVAL_LOGIN_PASSWORD")
    if not email or not password:
        parser.error("Configure EVAL_LOGIN_EMAIL and EVAL_LOGIN_PASSWORD in the local environment")
    cases = json.loads(args.cases.read_text(encoding="utf-8-sig"))
    results = []
    with httpx.Client(base_url=args.base_url.rstrip("/") + "/api/v1/", timeout=15, follow_redirects=False) as client:
        def call(method, path, **kwargs):
            response = client.request(method, path, **kwargs)
            if not response.is_success:
                raise RuntimeError("Evaluation API request failed with HTTP " + str(response.status_code))
            return response.json()["data"]

        call("POST", "auth/login", json={"email": email, "password": password})
        headers = {"X-CSRF-Token": call("GET", "auth/me")["csrf_token"]}
        for case in cases:
            hits = None
            if case.get("relevant_documents"):
                hits = call("POST", "knowledge/search", headers=headers,
                            json={"query": case.get("retrieval_query", case["query"]), "top_k": args.top_k})["items"]
            result = call("POST", "agent/runs", headers=headers, json={"query": case["query"]})
            finish = monotonic() + 245
            while result["status"] in {"pending", "running"} and monotonic() < finish:
                sleep(0.75)
                result = call("GET", "agent/runs/" + result["id"])
            results.append(score_case(case, result, hits))
        call("POST", "auth/logout", headers=headers)
    print(json.dumps({"utc": datetime.now(timezone.utc).isoformat(), "top_k": args.top_k,
                      "summary": summarize(results), "results": results}, ensure_ascii=False, indent=2))
    return 0 if results and all(row["success"] for row in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
