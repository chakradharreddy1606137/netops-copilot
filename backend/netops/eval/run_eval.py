"""Runs the agent on every scenario and writes a scored report.

    python -m netops.eval.run_eval --limit 5        # quick, cheap smoke run
    python -m netops.eval.run_eval                  # all 30 scenarios

Each run calls the Claude API and costs money; the script prints an estimate
and asks before starting unless you pass --yes.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

from ..agent.agent import EFFORT, MODEL, make_client, run_agent
from ..lab.drivers import SimDriver
from ..rag.store import RunbookStore
from .grading import grade
from .scenarios import Scenario, build_scenarios

RESULTS_DIR = Path(__file__).resolve().parents[2] / "results"
EST_COST_PER_SCENARIO = 0.25  # rough upper estimate in USD at the default model and effort


def run_one(scenario: Scenario, client, store: RunbookStore) -> dict:
    lab = scenario.build_lab()
    result = run_agent(scenario.problem, SimDriver(lab), store, client=client)
    scores = grade(scenario, result.diagnosis)
    return {
        "id": scenario.id,
        "faults": [f.to_dict() for f in scenario.faults],
        "problem": scenario.problem,
        "status": result.status,
        "error": result.error,
        **scores,
        "tool_calls": result.tool_calls,
        "latency_s": round(result.latency_s, 1),
        "usage": result.usage.to_dict(),
        "diagnosis": result.diagnosis,
    }


def pct(rows: list[dict], key: str) -> float:
    return round(100 * sum(bool(r[key]) for r in rows) / max(len(rows), 1), 1)


def summarize(rows: list[dict]) -> dict:
    costs = [r["usage"]["cost_usd"] for r in rows]
    lat = [r["latency_s"] for r in rows]
    return {
        "scenarios": len(rows),
        "root_cause_accuracy_pct": pct(rows, "root_cause_correct"),
        "localization_accuracy_pct": pct(rows, "localized"),
        "fix_success_pct": pct(rows, "fix_success"),
        "safe_change_pct": pct(rows, "safe"),
        "false_positive_findings": sum(r["false_positives"] for r in rows),
        "errors": sum(r["status"] not in ("diagnosed",) for r in rows),
        "avg_tool_calls": round(statistics.mean(r["tool_calls"] for r in rows), 1),
        "median_latency_s": round(statistics.median(lat), 1),
        "p90_latency_s": round(sorted(lat)[int(0.9 * (len(lat) - 1))], 1),
        "avg_cost_usd": round(statistics.mean(costs), 4),
        "total_cost_usd": round(sum(costs), 3),
    }


def to_markdown(summary: dict, rows: list[dict], meta: dict) -> str:
    lines = [
        f"# NetOps Copilot eval: {meta['date']}",
        "",
        f"Model `{meta['model']}`, effort `{meta['effort']}`, {summary['scenarios']} scenarios.",
        "",
        "| Metric | Value |",
        "|---|---|",
        f"| Root-cause accuracy | {summary['root_cause_accuracy_pct']}% |",
        f"| Exact fault location | {summary['localization_accuracy_pct']}% |",
        f"| Proposed fix verified working | {summary['fix_success_pct']}% |",
        f"| Changes that passed safety checks | {summary['safe_change_pct']}% |",
        f"| Extra (wrong) findings | {summary['false_positive_findings']} |",
        f"| Runs with errors | {summary['errors']} |",
        f"| Avg tool calls per incident | {summary['avg_tool_calls']} |",
        f"| Median / p90 time to diagnosis | {summary['median_latency_s']} s / {summary['p90_latency_s']} s |",
        f"| Avg cost per incident | ${summary['avg_cost_usd']} |",
        "",
        "## Per scenario",
        "",
        "| Scenario | Root cause | Location | Fix works | Tools | Time (s) |",
        "|---|---|---|---|---|---|",
    ]
    mark = lambda b: "yes" if b else "**no**"  # noqa: E731
    for r in rows:
        lines.append(f"| {r['id']} | {mark(r['root_cause_correct'])} | {mark(r['localized'])} | "
                     f"{mark(r['fix_success'])} | {r['tool_calls']} | {r['latency_s']} |")
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--limit", type=int, default=0, help="Run only the first N scenarios")
    p.add_argument("--only", default="", help="Comma-separated scenario id prefixes")
    p.add_argument("--concurrency", type=int, default=3)
    p.add_argument("--yes", action="store_true", help="Skip the cost confirmation")
    args = p.parse_args(argv)

    scenarios = build_scenarios()
    if args.only:
        prefixes = tuple(args.only.split(","))
        scenarios = [s for s in scenarios if s.id.startswith(prefixes)]
    if args.limit:
        scenarios = scenarios[: args.limit]

    est = len(scenarios) * EST_COST_PER_SCENARIO
    print(f"{len(scenarios)} scenarios on {MODEL} (effort {EFFORT}). Rough cost: up to ${est:.2f}.")
    if not args.yes and input("Continue? [y/N] ").strip().lower() != "y":
        return 1

    client, store = make_client(), RunbookStore()
    started = time.monotonic()
    rows: list[dict] = []
    with ThreadPoolExecutor(max_workers=args.concurrency) as pool:
        for row in pool.map(lambda s: run_one(s, client, store), scenarios):
            flag = "ok " if row["fix_success"] else "MISS"
            print(f"  [{flag}] {row['id']:<38} {row['status']:<12} {row['tool_calls']:>2} tools "
                  f"{row['latency_s']:>5}s ${row['usage']['cost_usd']}")
            if row["error"]:
                print(f"         error: {row['error']}")
            rows.append(row)

    summary = summarize(rows)
    meta = {"date": datetime.now().strftime("%Y-%m-%d %H:%M"), "model": MODEL, "effort": EFFORT,
            "wall_time_s": round(time.monotonic() - started, 1)}
    RESULTS_DIR.mkdir(exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    (RESULTS_DIR / f"eval-{stamp}.json").write_text(json.dumps({"meta": meta, "summary": summary, "rows": rows}, indent=2))
    (RESULTS_DIR / "latest.md").write_text(to_markdown(summary, rows, meta), encoding="utf-8")
    print(json.dumps(summary, indent=2))
    print(f"Report: {RESULTS_DIR / 'latest.md'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
