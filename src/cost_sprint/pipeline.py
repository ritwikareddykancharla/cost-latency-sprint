"""Six-stage Cost & Latency Sprint execution engine.

Stages:
  Stage 0  (stage_0_baseline):             Sequential, full uncached ~3.2k-token handbook, 100% Llama-3.3-70B.
  Stage 1  (stage_1_prefix_cache_compact): Sequential, canonical prefix + compact domain retrieval, 100% Llama-3.3-70B.
  Stage 2  (stage_2_async_batching):       Async micro-batching (c=10, prefix-grouped), compact prefix, 100% Llama-3.3-70B.
  Stage 3  (stage_3_complexity_routing):   Sequential, compact prefix, complexity routing (8B routine / 70B complex) + 1x escalation.
  Stage 4  (stage_4_full_sprint):          Combined: prefix caching + compact retrieval + async batching (c=10) + complexity routing (8B routine / 72B complex) + 1x escalation.
  Stage 4b (stage_4b_unchecked_8b):        Deliberate over-optimization control: blind 100% 8B with escalation disabled -> FAILS CI quality gate.
"""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass
from typing import Literal

from cost_sprint.client import LLMClient
from cost_sprint.evaluator import parse_decision_output, score_output, summarize_stage
from cost_sprint.pricing import FAST_8B_MODEL, FLAGSHIP_70B_MODEL, FLAGSHIP_72B_MODEL
from cost_sprint.retriever import (
    BuiltPrompt,
    build_baseline_prompt,
    build_compact_cached_prompt,
)
from cost_sprint.router import check_runtime_invariants, classify_complexity
from cost_sprint.schemas import AttemptRecord, StageSummary, TaskTrace, TriageTask


@dataclass(frozen=True)
class StageConfig:
    """Declarative configuration for one optimization stage."""

    stage_id: str
    stage_name: str
    description: str
    use_compact_cached_prompt: bool
    group_by_prefix: bool
    concurrency: int
    routing_mode: Literal["all_flagship", "complexity_router", "all_fast_unchecked"]
    fast_model: str = FAST_8B_MODEL
    flagship_model: str = FLAGSHIP_70B_MODEL
    enable_escalation: bool = True
    max_tokens: int = 240


SPRINT_STAGES: tuple[StageConfig, ...] = (
    StageConfig(
        stage_id="stage_0_baseline",
        stage_name="Stage 0 — Slow Expensive Baseline",
        description="Sequential (c=1), full uncached ~3.2k-token handbook with dynamic header on Llama-3.3-70B-Instruct.",
        use_compact_cached_prompt=False,
        group_by_prefix=False,
        concurrency=1,
        routing_mode="all_flagship",
        flagship_model=FLAGSHIP_70B_MODEL,
        enable_escalation=False,
        max_tokens=300,
    ),
    StageConfig(
        stage_id="stage_1_prefix_cache_compact",
        stage_name="Stage 1 — Prefix Caching + Compact Retrieval",
        description="Sequential (c=1), static canonical prefix + deterministic policy section retrieval on Llama-3.3-70B-Instruct.",
        use_compact_cached_prompt=True,
        group_by_prefix=True,
        concurrency=1,
        routing_mode="all_flagship",
        flagship_model=FLAGSHIP_70B_MODEL,
        enable_escalation=False,
        max_tokens=220,
    ),
    StageConfig(
        stage_id="stage_2_async_batching",
        stage_name="Stage 2 — Async Concurrent Batching",
        description="Domain-grouped async micro-batching (c=10) + Stage 1 prefix caching & compact retrieval on Llama-3.3-70B-Instruct.",
        use_compact_cached_prompt=True,
        group_by_prefix=True,
        concurrency=10,
        routing_mode="all_flagship",
        flagship_model=FLAGSHIP_70B_MODEL,
        enable_escalation=False,
        max_tokens=220,
    ),
    StageConfig(
        stage_id="stage_3_complexity_routing",
        stage_name="Stage 3 — Complexity Routing + Escalation",
        description="Sequential (c=1), compact prefix + deterministic complexity router (Llama-3.1-8B routine / Llama-3.3-70B complex) + 1x schema/invariant escalation.",
        use_compact_cached_prompt=True,
        group_by_prefix=True,
        concurrency=1,
        routing_mode="complexity_router",
        fast_model=FAST_8B_MODEL,
        flagship_model=FLAGSHIP_70B_MODEL,
        enable_escalation=True,
        max_tokens=220,
    ),
    StageConfig(
        stage_id="stage_4_full_sprint",
        stage_name="Stage 4 — Full Combined Sprint",
        description="Prefix caching + compact policy retrieval + async micro-batching (c=10) + complexity routing (Llama-3.1-8B routine / Qwen2.5-72B complex) + 1x schema/invariant escalation.",
        use_compact_cached_prompt=True,
        group_by_prefix=True,
        concurrency=10,
        routing_mode="complexity_router",
        fast_model=FAST_8B_MODEL,
        flagship_model=FLAGSHIP_72B_MODEL,
        enable_escalation=True,
        max_tokens=220,
    ),
    StageConfig(
        stage_id="stage_4b_unchecked_8b",
        stage_name="Stage 4b — Unchecked 8B-Only (Rejected Control)",
        description="Deliberate over-optimization: routes 100% of tasks to Llama-3.1-8B-Instruct with escalation disabled; proves CI rejects accuracy regression.",
        use_compact_cached_prompt=True,
        group_by_prefix=True,
        concurrency=10,
        routing_mode="all_fast_unchecked",
        fast_model=FAST_8B_MODEL,
        flagship_model=FLAGSHIP_72B_MODEL,
        enable_escalation=False,
        max_tokens=220,
    ),
)


