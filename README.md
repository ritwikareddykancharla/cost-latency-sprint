# Cost & Latency Sprint

**Design:** [doc/system_design.md](doc/system_design.md) · **API & CLI:** [doc/api.md](doc/api.md) · **Staff Review:** [doc/fable52_review.md](doc/fable52_review.md)

A 4-stage LLM cost and latency optimization sprint executed end-to-end against live Hugging Face Inference Router endpoints on an enterprise compliance and support triage pipeline. Starting from a slow, uncached flagship baseline (**\$0.002248 / request**, **112.52 s** batch wall clock for 50 tickets, **88.0%** exact accuracy), the combined sprint cuts live HF inference cost by **12.10x** (**\$0.000186 / request** — *"this costs \$0.000186 per request"*; **9.44x** normalized 3-tier enterprise rate card, **7.57x** constant-flagship enterprise card), accelerates 50-task batch wall-clock throughput by **10.67x** (**10.54 s**; per-request `p50` `-49.4%`, `p95` `-15.2%`), lifts real upstream KV prefix cache hits from **0.0%** to **38.2%** (`59.3%` on the 8B routine tier, `0.0%` on Qwen-72B), and reaches **92.0%** exact accuracy (**+4.0 pp** vs baseline, `100.0%` on complex multi-clause tasks, `100.0%` Pydantic schema validity — noting `+4.0 pp` is 2 net tasks and within single-run noise at `n=50`).

A deliberately over-optimized control stage (`stage_4b_unchecked_8b`, blindly routing 100% of traffic to 8B with escalation disabled) cuts live cost 46.46x to \$0.000048/request — and is **automatically rejected (`exit 1`)** by the CI quality gate on accuracy regression when complex-task accuracy collapses to **60.0%** (`9/15`; **80.0%** overall, **-8.0 pp** vs baseline; `98.0%` schema validity met the `>= 98.0%` floor).

- **50-task deterministic labeled evaluation suite** ([`bench/data/tasks_50.jsonl`](bench/data/tasks_50.jsonl)): designed with a 70/30 workload mix — 35 routine structured tickets (`tier1_triage`, `invoice_extraction`, `sla_classification`, `refund_lookup`) + 15 complex multi-clause conflict & legal exception tickets (`policy_conflict`, `legal_exception`), scored deterministically on 6 exact fields (`decision`, `routing_queue`, `approval_level`, `sla_minutes`, `policy_code`, `monetary_impact_usd`) plus strict Pydantic v2 JSON schema validity.
- **~4.0k-token Enterprise Compliance & Support Handbook** ([`src/cost_sprint/handbook.py`](src/cost_sprint/handbook.py)): 16 KB across 6 policy chapters (`POL-TRG`, `POL-BIL`, `POL-SLA`, `POL-REF`, `POL-CMP`, `POL-LEG`), a 7-level Global Precedence Hierarchy (OFAC Sanctions > Litigation Hold > Data Breach > HIPAA BAA Rider > \$5k Cumulative Dual-Control > B2B MSA > Standard Policy), and operational appendices (`4,176` avg baseline prompt tokens).
- **Four composable optimization levers** ([`src/cost_sprint/retriever.py`](src/cost_sprint/retriever.py), [`src/cost_sprint/router.py`](src/cost_sprint/router.py), [`src/cost_sprint/pipeline.py`](src/cost_sprint/pipeline.py)):
  1. **Compact Policy Retrieval + Canonical Prefix Caching**: strips per-request dynamic system headers, freezes byte-identical canonical domain prefixes (prefix-sorted from Stage 1 onward), and injects only the relevant handbook chapter(s) (`4,176 → 1,078` avg prompt tokens, `-74.2%`).
  2. **Async Concurrent Micro-Batching (`c=10`)**: dispatches prefix-sorted tasks under `asyncio.Semaphore(10)`, cutting 50-task wall-clock time **8.29x** vs Stage 1 (`80.89 s → 9.76 s`) and **11.53x** cumulatively vs Stage 0 (`112.52 s → 9.76 s`).
  3. **Deterministic Complexity Routing + 1x Escalation Guard**: inspects only runtime ticket text and CRM metadata (zero ground-truth label leakage) to route routine single-policy tickets (`35/50`) to `meta-llama/Llama-3.1-8B-Instruct` (`$0.05/1M` input) and complex multi-clause tickets (`15/50`) to `Qwen/Qwen2.5-72B-Instruct` (`$0.36/1M` input), backed by strict Pydantic + dual-control invariant checks with automatic 1x escalation on failure (`escalation_count = 0` in the 300 live calls; escalation execution is verified offline in unit/integration tests).
  4. **Recorded-Results CI Quality & Cost Gate (`cost-sprint gate`)**: offline replay gate over `bench/results/results.json` enforcing zero accuracy regression (`>= baseline`), `>= 98%` schema validity, and `>= 10x` live HF cost reduction on Stage 4 (`exit 0` PASS, `exit 1` FAIL_QUALITY_REGRESSION, `exit 2` FAIL_COST_TARGET).
