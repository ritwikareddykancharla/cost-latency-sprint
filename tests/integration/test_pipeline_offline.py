"""Offline integration tests exercising the full 6-stage sprint pipeline and escalation."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

from bench.data.generate_dataset import load_dataset
from cost_sprint.client import CompletionResult
from cost_sprint.pipeline import SPRINT_STAGES, run_full_sprint
from cost_sprint.pricing import (
    FAST_8B_MODEL,
    HF_FALLBACK_RATES,
    compute_enterprise_cost,
    compute_rate_card_cost,
)
from cost_sprint.schemas import TriageTask

DATASET_PATH = Path(__file__).resolve().parents[2] / "bench" / "data" / "tasks_50.jsonl"


class DeterministicFakeLLMClient:
    """Offline async client simulating prefix caching, 8B complex degradation, and schema failure."""

    def __init__(self, tasks: list[TriageTask], inject_schema_glitch_id: str | None = None) -> None:
        self._by_id = {t.task_id: t for t in tasks}
        self._seen_prefixes: set[tuple[str, str]] = set()
        self._glitch_id = inject_schema_glitch_id
        self._glitched_once = False

    async def complete(
        self,
        *,
        model: str,
        system_prompt: str,
        user_prompt: str,
        max_tokens: int = 256,
        temperature: float = 0.0,
    ) -> CompletionResult:
        # Locate exact task ID from TICKET_REF or REQUEST_ID marker
        import re

        m = re.search(r"(?:TICKET_REF=|REQUEST_ID=req-)(T-\d{3})", user_prompt + "\n" + system_prompt)
        assert m is not None
        task = self._by_id[m.group(1)]

        # Simulate realistic network latency difference (tiny so tests stay fast)
        await asyncio.sleep(0.002)

        prompt_tokens = max(120, len(system_prompt) // 4 + len(user_prompt) // 4)
        key = (model, system_prompt[:400])
        cached_tokens = int((len(system_prompt) // 4) * 0.65) if key in self._seen_prefixes else 0
        self._seen_prefixes.add(key)

        # Inject a 1-time malformed JSON glitch on fast 8B to verify automatic escalation works.
        if (
            model == FAST_8B_MODEL
            and self._glitch_id == task.task_id
            and not self._glitched_once
        ):
            self._glitched_once = True
            content = "{broken json output"
        elif model == FAST_8B_MODEL and task.complexity == "complex":
            # Simulate realistic 8B failure on complex multi-clause overrides
            content = json.dumps(
                {
                    "decision": "DENY_SLA_CREDIT",
                    "routing_queue": "L1_SUPPORT",
                    "approval_level": "AUTO",
                    "sla_minutes": 480,
                    "policy_code": "POL-SLA-03",
                    "monetary_impact_usd": 0.0,
                    "confidence": 0.88,
                    "rationale": "Standard exclusion applied.",
                }
            )
        else:
            exp = task.expected
            content = json.dumps(
                {
                    "decision": exp.decision,
                    "routing_queue": exp.routing_queue,
                    "approval_level": exp.approval_level,
                    "sla_minutes": exp.sla_minutes,
                    "policy_code": exp.policy_code,
                    "monetary_impact_usd": exp.monetary_impact_usd,
                    "confidence": 0.96,
                    "rationale": f"Applied {exp.policy_code} per handbook.",
                }
            )

        completion_tokens = max(40, len(content) // 4)
        rate = HF_FALLBACK_RATES[model]
        hf_cost = compute_rate_card_cost(rate, prompt_tokens, cached_tokens, completion_tokens)
        ent_cost = compute_enterprise_cost(model, prompt_tokens, cached_tokens, completion_tokens)
        return CompletionResult(
            model=model,
            content=content,
            prompt_tokens=prompt_tokens,
            cached_tokens=cached_tokens,
            completion_tokens=completion_tokens,
            total_tokens=prompt_tokens + completion_tokens,
            live_hf_cost_usd=hf_cost,
            enterprise_cost_usd=ent_cost,
            latency_ms=15.0 if model == FAST_8B_MODEL else 45.0,
            error=None,
        )


async def test_full_six_stage_pipeline_offline_achieves_10x_and_rejects_4b() -> None:
    tasks = load_dataset(DATASET_PATH)
    client = DeterministicFakeLLMClient(tasks, inject_schema_glitch_id="T-001")
    summaries, traces = await run_full_sprint(client, tasks, stages=SPRINT_STAGES)

    assert len(summaries) == 6
    assert len(traces) == 300

    by_id = {s.stage_id: s for s in summaries}
    s0 = by_id["stage_0_baseline"]
    s1 = by_id["stage_1_prefix_cache_compact"]
    s2 = by_id["stage_2_async_batching"]
    s3 = by_id["stage_3_complexity_routing"]
    s4 = by_id["stage_4_full_sprint"]
    s4b = by_id["stage_4b_unchecked_8b"]

    assert s0.gate.status == "BASELINE"
    assert s1.avg_prompt_tokens < s0.avg_prompt_tokens * 0.40
    assert s1.cache_hit_token_pct > 30.0
    assert s2.wall_clock_speedup_vs_baseline > 2.0
    assert s3.escalation_count == 1  # Triggered by injected T-001 glitch and recovered!
    assert s3.accuracy_pct == 100.0
    assert s4.cost_reduction_vs_baseline_hf >= 10.0
    assert s4.accuracy_pct == 100.0
    assert s4.gate.status == "PASS" and s4.gate.exit_code == 0

    # Stage 4b blindly routes complex tasks to 8B without escalation -> MUST FAIL CI gate
    assert s4b.complex_accuracy_pct == 0.0
    assert s4b.accuracy_pct == 70.0
    assert s4b.gate.status == "FAIL_QUALITY_REGRESSION"
    assert s4b.gate.exit_code == 1
