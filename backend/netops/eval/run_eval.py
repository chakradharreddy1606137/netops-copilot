"""Runs the agent on every scenario and writes a scored report.

    python -m netops.eval.run_eval --limit 5        # quick, cheap smoke run
    python -m netops.eval.run_eval                  # all 30 scenarios

With Gemini (the default) the runs use the free tier: $0, paced to stay under
the requests-per-minute limit (NETOPS_GEMINI_RPM). With Claude each run costs
money; the script prints an estimate and asks before starting unless you pass
--yes.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

from .. import config
from ..agent.agent import EFFORT, MODEL, PROVIDER, make_client, run_agent
from ..lab.drivers import SimDriver
from ..rag.store import RunbookStore
from .grading import grade
from .scenarios import Scenario, build_scenarios

RESULTS_DIR = Path(__file__).resolve().parents[2] / "results"
EST_COST_PER_SCENARIO = {"anthropic": 0.25, "gemini": 0.0}  # rough upper estimate in USD
EST_REQUESTS_PER_SCENARIO = 8
QUOTA_SPENT = threading.Event()


def run_one(scenario: Scenario, client, store: RunbookStore) -> dict:
    if QUOTA_SPENT.is_set():
        return skipped_row(scenario, "Skipped: the daily quota was used up earlier in this run.")
    lab = scenario.build_lab()
    try:
        result = run_agent(scenario.problem, SimDriver(lab), store, client=client)
    except Exception as exc:  # one broken scenario must not stop the other 29
        return skipped_row(scenario, f"{type(exc).__name__}: {exc}", status="error")
    if result.error and "daily request quota" in result.error:
        QUOTA_SPENT.set()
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


def skipped_row(scenario: Scenario, reason: str, status: str = "skipped") -> dict:
    return {
        "id": scenario.id, "faults": [f.to_dict() for f in scenario.faults], "problem": scenario.problem,
        "status": status, "error": reason, **grade(scenario, None), "tool_calls": 0, "latency_s": 0.0,
        "usage": {"cost_usd": 0.0}, "diagnosis": None,
    }


def pct(rows: list[dict], key: str) -> float:
    return round(100 * sum(bool(r[key]) for r in rows) / max(len(rows), 1), 1)


def summarize(all_rows: list[dict]) -> dict:
    # Scenarios skipped because the free quota ran out are reported, not scored.
    rows = [r for r in all_rows if r["status"] != "skipped"] or [skipped_placeholder()]
    costs = [r["usage"]["cost_usd"] for r in rows]
    lat = [r["latency_s"] for r in rows]
    return {
        "scenarios": sum(r["status"] != "skipped" for r in all_rows),
        "skipped": sum(r["status"] == "skipped" for r in all_rows),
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


def skipped_placeholder() -> dict:
    return {"root_cause_correct": False, "localized": False, "fix_success": False, "safe": False,
            "false_positives": 0, "status": "skipped", "tool_calls": 0, "latency_s": 0.0, "usage": {"cost_usd": 0.0}}


def to_markdown(summary: dict, rows: list[dict], meta: dict) -> str:
    lines = [
        f"# NetOps Copilot eval: {meta['date']}",
        "",
        f"Model `{meta['model']}` ({meta.get('provider', 'anthropic')}), effort `{meta['effort']}`, "
        f"{summary['scenarios']} scenarios scored" + (f", {summary['skipped']} skipped (quota)." if summary.get("skipped") else "."),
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
    p.add_argument("--concurrency", type=int, default=0, help="Parallel scenarios (default: 1 on Gemini, 3 on Claude)")
    p.add_argument("--yes", action="store_true", help="Skip the cost confirmation")
    p.add_argument("--rerun-errors", metavar="EVAL_JSON",
                   help="Re-run only the scenarios that ended in an API error or were skipped in this earlier "
                        "eval-*.json, and write a merged report (for runs hit by an outage or the daily quota)")
    args = p.parse_args(argv)

    scenarios = build_scenarios()
    previous: list[dict] = []
    if args.rerun_errors:
        previous = json.loads(Path(args.rerun_errors).read_text())["rows"]
        redo = {r["id"] for r in previous if r["status"] in ("error", "skipped")}
        scenarios = [s for s in scenarios if s.id in redo]
        print(f"Re-running {len(scenarios)} scenario(s) that hit errors: {', '.join(sorted(redo)) or 'none'}")
    if args.only:
        prefixes = tuple(args.only.split(","))
        scenarios = [s for s in scenarios if s.id.startswith(prefixes)]
    if args.limit:
        scenarios = scenarios[: args.limit]

    concurrency = args.concurrency or (1 if PROVIDER == "gemini" else 3)
    print(f"{len(scenarios)} scenarios on {MODEL} via {PROVIDER} (effort {EFFORT}).")
    if PROVIDER == "gemini":
        minutes = len(scenarios) * EST_REQUESTS_PER_SCENARIO / config.GEMINI_RPM
        print(f"Gemini free tier: $0. Paced at {config.GEMINI_RPM} requests/min (NETOPS_GEMINI_RPM), "
              f"so this takes roughly {minutes:.0f} minutes. 429s are retried automatically.")
    else:
        est = len(scenarios) * EST_COST_PER_SCENARIO[PROVIDER]
        print(f"Rough cost: up to ${est:.2f}.")
    if not args.yes and input("Continue? [y/N] ").strip().lower() != "y":
        return 1

    try:
        client = make_client()
    except RuntimeError as exc:
        print(exc)
        return 2
    store = RunbookStore()
    started = time.monotonic()
    rows: list[dict] = []
    with ThreadPoolExecutor(max_workers=concurrency) as pool:
        for row in pool.map(lambda s: run_one(s, client, store), scenarios):
            flag = "skip" if row["status"] == "skipped" else ("ok " if row["fix_success"] else "MISS")
            print(f"  [{flag}] {row['id']:<38} {row['status']:<12} {row['tool_calls']:>2} tools "
                  f"{row['latency_s']:>5}s ${row['usage']['cost_usd']}")
            if row["error"]:
                print(f"         error: {row['error']}")
            rows.append(row)

    if previous:
        fresh = {r["id"]: r for r in rows}
        rows = [fresh.get(r["id"], r) for r in previous]
    summary = summarize(rows)
    meta = {"date": datetime.now().strftime("%Y-%m-%d %H:%M"), "model": MODEL, "provider": PROVIDER, "effort": EFFORT,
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
