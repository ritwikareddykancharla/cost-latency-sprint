# System Design: Cost & Latency Sprint

## 1. Problem Statement & Baseline Bottlenecks

Production enterprise LLM pipelines routinely begin as a naive single-model loop: stuff the entire corporate policy handbook into the system prompt, prepend per-request tracing metadata, call a flagship 70B+ model sequentially, and hope unit economics work out at scale.

In our Stage 0 baseline (`stage_0_baseline`), an enterprise compliance and support triage pipeline processes 50 labeled tickets (`bench/data/tasks_50.jsonl`) sequentially (`concurrency=1`) using `meta-llama/Llama-3.3-70B-Instruct` (reference `$0.72 / 1M` input and output tokens on Hugging Face Inference Router):

- **Average prompt size:** `4,176` tokens per request (full ~4.0k-token / 16 KB 6-chapter handbook + appendix + dynamic request header).
- **Upstream KV prefix cache hit rate:** `0.0%` — placing `[REQUEST_ID=req-T-001-0001 | ...]` at line 1 of the system prompt invalidates the KV cache prefix on every single request.
- **Unit cost:** `$0.002248 / request` live on HF Router (`$0.01424 / request` normalized enterprise Sonnet-tier list pricing). Note that HF Router dynamically routed Stage 0 `Llama-3.3-70B` calls across multiple upstream providers even at `c=1`, yielding per-request costs from `$0.000452` to `$0.003105` (effective blended rate `$0.524/1M` vs `$0.72/1M` reference; see Section 3).
- **Batch wall-clock time:** `112.52 s` (`0.444 req/s`, `p50 = 1,748 ms`, `p95 = 5,265 ms`).
- **Baseline accuracy:** `88.0%` (`44/50` exact 6-field match, Wilson 95% CI `76.2–94.4%`; `100.0%` schema validity).

The goal of the sprint is to reduce live per-request cost by **>= 10x** and dramatically improve 50-task batch throughput **without regressing evaluation accuracy below the Stage 0 baseline**, enforced by a deterministic CI blocking gate (`cost-sprint gate`).

---

## 2. The Four Optimization Levers

### Lever 1: Compact Policy Retrieval + Canonical Prefix Caching (`src/cost_sprint/retriever.py`)

Two orthogonal prompt-engineering defects inflate Stage 0 token spend:

1. **Prefix cache invalidation:** Moving all per-request fields (`ACCOUNT_METADATA`, `TICKET`, `TICKET_REF`) strictly into the user message guarantees that every ticket sharing a policy domain sends a **byte-identical** `system` message (`prefix_sha256`). From Stage 1 onward, `pipeline.py` sorts tasks by `(prefix_key, task_id)` so identical prefixes execute back-to-back.
2. **Irrelevant policy chapters in context:** Most tickets touch a single domain (`triage`, `billing`, `sla`, or `refunds`). A deterministic word-boundary regex + CRM-metadata retriever selects only the governing chapter(s), adding the 7-level `PRECEDENCE_RULES` table only when multiple domains or compliance/legal flags are active, and tightening `max_tokens` (`300 → 220`).

**Measured impact (Stage 0 → Stage 1):**
- Average prompt tokens dropped **74.2%** (`4,176 → 1,078`).
- Real upstream `cached_tokens` rose from **0.0%** to **13.4%**.
- Live HF cost fell **3.43x** (`$0.002248 → $0.000655 / req`; enterprise equivalent fell **3.19x**, `$0.01424 → $0.00446`).
- Exact accuracy netted **+2.0 pp** (`88.0% → 90.0%`, `+1` task): compaction **fixed 3 tasks** (`T-014`, `T-016`, `T-026`) by removing distracting billing/SLA chapters, while **regressing 2 tasks** (`T-023`, `T-024`) where `Llama-3.3-70B` copied `240` from the policy heading `"POL-SLA-02 ... >= 240 Minutes"` into `sla_minutes` instead of `120`.

### Lever 2: Async Concurrent Micro-Batching (`src/cost_sprint/pipeline.py`)

Sequential dispatch leaves 90%+ of wall-clock time idle waiting on network RTT and remote prefill/decode queues. Stage 2 keeps Stage 1's exact `prefix_key` sorting and prompts, and increases bounded concurrency to `asyncio.Semaphore(10)` to saturate available throughput without triggering upstream 429 bursts.

