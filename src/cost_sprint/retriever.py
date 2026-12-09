"""Deterministic policy section retriever and canonical prompt builder.

Crucially, retrieval inspects ONLY production runtime inputs (ticket_text and
account metadata) — never ground-truth labels or task complexity annotations.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass

from cost_sprint.handbook import (
    HANDBOOK_HEADER,
    PRECEDENCE_RULES,
    SECTIONS,
    get_full_handbook,
)
from cost_sprint.schemas import PolicyDomain, TriageTask

DOMAIN_PATTERNS: dict[PolicyDomain, tuple[re.Pattern[str], ...]] = {
    "triage": tuple(
        re.compile(p, re.IGNORECASE)
        for p in (
            r"\bpassword\b",
            r"\blogin\b",
            r"\bmfa\b",
            r"\bdocumentation\b",
            r"\bhow-to\b",
            r"\bwebhook\b",
            r"\bsdk bug\b",
            r"\bstaging\b",
            r"\b5xx\b",
            r"\blatency spike\b",
            r"\bproduction unavailable\b",
            r"\btotal unavailability\b",
            r"\bcannot authenticate\b",
            r"\bpipeline halt\b",
            r"\btriage\b",
            r"\bbroken production integration\b",
        )
    ),
    "billing": tuple(
        re.compile(p, re.IGNORECASE)
        for p in (
            r"\bduplicate charge\b",
            r"\bcharged twice\b",
            r"\bduplicate invoice\b",
            r"\bvat\b",
            r"\btax[- ]exempt\b",
            r"\bsales tax\b",
            r"\bbilling adjustment\b",
            r"\bcumulative\b",
            r"\bledger\b",
            r"\bcredit threshold\b",
            r"\bretroactive\b",
            r"\bre-dat",
        )
    ),
    "sla": tuple(
        re.compile(p, re.IGNORECASE)
        for p in (
            r"\bsla\b",
            r"\boutage credit\b",
            r"\bdowntime\b",
            r"\bscheduled maintenance\b",
            r"\bmaintenance window\b",
            r"\buptime\b",
            r"\bfailover\b",
            r"\badvance notice\b",
        )
    ),
    "refunds": tuple(
        re.compile(p, re.IGNORECASE)
        for p in (
            r"\bself-serve refund\b",
            r"\bcancel(?:lation|s)?\b",
            r"\bearly termination\b",
            r"\bcooling[- ]off\b",
            r"\bunused months\b",
            r"\bprorated\b",
            r"\bannual contract\b",
            r"\bprofessional services\b",
            r"\bdedicated gpu\b",
            r"\bhsm\b",
            r"\bquota usage\b",
            r"\bmonthly plan\b",
            r"\badd-on\b",
        )
    ),
    "compliance": tuple(
        re.compile(p, re.IGNORECASE)
        for p in (
            r"\bofac\b",
            r"\bsanction(?:ed|s)?\b",
            r"\biran\b",
            r"\bsyria\b",
            r"\bcuba\b",
            r"\bnorth korea\b",
            r"\bcrimea\b",
            r"\bwatchlist\b",
            r"\bsdn\b",
            r"\bsoc2\b",
            r"\baudit freeze\b",
            r"\bdata residency\b",
            r"\bcross-region\b",
        )
    ),
    "legal": tuple(
        re.compile(p, re.IGNORECASE)
        for p in (
            r"\blitigation\b",
            r"\blegal hold\b",
            r"\bsubpoena\b",
            r"\bpreservation order\b",
            r"\bgdpr\b",
            r"\barticle 17\b",
            r"\berasure\b",
            r"\bpurge\b",
            r"\bchargeback\b",
            r"\bcounsel\b",
            r"\battorney\b",
            r"\blawsuit\b",
            r"\bdemand letter\b",
            r"\bdata breach\b",
            r"\bpii\b",
            r"\bunauthorized access\b",
            r"\bsub-processor\b",
        )
    ),
}

DOMAIN_ORDER: tuple[PolicyDomain, ...] = (
    "triage",
    "billing",
    "sla",
    "refunds",
    "compliance",
    "legal",
)


@dataclass(frozen=True)
class BuiltPrompt:
    """Serialized messages plus deterministic prefix key for micro-batch grouping."""

    system_prompt: str
    user_prompt: str
    prefix_key: str
    prefix_sha256: str
    retrieved_domains: tuple[PolicyDomain, ...]


def retrieve_domains(ticket_text: str, metadata: dict) -> tuple[PolicyDomain, ...]:
    """Deterministically select relevant handbook sections from ticket + CRM metadata."""
    matched: list[PolicyDomain] = []

    for domain in DOMAIN_ORDER:
        if any(pat.search(ticket_text) for pat in DOMAIN_PATTERNS[domain]):
            matched.append(domain)

    # Account-level CRM/compliance signals always pull their governing chapters.
    if metadata.get("sanctions_flag") and "compliance" not in matched:
        matched.append("compliance")
    if (metadata.get("active_litigation_hold") or metadata.get("breach_reported")) and (
        "legal" not in matched
    ):
        matched.append("legal")
    if metadata.get("has_hipaa_baa") and "sla" not in matched:
        if re.search(r"\b(maintenance|outage|downtime|sla)\b", ticket_text, re.IGNORECASE):
            matched.append("sla")
    if metadata.get("audit_freeze_active") and "compliance" not in matched:
        matched.append("compliance")
    if float(metadata.get("prior_90d_credits_usd", 0.0) or 0.0) >= 2000.0 and "billing" not in matched:
        matched.append("billing")
    # Generic "refund" fallback when no billing/refund/compliance/legal cue matched yet.
    if not matched and re.search(r"\brefund\b", ticket_text, re.IGNORECASE):
        matched.append("refunds")
    if not matched:
        matched = ["triage"]

    # Canonical deterministic ordering ensures identical byte prefixes across tasks.
    ordered = tuple(d for d in DOMAIN_ORDER if d in matched)
    return ordered


def build_baseline_prompt(task: TriageTask, request_seq: int) -> BuiltPrompt:
    """Stage 0 anti-pattern: dynamic cache-busting header + full ~3,200-token handbook."""
    dynamic_header = (
        f"[REQUEST_ID=req-{task.task_id}-{request_seq:04d} | "
        f"PIPELINE=v0-baseline | TASK_CATEGORY_HINT=unspecified]\n"
        "You are CloudScale Corp's enterprise compliance and support triage assistant. "
        "Carefully read the entire corporate handbook below and classify the incoming ticket.\n\n"
    )
    system_prompt = dynamic_header + get_full_handbook()
    user_prompt = (
        "Please analyze the customer support ticket and account metadata below, evaluate all "
        "applicable corporate rules, verify calculations carefully, and return ONLY the strict JSON object.\n\n"
        f"Account Metadata (JSON):\n{json.dumps(task.metadata, sort_keys=True, indent=2)}\n\n"
        f"Customer Ticket:\n{task.ticket_text}\n"
    )
    digest = hashlib.sha256(system_prompt.encode()).hexdigest()[:16]
    return BuiltPrompt(
        system_prompt=system_prompt,
        user_prompt=user_prompt,
        prefix_key=f"uncached-{task.task_id}",
        prefix_sha256=digest,
        retrieved_domains=DOMAIN_ORDER,
    )


def build_compact_cached_prompt(task: TriageTask) -> BuiltPrompt:
    """Stage 1+: canonical static prefix (zero per-request headers) + retrieved sections only."""
    domains = retrieve_domains(task.ticket_text, task.metadata)
    parts = [HANDBOOK_HEADER.strip()]

    needs_precedence = len(domains) > 1 or "compliance" in domains or "legal" in domains
    if needs_precedence:
        parts.append(PRECEDENCE_RULES.strip())

    for d in domains:
        parts.append(SECTIONS[d].strip())

    system_prompt = "\n\n".join(parts)

    compact_meta = json.dumps(task.metadata, sort_keys=True, separators=(",", ":"))
    user_prompt = (
        f"ACCOUNT_METADATA={compact_meta}\n"
        f"TICKET={task.ticket_text}\n"
        f"TICKET_REF={task.task_id}\n"
        "Return strict JSON only."
    )
    prefix_key = "+".join(domains)
    digest = hashlib.sha256(system_prompt.encode()).hexdigest()[:16]
    return BuiltPrompt(
        system_prompt=system_prompt,
        user_prompt=user_prompt,
        prefix_key=prefix_key,
        prefix_sha256=digest,
        retrieved_domains=domains,
    )
