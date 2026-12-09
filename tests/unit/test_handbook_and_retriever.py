"""Unit tests for handbook structure, deterministic domain retrieval, and prefix caching."""

from __future__ import annotations

from pathlib import Path

from bench.data.generate_dataset import load_dataset
from cost_sprint.handbook import SECTIONS, get_full_handbook
from cost_sprint.retriever import (
    build_baseline_prompt,
    build_compact_cached_prompt,
    retrieve_domains,
)

DATASET_PATH = Path(__file__).resolve().parents[2] / "bench" / "data" / "tasks_50.jsonl"


def test_full_handbook_contains_all_six_sections() -> None:
    full = get_full_handbook()
    for domain in ("triage", "billing", "sla", "refunds", "compliance", "legal"):
        assert SECTIONS[domain].strip() in full
    # Full uncompacted handbook should be substantial (~2.5k-4k tokens)
    assert len(full) >= 10_000


def test_baseline_prompt_busts_prefix_cache_while_compact_shares_prefix() -> None:
    tasks = load_dataset(DATASET_PATH)
    t1, t2 = tasks[0], tasks[1]  # Both routine triage tasks

    b1 = build_baseline_prompt(t1, 1)
    b2 = build_baseline_prompt(t2, 2)
    assert b1.prefix_sha256 != b2.prefix_sha256

    c1 = build_compact_cached_prompt(t1)
    c2 = build_compact_cached_prompt(t2)
    assert c1.system_prompt == c2.system_prompt
    assert c1.prefix_sha256 == c2.prefix_sha256
    assert c1.prefix_key == "triage"
    assert len(c1.system_prompt) < len(b1.system_prompt) * 0.45


def test_word_boundary_retrieval_does_not_false_match_elevated_as_vat() -> None:
    domains = retrieve_domains(
        "Elevated 5xx error rates and single-region latency spike impacting EU users.",
        {"plan_tier": "Pro", "prior_90d_credits_usd": 0.0},
    )
    assert domains == ("triage",)


def test_metadata_flags_force_compliance_and_legal_sections() -> None:
    domains = retrieve_domains(
        "Please refund $149.00 on our Starter monthly plan.",
        {"sanctions_flag": True, "prior_90d_credits_usd": 0.0},
    )
    assert "compliance" in domains

    legal_domains = retrieve_domains(
        "Delete my data immediately.",
        {"active_litigation_hold": True, "prior_90d_credits_usd": 0.0},
    )
    assert "legal" in legal_domains