**Measured impact (Stage 1 → Stage 2):**
- 50-task batch wall-clock time fell **8.29x vs Stage 1** (`80.89 s → 9.76 s`) and **11.53x cumulatively vs Stage 0** (`112.52 s → 9.76 s`; throughput `0.444 → 5.122 req/s`).
- Real upstream KV prefix cache hit rate rose from **13.4%** to **39.5%**. Because Stage 2 executed immediately after Stage 1 warmed identical prefixes on the same endpoints, this lift is confounded by stage ordering as well as concurrency.
- Live HF cost rose slightly (`$0.000655 → $0.000690/req`, `+5.3%`) despite tripled cache hits because HF Router's dynamic upstream provider mix varied more than the KV cache discount; meanwhile, the token-normalized enterprise equivalent fell `$0.00446 → $0.00369/req`.
- Exact accuracy dropped 1 task (`90.0% → 88.0%`, `T-041` flipped pass → fail on identical `temperature=0.0` prompts), illustrating non-zero live inference variance across backend slots.

### Lever 3: Zero-Leakage Complexity Routing (`src/cost_sprint/router.py`)

Our 50-task benchmark suite was intentionally constructed with a **70/30 routine/complex workload mix** (`35/50` single-policy routine tickets vs `15/50` multi-clause precedence, proration, or legal/regulatory exception tickets).

`classify_complexity()` operates strictly on production runtime inputs (`ticket_text` and CRM `metadata`) — never inspecting dataset labels (`complexity`, `category`, `expected`):

- **Routine (`fast_8b`):** Single retrieved domain, zero compliance/legal CRM flags, no dual-control threshold proximity, no override/proration cues → routed to `meta-llama/Llama-3.1-8B-Instruct` (`$0.05/1M` input, `$0.08/1M` output, `$0.025/1M` cached input).
- **Complex (`flagship`):** Multi-domain match, `sanctions_flag`, `active_litigation_hold`, `breach_reported`, `audit_freeze_active`, `has_hipaa_baa`, cumulative 90-day credits approaching `$5,000`, single-ticket request `> $2,500`, Enterprise Plus outage cap, or explicit legal/override textual cues → routed directly to the flagship reasoning model.

*Design caveat:* Because the router and retriever were authored alongside this 50-task suite (with regexes hardened on named failure cases), the 50/50 routing match represents in-sample fit rather than held-out generalization, and both components fail open (no match defaults to `fast_8b` / `triage`). Production rollouts require a held-out paraphrase/adversarial eval set and retrieval-recall tracking.

### Lever 4: Schema & Business-Invariant Escalation Guard + Complex-Tier Model Selection

Every fast-tier (`8B`) response passes through two runtime gates before acceptance:
1. **Strict Pydantic v2 schema validation** (`DecisionOutput` with `extra="forbid"`, enum validation, `POL-XXX-NN` regex, non-negative bounds).
2. **Deterministic business-invariant guard (`check_runtime_invariants`):** Flags low confidence (`< 0.70`), non-monetary decisions carrying non-zero amounts, monetary approvals carrying `$0`, or dual-control breaches (`> $2,500` single ticket or `> $5,000` rolling 90-day cumulative). Any failure automatically triggers a **1x escalation** to the flagship model.

**Observed live behavior of escalation:** Across all 300 live calls, `escalation_count` was **0** — every parsed 8B output reported `confidence = 1.0` even when wrong, and none of the 4 Stage 4 routine misses violated the coarse dual-control invariants. Consequently, the 1x escalation mechanism is verified offline via unit/integration tests (`tests/integration/test_pipeline_offline.py`), not exercised in the live run. Notably, in Stage 4b (where escalation was disabled), `T-039`, `T-041`, and `T-042` would have triggered invariant/schema escalation had the guard been active.