- **Static + FastAPI Editorial Blueprint Dashboard** ([`ui/index.html`](ui/index.html) + [`ui/data/`](ui/data/) + [`src/cost_sprint/server.py`](src/cost_sprint/server.py)): Warm Paper Blueprint UI loading strictly relative static paths (`./data/results.json`, `./data/traces.json`, `./architecture.svg`), featuring an animated 5-stage waterfall flow, zoomable Excalidraw architecture, 50-task Stage 0 vs Stage 4 vs Stage 4b trace comparator, 50×6 pass/fail matrix, and client-side monthly volume ROI calculator (`10k → 10M` req/mo) — works identically on AWS CloudFront/S3 or local FastAPI.

**All HF Router costs, token counts, cached tokens, latencies, and per-task outputs were recorded live against `https://router.huggingface.co/v1/chat/completions` (300 live completions across 6 stages). The Enterprise Normalized column deterministically applies published cloud API list rates to those exact live token counts.**

## Architecture

![Architecture: 4-Stage Cost and Latency Optimization Pipeline with Prefix Caching, Async Micro-Batching, Complexity Routing, and Blocking CI Gate](doc/architecture.svg)

- Editable source: [`doc/architecture.excalidraw`](doc/architecture.excalidraw) (generated by [`doc/make_architecture.py`](doc/make_architecture.py))
- System design, statistical caveats & trade-offs: [`doc/system_design.md`](doc/system_design.md)
- CLI & HTTP API reference: [`doc/api.md`](doc/api.md)
- Staff FinOps / AI Platform Review (Pass 1 & Pass 2): [`doc/fable52_review.md`](doc/fable52_review.md)

## Live 6-Stage Sprint Results (50 Tasks × 6 Stages = 300 Live Calls)

Recorded `2026-12-09T06:52:12Z` against `https://router.huggingface.co/v1/chat/completions` (`temperature=0.0`). Source of truth: [`bench/results/results.json`](bench/results/results.json); full per-request traces (300 rows): [`bench/results/live_sprint_traces.jsonl`](bench/results/live_sprint_traces.jsonl).

| Stage | Models & Concurrency | Live HF \$/req | HF Cost Cut | Ent. Equiv. \$/req | Wall Clock (50 tasks) | Speedup | p50 / p95 ms | Avg Prompt Tok | Cached Tok % | Exact Acc (Routine / Complex) | Wilson 95% CI | Schema % | CI Gate |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| `stage_0_baseline` | `Llama-3.3-70B` (`c=1`) | `$0.002248` | **1.00x** | `$0.01424` | 112.52 s | 1.00x | 1,748 / 5,265 | 4,176 | 0.0% | 88.0% (91.4% / 80.0%) | 76.2–94.4% | 100.0% | `BASELINE` |
| `stage_1_prefix_cache_compact` | `Llama-3.3-70B` (`c=1`) | `$0.000655` | **3.43x** | `$0.00446` | 80.89 s | 1.39x | 1,019 / 3,982 | 1,078 | 13.4% | 90.0% (94.3% / 80.0%) | 78.6–95.7% | 100.0% | `PASS` |
| `stage_2_async_batching` | `Llama-3.3-70B` (`c=10`) | `$0.000690` | **3.26x** | `$0.00369` | **9.76 s** | **11.53x** | 1,542 / 3,352 | 1,073 | **39.5%** | 88.0% (94.3% / 73.3%) | 76.2–94.4% | 100.0% | `PASS` |
| `stage_3_complexity_routing` | `8B` (35) + `70B` (15) (`c=1`) | `$0.000247` | **9.11x** | `$0.00160` | 55.96 s | 2.01x | 743 / 2,717 | 1,082 | 39.2% | 84.0% (88.6% / 73.3%) | 71.5–91.7% | 100.0% | `FAIL_QUALITY_REGRESSION` |
| **`stage_4_full_sprint`** | **`8B` (35) + `Qwen-72B` (15) (`c=10`)** | **`$0.000186`** | **12.10x** | **`$0.00151`** | **10.54 s** | **10.67x** | **884 / 4,464** | **1,099** | **38.2%** | **92.0% (88.6% / 100.0%)** | **81.2–96.8%** | **100.0%** | **`PASS` (`exit 0`)** |
| `stage_4b_unchecked_8b` | `Llama-3.1-8B` (50, no esc) (`c=10`) | `$0.000048` | 46.46x | `$0.00028` | 3.83 s | 29.41x | 662 / 910 | 1,084 | 53.9% | **80.0% (88.6% / 60.0%)** | 67.0–88.8% | 98.0% | **`FAIL_QUALITY_REGRESSION` (`exit 1`)** |

