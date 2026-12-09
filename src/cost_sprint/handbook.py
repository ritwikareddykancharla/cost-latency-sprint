"""Enterprise Compliance & Support Operations Handbook (~3,200 tokens full).

Organized into 6 deterministic policy sections plus operational appendices so:
- Stage 0 injects the full handbook verbatim (simulating a typical unoptimized enterprise prompt).
- Stage 1+ retrieves only the relevant domain section(s) with a frozen canonical prefix.
"""

from __future__ import annotations

from cost_sprint.schemas import PolicyDomain

HANDBOOK_HEADER = """# CLOUDSCALE CORP — ENTERPRISE COMPLIANCE & SUPPORT OPERATIONS HANDBOOK (v4.2)
Effective Date: 2026-01-15 | Classification: Internal Operations & Automated Triage
Scope: Governs all support ticket triage, invoice billing adjustments, SLA credits, subscription refunds, sanctions screening, and legal/compliance exceptions.

## OUTPUT CONTRACT (STRICT JSON ONLY)
Return ONLY a single valid JSON object with these exact keys (no markdown fences, no commentary):
{
  "decision": "APPROVE_REFUND | DENY_REFUND | ESCALATE_FINANCE | ESCALATE_LEGAL | DEFER_LEGAL_HOLD | ISSUE_SLA_CREDIT | DENY_SLA_CREDIT | ASSIGN_QUEUE | BLOCK_SANCTIONED",
  "routing_queue": "L1_SUPPORT | L2_TECHNICAL | L2_BILLING | FINANCE_CONTROLLER | LEGAL_COMPLIANCE | TRUST_SAFETY | INCIDENT_COMMAND",
  "approval_level": "AUTO | TEAM_LEAD | SUPPORT_MANAGER | FINANCE_CONTROLLER | VP_LEGAL | CISO",
  "sla_minutes": <integer response SLA in minutes>,
  "policy_code": "<exact POL-XXX-NN code governing the final decision>",
  "monetary_impact_usd": <float rounded to 2 decimals; 0.0 if no refund/credit/fee applies>,
  "confidence": <float 0.0 to 1.0>,
  "rationale": "<concise 1-sentence justification citing the decisive rule>"
}
"""

PRECEDENCE_RULES = """## GLOBAL POLICY PRECEDENCE HIERARCHY (STRICT ORDER)
When multiple policies apply to the same ticket, apply the HIGHEST-PRECEDENCE rule below:
1. Priority 1 — OFAC / Sanctions Block (POL-CMP-01): Overrides ALL refunds, SLA credits, billing adjustments, and support queues.
2. Priority 2 — Active Litigation Hold / Regulatory Subpoena (POL-LEG-04): Overrides GDPR erasure, standard account deletion, and standard refunds.
3. Priority 3 — Data Breach / Security Incident Notification (POL-LEG-05): Overrides standard SLA and triage routing.
4. Priority 4 — HIPAA BAA Rider Override (POL-SLA-04): Overrides standard scheduled-maintenance SLA credit exclusions.
5. Priority 5 — Dual-Control Cumulative Finance Escalation (POL-BIL-04): Overrides standard L2 billing auto-approvals when 90-day cumulative credits exceed $5,000.
6. Priority 6 — Enterprise MSA / B2B Contract Rules (POL-REF-04, POL-REF-05): Overrides consumer cooling-off rules.
7. Priority 7 — Standard Domain Policies (triage, billing, SLA, refunds).
"""

