"""CLI entrypoint (`cost-sprint`) for running benchmarks, CI gate replay, and the dashboard."""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

from cost_sprint.evaluator import (
    evaluate_stage_gate,
    format_markdown_scorecard,
)
from cost_sprint.schemas import SprintResults

DEFAULT_RESULTS_PATH = Path(__file__).resolve().parents[2] / "bench" / "results" / "results.json"


def _load_results(path: Path) -> SprintResults:
    return SprintResults.model_validate_json(path.read_text(encoding="utf-8"))


def cmd_summary(args: argparse.Namespace) -> int:
    results = _load_results(Path(args.results))
    print(format_markdown_scorecard(results.stages))
    return 0


def cmd_gate(args: argparse.Namespace) -> int:
    results = _load_results(Path(args.results))
    baseline = next((s for s in results.stages if s.stage_id == "stage_0_baseline"), None)
    target = next((s for s in results.stages if s.stage_id == args.stage), None)
    if baseline is None:
        print("ERROR: stage_0_baseline not found in results.", file=sys.stderr)
        return 3
    if target is None:
        print(f"ERROR: stage '{args.stage}' not found in results.", file=sys.stderr)
        return 3

    verdict = evaluate_stage_gate(
        stage_id=target.stage_id,
        accuracy_pct=target.accuracy_pct,
        schema_validity_pct=target.schema_validity_pct,
        cost_reduction_hf=target.cost_reduction_vs_baseline_hf,
        baseline_accuracy_pct=baseline.accuracy_pct,
        max_allowed_drop_pp=args.max_drop_pp,
        min_schema_validity_pct=args.min_schema_pct,
        min_cost_reduction_for_final=args.min_cost_cut,
    )

    payload = {
        "stage_id": target.stage_id,
        "stage_name": target.stage_name,
        "accuracy_pct": target.accuracy_pct,
        "baseline_accuracy_pct": baseline.accuracy_pct,
        "accuracy_delta_pp": round(target.accuracy_pct - baseline.accuracy_pct, 2),
        "schema_validity_pct": target.schema_validity_pct,
        "cost_per_request_hf_usd": target.cost_per_request_hf_usd,
        "cost_reduction_vs_baseline_hf": target.cost_reduction_vs_baseline_hf,
        "wall_clock_seconds": target.wall_clock_seconds,
        "wall_clock_speedup_vs_baseline": target.wall_clock_speedup_vs_baseline,
        "gate": verdict.model_dump(mode="json"),
    }
    print(json.dumps(payload, indent=2))
    return verdict.exit_code


def cmd_serve(args: argparse.Namespace) -> int:
    import uvicorn

    from cost_sprint.server import create_app

    app = create_app(
        results_path=Path(args.results),
        traces_path=Path(args.traces),
    )
    uvicorn.run(app, host=args.host, port=args.port)
    return 0


def cmd_bench(_: argparse.Namespace) -> int:
    from bench.run_sprint import run_live_benchmark

    asyncio.run(run_live_benchmark())
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="cost-sprint",
        description="Cost & Latency Sprint CLI — live benchmarks, CI quality/cost gate, and dashboard.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_sum = sub.add_parser("summary", help="Print Markdown waterfall scorecard from results.json")
    p_sum.add_argument("--results", default=str(DEFAULT_RESULTS_PATH))
    p_sum.set_defaults(func=cmd_summary)

    p_gate = sub.add_parser("gate", help="Evaluate CI quality + cost gate on a recorded stage")
    p_gate.add_argument("--stage", required=True, help="Stage ID (e.g. stage_4_full_sprint or stage_4b_unchecked_8b)")
    p_gate.add_argument("--results", default=str(DEFAULT_RESULTS_PATH))
    p_gate.add_argument("--max-drop-pp", type=float, default=0.0)
    p_gate.add_argument("--min-schema-pct", type=float, default=98.0)
    p_gate.add_argument("--min-cost-cut", type=float, default=10.0)
    p_gate.set_defaults(func=cmd_gate)

    p_serve = sub.add_parser("serve", help="Launch the FastAPI Cost vs. Latency vs. Quality dashboard")
    p_serve.add_argument("--host", default="127.0.0.1")
    p_serve.add_argument("--port", type=int, default=8000)
    p_serve.add_argument("--results", default=str(DEFAULT_RESULTS_PATH))
    p_serve.add_argument(
        "--traces",
        default=str(DEFAULT_RESULTS_PATH.parent / "live_sprint_traces.jsonl"),
    )
    p_serve.set_defaults(func=cmd_serve)

    p_bench = sub.add_parser("bench", help="Run live 6-stage x 50-task sprint against HF Inference Router")
    p_bench.set_defaults(func=cmd_bench)

    return parser


def main(argv: list[str] | None = None) -> None:
    parser = build_parser()
    args = parser.parse_args(argv)
    code = args.func(args)
    raise SystemExit(code)


if __name__ == "__main__":
    main()