**Critical Live Discovery (Stage 3 vs Stage 4):**
- In **Stage 3**, routing complex tasks to `Llama-3.3-70B-Instruct` (`c=1`) achieved `9.11x` live cost reduction (`$0.000247/req`), **but dropped overall accuracy to 84.0% (`-4.0 pp`)** because `Llama-3.3-70B` missed 4 complex arithmetic/cap tasks (`T-036`, `T-038`, `T-041`, `T-042`). `cost-sprint gate` rejected Stage 3 (`FAIL_QUALITY_REGRESSION`).
- In **Stage 4**, selecting `Qwen/Qwen2.5-72B-Instruct` (`$0.36/1M` input, `$0.40/1M` output) as the complex-tier reasoning model under `c=10` solved **15/15 (100.0%)** complex tasks:
  - **Live HF Cost:** `$0.000186 / req` (**12.10x cheaper** than observed baseline; **16.63x cheaper** vs a uniform `$0.72/1M` baseline).
  - **Where Stage 4's dollars and cache hits actually went:** `Llama-3.1-8B` (35 tasks) cost `$0.001545` (`$0.0000442/task`, `16.6%` of spend) with **`59.3%` cached tokens** (`20,992 / 35,413`). `Qwen2.5-72B` (15 tasks) cost `$0.007742` (`$0.0005161/task`, **`83.4%` of spend**) with **`0.0%` cached tokens** (`0 / 19,534`). Thus, the 8B KV cache discount contributed `~$0.0005` (`~5.6%` of Stage 4 spend, or `~0.5%` of total savings); **prompt compaction (`-74.2%`) and routing/model swap drove >99% of the cost savings**.
  - **Batch Throughput vs Per-Request Tail Latency:** Wall-clock time dropped **10.67x** (`112.52 s → 10.54 s`, `4.74 req/s`). Per-request `p50` dropped `49.4%` (`1,748 → 884 ms`), while `p95` dropped only `15.2%` (`5,265 → 4,464 ms`, higher than Stage 2's `3,352 ms` and Stage 3's `2,717 ms`) because Qwen-72B complex calls averaged `4,153 ms` (vs `3,038 ms` baseline). Per-task timing starts inside `asyncio.Semaphore`, so semaphore queue wait is excluded from per-task `latency_ms` (though included in total `wall_clock_seconds`).
  - **Exact Accuracy:** **`92.0%`** (`46/50`, Wilson 95% CI `81.2–96.8%`, `+4.0 pp` vs baseline), **100.0%** schema validity.

---

## 3. Dual Cost Accounting & Workload Sensitivity

Every live request records two cost figures (`src/cost_sprint/pricing.py`):
1. **Live HF Router Cost (`live_hf_cost_usd`):** Extracted verbatim from `usage.cost` (or `usage.cost_details.upstream_inference_cost`) returned by `https://router.huggingface.co/v1/chat/completions`. Because HF Router dynamically selects among upstream providers for `Llama-3.3-70B` without surfacing the provider name in `client.py`, Stage 0's implied rate varied `~7x` (`$0.000452–$0.003105/req`, effective `$0.524/1M`). Stage 4 billed cleanly at reference rates (`$0.05/1M` 8B, `$0.36/1M` Qwen).
2. **Enterprise Normalized Equivalent (`enterprise_cost_usd`):** Computed deterministically from exact live `(prompt_tokens, cached_tokens, completion_tokens)` across three published cloud API list tiers (90% cache read discount):
   - `meta-llama/Llama-3.3-70B-Instruct` (Sonnet-class): `$3.00` input / `$0.30` cached / `$15.00` output per 1M tokens.
   - `Qwen/Qwen2.5-72B-Instruct` (Mid-flagship tier): `$2.50` input / `$0.25` cached / `$10.00` output per 1M tokens.
   - `meta-llama/Llama-3.1-8B-Instruct` (Haiku/Nova-class): `$0.25` input / `$0.025` cached / `$1.25` output per 1M tokens.
   - Under this 3-tier card, Stage 4 reduces normalized enterprise cost **9.44x** (`$0.01424 → $0.00151/req`). Holding a **single constant flagship card (`$3.00 / $15.00`)** for both Llama-70B and Qwen-72B yields `$0.00188/req` (**7.57x** cut). Both enterprise equivalents are below the `10x` live HF gate threshold.

### Complex-Traffic Share Sensitivity (Using Measured Stage 4 Tier Costs)

At Stage 4's measured per-request costs (`$0.0000442` routine 8B, `$0.0005161` complex Qwen-72B), the blended cost is `c(p) = (1 - p) * $0.0000442 + p * $0.0005161`:

| Complex Share (`p`) | Blended Stage 4 HF \$/req | Cost Cut vs Stage 0 (`$0.002248`) | Meets `>= 10x` Target? |
| ---: | ---: | ---: | --- |
| 10% | `$0.000091` | **24.60x** | Yes |
| 20% | `$0.000139` | **16.22x** | Yes |
| **30% (benchmark)** | **`$0.000186`** | **12.10x** | **Yes** |
| **38.3% (break-even)** | **`$0.000225`** | **10.00x** | **Threshold** |
| 50% | `$0.000280` | **8.02x** | No |

---

