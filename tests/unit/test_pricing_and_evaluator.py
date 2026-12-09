"""Unit tests for pricing math, strict JSON parsing, and CI quality/cost gate."""

from __future__ import annotations

from cost_sprint.evaluator import (
    evaluate_stage_gate,
    parse_decision_output,
    percentile,
    score_output,
)
from cost_sprint.pricing import (
    FAST_8B_MODEL,
    FLAGSHIP_70B_MODEL,
    compute_enterprise_cost,
    resolve_hf_cost,
)
from cost_sprint.schemas import ExpectedDecision


def test_resolve_hf_cost_prefers_exact_upstream_cost() -> None:
    usage = {
        "prompt_tokens": 1000,
        "completion_tokens": 50,
        "cost": 0.00012345,
    }
    assert resolve_hf_cost(FAST_8B_MODEL, usage, 1000, 0, 50) == 0.00012345


def test_enterprise_cost_applies_90_pct_cache_discount() -> None:
    cold = compute_enterprise_cost(FLAGSHIP_70B_MODEL, prompt_tokens=2000, cached_tokens=0, completion_tokens=100)
    warm = compute_enterprise_cost(FLAGSHIP_70B_MODEL, prompt_tokens=2000, cached_tokens=1500, completion_tokens=100)
    assert warm < cold
    # Saving 1500 tokens * ($3.00 - $0.30) / 1M = $0.00405
    assert abs((cold - warm) - 0.00405) < 1e-6


def test_parse_decision_output_handles_fenced_json_and_rejects_bad_schema() -> None:
    fenced = """```json
    {
      "decision": "APPROVE_REFUND",
      "routing_queue": "L2_BILLING",
      "approval_level": "AUTO",
      "sla_minutes": 240,
      "policy_code": "POL-REF-01",
      "monetary_impact_usd": 99.0,
      "confidence": 0.96,
      "rationale": "Within 14 days and under 25% quota."
    }
    ```"""
    parsed, err = parse_decision_output(fenced)
    assert err is None and parsed is not None
    exact, fields = score_output(
        parsed,
        ExpectedDecision(
            decision="APPROVE_REFUND",
            routing_queue="L2_BILLING",
            approval_level="AUTO",
            sla_minutes=240,
            policy_code="POL-REF-01",
            monetary_impact_usd=99.0,
        ),
    )
    assert exact and all(fields.values())

    bad_parsed, bad_err = parse_decision_output('{"decision": "INVALID_ENUM"}')
    assert bad_parsed is None
    assert bad_err is not None and bad_err.startswith("schema_error:")


def test_ci_gate_verdicts_and_percentile() -> None:
    assert percentile([10.0, 20.0, 30.0, 40.0, 50.0], 50) == 30.0
    assert percentile([10.0, 20.0, 30.0, 40.0, 50.0], 95) == 48.0

    v_pass = evaluate_stage_gate("stage_4_full_sprint", 98.0, 100.0, 14.5, baseline_accuracy_pct=96.0)
    assert v_pass.status == "PASS" and v_pass.exit_code == 0

    v_reg = evaluate_stage_gate("stage_4b_unchecked_8b", 82.0, 100.0, 35.0, baseline_accuracy_pct=96.0)
    assert v_reg.status == "FAIL_QUALITY_REGRESSION" and v_reg.exit_code == 1

    v_cost = evaluate_stage_gate("stage_4_full_sprint", 98.0, 100.0, 6.2, baseline_accuracy_pct=96.0)
    assert v_cost.status == "FAIL_COST_TARGET" and v_cost.exit_code == 2