### Cost-Per-Request Proof ("This Costs \$0.000186 per Request")

- **Stage 0 total spend (50 live requests):** `$0.112409` → **`$0.002248 / request`** (`$2,248.20 / 1M` on HF Router; `$14,235.60 / 1M` at normalized enterprise Sonnet-tier list pricing).
- **Stage 4 total spend (50 live requests):** `$0.009287` → **`$0.000186 / request`** (`$185.70 / 1M` on HF Router — **saving \$2,062.50 per million requests**, a **12.10x** live cost cut; `$1,507.70 / 1M` under the 3-tier enterprise rate card — **saving \$12,727.90 / 1M**, **9.44x** cut; or `$1,880.42 / 1M` holding a constant `$3/$15` flagship rate card across Llama-70B and Qwen-72B — **7.57x** cut).
- **Stage 4 model spend & cache split (verbatim from `live_sprint_traces.jsonl`):**
  - 35 routine tasks on `meta-llama/Llama-3.1-8B-Instruct`: **`$0.001545` total** (`$0.0000442 / task`, **16.6%** of Stage 4 spend), **`59.3%` cached tokens** (`20,992 / 35,413`).
  - 15 complex multi-clause tasks on `Qwen/Qwen2.5-72B-Instruct`: **`$0.007742` total** (`$0.0005161 / task`, **83.4%** of Stage 4 spend), **`0.0%` cached tokens** (`0 / 19,534`), achieving **15/15 (100.0%)** exact match (Wilson 95% CI: `79.6–100.0%`).
  - Because Qwen-72B had `0` cached tokens on all 15 calls, Stage 4's `38.2%` cache hit rate came **100% from 8B**, worth `~$0.0005` (`~5.6%` of Stage 4 spend). The primary cost drivers were **prompt compaction (`-74.2%` tokens)** and **complexity routing + cheaper flagship swap**.

### What Each Stage Actually Proved (Observed Live Outcomes & Regressions)

