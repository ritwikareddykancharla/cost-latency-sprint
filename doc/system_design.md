# System Design: Cost & Latency Sprint

## 1. Problem Statement & Baseline Bottlenecks

Production enterprise LLM pipelines routinely begin as a naive single-model loop: stuff the entire corporate policy handbook into the system prompt, prepend per-request tracing metadata, call a flagship 70B+ model sequentially, and hope unit economics work out at scale.

In our Stage 0 baseline (`stage_0_baseline`), an enterprise compliance and support triage pipeline processes 50 labeled tickets (`bench/data/tasks_50.jsonl`) sequentially (`concurrency=1`) using `meta-llama/Llama-3.3-70B-Instruct` (`$0.72 / 1M` input and output tokens on Hugging Face Inference Router):

- **Average prompt size:** `4,176` tokens per request (full 6-chapter handbook + appendix + dynamic request header).
- **Upstream KV prefix cache hit rate:** `0.0%` — placing `[REQUEST_ID=req-T-001-0001 | ...]` at line 1 of the system prompt invalidates the KV cache prefix on every single request.
- **Unit cost:** `$0.002248 / request` live on HF Router (`$0.01424 / request` normalized enterprise Sonnet-tier list pricing).
- **Batch wall-clock time:** `112.52 s` (`0.44 req/s`, `p50 = 1,748 ms`, `p95 = 5,265 ms`).
- **Baseline accuracy:** `88.0%` (`44/50` exact 6-field match; `100.0%` schema validity).

The goal of the sprint is to reduce live per-request cost by **>= 10x** and dramatically reduce batch wall-clock latency **without regressing evaluation accuracy below the Stage 0 baseline**, enforced by a deterministic CI blocking gate.

---

## 2. The Four Optimization Levers

### Lever 1: Canonical Prefix Caching + Compact Policy Retrieval (`src/cost_sprint/retriever.py`)

Two orthogonal prompt-engineering defects inflate Stage 0 token spend:

1. **Prefix cache invalidation:** Moving all per-request fields (`ACCOUNT_METADATA`, `TICKET`, `TICKET_REF`) strictly into the user message guarantees that every ticket sharing a policy domain sends a **byte-identical** `system` message (`prefix_sha256`).
2. **Irrelevant policy chapters in context:** Most tickets touch a single domain (`triage`, `billing`, `sla`, or `refunds`). A deterministic word-boundary regex + CRM-metadata retriever selects only the governing chapter(s), adding the 7-level `PRECEDENCE_RULES` table only when multiple domains or compliance/legal flags are active.

**Measured impact (Stage 0 → Stage 1):**
- Average prompt tokens dropped **74.2%** (`4,176 → 1,078`).
- Real upstream `cached_tokens` rose from **0.0%** to **13.4%**.
- Live cost fell **3.43x** (`$0.002248 → $0.000655 / req`).
- Exact accuracy **rose +2.0 pp** (`88.0% → 90.0%`) because removing unrelated policy sections prevented `Llama-3.3-70B` from confusing billing thresholds and SLA minimums.

### Lever 2: Prefix-Grouped Async Micro-Batching (`src/cost_sprint/pipeline.py`)

Sequential dispatch leaves 90%+ of wall-clock time idle waiting on network RTT and remote prefill/decode queues. Stage 2 adds:

- **Prefix sorting (`prefix_key`):** Tasks are sorted by canonical domain set (`billing`, `refunds`, `sla`, `triage`, ...) before dispatch so concurrent requests hit the same warm KV cache blocks on the inference backend.
- **Bounded concurrency (`asyncio.Semaphore(10)`):** Limits in-flight connections to avoid triggering upstream 429 rate-limit bursts while saturating available throughput.

**Measured impact (Stage 1 → Stage 2):**
- 50-task wall-clock time collapsed from `80.89 s` (`112.52 s` baseline) to **`9.76 s`** (**11.53x** speedup over baseline; `5.12 req/s`).
- Real upstream KV prefix cache hit rate jumped from **13.4%** to **39.5%** due to temporal locality across prefix-grouped micro-batches.

### Lever 3: Zero-Leakage Complexity Routing (`src/cost_sprint/router.py`)

Across realistic enterprise queues, ~70% of volume is routine single-policy classification/extraction (`35/50` tasks) while ~30% involves interacting policy clauses, precedence overrides, proration arithmetic, or regulatory/legal holds (`15/50` tasks).

`classify_complexity()` operates strictly on production runtime inputs (`ticket_text` and CRM `metadata`) — never inspecting dataset labels (`complexity`, `category`, `expected`):

- **Routine (`fast_8b`):** Single retrieved domain, zero compliance/legal CRM flags, no dual-control threshold proximity, no override/proration cues → routed to `meta-llama/Llama-3.1-8B-Instruct` (`$0.05/1M` input, `$0.08/1M` output, `$0.025/1M` cached input — **14.4x cheaper** per input token than `Llama-3.3-70B`).
- **Complex (`flagship`):** Multi-domain match, `sanctions_flag`, `active_litigation_hold`, `breach_reported`, `audit_freeze_active`, `has_hipaa_baa`, cumulative 90-day credits approaching `$5,000`, single-ticket request `> $2,500`, Enterprise Plus outage cap, or explicit legal/override textual cues → routed directly to flagship reasoning model.

