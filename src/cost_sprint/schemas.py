"""Strict Pydantic v2 schemas for tasks, LLM outputs, live traces, and stage summaries."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

DecisionType = Literal[
    "APPROVE_REFUND",
    "DENY_REFUND",
    "ESCALATE_FINANCE",
    "ESCALATE_LEGAL",
    "DEFER_LEGAL_HOLD",
    "ISSUE_SLA_CREDIT",
    "DENY_SLA_CREDIT",
    "ASSIGN_QUEUE",
    "BLOCK_SANCTIONED",
]

RoutingQueue = Literal[
    "L1_SUPPORT",
    "L2_TECHNICAL",
    "L2_BILLING",
    "FINANCE_CONTROLLER",
    "LEGAL_COMPLIANCE",
    "TRUST_SAFETY",
    "INCIDENT_COMMAND",
]

ApprovalLevel = Literal[
    "AUTO",
    "TEAM_LEAD",
    "SUPPORT_MANAGER",
    "FINANCE_CONTROLLER",
    "VP_LEGAL",
    "CISO",
]

TaskCategory = Literal[
    "tier1_triage",
    "invoice_extraction",
    "sla_classification",
    "refund_lookup",
    "policy_conflict",
    "legal_exception",
]

TaskComplexity = Literal["routine", "complex"]

PolicyDomain = Literal[
    "triage",
    "billing",
    "sla",
    "refunds",
    "compliance",
    "legal",
]


class DecisionOutput(BaseModel):
    """Structured enterprise triage/compliance decision emitted by the LLM."""

    model_config = ConfigDict(extra="forbid")

    decision: DecisionType
    routing_queue: RoutingQueue
    approval_level: ApprovalLevel
    sla_minutes: int = Field(ge=1, le=10080)
    policy_code: str = Field(pattern=r"^POL-[A-Z]{3}-\d{2}$")
    monetary_impact_usd: float = Field(ge=0.0, le=1_000_000.0)
    confidence: float = Field(ge=0.0, le=1.0)
    rationale: str = Field(min_length=5, max_length=400)

    @field_validator("monetary_impact_usd")
    @classmethod
    def round_usd(cls, v: float) -> float:
        return round(float(v), 2)


class ExpectedDecision(BaseModel):
    """Deterministic ground-truth labels for a single benchmark task."""

    decision: DecisionType
    routing_queue: RoutingQueue
    approval_level: ApprovalLevel
    sla_minutes: int
    policy_code: str = Field(pattern=r"^POL-[A-Z]{3}-\d{2}$")
    monetary_impact_usd: float = 0.0


class TriageTask(BaseModel):
    """One labeled evaluation item in bench/data/tasks_50.jsonl."""

    task_id: str
    category: TaskCategory
    complexity: TaskComplexity
    domain: PolicyDomain
    secondary_domains: list[PolicyDomain] = Field(default_factory=list)
    ticket_text: str
    metadata: dict[str, Any] = Field(default_factory=dict)
    expected: ExpectedDecision


class AttemptRecord(BaseModel):
    """Raw single-call telemetry for one upstream LLM request."""

    attempt_number: int
    model: str
    tier: Literal["fast_8b", "flagship_70b", "flagship_72b"]
    prompt_tokens: int = 0
    cached_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    live_hf_cost_usd: float = 0.0
    enterprise_cost_usd: float = 0.0
    latency_ms: float = 0.0
    schema_valid: bool = False
    error: str | None = None
    raw_content: str = ""


class TaskTrace(BaseModel):
    """Complete execution trace for one task within one optimization stage."""

    stage_id: str
    task_id: str
    category: TaskCategory
    domain: PolicyDomain
    ground_truth_complexity: TaskComplexity
    predicted_complexity: TaskComplexity
    router_signals: list[str] = Field(default_factory=list)
    routed_tier: Literal["fast_8b", "flagship_70b", "flagship_72b"]
    final_model: str
    escalated: bool = False
    escalation_reason: str | None = None
    attempts: int = 1
    attempt_records: list[AttemptRecord] = Field(default_factory=list)
    prompt_tokens: int = 0
    cached_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    live_hf_cost_usd: float = 0.0
    enterprise_cost_usd: float = 0.0
    latency_ms: float = 0.0
    schema_valid: bool = False
    exact_match: bool = False
    field_matches: dict[str, bool] = Field(default_factory=dict)
    error: str | None = None
    parsed_output: dict[str, Any] | None = None
    expected_output: dict[str, Any]


class GateVerdict(BaseModel):
    """CI quality/cost gate decision for a stage compared against Stage 0 baseline."""

    status: Literal["BASELINE", "PASS", "FAIL_QUALITY_REGRESSION", "FAIL_COST_TARGET"]
    exit_code: int
    reasons: list[str] = Field(default_factory=list)


class StageSummary(BaseModel):
    """Aggregated cost, latency, cache, routing, and quality metrics for one stage."""

    stage_id: str
    stage_name: str
    description: str
    task_count: int
    concurrency: int
    models_used: dict[str, int]
    total_live_hf_cost_usd: float
    cost_per_request_hf_usd: float
    cost_reduction_vs_baseline_hf: float
    total_enterprise_cost_usd: float
    cost_per_request_enterprise_usd: float
    cost_reduction_vs_baseline_enterprise: float
    wall_clock_seconds: float
    throughput_rps: float
    wall_clock_speedup_vs_baseline: float
    latency_avg_ms: float
    latency_p50_ms: float
    latency_p95_ms: float
    total_prompt_tokens: int
    total_cached_tokens: int
    cache_hit_token_pct: float
    total_completion_tokens: int
    avg_prompt_tokens: float
    schema_validity_pct: float
    accuracy_pct: float
    routine_accuracy_pct: float
    complex_accuracy_pct: float
    accuracy_delta_pp: float
    fast_tier_pct: float
    escalation_count: int
    gate: GateVerdict


class SprintResults(BaseModel):
    """Top-level benchmark report serialized to bench/results/results.json."""

    generated_at: str
    endpoint: str
    dataset_path: str
    dataset_size: int
    routine_count: int
    complex_count: int
    pricing_assumptions: dict[str, Any]
    stages: list[StageSummary]
