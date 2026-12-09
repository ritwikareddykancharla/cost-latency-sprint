"""Deterministic JSON parser, exact-match evaluator, and CI quality/cost gate."""

from __future__ import annotations

import json
import math
import re
from typing import Any

from pydantic import ValidationError

from cost_sprint.schemas import (
    DecisionOutput,
    ExpectedDecision,
    GateVerdict,
    StageSummary,
    TaskTrace,
)

JSON_BLOCK_RE = re.compile(r"```(?:json)?\s*(\{.*?\})\s*```", re.DOTALL | re.IGNORECASE)


def parse_decision_output(raw_text: str) -> tuple[DecisionOutput | None, str | None]:
    """Extract and strictly validate a DecisionOutput JSON payload from raw LLM text."""
    text = raw_text.strip()
    if not text:
        return None, "empty_response"

    candidate = text
    m = JSON_BLOCK_RE.search(text)
    if m:
        candidate = m.group(1).strip()
    elif not candidate.startswith("{"):
        first = candidate.find("{")
        last = candidate.rfind("}")
        if first != -1 and last != -1 and last > first:
            candidate = candidate[first : last + 1]

    try:
        data = json.loads(candidate)
    except json.JSONDecodeError as exc:
        return None, f"json_decode_error:{exc.msg}"

    if not isinstance(data, dict):
        return None, "json_not_object"

    try:
        parsed = DecisionOutput.model_validate(data)
    except ValidationError as exc:
        first_err = exc.errors()[0]
        loc = ".".join(str(p) for p in first_err.get("loc", ()))
        return None, f"schema_error:{loc}:{first_err.get('msg', 'invalid')}"

    return parsed, None


def score_output(
    parsed: DecisionOutput | None,
    expected: ExpectedDecision,
    amount_tolerance_usd: float = 0.05,
) -> tuple[bool, dict[str, bool]]:
    """Compare parsed DecisionOutput against deterministic ExpectedDecision."""
    if parsed is None:
        fields = {
            "decision": False,
            "routing_queue": False,
            "approval_level": False,
            "sla_minutes": False,
            "policy_code": False,
            "monetary_impact_usd": False,
        }
        return False, fields

    fields = {
        "decision": parsed.decision == expected.decision,
        "routing_queue": parsed.routing_queue == expected.routing_queue,
        "approval_level": parsed.approval_level == expected.approval_level,
        "sla_minutes": parsed.sla_minutes == expected.sla_minutes,
        "policy_code": parsed.policy_code.upper() == expected.policy_code.upper(),
        "monetary_impact_usd": abs(parsed.monetary_impact_usd - expected.monetary_impact_usd)
        <= amount_tolerance_usd,
    }
    return all(fields.values()), fields


def percentile(values: list[float], p: float) -> float:
    """Linear-interpolated percentile (0 <= p <= 100)."""
    if not values:
        return 0.0
    xs = sorted(values)
    if len(xs) == 1:
        return xs[0]
    k = (len(xs) - 1) * (p / 100.0)
    f = math.floor(k)
    c = math.ceil(k)
    if f == c:
        return xs[int(k)]
    return xs[f] * (c - k) + xs[c] * (k - f)