def _tier_for_model(model: str) -> Literal["fast_8b", "flagship_70b", "flagship_72b"]:
    if "8B" in model or "8b" in model:
        return "fast_8b"
    if "72B" in model or "72b" in model:
        return "flagship_72b"
    return "flagship_70b"


async def execute_task(
    client: LLMClient,
    stage: StageConfig,
    task: TriageTask,
    prompt: BuiltPrompt,
) -> TaskTrace:
    """Execute one task under the given stage configuration, handling optional 1x escalation."""
    routing = classify_complexity(task)

    if stage.routing_mode == "all_flagship":
        initial_model = stage.flagship_model
    elif stage.routing_mode == "all_fast_unchecked":
        initial_model = stage.fast_model
    else:
        initial_model = stage.flagship_model if routing.route_to_flagship else stage.fast_model

    initial_tier = _tier_for_model(initial_model)
    attempts: list[AttemptRecord] = []
    escalated = False
    escalation_reason: str | None = None

    t_start = time.perf_counter()
    res1 = await client.complete(
        model=initial_model,
        system_prompt=prompt.system_prompt,
        user_prompt=prompt.user_prompt,
        max_tokens=stage.max_tokens,
        temperature=0.0,
    )
    parsed, parse_err = parse_decision_output(res1.content) if res1.error is None else (None, res1.error)

    invariant_err: str | None = None
    if parsed is not None and initial_tier == "fast_8b" and stage.enable_escalation:
        invariant_err = check_runtime_invariants(parsed, task)

    attempts.append(
        AttemptRecord(
            attempt_number=1,
            model=initial_model,
            tier=initial_tier,
            prompt_tokens=res1.prompt_tokens,
            cached_tokens=res1.cached_tokens,
            completion_tokens=res1.completion_tokens,
            total_tokens=res1.total_tokens,
            live_hf_cost_usd=res1.live_hf_cost_usd,
            enterprise_cost_usd=res1.enterprise_cost_usd,
            latency_ms=res1.latency_ms,
            schema_valid=parsed is not None,
            error=parse_err or invariant_err,
            raw_content=res1.content[:800],
        )
    )

    final_model = initial_model
    final_error = parse_err

    # Automatic 1x escalation when fast_8b fails schema validation, transport, or business invariants.
    if (
        initial_tier == "fast_8b"
        and stage.enable_escalation
        and (parsed is None or invariant_err is not None)
    ):
        escalated = True
        escalation_reason = parse_err or invariant_err
        final_model = stage.flagship_model
        res2 = await client.complete(
            model=final_model,
            system_prompt=prompt.system_prompt,
            user_prompt=prompt.user_prompt,
            max_tokens=stage.max_tokens,
            temperature=0.0,
        )
        parsed2, parse_err2 = (
            parse_decision_output(res2.content) if res2.error is None else (None, res2.error)
        )
        attempts.append(
            AttemptRecord(
                attempt_number=2,
                model=final_model,
                tier=_tier_for_model(final_model),
                prompt_tokens=res2.prompt_tokens,
                cached_tokens=res2.cached_tokens,
                completion_tokens=res2.completion_tokens,
                total_tokens=res2.total_tokens,
                live_hf_cost_usd=res2.live_hf_cost_usd,
                enterprise_cost_usd=res2.enterprise_cost_usd,
                latency_ms=res2.latency_ms,
                schema_valid=parsed2 is not None,
                error=parse_err2,
                raw_content=res2.content[:800],
            )
        )
        parsed = parsed2
        final_error = parse_err2

    total_latency_ms = round((time.perf_counter() - t_start) * 1000.0, 2)
    exact_match, field_matches = score_output(parsed, task.expected)

    return TaskTrace(
        stage_id=stage.stage_id,
        task_id=task.task_id,
        category=task.category,
        domain=task.domain,
        ground_truth_complexity=task.complexity,
        predicted_complexity=routing.predicted_complexity,
        router_signals=list(routing.signals),
        routed_tier=initial_tier,
        final_model=final_model,
        escalated=escalated,
        escalation_reason=escalation_reason,
        attempts=len(attempts),
        attempt_records=attempts,
        prompt_tokens=sum(a.prompt_tokens for a in attempts),
        cached_tokens=sum(a.cached_tokens for a in attempts),
        completion_tokens=sum(a.completion_tokens for a in attempts),
        total_tokens=sum(a.total_tokens for a in attempts),
        live_hf_cost_usd=round(sum(a.live_hf_cost_usd for a in attempts), 8),
        enterprise_cost_usd=round(sum(a.enterprise_cost_usd for a in attempts), 8),
        latency_ms=total_latency_ms,
        schema_valid=parsed is not None,
        exact_match=exact_match,
        field_matches=field_matches,
        error=final_error,
        parsed_output=parsed.model_dump(mode="json") if parsed is not None else None,
        expected_output=task.expected.model_dump(mode="json"),
    )


