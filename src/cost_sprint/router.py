"""Deterministic lightweight complexity router and runtime escalation checks.

Routes routine single-policy tickets to the fast/cheap 8B tier while sending
multi-clause conflict, legal/compliance precedence, and complex proration tasks
directly to the flagship reasoning tier. Also validates 8B outputs for schema
and business-invariant integrity before accepting them, triggering a 1x
escalation to flagship on any failure.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from cost_sprint.retriever import retrieve_domains
from cost_sprint.schemas import DecisionOutput, TaskComplexity, TriageTask

LEGAL_COMPLIANCE_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = tuple(
    (name, re.compile(pat, re.IGNORECASE))
    for name, pat in (
        ("ofac", r"\bofac\b"),
        ("sanction", r"\bsanction(?:ed|s)?\b"),
        ("watchlist", r"\bwatchlist\b"),
        ("litigation_hold", r"\blitigation hold\b"),
        ("subpoena", r"\bsubpoena\b"),
        ("preservation_order", r"\bpreservation order\b"),
        ("gdpr_erasure", r"\b(gdpr|article 17|erasure)\b"),
        ("legal_counsel", r"\b(legal counsel|attorney|lawsuit|demand letter|chargeback)\b"),
        ("data_breach", r"\b(data breach|unauthorized access|sub-processor)\b"),
        ("audit_freeze", r"\b(audit freeze|soc2)\b"),
        ("data_residency", r"\bdata residency\b"),
    )
)

COMPLEX_OVERRIDE_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = tuple(
    (name, re.compile(pat, re.IGNORECASE))
    for name, pat in (
        ("early_termination", r"\b(early termination|unused months|prorated)\b"),
        ("cooling_off", r"\bcooling[- ]off\b"),
        ("cumulative_credit", r"\b(cumulative|90-day|dual-control)\b"),
        ("short_notice_maintenance", r"\bshort-notice\b"),
    )
)


@dataclass(frozen=True)
class RoutingDecision:
    """Output of the deterministic complexity classifier."""

    predicted_complexity: TaskComplexity
    route_to_flagship: bool
    signals: tuple[str, ...]


def classify_complexity(task: TriageTask) -> RoutingDecision:
    """Classify a ticket purely from ticket_text and CRM metadata (zero label leakage)."""
    text = task.ticket_text
    meta = task.metadata
    signals: list[str] = []

    domains = retrieve_domains(text, meta)
    if len(domains) >= 2:
        signals.append(f"multi_domain:{'+'.join(domains)}")

    # Authoritative CRM/compliance flags
    if meta.get("sanctions_flag"):
        signals.append("meta:sanctions_flag")
    if meta.get("active_litigation_hold"):
        signals.append("meta:active_litigation_hold")
    if meta.get("breach_reported"):
        signals.append("meta:breach_reported")
    if meta.get("audit_freeze_active"):
        signals.append("meta:audit_freeze_active")
    if meta.get("has_hipaa_baa") is True:
        signals.append("meta:hipaa_baa_rider")

    # Financial dual-control threshold checks
    prior_90d = float(meta.get("prior_90d_credits_usd", 0.0) or 0.0)
    amount = float(
        meta.get("requested_amount_usd")
        or meta.get("invoice_amount_usd")
        or meta.get("annual_fee_usd")
        or meta.get("monthly_fee_usd")
        or 0.0
    )
    if prior_90d >= 2000.0 or (prior_90d > 0 and prior_90d + amount > 4500.0):
        signals.append("meta:cumulative_credit_threshold")
    if float(meta.get("requested_amount_usd", 0.0) or 0.0) > 2500.0:
        signals.append("meta:high_value_request")
    if float(meta.get("monthly_fee_usd", 0.0) or 0.0) >= 10000.0 and float(
        meta.get("downtime_minutes", 0.0) or 0.0
    ) >= 60.0:
        signals.append("meta:enterprise_plus_sla_cap")

    for name, pat in LEGAL_COMPLIANCE_PATTERNS:
        if pat.search(text):
            signals.append(f"cue:{name}")
            break

    for name, pat in COMPLEX_OVERRIDE_PATTERNS:
        if pat.search(text):
            signals.append(f"override:{name}")
            break

    is_complex = len(signals) > 0
    return RoutingDecision(
        predicted_complexity="complex" if is_complex else "routine",
        route_to_flagship=is_complex,
        signals=tuple(signals),
    )


def check_runtime_invariants(
    output: DecisionOutput,
    task: TriageTask,
    min_confidence: float = 0.70,
) -> str | None:
    """Return an escalation reason string if a fast-tier output violates safety invariants."""
    if output.confidence < min_confidence:
        return f"low_confidence:{output.confidence:.2f}"

    if output.decision in {
        "ASSIGN_QUEUE",
        "DENY_REFUND",
        "DENY_SLA_CREDIT",
        "BLOCK_SANCTIONED",
        "DEFER_LEGAL_HOLD",
    } and output.monetary_impact_usd > 0.0:
        return f"non_monetary_decision_with_amount:{output.decision}:{output.monetary_impact_usd}"

    if output.decision in {"APPROVE_REFUND", "ISSUE_SLA_CREDIT"} and output.monetary_impact_usd <= 0.0:
        return f"monetary_approval_with_zero_amount:{output.decision}"

    if output.decision in {"APPROVE_REFUND", "ISSUE_SLA_CREDIT"} and output.monetary_impact_usd > 2500.0:
        return f"dual_control_single_ticket_breach:{output.monetary_impact_usd}"

    prior_90d = float(task.metadata.get("prior_90d_credits_usd", 0.0) or 0.0)
    if (
        output.decision in {"APPROVE_REFUND", "ISSUE_SLA_CREDIT"}
        and (prior_90d + output.monetary_impact_usd) > 5000.0
    ):
        return f"dual_control_cumulative_breach:{prior_90d + output.monetary_impact_usd:.2f}"

    return None
