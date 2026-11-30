import html
import json
from math import ceil
from statistics import mean


def usage_for(spans, key):
    if not spans:
        return 0
    values = [item.get("usage", {}).get(key) for item in spans]
    return sum(values) if all(isinstance(value, int) for value in values) else None


def cost_for(spans, prices, mode):
    if mode != "live" or not prices:
        return None
    total = 0
    for item in spans:
        capability = "embedding" if item["kind"] == "embedding" else "chat"
        rate = prices.get(capability, {})
        if (item.get("model_name"), item.get("model_provider")) != (rate.get("model"), rate.get("provider")):
            return None
        if capability == "embedding":
            tokens = item.get("usage", {}).get("total_tokens")
            if tokens is None:
                return None
            total += tokens * rate["input_per_million"] / 1_000_000
        else:
            prompt = item.get("usage", {}).get("input_tokens")
            completion = item.get("usage", {}).get("output_tokens")
            if prompt is None or completion is None:
                return None
            total += (prompt * rate["input_per_million"] + completion * rate["output_per_million"]) / 1_000_000
    return total


def make_row(case, dataset, architecture, iteration, run, trace, approval, checks, options):
    root = trace[0]
    llm = [item for item in trace if item["kind"] == "llm"]
    embedding = [item for item in trace if item["kind"] == "embedding"]
    evidence = [item for item in trace + approval if item["kind"] in {"tool", "mcp", "rag"}]
    mode = "fault-injected" if options.get("mode") == "live" and case.fault else options.get("mode", "mock")
    approval_calls = [item["duration_ms"] for item in approval
                      if item["kind"] == "tool" and item["name"] == "decide_approval"]
    return {
        "experiment_id": options["experiment_id"], "case_id": case.case_id, "category": case.category,
        "difficulty": case.difficulty, "architecture": architecture, "iteration": iteration,
        "dataset_version": dataset.dataset_version, "model_name": root.get("model_name"),
        "mode": mode, "trace_id": root["trace_id"], "approval_trace_id": approval[0]["trace_id"] if approval else None,
        "execution_status": run["status"], "error_code": run.get("error_code"), "task_success": all(checks.values()),
        "latency_ms": root["duration_ms"], "approval_execution_ms": approval_calls[0] if approval_calls else None,
        "approval_scenario_ms": approval[0]["duration_ms"] if approval else None,
        "approval_wait_ms": approval[0].get("approval_wait_ms") if approval else None, "prompt_tokens": usage_for(llm, "input_tokens"),
        "completion_tokens": usage_for(llm, "output_tokens"),
        "embedding_tokens": usage_for(embedding, "total_tokens"),
        "total_tokens": usage_for(llm + embedding, "total_tokens"),
        "estimated_cost": cost_for(llm + embedding, options.get("prices"), mode),
        "usage_sources": sorted({item.get("usage_source", "unavailable") for item in llm + embedding}),
        "llm_call_count": len(llm), "embedding_call_count": len(embedding),
        "agent_call_count": sum(item["kind"] == "agent" and item["name"] != "supervisor" for item in trace),
        "node_count": sum(item["kind"] == "node" for item in trace),
        "tool_call_count": len(evidence),
        "mcp_call_count": sum(item["kind"] == "mcp" for item in evidence),
        "mcp_duration_ms": sum(item["duration_ms"] for item in evidence if item["kind"] == "mcp"),
        "rag_duration_ms": sum(item["duration_ms"] for item in evidence if item["kind"] == "rag"),
        "evaluation_details": checks,
    }


def summarize(rows):
    if not rows:
        return {}
    latency = sorted(item["latency_ms"] for item in rows)
    successes = sum(item["task_success"] for item in rows)

    def average(key):
        values = [item[key] for item in rows]
        return mean(values) if all(value is not None for value in values) else None

    cost = average("estimated_cost")
    return {
        "samples": len(rows), "success_rate": 100 * successes / len(rows), "mean_ms": mean(latency),
        "p50_ms": latency[ceil(len(latency) * .50) - 1], "p95_ms": latency[ceil(len(latency) * .95) - 1],
        "max_ms": latency[-1], "mean_tokens": average("total_tokens"), "mean_cost": cost,
        "cost_per_success": cost * len(rows) / successes if cost is not None and successes else None,
        "mean_llm_calls": average("llm_call_count"), "mean_mcp_ms": average("mcp_duration_ms"),
        "mean_rag_ms": average("rag_duration_ms"),
    }