async def run_stage(
    client: LLMClient,
    stage: StageConfig,
    tasks: list[TriageTask],
    baseline: StageSummary | None = None,
) -> tuple[StageSummary, list[TaskTrace]]:
    """Run all tasks for one stage with optional prefix-grouped async micro-batching."""
    prepared: list[tuple[int, TriageTask, BuiltPrompt]] = []
    for idx, task in enumerate(tasks):
        prompt = (
            build_compact_cached_prompt(task)
            if stage.use_compact_cached_prompt
            else build_baseline_prompt(task, request_seq=idx + 1)
        )
        prepared.append((idx, task, prompt))

    if stage.group_by_prefix:
        # Sort by prefix_key so identical system prefixes hit warm KV caches back-to-back.
        prepared.sort(key=lambda item: (item[2].prefix_key, item[1].task_id))

    t0 = time.perf_counter()
    if stage.concurrency <= 1:
        ordered_traces: list[tuple[int, TaskTrace]] = []
        for idx, task, prompt in prepared:
            trace = await execute_task(client, stage, task, prompt)
            ordered_traces.append((idx, trace))
    else:
        sem = asyncio.Semaphore(stage.concurrency)

        async def _worker(idx: int, task: TriageTask, prompt: BuiltPrompt) -> tuple[int, TaskTrace]:
            async with sem:
                trace = await execute_task(client, stage, task, prompt)
                return idx, trace

        # Warm the first item per prefix group briefly when batching, then dispatch all tasks under semaphore.
        coros = [_worker(idx, task, prompt) for idx, task, prompt in prepared]
        ordered_traces = list(await asyncio.gather(*coros))

    wall_clock = time.perf_counter() - t0
    ordered_traces.sort(key=lambda pair: pair[0])
    traces = [pair[1] for pair in ordered_traces]

    summary = summarize_stage(
        stage_id=stage.stage_id,
        stage_name=stage.stage_name,
        description=stage.description,
        concurrency=stage.concurrency,
        wall_clock_seconds=wall_clock,
        traces=traces,
        baseline=baseline,
    )
    return summary, traces


async def run_full_sprint(
    client: LLMClient,
    tasks: list[TriageTask],
    stages: tuple[StageConfig, ...] = SPRINT_STAGES,
) -> tuple[list[StageSummary], list[TaskTrace]]:
    """Run all configured stages sequentially against the exact same task suite."""
    summaries: list[StageSummary] = []
    all_traces: list[TaskTrace] = []
    baseline: StageSummary | None = None

    for stage in stages:
        summary, traces = await run_stage(client, stage, tasks, baseline=baseline)
        if stage.stage_id == "stage_0_baseline":
            baseline = summary
        summaries.append(summary)
        all_traces.extend(traces)

    return summaries, all_traces