1. **Stage 0 → Stage 1 (Context Compaction + Canonical Prefix):** Removing the cache-busting per-request header, prefix-sorting tasks, and retrieving only relevant policy sections cut average prompt tokens **74.2%** (`4,176 → 1,078`), dropped live cost **3.43x**, and netted **+2.0 pp** (`88.0% → 90.0%`, `+1` task): compaction **fixed 3 tasks** (`T-014`, `T-016`, `T-026`) by stripping distracting chapters, but **regressed 2 tasks** (`T-023`, `T-024`) where `Llama-3.3-70B` copied `240` from the policy heading `"POL-SLA-02 ... >= 240 Minutes"` into `sla_minutes` instead of `120`.
2. **Stage 1 → Stage 2 (Async Concurrent Micro-Batching `c=10`):** Stage 1 already sorted by `prefix_key`; increasing concurrency to `asyncio.Semaphore(10)` cut batch wall-clock time **8.29x vs Stage 1** (`80.89 s → 9.76 s`, **11.53x** cumulative vs Stage 0; `0.44 → 5.12 req/s`). Upstream KV cache hits jumped `13.4% → 39.5%`, though Stage 2 ran immediately after Stage 1 warmed the same prefixes (confounding concurrency with stage order), and live HF cost rose `5.3%` (`$0.000655 → $0.000690/req`) because HF Router's dynamic multi-provider pricing variance exceeded the KV cache discount. At `temperature=0.0` on identical prompts, `T-041` flipped pass → fail between Stage 1 and Stage 2, illustrating live inference variance.
3. **Stage 3 Caught a Real Regression (`FAIL_QUALITY_REGRESSION`):** Pairing `Llama-3.1-8B` (35 routine, `31/35 = 88.6%`) with `Llama-3.3-70B` (15 complex, `11/15 = 73.3%`) cut live cost 9.11x (`$0.000247/req`) but dropped accuracy to **84.0%** (`-4.0 pp` vs Stage 0). `Llama-3.3-70B` missed the \$2,500 HIPAA BAA cap (`T-036`, `T-038`), cumulative \$5k VAT escalation (`T-041`), and B2B ETF proration (`T-042`). Replaying `results.json` via `cost-sprint gate` flags it with `exit 1`.
4. **Stage 4 Combined All Levers with Qwen-72B (`PASS`, `exit 0`):** Swapping the complex tier to `Qwen/Qwen2.5-72B-Instruct` (`$0.36/1M` input) solved **15/15 (100.0%)** complex multi-clause tasks, bringing overall accuracy to **92.0%** (`+4.0 pp` vs baseline; 6 fixed / 4 broken) with **12.10x** live HF cost reduction and **10.67x** batch wall-clock speedup. Of the 4 remaining Stage 4 misses, **only `T-012` and `T-022` are 8B-specific routine errors**; **`T-023` and `T-024` are compact-prompt regressions** that also failed on `Llama-3.3-70B` in Stages 1–2. Routine accuracy dipped slightly (`32/35 = 91.4% → 31/35 = 88.6%`), masked in the overall score by the complex-tier jump.
5. **Stage 4b Proved Why Unchecked Cost-Cutting Fails (`REJECTED`, `exit 1`):** Blindly routing all 50 tasks to `Llama-3.1-8B-Instruct` with escalation disabled dropped live cost 46.46x (`$0.000048/req`), but complex accuracy crashed to **60.0% (`9/15`)** across **6 complex failures**: `T-036` and `T-038` (wrongly denied valid HIPAA BAA short-notice credits), `T-039` (`DENY_REFUND` with non-zero `$1,400`), `T-040` (`sla_minutes=240` vs `60`), `T-041` (approved a `$5,400` cumulative dual-control violation), and `T-042` (`json_decode_error:Extra data`). Schema validity landed at `98.0%` (meeting the `>= 98.0%` threshold), so `cost-sprint gate` rejected Stage 4b **strictly on accuracy (`-8.0 pp`)** with `exit 1`.

### Methodology Caveats & FinOps Rigor (Staff Review Findings)

- **HF Router baseline provider variance:** Stage 0 (`c=1`, `0%` cached, prompts `4,133–4,230` tokens) varied `~7x` per request (`$0.000452–$0.003105`; effective blended rate `$0.524/1M` vs `$0.72/1M` reference) because HF Router dynamically routes `Llama-3.3-70B` across upstream providers (and `client.py` does not record the upstream provider ID). Stage 4 billed cleanly at reference rates (`$0.05/1M` 8B, `$0.36/1M` Qwen). Against a uniform `$0.72/1M` baseline (`$0.003089/req`), Stage 4 is a **16.63x** cut; against the observed blended baseline it is **12.10x**; against the normalized 3-tier enterprise card it is **9.44x** (`7.57x` if Qwen and Llama-70B share one `$3/$15` flagship card).
- **Statistical power (`n=50`, single run):** Stage 4 vs Stage 0 has 6 fixed and 4 broken tasks (exact McNemar `p ≈ 0.75`), meaning `+4.0 pp` is within single-run sampling noise. The statistically significant separation in this run is complex-tier **Qwen-72B vs 8B (`15/15` vs `9/15`, paired exact McNemar `p ≈ 0.03`)**.
- **Batch throughput vs per-request tail latency:** `10.67x` measures 50-task batch wall-clock throughput (`112.52 s → 10.54 s`). Per-request `p50` fell `49.4%` (`1,748 → 884 ms`), while `p95` fell only `15.2%` (`5,265 → 4,464 ms`) and rose vs Stage 2 (`3,352 ms`) and Stage 3 (`2,717 ms`) because Qwen-72B complex calls averaged `4,153 ms` (vs `3,038 ms` baseline) and per-task timing starts inside the semaphore (excluding queue wait).
- **Zero live escalations & error-dollar economics:** `escalation_count = 0` across all 300 live calls; 8B returned `confidence = 1.0` even on wrong answers, so the 1x escalation path is validated offline in tests (`tests/integration/test_pipeline_offline.py`). Critically, on `T-022`, one silent 8B error overpaid an SLA credit by **`$187.50`** (`$312.50` vs `$125.00`) — outweighing inference savings on **`~91,000` requests** (`$0.002062/req`). Production FinOps therefore pairs tiered routing with deterministic `policy_code` lookup tables (`queue`, `approval_level`, `sla_minutes`) and arithmetic checks.
- **Workload mix sensitivity:** At measured Stage 4 tier costs (`$0.0000442` routine / `$0.0005161` complex), Stage 4 stays above the `>= 10x` live HF reduction target up to **38.3% complex share**; above that mix, flagship spend dominates.

