"""Unit tests verifying dataset integrity, determinism, and schema compliance."""

from __future__ import annotations

from pathlib import Path

from bench.data.generate_dataset import build_tasks, load_dataset

DATASET_PATH = Path(__file__).resolve().parents[2] / "bench" / "data" / "tasks_50.jsonl"


def test_dataset_file_matches_deterministic_generator() -> None:
    from_disk = load_dataset(DATASET_PATH)
    generated = build_tasks()
    assert len(from_disk) == 50
    assert [t.task_id for t in from_disk] == [t.task_id for t in generated]
    assert sum(1 for t in from_disk if t.complexity == "routine") == 35
    assert sum(1 for t in from_disk if t.complexity == "complex") == 15
    assert len({t.task_id for t in from_disk}) == 50


def test_dataset_expected_decisions_satisfy_policy_code_format() -> None:
    tasks = load_dataset(DATASET_PATH)
    for t in tasks:
        assert t.expected.policy_code.startswith("POL-")
        assert t.expected.sla_minutes >= 15
        assert t.expected.monetary_impact_usd >= 0.0