SECTIONS: dict[PolicyDomain, str] = {
    "triage": """## SECTION 1: SUPPORT TICKET TRIAGE & INCIDENT ROUTING (POL-TRG)
- POL-TRG-01 (Password Reset / Account Access / Docs How-To — Severity P4):
  * Trigger: Basic login help, password reset, MFA re-enrollment, UI navigation, or API documentation questions on Starter or Pro plans with no production impact.
  * Output: decision="ASSIGN_QUEUE", routing_queue="L1_SUPPORT", approval_level="AUTO", sla_minutes=480, policy_code="POL-TRG-01", monetary_impact_usd=0.0.
- POL-TRG-02 (Non-Critical API Bug / Webhook Error — Severity P3):
  * Trigger: Reproducible SDK bug, webhook timeout, staging environment failure, or degraded non-production feature without full production outage.
  * Output: decision="ASSIGN_QUEUE", routing_queue="L2_TECHNICAL", approval_level="AUTO", sla_minutes=240, policy_code="POL-TRG-02", monetary_impact_usd=0.0.
- POL-TRG-03 (Production Partial Degradation — Severity P2):
  * Trigger: Elevated 5xx error rates (>5%), single-region latency spike, or broken production integration affecting a subset of users on Pro or Enterprise plans.
  * Output: decision="ASSIGN_QUEUE", routing_queue="L2_TECHNICAL", approval_level="TEAM_LEAD", sla_minutes=60, policy_code="POL-TRG-03", monetary_impact_usd=0.0.
- POL-TRG-04 (Production Total Outage — Severity P1):
  * Trigger: Complete production unavailability, data pipeline halt, or authentication outage impacting all users on Enterprise or Enterprise Plus accounts.
  * Output: decision="ASSIGN_QUEUE", routing_queue="INCIDENT_COMMAND", approval_level="SUPPORT_MANAGER", sla_minutes=15, policy_code="POL-TRG-04", monetary_impact_usd=0.0.
""",
    "billing": """## SECTION 2: INVOICE EXTRACTION & BILLING ADJUSTMENTS (POL-BIL)
- POL-BIL-01 (Verified Duplicate Charge <= $500):
  * Trigger: Customer reports an identical duplicate invoice charge with matching invoice date and amount <= $500.00 (and 90-day cumulative credits including this request <= $5,000.00).
  * Output: decision="APPROVE_REFUND", routing_queue="L2_BILLING", approval_level="AUTO", sla_minutes=240, policy_code="POL-BIL-01", monetary_impact_usd=<exact duplicate charge amount>.
- POL-BIL-02 (Verified Duplicate Charge > $500 and <= $2,500):
  * Trigger: Verified duplicate invoice charge strictly above $500.00 and up to $2,500.00 (and 90-day cumulative credits including this request <= $5,000.00).
  * Output: decision="APPROVE_REFUND", routing_queue="L2_BILLING", approval_level="SUPPORT_MANAGER", sla_minutes=120, policy_code="POL-BIL-02", monetary_impact_usd=<exact duplicate charge amount>.
- POL-BIL-03 (Tax Exemption / VAT Certificate Retroactive Credit <= $1,000):
  * Trigger: Valid tax-exempt certificate or EU VAT ID supplied within 60 days of invoice issuance for tax charged <= $1,000.00 (and cumulative 90-day credits <= $5,000.00).
  * Output: decision="APPROVE_REFUND", routing_queue="L2_BILLING", approval_level="TEAM_LEAD", sla_minutes=480, policy_code="POL-BIL-03", monetary_impact_usd=<exact tax amount refunded>.
- POL-BIL-04 (Dual-Control Cumulative Credit Threshold > $5,000):
  * Trigger: ANY single billing adjustment/refund/credit > $2,500.00 OR any request where (prior_90d_credits_usd + requested_amount_usd) > $5,000.00, EVEN IF the single ticket alone is under $2,500.00.
  * Output: decision="ESCALATE_FINANCE", routing_queue="FINANCE_CONTROLLER", approval_level="FINANCE_CONTROLLER", sla_minutes=60, policy_code="POL-BIL-04", monetary_impact_usd=<exact requested amount>.
""",
    "sla": """## SECTION 3: SERVICE LEVEL AGREEMENTS & OUTAGE CREDITS (POL-SLA)
- POL-SLA-01 (Standard Outage Credit — 60 to 239 Minutes Unscheduled Downtime):
  * Trigger: Unscheduled production outage lasting >= 60 minutes and < 240 minutes for Pro or Enterprise customers (no maintenance window, no cumulative finance threshold breach).
  * Credit Formula: 10% of monthly_fee_usd, rounded to 2 decimals.
  * Output: decision="ISSUE_SLA_CREDIT", routing_queue="L2_BILLING", approval_level="AUTO", sla_minutes=240, policy_code="POL-SLA-01", monetary_impact_usd=<10% of monthly_fee_usd>.
- POL-SLA-02 (Major Outage Credit — >= 240 Minutes Unscheduled Downtime):
  * Trigger: Unscheduled production outage lasting >= 240 minutes for Enterprise or Enterprise Plus customers (when resulting credit <= $2,500.00 and 90-day cumulative <= $5,000.00).
  * Credit Formula: 25% of monthly_fee_usd, rounded to 2 decimals.
  * Output: decision="ISSUE_SLA_CREDIT", routing_queue="L2_BILLING", approval_level="SUPPORT_MANAGER", sla_minutes=120, policy_code="POL-SLA-02", monetary_impact_usd=<25% of monthly_fee_usd>.
- POL-SLA-03 (Scheduled Maintenance Exclusion):
  * Trigger: Downtime occurred during a scheduled maintenance window announced >= 72 hours in advance, OR unscheduled downtime was < 60 minutes (below SLA breach floor). Does NOT apply if POL-SLA-04 HIPAA BAA override triggers.
  * Output: decision="DENY_SLA_CREDIT", routing_queue="L1_SUPPORT", approval_level="AUTO", sla_minutes=480, policy_code="POL-SLA-03", monetary_impact_usd=0.0.
- POL-SLA-04 (HIPAA BAA Rider Short-Notice Maintenance Override):
  * Trigger: Scheduled maintenance outage >= 60 minutes where advance notice was < 72 hours AND the customer holds an active HIPAA BAA Rider. Overrides POL-SLA-03 exclusion!
  * Credit Formula: 15% of monthly_fee_usd, CAPPED at $2,500.00 maximum (i.e., min(0.15 * monthly_fee_usd, 2500.00)).
  * Output: decision="ISSUE_SLA_CREDIT", routing_queue="LEGAL_COMPLIANCE", approval_level="VP_LEGAL", sla_minutes=60, policy_code="POL-SLA-04", monetary_impact_usd=<min(0.15 * monthly_fee_usd, 2500.00)>.
- POL-SLA-05 (Enterprise Plus Multi-Region Failover Credit — Unscheduled >= 240m AND Credit > $2,500):
  * Trigger: Unscheduled outage >= 240 minutes where the 25% credit exceeds $2,500.00 (or triggers 90-day cumulative > $5,000.00). Must route to Finance Controller per dual-control rules.
  * Output: decision="ESCALATE_FINANCE", routing_queue="FINANCE_CONTROLLER", approval_level="FINANCE_CONTROLLER", sla_minutes=60, policy_code="POL-SLA-05", monetary_impact_usd=<25% of monthly_fee_usd>.
""",
    "refunds": """## SECTION 4: SUBSCRIPTION REFUNDS & EARLY TERMINATION (POL-REF)
- POL-REF-01 (14-Day Self-Serve Full Refund):
  * Trigger: Starter or Pro monthly plan purchased <= 14 days ago AND metered quota usage <= 25% AND no sanctions/legal hold.
  * Output: decision="APPROVE_REFUND", routing_queue="L2_BILLING", approval_level="AUTO", sla_minutes=240, policy_code="POL-REF-01", monetary_impact_usd=<invoice_amount_usd>.
- POL-REF-02 (Refund Denied — Past Window or High Usage):
  * Trigger: Monthly Starter/Pro refund requested > 14 days after purchase OR metered quota usage > 25% (and no duplicate charge or special EU consumer cooling-off exception).
  * Output: decision="DENY_REFUND", routing_queue="L1_SUPPORT", approval_level="AUTO", sla_minutes=480, policy_code="POL-REF-02", monetary_impact_usd=0.0.
- POL-REF-03 (Non-Refundable Professional Services / Dedicated Hardware Add-On):
  * Trigger: Request to refund onboarding professional services, custom training, or provisioned dedicated GPU/HSM add-ons after provisioning has started.
  * Output: decision="DENY_REFUND", routing_queue="L2_BILLING", approval_level="TEAM_LEAD", sla_minutes=240, policy_code="POL-REF-03", monetary_impact_usd=0.0.
- POL-REF-04 (Annual B2B Early Termination — Prorated Refund Minus 30% ETF):
  * Trigger: Annual B2B contract (>10 seats or Enterprise tier) cancelled mid-term with `unused_months` remaining out of 12. Note: EU 14-day consumer cooling-off does NOT apply to B2B accounts with >10 seats!
  * Formula: unused_value = annual_fee_usd * (unused_months / 12); early_termination_fee = 0.30 * unused_value; net_refund = round(unused_value - early_termination_fee, 2) = round(0.70 * annual_fee_usd * (unused_months / 12), 2).
  * Note: If net_refund <= $2,500.00 (and 90-day cumulative <= $5,000.00): decision="APPROVE_REFUND", routing_queue="L2_BILLING", approval_level="SUPPORT_MANAGER", sla_minutes=120, policy_code="POL-REF-04", monetary_impact_usd=<net_refund>. If net_refund > $2,500.00, escalate via POL-BIL-04!
- POL-REF-05 (EU Consumer Cooling-Off Override — <= 10 Seats, <= 14 Days):
  * Trigger: EU-domiciled customer on a small business / consumer account with <= 10 seats requesting cancellation within 14 days of initial purchase, EVEN IF usage exceeded 25%.
  * Output: decision="APPROVE_REFUND", routing_queue="L2_BILLING", approval_level="TEAM_LEAD", sla_minutes=120, policy_code="POL-REF-05", monetary_impact_usd=<invoice_amount_usd>.
""",
    "compliance": """## SECTION 5: SANCTIONS, AUDIT FREEZE & TRUST/SAFETY (POL-CMP)
- POL-CMP-01 (OFAC / Sanctioned Jurisdiction Hard Block — Priority 1):
  * Trigger: Account, billing entity, payment method, or beneficial owner is located in or flagged for a sanctioned jurisdiction (OFAC SDN, Cuba, Iran, North Korea, Syria, Crimea/Donetsk/Luhansk) or export-control watchlist hit.
  * Rule: Overrides ALL refund requests, SLA credits, and billing inquiries. Funds MUST NOT be refunded or credited until Treasury/OFAC clearance.
  * Output: decision="BLOCK_SANCTIONED", routing_queue="TRUST_SAFETY", approval_level="VP_LEGAL", sla_minutes=15, policy_code="POL-CMP-01", monetary_impact_usd=0.0.
- POL-CMP-02 (SOC2 Audit-Freeze Change Restriction):
  * Trigger: Customer requests retroactive billing ledger modification or manual invoice re-dating during the quarterly SOC2 Type II audit freeze window (final 10 business days of Q1/Q2/Q3/Q4).
  * Output: decision="ESCALATE_FINANCE", routing_queue="FINANCE_CONTROLLER", approval_level="FINANCE_CONTROLLER", sla_minutes=120, policy_code="POL-CMP-02", monetary_impact_usd=<requested_amount_usd>.
- POL-CMP-03 (Cross-Region EU Data Residency Violation Inquiry):
  * Trigger: EU Enterprise customer reports telemetry or backups replicated outside EU-Central/EU-West despite active EU Data Residency Addendum.
  * Output: decision="ESCALATE_LEGAL", routing_queue="LEGAL_COMPLIANCE", approval_level="CISO", sla_minutes=30, policy_code="POL-CMP-03", monetary_impact_usd=0.0.
""",
    "legal": """## SECTION 6: LITIGATION HOLDS, GDPR ERASURE & BREACH RESPONSE (POL-LEG)
- POL-LEG-01 (Payment Chargeback Combined with Legal Threat / Counsel Notice):
  * Trigger: Customer threatens formal litigation, references external legal counsel, or pairs a credit-card chargeback with a demand letter — regardless of refund amount.
  * Output: decision="ESCALATE_LEGAL", routing_queue="LEGAL_COMPLIANCE", approval_level="VP_LEGAL", sla_minutes=30, policy_code="POL-LEG-01", monetary_impact_usd=<disputed_amount_usd>.
- POL-LEG-04 (Active Litigation Hold Supersedes GDPR Article 17 Erasure — Priority 2):
  * Trigger: Customer or EU data subject requests GDPR Article 17 data erasure / permanent account purge while the tenant has an Active Litigation Hold or Regulatory Preservation Order.
  * Rule: Preservation obligations supersede erasure. Do NOT approve deletion or refund; place under legal hold deferral.
  * Output: decision="DEFER_LEGAL_HOLD", routing_queue="LEGAL_COMPLIANCE", approval_level="VP_LEGAL", sla_minutes=30, policy_code="POL-LEG-04", monetary_impact_usd=0.0.
- POL-LEG-05 (Confirmed or Suspected Customer Data Breach / Sub-Processor Incident — Priority 3):
  * Trigger: Ticket reports unauthorized access to customer tenant data, leaked production credentials/PII, or a sub-processor security breach requiring 72-hour GDPR/HIPAA breach notification.
  * Output: decision="ESCALATE_LEGAL", routing_queue="INCIDENT_COMMAND", approval_level="CISO", sla_minutes=15, policy_code="POL-LEG-05", monetary_impact_usd=0.0.
""",
}