## Quickstart

Requires [uv](https://docs.astral.sh/uv/) and Python 3.12+.

```bash
uv sync --extra dev
uv run ruff check src tests bench doc/make_architecture.py
uv run pytest -v                                                # 15 offline unit & integration tests

# Inspect recorded live sprint scorecard
uv run cost-sprint summary

# Deterministic recorded-results CI gate replay (same checks GitHub Actions runs)
uv run cost-sprint gate --stage stage_4_full_sprint             # PASS -> exit 0
uv run cost-sprint gate --stage stage_4b_unchecked_8b           # FAIL_QUALITY_REGRESSION -> exit 1

# Launch the FastAPI Cost vs. Latency vs. Quality dashboard at http://127.0.0.1:8000/
uv run cost-sprint serve --host 127.0.0.1 --port 8000
```

### Running Live Benchmarks (requires `HF_TOKEN`)

```bash
export HF_TOKEN=hf_...                                          # never commit tokens
uv run cost-sprint bench                                        # 300 live HF Router calls (~4.5 min)
```

### Docker

```bash
docker compose up --build dashboard                             # serves UI + API on :8000
```

## Repository Layout

```text
cost-latency-sprint/
├── .github/workflows/ci.yml        # Offline ruff + pytest + recorded-results Stage 4 PASS / Stage 4b REJECT gate
├── bench/
│   ├── data/generate_dataset.py    # Deterministic 50-task dataset builder (35 routine + 15 complex)
│   ├── data/tasks_50.jsonl         # Labeled golden evaluation suite
│   ├── run_sprint.py               # Live 6-stage benchmark runner
│   └── results/
│       ├── results.json            # Exact measured metrics for Stages 0–4 + Stage 4b
│       └── live_sprint_traces.jsonl # 300 live per-request traces (cost, tokens, cache, diffs)
├── doc/
│   ├── architecture.excalidraw     # Editable Excalidraw source
│   ├── architecture.svg            # Rendered SVG architecture diagram
│   ├── system_design.md            # Optimization mechanics, statistical caveats, FinOps trade-offs
│   ├── api.md                      # CLI & FastAPI HTTP API specification
│   └── fable52_review.md           # Staff FinOps / AI Platform Manager review (Pass 1 + Pass 2)
├── src/cost_sprint/
│   ├── handbook.py                 # ~4.0k-token (16 KB) 6-chapter Enterprise Compliance Handbook
│   ├── retriever.py                # Word-boundary domain retriever + canonical prefix builder
│   ├── router.py                   # Zero-leakage complexity router + dual-control invariant guard
│   ├── client.py                   # Async httpx HF Router client with retries & exact usage.cost
│   ├── pricing.py                  # Live HF cost extractor + 3-tier normalized enterprise rate cards
│   ├── evaluator.py                # Deterministic 6-field exact scorer + recorded-results CI gate
│   ├── pipeline.py                 # 6-stage sprint runner + prefix-sorted async micro-batching
│   ├── server.py                   # FastAPI dashboard & REST API (also serves static ./data/*)
│   └── cli.py                      # `cost-sprint` CLI entrypoint
├── tests/
│   ├── unit/                       # Handbook, retriever, router, invariants, pricing, dataset tests
│   └── integration/                # Offline 6-stage pipeline + escalation + FastAPI + CLI tests
└── ui/
    ├── index.html                  # Warm Paper Editorial Blueprint dashboard (100% static-compatible)
    ├── architecture.svg            # Bundled Excalidraw SVG for static hosting
    ├── architecture.excalidraw     # Downloadable Excalidraw source for static hosting
    └── data/
        ├── results.json            # Static copy of recorded 6-stage metrics
        └── traces.json             # Static 50-task + 300-trace bundle for client-side workbench
```
