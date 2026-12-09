"""Run the live 6-stage x 50-task Cost & Latency Sprint benchmark against HF Inference Router.

Writes:
  - bench/results/results.json
  - bench/results/live_sprint_traces.jsonl
"""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime
from pathlib import Path

from cost_sprint.client import HF_ROUTER_URL, HFRouterClient
from cost_sprint.evaluator import format_markdown_scorecard, serialize_trace_line
from cost_sprint.pipeline import SPRINT_STAGES, run_stage
from cost_sprint.pricing import pricing_assumptions_dict
from cost_sprint.schemas import SprintResults, StageSummary, TaskTrace, TriageTask

ROOT = Path(__file__).resolve().parent.parent
DATASET_PATH = ROOT / "bench" / "data" / "tasks_50.jsonl"
RESULTS_PATH = ROOT / "bench" / "results" / "results.json"
TRACES_PATH = ROOT / "bench" / "results" / "live_sprint_traces.jsonl"


def load_dataset(path: Path) -> list[TriageTask]:
    tasks: list[TriageTask] = []
    with path.open("r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                tasks.append(TriageTask.model_validate_json(line))
    return tasks


async def run_live_benchmark() -> SprintResults:
    tasks = load_dataset(DATASET_PATH)
    summaries: list[StageSummary] = []
    all_traces: list[TaskTrace] = []
    baseline: StageSummary | None = None

    print(
        f"Starting live Cost & Latency Sprint: {len(tasks)} tasks x {len(SPRINT_STAGES)} stages "
        f"against {HF_ROUTER_URL}",
        flush=True,
    )

    async with HFRouterClient(endpoint=HF_ROUTER_URL) as client:
        for stage in SPRINT_STAGES:
            print(
                f"\n>>> Running {stage.stage_name} (concurrency={stage.concurrency}, "
                f"routing={stage.routing_mode})...",
                flush=True,
            )
            summary, traces = await run_stage(client, stage, tasks, baseline=baseline)
            if stage.stage_id == "stage_0_baseline":
                baseline = summary
            summaries.append(summary)
            all_traces.extend(traces)
            print(
                f"    Done in {summary.wall_clock_seconds:.2f}s | "
                f"HF $/req=${summary.cost_per_request_hf_usd:.6f} "
                f"({summary.cost_reduction_vs_baseline_hf:.2f}x) | "
                f"Acc={summary.accuracy_pct:.1f}% "
                f"(R={summary.routine_accuracy_pct:.1f}%, C={summary.complex_accuracy_pct:.1f}%) | "
                f"Schema={summary.schema_validity_pct:.1f}% | "
                f"Cached={summary.cache_hit_token_pct:.1f}% | "
                f"Esc={summary.escalation_count} | Gate={summary.gate.status}",
                flush=True,
            )

    results = SprintResults(
        generated_at=datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        endpoint=HF_ROUTER_URL,
        dataset_path="bench/data/tasks_50.jsonl",
        dataset_size=len(tasks),
        routine_count=sum(1 for t in tasks if t.complexity == "routine"),
        complex_count=sum(1 for t in tasks if t.complexity == "complex"),
        pricing_assumptions=pricing_assumptions_dict(),
        stages=summaries,
    )

    RESULTS_PATH.parent.mkdir(parents=True, exist_ok=True)
    RESULTS_PATH.write_text(
        json.dumps(results.model_dump(mode="json"), indent=2) + "\n",
        encoding="utf-8",
    )
    with TRACES_PATH.open("w", encoding="utf-8") as f:
        for trace in all_traces:
            f.write(serialize_trace_line(trace) + "\n")

    print("\n=== LIVE SPRINT SCORECARD ===\n")
    print(format_markdown_scorecard(summaries))
    print(f"\nSaved results to {RESULTS_PATH} and {len(all_traces)} traces to {TRACES_PATH}")
    return results


if __name__ == "__main__":
    asyncio.run(run_live_benchmark())
