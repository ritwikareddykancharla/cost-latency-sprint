"""Unit tests for complexity router precision and runtime escalation invariants."""

from __future__ import annotations

from pathlib import Path

from bench.data.generate_dataset import load_dataset
from cost_sprint.router import check_runtime_invariants, classify_complexity
from cost_sprint.schemas import DecisionOutput

DATASET_PATH = Path(__file__).resolve().parents[2] / "bench" / "data" / "tasks_50.jsonl"


def test_router_separates_all_35_routine_and_15_complex_tasks() -> None:
    tasks = load_dataset(DATASET_PATH)
    routine_routed_fast = 0
    complex_routed_flagship = 0
    for task in tasks:
        decision = classify_complexity(task)
        assert decision.predicted_complexity == task.complexity, (
            f"Misclassified {task.task_id}: expected {task.complexity}, "
            f"got {decision.predicted_complexity} ({decision.signals})"
        )
        if task.complexity == "routine":
            assert not decision.route_to_flagship
            routine_routed_fast += 1
        else:
            assert decision.route_to_flagship
            complex_routed_flagship += 1

    assert routine_routed_fast == 35
    assert complex_routed_flagship == 15


def test_runtime_invariants_catch_dual_control_and_monetary_bugs() -> None:
    tasks = load_dataset(DATASET_PATH)
    t_cum = next(t for t in tasks if t.task_id == "T-039")  # prior_90d = 4100

    bad_dual_control = DecisionOutput(
        decision="APPROVE_REFUND",
        routing_queue="L2_BILLING",
        approval_level="SUPPORT_MANAGER",
        sla_minutes=120,
        policy_code="POL-BIL-02",
        monetary_impact_usd=1400.0,
        confidence=0.92,
        rationale="Approved duplicate charge under $2500.",
    )
    reason = check_runtime_invariants(bad_dual_control, t_cum)
    assert reason is not None
    assert "dual_control_cumulative_breach" in reason

    bad_non_monetary = DecisionOutput(
        decision="DENY_REFUND",
        routing_queue="L1_SUPPORT",
        approval_level="AUTO",
        sla_minutes=480,
        policy_code="POL-REF-02",
        monetary_impact_usd=199.0,
        confidence=0.95,
        rationale="Denied refund past window.",
    )
    reason2 = check_runtime_invariants(bad_non_monetary, tasks[0])
    assert reason2 is not None
    assert "non_monetary_decision_with_amount" in reason2

    low_conf = DecisionOutput(
        decision="ASSIGN_QUEUE",
        routing_queue="L1_SUPPORT",
        approval_level="AUTO",
        sla_minutes=480,
        policy_code="POL-TRG-01",
        monetary_impact_usd=0.0,
        confidence=0.52,
        rationale="Uncertain triage.",
    )
    reason3 = check_runtime_invariants(low_conf, tasks[0])
    assert reason3 is not None
    assert "low_confidence" in reason3