## 4. Statistical Power & Economic Error Analysis

At `n=50` on a single run, binomial uncertainty is wide:
- **Stage 0 (`44/50 = 88.0%`):** Wilson 95% CI `76.2–94.4%`
- **Stage 4 (`46/50 = 92.0%`):** Wilson 95% CI `81.2–96.8%` (paired vs Stage 0: 6 fixed, 4 broken, exact McNemar `p ≈ 0.75` — `+4.0 pp` is within single-run noise)
- **Stage 4b (`40/50 = 80.0%`):** Wilson 95% CI `67.0–88.8%` (paired vs Stage 0: 3 fixed, 7 broken, exact McNemar `p ≈ 0.34`)
- **Complex tier (`n=15`):** Stage 4 Qwen-72B (`15/15 = 100.0%`, CI `79.6–100.0%`) vs Stage 4b 8B (`9/15 = 60.0%`, CI `35.7–80.2%`) is statistically significant (paired exact McNemar `p ≈ 0.03`).

**FinOps Error-Dollar Trade-Off:** On routine task `T-022`, `Llama-3.1-8B` misclassified `POL-SLA-01` (10% = `$125.00`) as `POL-SLA-02` (25% = `$312.50`) with `confidence = 1.0`, passing every coarse invariant. That single **`$187.50` overpayment** equals the live HF inference savings (`$0.002062/req`) on **`~91,000` requests**. In a real Stripe/Databricks/DoorDash billing pipeline, inference savings only net positive when paired with deterministic post-checks: deriving `(routing_queue, approval_level, sla_minutes)` directly from a `policy_code` lookup table (which immediately eliminates `T-023`, `T-024`, and `T-040`) and verifying credit math deterministically against `monthly_fee_usd` and `downtime_minutes`.

---

## 5. Failure Modes & Production Mitigations

| Failure Mode | Observed Evidence | Current Safeguard & Production Hardening Path |
| --- | --- | --- |
| **Blind small-model over-optimization** | Stage 4b dropped complex accuracy to `60.0%` (`9/15`: `T-036`, `T-038`, `T-039`, `T-040`, `T-041`, `T-042`). Schema validity (`98.0%`) met the floor; gate blocked strictly on accuracy (`-8.0 pp`). | Deterministic complexity router + `cost-sprint gate` (`exit 1` on regression); add per-segment accuracy floors (routine + complex separately) so complex gains cannot mask a routine dip (`91.4% → 88.6%`). |
| **Compact-prompt heading interference** | `T-023` and `T-024` passed in Stage 0 but failed in Stages 1–4 on **both** 70B and 8B (`sla_minutes=240` copied from `"POL-SLA-02 ... >= 240 Minutes"`). | Disambiguate policy titles and derive fixed policy tuples (`routing_queue`, `approval_level`, `sla_minutes`) deterministically from `policy_code` instead of asking the LLM to repeat lookup constants. |
| **8B silent high-confidence arithmetic slips** | `T-012` (`POL-BIL-02` vs `POL-BIL-01`) and `T-022` (`$312.50` vs `$125.00`, `$187.50` overpayment) returned `confidence=1.0`, bypassing `check_runtime_invariants`. | Replace self-reported confidence thresholds with deterministic credit/threshold verification and track **wrong-dollars per 1M requests** alongside inference `$/1M`. |
| **HF Router multi-provider pricing variance** | Stage 0 (`c=1`, `0%` cached) varied `~7x` (`$0.000452–$0.003105/req`), and Stage 2 live cost rose `5.3%` despite `39.5%` cache hits. | Record exact `usage.cost` AND fixed-rate enterprise equivalents; in production benchmarks, pin upstream providers, log provider ID per attempt, and run 3–5 replicates with randomized stage order. |
| **Substring false-positive domain matching & open-fail routing** | Initial keyword checks matched `"vat"` inside `"elevated"` (`T-007`) and `"hipaa"` inside `"no HIPAA rider"` (`T-025`). | Word-boundary regexes (`\bvat\b`) + authoritative CRM booleans (`has_hipaa_baa is True`); harden with a held-out paraphrase/adversarial eval suite and retrieval-recall telemetry. |
| **Offline CI gate replay scope** | `cost-sprint gate` in GitHub Actions replays committed `results.json` offline (zero secrets) rather than calling live LLMs on every PR. | Documented transparently as recorded-results replay; in production CI, pair offline trace/hash verification with nightly live golden-suite runs against pinned endpoints. |