def evaluate_stage_gate(
    stage_id: str,
    accuracy_pct: float,
    schema_validity_pct: float,
    cost_reduction_hf: float,
    baseline_accuracy_pct: float,
    max_allowed_drop_pp: float = 0.0,
    min_schema_validity_pct: float = 98.0,
    min_cost_reduction_for_final: float = 10.0,
) -> GateVerdict:
    """Enforce zero-regression eval floor and (for Stage 4) >=10x cost reduction."""
    if stage_id == "stage_0_baseline":
        return GateVerdict(
            status="BASELINE",
            exit_code=0,
            reasons=[f"Baseline established at {accuracy_pct:.1f}% exact accuracy."],
        )

    reasons: list[str] = []
    delta_pp = round(accuracy_pct - baseline_accuracy_pct, 2)

    if delta_pp < -max_allowed_drop_pp:
        reasons.append(
            f"Eval accuracy regressed by {delta_pp:+.1f} pp "
            f"({accuracy_pct:.1f}% vs baseline {baseline_accuracy_pct:.1f}%, "
            f"max allowed drop {max_allowed_drop_pp:.1f} pp)."
        )

    if schema_validity_pct < min_schema_validity_pct:
        reasons.append(
            f"JSON schema validity {schema_validity_pct:.1f}% below floor {min_schema_validity_pct:.1f}%."
        )

    if reasons:
        return GateVerdict(status="FAIL_QUALITY_REGRESSION", exit_code=1, reasons=reasons)

    if stage_id == "stage_4_full_sprint" and cost_reduction_hf < min_cost_reduction_for_final:
        return GateVerdict(
            status="FAIL_COST_TARGET",
            exit_code=2,
            reasons=[
                f"Live HF cost reduction {cost_reduction_hf:.2f}x below target >= {min_cost_reduction_for_final:.1f}x."
            ],
        )

    return GateVerdict(
        status="PASS",
        exit_code=0,
        reasons=[
            f"Accuracy {accuracy_pct:.1f}% ({delta_pp:+.1f} pp vs baseline), "
            f"schema validity {schema_validity_pct:.1f}%, "
            f"live cost reduction {cost_reduction_hf:.2f}x."
        ],
    )


def summarize_stage(
    stage_id: str,
    stage_name: str,
    description: str,
    concurrency: int,
    wall_clock_seconds: float,
    traces: list[TaskTrace],
    baseline: StageSummary | None = None,
) -> StageSummary:
    """Aggregate task traces into a StageSummary with baseline comparisons and gate verdict."""
    n = len(traces)
    if n == 0:
        raise ValueError(f"Cannot summarize empty trace list for {stage_id}")

    models_used: dict[str, int] = {}
    for t in traces:
        models_used[t.final_model] = models_used.get(t.final_model, 0) + 1

    total_hf = sum(t.live_hf_cost_usd for t in traces)
    total_ent = sum(t.enterprise_cost_usd for t in traces)
    cpr_hf = total_hf / n
    cpr_ent = total_ent / n

    total_prompt = sum(t.prompt_tokens for t in traces)
    total_cached = sum(t.cached_tokens for t in traces)
    total_completion = sum(t.completion_tokens for t in traces)

    latencies = [t.latency_ms for t in traces]
    schema_valid_count = sum(1 for t in traces if t.schema_valid)
    exact_match_count = sum(1 for t in traces if t.exact_match)

    routine_traces = [t for t in traces if t.ground_truth_complexity == "routine"]
    complex_traces = [t for t in traces if t.ground_truth_complexity == "complex"]
    routine_acc = (
        100.0 * sum(1 for t in routine_traces if t.exact_match) / len(routine_traces)
        if routine_traces
        else 0.0
    )
    complex_acc = (
        100.0 * sum(1 for t in complex_traces if t.exact_match) / len(complex_traces)
        if complex_traces
        else 0.0
    )

    acc_pct = round(100.0 * exact_match_count / n, 2)
    schema_pct = round(100.0 * schema_valid_count / n, 2)
    cache_pct = round(100.0 * total_cached / total_prompt, 2) if total_prompt > 0 else 0.0
    fast_pct = round(100.0 * sum(1 for t in traces if t.routed_tier == "fast_8b") / n, 2)
    escalations = sum(1 for t in traces if t.escalated)

    if baseline is None:
        cost_red_hf = 1.0
        cost_red_ent = 1.0
        speedup = 1.0
        acc_delta = 0.0
        base_acc = acc_pct
    else:
        cost_red_hf = round(baseline.cost_per_request_hf_usd / cpr_hf, 2) if cpr_hf > 0 else 0.0
        cost_red_ent = (
            round(baseline.cost_per_request_enterprise_usd / cpr_ent, 2) if cpr_ent > 0 else 0.0
        )
        speedup = (
            round(baseline.wall_clock_seconds / wall_clock_seconds, 2)
            if wall_clock_seconds > 0
            else 0.0
        )
        acc_delta = round(acc_pct - baseline.accuracy_pct, 2)
        base_acc = baseline.accuracy_pct

    gate = evaluate_stage_gate(
        stage_id=stage_id,
        accuracy_pct=acc_pct,
        schema_validity_pct=schema_pct,
        cost_reduction_hf=cost_red_hf,
        baseline_accuracy_pct=base_acc,
    )

    return StageSummary(
        stage_id=stage_id,
        stage_name=stage_name,
        description=description,
        task_count=n,
        concurrency=concurrency,
        models_used=models_used,
        total_live_hf_cost_usd=round(total_hf, 6),
        cost_per_request_hf_usd=round(cpr_hf, 7),
        cost_reduction_vs_baseline_hf=cost_red_hf,
        total_enterprise_cost_usd=round(total_ent, 6),
        cost_per_request_enterprise_usd=round(cpr_ent, 7),
        cost_reduction_vs_baseline_enterprise=cost_red_ent,
        wall_clock_seconds=round(wall_clock_seconds, 3),
        throughput_rps=round(n / wall_clock_seconds, 3) if wall_clock_seconds > 0 else 0.0,
        wall_clock_speedup_vs_baseline=speedup,
        latency_avg_ms=round(sum(latencies) / n, 1),
        latency_p50_ms=round(percentile(latencies, 50), 1),
        latency_p95_ms=round(percentile(latencies, 95), 1),
        total_prompt_tokens=total_prompt,
        total_cached_tokens=total_cached,
        cache_hit_token_pct=cache_pct,
        total_completion_tokens=total_completion,
        avg_prompt_tokens=round(total_prompt / n, 1),
        schema_validity_pct=schema_pct,
        accuracy_pct=acc_pct,
        routine_accuracy_pct=round(routine_acc, 2),
        complex_accuracy_pct=round(complex_acc, 2),
        accuracy_delta_pp=acc_delta,
        fast_tier_pct=fast_pct,
        escalation_count=escalations,
        gate=gate,
    )


