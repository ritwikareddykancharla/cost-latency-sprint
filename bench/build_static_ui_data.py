"""Build static UI data & diagram artifacts from bench/results and doc/."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
TASKS_PATH = ROOT_DIR / "bench" / "data" / "tasks_50.jsonl"
RESULTS_PATH = ROOT_DIR / "bench" / "results" / "results.json"
TRACES_PATH = ROOT_DIR / "bench" / "results" / "live_sprint_traces.jsonl"
DOC_DIR = ROOT_DIR / "doc"
UI_DIR = ROOT_DIR / "ui"
UI_DATA_DIR = UI_DIR / "data"


def build_static_ui_bundle() -> None:
    """Copy results/diagrams and compile compact traces.json for static UI hosting."""
    UI_DATA_DIR.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(RESULTS_PATH, UI_DATA_DIR / "results.json")
    shutil.copyfile(DOC_DIR / "architecture.svg", UI_DIR / "architecture.svg")
    shutil.copyfile(DOC_DIR / "architecture.excalidraw", UI_DIR / "architecture.excalidraw")

    tasks = [
        json.loads(line)
        for line in TASKS_PATH.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    traces = [
        json.loads(line)
        for line in TRACES_PATH.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]

    compact_traces = [
        {
            "stage_id": t["stage_id"],
            "task_id": t["task_id"],
            "category": t["category"],
            "domain": t["domain"],
            "ground_truth_complexity": t["ground_truth_complexity"],
            "predicted_complexity": t["predicted_complexity"],
            "router_signals": t.get("router_signals", []),
            "routed_tier": t["routed_tier"],
            "final_model": t["final_model"],
            "escalated": t["escalated"],
            "escalation_reason": t.get("escalation_reason"),
            "attempts": t.get("attempts", 1),
            "prompt_tokens": t["prompt_tokens"],
            "cached_tokens": t["cached_tokens"],
            "completion_tokens": t["completion_tokens"],
            "total_tokens": t["total_tokens"],
            "live_hf_cost_usd": t["live_hf_cost_usd"],
            "enterprise_cost_usd": t["enterprise_cost_usd"],
            "latency_ms": t["latency_ms"],
            "schema_valid": t["schema_valid"],
            "exact_match": t["exact_match"],
            "field_matches": t["field_matches"],
            "error": t.get("error"),
            "parsed_output": t.get("parsed_output"),
            "expected_output": t["expected_output"],
        }
        for t in traces
    ]

    payload = {
        "dataset_size": len(tasks),
        "routine_count": sum(1 for x in tasks if x["complexity"] == "routine"),
        "complex_count": sum(1 for x in tasks if x["complexity"] == "complex"),
        "tasks": tasks,
        "traces": compact_traces,
    }
    out = UI_DATA_DIR / "traces.json"
    out.write_text(json.dumps(payload, separators=(",", ":")), encoding="utf-8")
    print(f"Built static UI bundle: {out} ({out.stat().st_size:,} bytes)")


if __name__ == "__main__":
    build_static_ui_bundle()