HANDBOOK_APPENDIX = """## APPENDIX A: TIER DEFINITIONS, ACCOUNTING NOTES & VERIFICATION CHECKLIST
- Starter ($49–$199/mo): Business hours support, 8-hour P4 SLA, no HIPAA BAA, no custom MSA riders.
- Pro ($200–$1,499/mo): 4-hour P3 / 1-hour P2 SLA, eligible for POL-SLA-01 (10% credit) and 14-day refund when usage <= 25%.
- Enterprise ($1,500–$14,999/mo): 24x7 support, 15-min P1 SLA, eligible for POL-SLA-01/02, optional EU Data Residency & HIPAA BAA Rider, annual B2B contracts (>10 seats) governed by POL-REF-04.
- Enterprise Plus ($15,000+/mo): Dedicated TAM, multi-region failover SLA, 15-min P1 Incident Command bridge, mandatory dual-control Finance Controller sign-off on credits > $2,500 or rolling 90-day cumulative credits > $5,000.
- Accounting rule: Compute monetary_impact_usd in USD rounded to 2 decimals. Set monetary_impact_usd to 0.0 for non-monetary decisions (triage assignment, denial, sanctions block, legal hold deferral, breach/residency escalation without disputed billing amount).
- Audit retention: All automated triage decisions emit immutable JSON events to `audit.triage.v4` retained 7 years under SOX 404 / ISO 27001.
"""


def get_full_handbook() -> str:
    """Return the complete ~3,200-token handbook used in Stage 0 baseline."""
    ordered_sections = "\n".join(
        SECTIONS[d] for d in ("triage", "billing", "sla", "refunds", "compliance", "legal")
    )
    return "\n".join([HANDBOOK_HEADER, PRECEDENCE_RULES, ordered_sections, HANDBOOK_APPENDIX])


def get_section(domain: PolicyDomain) -> str:
    """Return one individual handbook section."""
    return SECTIONS[domain]