def comparison(rows):
    groups = {"overall": [row for row in rows if row["difficulty"] != "boundary"]}
    for key in ("simple", "complex", "boundary"):
        groups[key] = [row for row in rows if row["difficulty"] == key]
    for key in sorted({row["category"] for row in groups["overall"]}):
        groups[key] = [row for row in groups["overall"] if row["category"] == key]
    return {name: {arch: summarize([row for row in group if row["architecture"] == arch])
                   for arch in ("simple", "multi")} for name, group in groups.items()}


def write_report(directory, metadata, test_exit_code):
    architectures = metadata["architectures"]
    rows = [json.loads(line) for arch in architectures if (directory / f"{arch}.jsonl").exists()
            for line in (directory / f"{arch}.jsonl").read_text(encoding="utf-8").splitlines()]
    groups = {mode: comparison([row for row in rows if row["mode"] == mode])
              for mode in sorted({row["mode"] for row in rows})}
    (directory / "summary.json").write_text(json.dumps({
        "metadata": metadata, "pytest_exit_code": test_exit_code,
        "recorded_runs": len(rows), "expected_runs": metadata["expected_runs"], "groups": groups,
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    lines = ["# Phase 6 architecture comparison", "", f"Experiment {metadata['experiment_id']}",
             f"Recorded runs {len(rows)} / {metadata['expected_runs']}. Pytest exit code {test_exit_code}.",
             "Boundary cases are excluded from overall and category results.",
             "Mock calls have no billable usage. Missing usage or a missing price is reported as unavailable.", ""]
    charts = []
    currency = metadata.get("currency") or "currency unavailable"
    metrics = {"success_rate": ("Task success rate", "%"), "mean_ms": ("Mean latency", "ms"),
               "p50_ms": ("P50 latency", "ms"), "p95_ms": ("P95 latency", "ms"),
               "mean_tokens": ("Mean tokens", "tokens"), "mean_cost": ("Mean task cost", currency),
               "cost_per_success": ("Cost per successful task", currency)}
    for mode, by_group in groups.items():
        lines.extend((f"## {mode}", "", "| Group | Metric | Simple | Multi | Multi − Simple |",
                      "|---|---|---:|---:|---:|"))
        chart_rows = {}
        for name, values in by_group.items():
            for metric in ("samples", *metrics, "max_ms", "mean_llm_calls", "mean_mcp_ms", "mean_rag_ms"):
                if name != "overall" and metric not in {"samples", "success_rate"}:
                    continue
                a, b = (values[arch].get(metric) for arch in ("simple", "multi"))
                delta = b - a if a is not None and b is not None else None
                formatted = ["—" if value is None else f"{value:.4g}" for value in (a, b, delta)]
                lines.append(f"| {name} | {metric} | " + " | ".join(formatted) + " |")
                if metric in metrics:
                    chart_rows.setdefault(metric, []).append((name, a, b, values))
        lines.append("")
        for metric, entries in chart_rows.items():
            axis, unit = metrics[metric]
            upper = 100 if metric == "success_rate" else max(
                (value for _, a, b, _ in entries for value in (a, b) if value is not None), default=0
            ) or 1
            body = []
            for name, a, b, values in entries:
                body.append(f"<h3>{html.escape(name)}</h3>")
                for arch, value in (("simple", a), ("multi", b)):
                    samples = values[arch].get("samples", 0)
                    label = "Unavailable" if value is None else f"{value:.4g} {html.escape(unit)}"
                    width = 0 if value is None else 100 * value / upper
                    body.append(f'<div>{arch} (n={samples}) · {label}<div class="track">'
                                f'<div class="{arch}" style="width:{width:.2f}%"></div></div></div>')
            charts.append(f"<section><h2>{html.escape(mode)} · {html.escape(axis)}</h2>"
                          f"<p>Axis 0–{upper:.4g} {html.escape(unit)}</p>{''.join(body)}</section>")
    (directory / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    (directory / "charts.html").write_text(
        '<!doctype html><html lang="en"><meta charset="utf-8"><title>Architecture comparison</title>'
        '<style>body{font:16px system-ui;margin:2rem auto;max-width:64rem;padding:0 1rem}'
        'section{border-top:1px solid #ccd5df;padding:.8rem 0}'
        '.track{background:#edf1f7;height:12px;margin:.3rem 0 .7rem}.track div{height:100%}'
        '.simple{background:#2264ad}.multi{background:#167256}</style>'
        '<h1>Architecture comparison</h1>'
        f"<p>Source {html.escape(metadata['experiment_id'])}. Results from {len(rows)} recorded runs.</p>"
        + "".join(charts) + "</html>", encoding="utf-8",
    )