### Lever 4: Strict Schema & Business-Invariant Escalation + Optimal Flagship Selection

Every fast-tier (`8B`) response passes through two runtime gates before acceptance:
1. **Strict Pydantic v2 schema validation** (`DecisionOutput` with `extra="forbid"`, enum validation, `POL-XXX-NN` regex, non-negative bounds).
2. **Deterministic business-invariant guard (`check_runtime_invariants`):** Flags low confidence (`< 0.70`), non-monetary decisions carrying non-zero amounts, monetary approvals carrying `$0`, or dual-control breaches (`> $2,500` single ticket or `> $5,000` rolling 90-day cumulative). Any failure automatically triggers a **1x escalation** to the flagship model.

**Critical Live Discovery (Stage 3 vs Stage 4):**
- In **Stage 3**, routing complex tasks to `Llama-3.3-70B-Instruct` (`$0.72/1M`) achieved `9.11x` cost reduction (`$0.000247/req`), **but dropped overall accuracy to 84.0% (`-4.0 pp`)** because `Llama-3.3-70B` still missed 4 complex arithmetic/cap tasks (`T-036`, `T-038`, `T-041`, `T-042`). The CI gate rejected Stage 3 (`FAIL_QUALITY_REGRESSION`).
- In **Stage 4**, selecting `Qwen/Qwen2.5-72B-Instruct` (`$0.36/1M` input — **2x cheaper** than `Llama-3.3-70B`) as the complex-tier reasoning model solved **15/15 (100.0%)** complex tasks while combining all four levers:
  - **Live HF Cost:** `$0.000186 / req` (**12.10x cheaper** than baseline).
  - **Enterprise Normalized Cost:** `$0.00151 / req` (**9.44x cheaper** than baseline).
  - **Wall-Clock Latency:** `10.54 s` (**10.67x faster** than baseline; `p50 = 884 ms`).
  - **Exact Accuracy:** **`92.0%`** (**+4.0 pp above Stage 0 baseline**), **100.0%** schema validity, **38.2%** cached tokens.

---

## 3. Dual Cost Accounting Methodology

Every live request records two cost figures:
1. **Live HF Router Cost (`live_hf_cost_usd`):** Extracted verbatim from the provider response's `usage.cost` (or `usage.cost_details.upstream_inference_cost`) field returned by `https://router.huggingface.co/v1/chat/completions`. No estimation is performed when upstream reports cost.
2. **Enterprise Normalized Equivalent (`enterprise_cost_usd`):** Computed deterministically from exact live `(prompt_tokens, cached_tokens, completion_tokens)` using cloud API list pricing (flagship Sonnet-class `$3.00 / $15.00` per 1M with 90% cache read discount vs fast Haiku/Nova-class `$0.25 / $1.25` per 1M with 90% cache read discount). This translates open-weight router telemetry directly into enterprise cloud budget projections.

---

## 4. Failure Modes & Mitigations

| Failure Mode | Observed Evidence | Mitigation Built Into System |
| --- | --- | --- |
| **Blind small-model over-optimization** | Stage 4b (`stage_4b_unchecked_8b`) dropped complex accuracy to `60.0%` (`9/15`), failing HIPAA overrides, \$5k dual-control escalations, and emitting broken JSON on `T-042`. | Deterministic complexity router + blocking CI gate (`cost-sprint gate`, `exit 1` on any drop below baseline). |
| **Substring false-positive domain matching** | Initial keyword check matched `"vat"` inside `"elevated"` (`T-007`) and `"hipaa"` inside `"no HIPAA rider"` (`T-025`). | Word-boundary regex patterns (`\bvat\b`) + authoritative CRM metadata flags (`has_hipaa_baa is True`). |
| **Dynamic prefix cache busting** | Stage 0's per-request system header forced `0.0%` cached tokens across 50 requests. | Strict separation: canonical static system prefix (sorted by `prefix_key`) + dynamic payload only in user message. |
| **HF Router multi-provider price jitter** | Under `c=10` in Stage 2, concurrent slots occasionally routed to slightly different upstream providers (`$0.000655 → $0.000690/req`). | Record exact per-call `usage.cost` AND normalized token-based enterprise equivalent so architectural gains remain measurable independently of transient router backend variance. |
| **Routine 8B boundary drift** | Stage 4's 4 misses (`T-012`, `T-022`, `T-023`, `T-024`) were all 8B threshold/SLA boundary slips (`sla_minutes=240` vs `120`). | Keep a labeled golden regression suite in CI; if routine SLA/billing thresholds tighten further, promote those specific sub-domains to flagship or add deterministic post-check rules in `check_runtime_invariants`. |
