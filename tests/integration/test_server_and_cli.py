"""Integration tests for FastAPI dashboard endpoints and CLI gate replay."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from fastapi.testclient import TestClient

from cost_sprint.evaluator import serialize_trace_line
from cost_sprint.pricing import pricing_assumptions_dict
from cost_sprint.schemas import (
    GateVerdict,
    SprintResults,
    StageSummary,
    TaskTrace,
)
from cost_sprint.server import create_app


def _write_fixture_artifacts(tmp_path: Path) -> tuple[Path, Path]:
    s0 = StageSummary(
        stage_id="stage_0_baseline",
        stage_name="Stage 0 — Baseline",
        description="Baseline",
        task_count=50,
        concurrency=1,
        models_used={"meta-llama/Llama-3.3-70B-Instruct": 50},
        total_live_hf_cost_usd=0.125,
        cost_per_request_hf_usd=0.0025,
        cost_reduction_vs_baseline_hf=1.0,
        total_enterprise_cost_usd=0.55,
        cost_per_request_enterprise_usd=0.011,
        cost_reduction_vs_baseline_enterprise=1.0,
        wall_clock_seconds=70.0,
        throughput_rps=0.714,
        wall_clock_speedup_vs_baseline=1.0,
        latency_avg_ms=1400.0,
        latency_p50_ms=1350.0,
        latency_p95_ms=1900.0,
        total_prompt_tokens=165000,
        total_cached_tokens=0,
        cache_hit_token_pct=0.0,
        total_completion_tokens=4500,
        avg_prompt_tokens=3300.0,
        schema_validity_pct=100.0,
        accuracy_pct=96.0,
        routine_accuracy_pct=100.0,
        complex_accuracy_pct=86.67,
        accuracy_delta_pp=0.0,
        fast_tier_pct=0.0,
        escalation_count=0,
        gate=GateVerdict(status="BASELINE", exit_code=0, reasons=["Baseline"]),
    )
    s4 = s0.model_copy(
        update={
            "stage_id": "stage_4_full_sprint",
            "stage_name": "Stage 4 — Full Sprint",
            "concurrency": 10,
            "total_live_hf_cost_usd": 0.009,
            "cost_per_request_hf_usd": 0.00018,
            "cost_reduction_vs_baseline_hf": 13.89,
            "total_enterprise_cost_usd": 0.04,
            "cost_per_request_enterprise_usd": 0.0008,
            "cost_reduction_vs_baseline_enterprise": 13.75,
            "wall_clock_seconds": 7.0,
            "throughput_rps": 7.14,
            "wall_clock_speedup_vs_baseline": 10.0,
            "accuracy_pct": 98.0,
            "accuracy_delta_pp": 2.0,
            "fast_tier_pct": 70.0,
            "gate": GateVerdict(status="PASS", exit_code=0, reasons=["PASS"]),
        }
    )
    s4b = s4.model_copy(
        update={
            "stage_id": "stage_4b_unchecked_8b",
            "stage_name": "Stage 4b — Unchecked 8B",
            "accuracy_pct": 80.0,
            "complex_accuracy_pct": 33.33,
            "accuracy_delta_pp": -16.0,
            "fast_tier_pct": 100.0,
            "gate": GateVerdict(
                status="FAIL_QUALITY_REGRESSION",
                exit_code=1,
                reasons=["Accuracy dropped -16.0 pp"],
            ),
        }
    )

    results = SprintResults(
        generated_at="2026-12-09T00:00:00Z",
        endpoint="https://router.huggingface.co/v1/chat/completions",
        dataset_path="bench/data/tasks_50.jsonl",
        dataset_size=50,
        routine_count=35,
        complex_count=15,
        pricing_assumptions=pricing_assumptions_dict(),
        stages=[s0, s4, s4b],
    )
    results_path = tmp_path / "results.json"
    results_path.write_text(json.dumps(results.model_dump(mode="json")), encoding="utf-8")

    trace = TaskTrace(
        stage_id="stage_4_full_sprint",
        task_id="T-001",
        category="tier1_triage",
        domain="triage",
        ground_truth_complexity="routine",
        predicted_complexity="routine",
        router_signals=[],
        routed_tier="fast_8b",
        final_model="meta-llama/Llama-3.1-8B-Instruct",
        escalated=False,
        prompt_tokens=850,
        cached_tokens=512,
        completion_tokens=90,
        total_tokens=940,
        live_hf_cost_usd=0.000038,
        enterprise_cost_usd=0.00021,
        latency_ms=420.0,
        schema_valid=True,
        exact_match=True,
        field_matches={"decision": True},
        parsed_output={"policy_code": "POL-TRG-01", "monetary_impact_usd": 0.0},
        expected_output={"policy_code": "POL-TRG-01", "monetary_impact_usd": 0.0},
    )
    traces_path = tmp_path / "traces.jsonl"
    traces_path.write_text(serialize_trace_line(trace) + "\n", encoding="utf-8")
    return results_path, traces_path


def test_fastapi_dashboard_and_api_endpoints(tmp_path: Path) -> None:
    results_path, traces_path = _write_fixture_artifacts(tmp_path)
    app = create_app(results_path=results_path, traces_path=traces_path)
    client = TestClient(app)

    assert client.get("/health").json()["status"] == "ok"
    assert client.get("/").status_code == 200
    assert client.get("/architecture.svg").status_code == 200
    assert client.get("/architecture.excalidraw").status_code == 200

    static_res = client.get("/data/results.json")
    assert static_res.status_code == 200
    assert len(static_res.json()["stages"]) == 3

    static_traces = client.get("/data/traces.json")
    assert static_traces.status_code == 200
    assert len(static_traces.json()["traces"]) == 1

    res = client.get("/api/results")
    assert res.status_code == 200
    assert len(res.json()["stages"]) == 3

    stage_res = client.get("/api/stages/stage_4_full_sprint")
    assert stage_res.status_code == 200
    assert stage_res.json()["cost_reduction_vs_baseline_hf"] == 13.89

    traces_res = client.get("/api/traces?stage_id=stage_4_full_sprint")
    assert traces_res.status_code == 200
    assert traces_res.json()["total"] == 1

    sim_pass = client.post(
        "/api/simulate",
        json={"stage_id": "stage_4_full_sprint", "monthly_requests": 1_000_000},
    )
    assert sim_pass.status_code == 200
    assert sim_pass.json()["verdict"]["status"] == "PASS"
    assert sim_pass.json()["monthly_hf_savings_usd"] > 2000.0

    sim_fail = client.post(
        "/api/simulate",
        json={"stage_id": "stage_4b_unchecked_8b", "monthly_requests": 1_000_000},
    )
    assert sim_fail.status_code == 200
    assert sim_fail.json()["verdict"]["status"] == "FAIL_QUALITY_REGRESSION"


def test_cli_gate_exit_codes(tmp_path: Path) -> None:
    results_path, _ = _write_fixture_artifacts(tmp_path)

    p_pass = subprocess.run(
        [sys.executable, "-m", "cost_sprint.cli", "gate", "--stage", "stage_4_full_sprint", "--results", str(results_path)],
        capture_output=True,
        text=True,
    )
    assert p_pass.returncode == 0
    assert '"PASS"' in p_pass.stdout

    p_fail = subprocess.run(
        [sys.executable, "-m", "cost_sprint.cli", "gate", "--stage", "stage_4b_unchecked_8b", "--results", str(results_path)],
        capture_output=True,
        text=True,
    )
    assert p_fail.returncode == 1
    assert '"FAIL_QUALITY_REGRESSION"' in p_fail.stdout