def format_markdown_scorecard(stages: list[StageSummary]) -> str:
    """Render a compact Markdown waterfall table for CLI output and CI logs."""
    lines = [
        "| Stage | Live HF $/req | HF Cost Cut | Ent. $/req | Wall Clock | Speedup | p50 / p95 ms | Avg Prompt Tok | Cached Tok % | Accuracy (Routine / Complex) | Schema % | Gate |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |",
    ]
    for s in stages:
        lines.append(
            f"| `{s.stage_id}` | `${s.cost_per_request_hf_usd:.6f}` | **{s.cost_reduction_vs_baseline_hf:.2f}x** "
            f"| `${s.cost_per_request_enterprise_usd:.5f}` | {s.wall_clock_seconds:.2f}s | {s.wall_clock_speedup_vs_baseline:.2f}x "
            f"| {s.latency_p50_ms:.0f} / {s.latency_p95_ms:.0f} | {s.avg_prompt_tokens:.0f} | {s.cache_hit_token_pct:.1f}% "
            f"| {s.accuracy_pct:.1f}% ({s.routine_accuracy_pct:.0f}% / {s.complex_accuracy_pct:.0f}%) "
            f"| {s.schema_validity_pct:.1f}% | `{s.gate.status}` |"
        )
    return "\n".join(lines)


def serialize_trace_line(trace: TaskTrace) -> str:
    return json.dumps(trace.model_dump(mode="json"), separators=(",", ":"))


def load_traces_jsonl(path: str) -> list[TaskTrace]:
    traces: list[TaskTrace] = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                traces.append(TaskTrace.model_validate_json(line))
    return traces


def check_stage_in_results(results: dict[str, Any], stage_id: str) -> GateVerdict:
    for s in results.get("stages", []):
        if s["stage_id"] == stage_id:
            return GateVerdict.model_validate(s["gate"])
    raise KeyError(f"Stage '{stage_id}' not found in results")
