# Claude Fable 5.2 Staff FinOps / AI Platform Review (`cost-latency-sprint`)

- **Reviewer Persona:** Staff FinOps / AI Platform Hiring Manager (Stripe / Databricks / DoorDash)
- **Model:** `claude-fable-5-2[1m]` via Claude CLI (`--no-session-persistence`)
- **Scope:** Full trace forensics against `bench/results/results.json` & `bench/results/live_sprint_traces.jsonl` (300 live completions), documentation (`README.md`, `doc/system_design.md`, `doc/api.md`), source code (`src/cost_sprint/`), CI workflow, and static UI (`ui/index.html` + `ui/data/`).

---

# Pass 1 Technical Review: `cost-latency-sprint`

**Verdict: lean no-hire signal as written, strong hire signal if the P0s are fixed.** The arithmetic is clean: nearly every headline number reproduces from `results.json` and the 300 traces. The problem is causal attribution. Several claims about *why* the numbers moved are contradicted by the repo's own traces, and the headline 12.10x rests on a baseline whose price varied about 7x per request for identical work.

I re-aggregated `bench/results/live_sprint_traces.jsonl` with `jq` and read the code. I did not run the test suite or the server.

## 1. Technical Accuracy & Numbers Integrity

### What checks out
- All table values in `README.md:34-39` match `results.json`, including 12.10x, 10.67x, 74.2%, 38.2%, the $2,062 and $12,728 per-million savings, and the 9.44x enterprise cut.
- The per-model sums from the traces equal the stage totals.
- "15 offline tests" (`README.md:64`) and "~4.5 min" (`README.md:81`) are correct: 15 `def test_` functions, 273.5 s of summed wall clock.
- The router classified 50/50 tasks in agreement with the ground-truth labels in every stage.

### Discrepancies, most damaging first

**1. The Stage 0 baseline price is not a stable quantity.**
- Stage 0 has zero cached tokens and prompts of 4,133–4,230 tokens, yet per-request cost ranges from $0.00045 to $0.00311.
- The implied 70B rate clusters at roughly $0.70 (17 requests), $0.60 (17), $0.35 (5), $0.25 (9) and $0.10 (2) per 1M tokens.
- The baseline's effective rate is $0.524/1M, against the $0.72 reference in `results.json:13`.
- Stage 4 is priced exactly at reference rates: 8B reproduces to $0.0015453 and Qwen to $0.0077418 from the rate card.
- So the 12.10x is a fixed-price numerator over a lottery denominator. At a uniform $0.72 the baseline is $0.003089/request and the cut is 16.6x; at the cheapest observed rate it is about 2.4x.

**2. The "price jitter" explanation is wrong.**
- `doc/system_design.md:85` and `README.md:52` blame concurrency ("across concurrent slots", "slightly different upstream providers").
- The spread is about 7x, not slight, and it is already present in Stage 0 at `c=1`.
- The provider is never recorded (`client.py:126-138` drops it), so the claim is unverifiable from the artifacts.

**3. "All routine 8B boundary errors" (`README.md:54`, `system_design.md:86`) is false for 2 of 4 misses.**
- T-023 and T-024 (`sla_minutes=240` instead of 120) also fail on Llama-3.3-70B in Stages 1 and 2, and pass in Stage 0.
- That makes them a compact-prompt regression, not a model-size effect. The model copies "240" from the policy title "POL-SLA-02 … >= 240 Minutes" (`handbook.py:75`).
- The README's chosen example of the "8B trade-off boundary" is exactly the failure that is not 8B-specific. Only T-012 and T-022 are.

**4. The Stage 0 → 1 story omits the regressions (`README.md:51`).**
- Compaction fixed T-014, T-016 and T-026 but broke T-023 and T-024.
- "+2.0 pp" is a net of one task.

**5. Stage 4b lists five complex failures but 9/15 means six (`README.md:55`).**
- T-040 (`sla_minutes` 240 vs 60) is missing.
- The 98.0% schema validity is presented as part of the rejection, but 98.0 is not below the 98.0 floor (`evaluator.py:129`). The gate rejected on accuracy only.

**6. The cache-hit attribution to batching is unsupported (`README.md:13,52`, `system_design.md:38,43`).**
- `system_design.md:38` says Stage 2 "adds prefix sorting", but Stage 1 already sorts (`pipeline.py:66`). The only difference is concurrency.
- Stage 2 ran seconds after Stage 1 warmed the same prefixes, so 13.4% → 39.5% is confounded by stage order.
- Cached tokens tripled while HF cost rose 5%, so provider noise exceeds the whole caching effect.
- The comment at `pipeline.py:297` describes a warm-up step that does not exist.

**7. The Stage 4 cache figure hides that Qwen cached nothing.**
- Qwen has 0 cached tokens on 15/15 calls; the 38.2% is all 8B (20,992 of 35,413 tokens, 59.3%).
- Qwen is 83.4% of Stage 4 spend ($0.007742 of $0.009287).
- The 8B cache discount is worth about $0.0005, or 5.6% of the stage. The lever named "Prefix Caching" is really prompt compaction plus a model swap.

**8. The enterprise cut depends on an undocumented third rate card.**
- Docs describe two tiers, Sonnet-class $3/$15 and Haiku-class $0.25/$1.25 (`system_design.md:74`).
- Qwen is priced at $2.50/$10 (`pricing.py:40`). Holding the flagship card constant gives 7.57x, not 9.44x.
- Either way the enterprise figure is below the 10x target; the gate checks HF only (`evaluator.py:137`).

**9. The `/api/simulate` example in `doc/api.md:126-131` is stale.**

| Field | `api.md` | Actual at 1M requests |
| --- | ---: | ---: |
| `monthly_hf_baseline_usd` | 2248.0 | 2248.2 |
| `monthly_hf_stage_usd` | 175.0 | 185.7 |
| `monthly_hf_savings_usd` | 2073.0 | 2062.5 |
| `monthly_enterprise_baseline_usd` | 11000.0 | 14235.6 |
| `monthly_enterprise_stage_usd` | 800.0 | 1507.7 |
| `monthly_enterprise_savings_usd` | 10200.0 | 12727.9 |

**10. Smaller items.**
- `README.md:46`: "~$0.000046/task" is the Stage 3 8B figure. Stage 4 is $0.0000442.
- `README.md:52`: the heading says "Stage 1 → Stage 2" but quotes 11.53x, which is against Stage 0. Batching alone is 80.89 s → 9.76 s, or 8.29x.
- "~3.2k-token handbook" (`README.md:10`, `pipeline.py:52`, `results.json:54`): the handbook is 16,000 bytes and baseline prompts are about 4,180 tokens, so it is closer to 4k.
- `README.md:18`: "Zero simulated … numbers" sits above a table with a computed enterprise column.
- `system_design.md:47`: the 70/30 mix is a dataset construction choice, stated as an empirical fact.

## 2. Architecture, Methodology & FinOps Rigor

**The gate has no statistical power at n=50, single run.**

| Result | Accuracy | Wilson 95% CI |
| --- | ---: | --- |
| Stage 0, 44/50 | 88% | 76.2–94.4% |
| Stage 4, 46/50 | 92% | 81.2–96.8% |
| Stage 4b, 40/50 | 80% | 67.0–88.8% |
| Stage 4 complex, 15/15 | 100% | 79.6–100% |

- Stage 4 vs Stage 0, paired: 6 tasks fixed, 4 broken, exact McNemar p ≈ 0.75. "+4.0 pp" is two tasks.
- Even 4b vs Stage 0 is 3 vs 7 discordant, p ≈ 0.34. The "obviously bad" control is not distinguishable from baseline on the metric the gate uses.
- Qwen vs Llama-70B on complex tasks (15/15 vs 11/15) is p ≈ 0.125. The one solid signal is Qwen vs 8B on complex (15/15 vs 9/15, p ≈ 0.03).
- The traces show the noise directly: Stages 1 and 2 send identical prompts to the same model at `temperature=0.0`, and T-041 flips from pass to fail. Stage 2 passes at exactly +0.0 pp; Stage 3 fails by two tasks.

**The overall-accuracy gate masks a routine-tier regression.**
- Routine accuracy fell from 32/35 to 31/35 between Stage 0 and Stage 4. The complex gain hides it.
- There is no per-segment floor and no cost-weighted error metric.

**The CI gate never runs a model.**
- `cli.py:30-66` re-evaluates aggregates stored in the committed `results.json`.
- A PR that breaks `retriever.py` or `router.py` cannot fail it. "The CI gate flagged it immediately" (`README.md:53`) describes a replay of a static file.
- CI does not check that `results.json` matches the traces or the current prompt and router code.

**The escalation path has zero live evidence.**
- `escalation_count` is 0 in all six stages. The only coverage is one injected malformed-JSON case (`tests/integration/test_pipeline_offline.py:56,131`).
- The `confidence < 0.70` check (`router.py:119`) never fired on the fast tier. Every parsed 8B response reported confidence 1.0, including all 17 wrong ones.
- The guard caught 0 of the 4 real 8B errors in Stage 4. The cost and latency of a second call are not in any number.

**Error cost dwarfs inference savings.**
- On T-022, 8B issued a $312.50 credit instead of $125.00, with confidence 1.0 and inside every invariant.
- That $187.50 overpayment equals the inference savings on about 91,000 requests at $0.002062 each. A Stripe reviewer will ask for dollars of wrong decisions per 1M requests next to dollars of inference.

**Router and retriever are fit to the test set.**
- A 50/50 match on templated data from the same author, with regexes tuned on named test tasks (`system_design.md:83`), is in-sample fit. There is no held-out or paraphrase set.
- Both fail open: no signal routes to 8B (`router.py:105`), and no domain match defaults to triage (`retriever.py:180-181`).
- A retrieval miss is worse than a routing miss, because the model never sees the governing policy and nothing downstream catches it. No retrieval-recall metric exists.
- `router.py:79-86` falls back to `monthly_fee_usd` as the "amount", mixing fees with credits.
- Qwen was picked after 70B failed on these same 50 tasks, which is model selection on the test set.

**The speedup is throughput, not latency.**
- Mean per-request time moved from 2,250 ms to 1,778 ms and p95 from 5,265 ms to 4,464 ms, only 15% better.
- Stage 4 p95 is 64% worse than Stage 3 (2,717 ms) and 33% worse than Stage 2 (3,352 ms).
- Complex tickets got slower: 3,038 ms average at baseline vs 4,153 ms on Qwen. Qwen never ran at `c=1`, so model and concurrency are confounded.
- Timing starts inside the semaphore (`pipeline.py:156,293`), so queue wait is excluded. Retries and backoff are not recorded.
- A p95 on 50 samples is set by the three slowest requests.

**No ablations or mix sensitivity.**
- Stage 0 → 1 changes the header, handbook, user prompt and `max_tokens` (300 → 220) at once.
- Stage 4 cost is 0.7 × $0.0000442 + 0.3 × $0.000516. Above roughly 38% complex share the 10x target fails.

**Half the output is derivable.**
- Each policy in the handbook lists a fixed output tuple for queue, approval level and SLA minutes.
- A lookup keyed on `policy_code` would fix T-023, T-024 and T-040 with no model change.

## 3. UI & Interactive Experience

- **Not actually static.** `README.md:120` calls it static, but `ui/index.html:296,393,415,280` fetch `/api/results`, `/api/simulate`, `/api/traces` and `/doc/architecture.svg` by absolute path. It cannot be hosted on GitHub Pages or opened from disk. A reviewer will not run `uv sync` to look at a dashboard.
- **No error handling.** If `/api/results` fails, the page stays on "Loading live results..." (`index.html:296-298`).
- **The simulator round-trip is unnecessary.** `server.py:124-139` is two multiplications that could run in the browser. The UI also never sends `min_schema_validity_pct` (`index.html:387-392`).
- **The trace inspector hides the diffs that matter.** The last column shows only policy code and dollars (`index.html:434`). T-023 and T-024 render as `POL-SLA-02 ($1500) vs POL-SLA-02 ($1500)` with a MISMATCH badge. `field_matches`, `router_signals` and `rationale` are loaded but never shown.
- **Dead controls.** The "Escalated only" filter and the Esc column are empty for every stage, with no empty state.
- **No task-level comparison.** A 50 × 6 pass/fail grid would show the three most interesting facts at a glance: T-023/T-024 red from Stage 1 on, T-041 flipping between Stages 1 and 2, and the complex block going green only under Qwen.
- **The "waterfall" is a 13-column table plus three bar lists.** There are no incremental deltas. The linear cost scale turns Stages 3, 4 and 4b into slivers (8.3% and 2.2% of the track). The accuracy bars run 0–100 with no baseline marker, so 80% and 92% look alike (`index.html:371`).
- **Latency is shown as wall clock only.** The p95 regression in Stage 4 is not charted.
- **The architecture is a static image.** It sits in a white box on a dark page and does not link stages to their numbers.
- **Minor.** Hard-coded "(50)/(35)/(15)" labels (`index.html:244-246`), trace fields written through `innerHTML` unescaped (`index.html:417-436`), and Stage 3 and 4b share one "REJECTED" badge.

## 4. Prioritized Checklist

### P0: credibility blockers
- [ ] Re-run with a pinned provider per model, record the provider in every attempt, and repeat each stage at least 3–5 times. Report mean ± range.
- [ ] Lead with a fixed-rate-card cost cut. Show the live HF figure as a range (about 2.4x–16.6x by provider mix) or drop it as the headline.
- [ ] Fix `README.md:54` and `system_design.md:86`: T-023 and T-024 are compact-prompt regressions that also fail on 70B.
- [ ] Fix `README.md:51` (the regressions from compaction) and `README.md:55` (add T-040, drop the schema implication).
- [ ] Rewrite the jitter explanation in `README.md:52` and `system_design.md:85`, and the sorting claim in `system_design.md:38`.
- [ ] Regenerate the `doc/api.md:116-132` example from the live endpoint.
- [ ] Add Wilson intervals and a paired test to `results.json` and the README. State plainly that the +4 pp is within noise.
- [ ] Rename the CI step to "recorded-results replay", or add a real offline regression such as recomputing `results.json` from the traces and failing on a stale prompt or router hash.

### P1: methodology and data
- [ ] State that Qwen had 0% cache hits and 83% of Stage 4 spend. Reframe Lever 1 as compaction.
- [ ] Document the Qwen enterprise rate card, or use one flagship card and report 7.57x.
- [ ] Add a `policy_code` lookup for queue, approval and SLA minutes. Disambiguate the POL-SLA-02 title.
- [ ] Replace the self-reported confidence check with deterministic amount checks (credit equals the policy percentage of the monthly fee).
- [ ] Add per-segment gate floors and a wrong-dollars metric.
- [ ] Build a held-out paraphrase and adversarial set for router and retriever. Report routing and retrieval recall.
- [ ] Measure end-to-end latency including queue wait, log retries, and run Qwen at `c=1`.
- [ ] Run cache measurements cold and with randomized stage order. Delete the stale comment at `pipeline.py:297`.
- [ ] Add a complex-share sensitivity table, and fix the smaller README items (`:46`, `:52`, the 3.2k claim, `:18`).

### P2: UI upgrade
- [ ] Make the dashboard truly static: load a bundled JSON by relative path, compute the simulator in the browser, and keep FastAPI optional.
- [ ] Add the 50 × 6 task matrix with a Stage 0 / Stage 4 / Stage 4b drill-down showing per-field diffs, router signals and rationale.
- [ ] Build a real waterfall with per-lever deltas, a log or broken cost axis, a baseline line on accuracy, and a p50/p95 chart.
- [ ] Make the architecture interactive, with each node showing its stage's numbers.
- [ ] Add empty and error states, escape trace text, and derive the filter counts from the data.

---

# Pass 2 Verification: cost-latency-sprint

**Verdict: 9 of 10 Pass 1 items are resolved and every number I rechecked matches the 300 recorded traces.** One item remains (dead review link and stale "~3.2k-token" strings), plus a handful of small UI bugs.

How I checked: I recomputed the claims from `live_sprint_traces.jsonl` and `results.json` with `jq` and hand arithmetic, and read the code. I could not run `pytest`, the gate CLI, or a browser in this session, so test/gate status and visual rendering are unverified. The Pass 1 transcript is not in the repo, so I matched against your list of ten.

## 1. Pass 1 discrepancy audit

| # | Item | Status | Evidence |
|---|---|---|---|
| 1 | Stage 0 provider variance | **RESOLVED** | `README.md:61`, `doc/system_design.md:11,76,116`, `ui/index.html:868,912`. Traces confirm $0.000452–$0.003105, 4,133–4,230 tokens, effective $0.524/1M, and 16.63x vs a uniform $0.72 baseline. |
| 2 | Jitter attribution | **RESOLVED** | No "jitter" wording remains anywhere. The Stage 2 +5.3% cost rise is now attributed to provider mix (`README.md:54`, `system_design.md:41`). Traces are consistent: Stage 1 billed at about 82% of the $0.72 reference, Stage 2 at about 99%. |
| 3 | T-023/T-024 compact-prompt regression | **RESOLVED** | `README.md:56`, `system_design.md:114`, `index.html:894`. Both fail with `sla_minutes=240` vs 120 on 70B (Stages 1–2) and 8B (Stages 3, 4, 4b). |
| 4 | Stage 0→1 regressions | **RESOLVED** | `README.md:53`, `system_design.md:32`, `index.html:1034`. Fixed T-014/016/026, broke T-023/024. |
| 5 | Stage 4b six complex failures + 98.0% floor | **RESOLVED** | `README.md:7,57`, `system_design.md:113`, `index.html:1109`. Traces show T-036/038/039/040/041/042; only T-042 is schema-invalid (49/50). |
| 6 | Stage 1→2 sorting, cache confound, `pipeline.py:297` | **RESOLVED (nit)** | `README.md:54`, `system_design.md:36,40`; the comment at `pipeline.py:297` is corrected. Residue: `pipeline.py:76` still says "Domain-grouped async micro-batching", and `pipeline.py:280` says "back-to-back", which only holds at `c=1`. |
| 7 | Qwen 0% cache / 83.4% spend | **RESOLVED (nit)** | `README.md:47-49`, `system_design.md:67`, `index.html:885`. Traces: $0.007742 of $0.009287, 0/19,534 cached; 8B 20,992/35,413. Nit below. |
| 8 | 3-tier 9.44x and constant-flagship 7.57x | **RESOLVED** | `README.md:5,45,61`, `system_design.md:81`, `index.html:375,868`. Recomputed $1,880.42/1M and 7.57x. |
| 9 | `/api/simulate` numbers | **RESOLVED** | `doc/api.md:123-142` matches `server.py:148-163` arithmetic and the reason string at `evaluator.py:150-152`. |
| 10 | Smaller README items | **REMAINING** | See below. |

**Item 10, still open:**
- **Dead link:** `README.md:3,27,117` and `index.html:952` point to `doc/fable52_review.md`, which does not exist.
- **Premature sign-off:** `index.html:951-956` claims a "Pass 1 + Pass 2" review that "Fixed Every P0/P1 Credibility Blocker" and cites "9 gaps". That was written before Pass 2 ran, and the count conflicts with ten.
- **Stale handbook size:** "~3.2k-token" survives in `pipeline.py:4,52`, `doc/make_architecture.py:56`, both architecture SVGs, and the Stage 0 description in `results.json`. The README and UI say ~4.0k / 4,176.

**Nit on item 7:** `system_design.md:67` and `index.html:885` say compaction and routing drove ">94% of the savings". The cache discount (about $0.0005) is 5.6% of Stage 4 *spend* but only about 0.5% of the *savings*, so the right figure is ">99%".

The other statistics check out: Wilson CIs, McNemar p≈0.75 and p≈0.34, the 38.3% break-even, the $187.50 / ~91,000-request trade-off, the p50/p95 deltas and the 15-test count. The "p≈0.03" for 15/15 vs 9/15 is the paired McNemar value; name the test.

## 2. UI and static portability audit

**Passes:**
- **Static paths:** the only fetches are `./data/results.json` and `./data/traces.json` (`index.html:1681-1682`); `./architecture.svg` and `./architecture.excalidraw` are relative. There are no `/api` calls.
- **Data parity:** `ui/data/results.json` is byte-identical to the bench copy. `traces.json` has 50 tasks and 300 traces, and its cost total and 39 failures match the JSONL.
- **Hardcoded fallbacks:** every static number and `FLOW_STAGES` string I compared matches the JSON. The differences are wording only.
- **Features present:** five-stage waterfall with the red Stage 4b block stamp, 50×6 matrix, three-way six-field inspector, 10k→10M calculator, mix slider, `#B45309` accent, dark-mode toggle.
- **Gate parity:** the client-side gate logic mirrors `evaluator.py`.

**Bugs, from reading the code:**

| Severity | Issue | Location |
|---|---|---|
| Medium | The 5M preset drifts: any later control change recomputes volume from the slider (10^6.70) and shows 5,011,872. | `index.html:1462,1508` |
| Medium | In-bar labels are clipped on the narrow bars (`nowrap` + `overflow:hidden`): Stage 2, 4 and 4b latency, Stage 4b cost. | `index.html:276-277,1570,1586` |
| Medium | "cap: 38.3%" is hardcoded but the minimum-cut input is editable, so the label is wrong for any target other than 10x. | `index.html:1557` |
| Low | The "1M" preset stays highlighted after clicking another volume. | `index.html:768,1460` |
| Low | Mix slider tick labels are evenly spaced but the values are not (30% sits at 40% of the track, 38.3% at 57%). | `index.html:790` |
| Low | Hydration overwrites the gauge line and drops "Const flagship: 7.57×". | `index.html:643,1276` |
| Low | XSS gap: `onclick="selectTask('${escHtml(id)}')"` is not safe in a JS-string context, since `&#39;` decodes back to a quote. Not exploitable with `T-0NN` ids. Numeric fields are also interpolated unescaped. | `index.html:1349` |
| Low | On fetch failure the banner shows, but the stepper still changes titles while the gauges stay on Stage 4 values. One failed file blocks both. | `index.html:1680-1730` |
| Low | FastAPI's fallback `/data/traces.json` omits the counts, so the pill reads "undefined routine / undefined complex". | `server.py:88-92`, `index.html:1330` |
| Low | Dark mode covers the page chrome only: the waterfall SVG stays a light panel, and the theme neither persists nor follows the OS setting. | `index.html:2,531,1150` |
| Low | A missing trace renders as ✕, the same as a mismatch. | `index.html:1344` |
| Nit | Hero and captions credit the full 10.67x to `c=10`; the isolated effect is 8.29x (Stage 1→2). | `index.html:369,462,832` |
| Nit | The `router.py` "source" panel is paraphrased: `meta:compliance_override` is not a real signal and the threshold condition differs. | `index.html:923-931`, `router.py:75,86` |
| Nit | Google Fonts is an external dependency, so "100% static" is slightly overstated. No reduced-motion handling on the 4.8 s auto-advance. | `index.html:7-9,1200` |

**Portability risks:**
- `ui/data/` and `ui/architecture.*` are untracked, and the whole upgrade is uncommitted.
- No script generates `traces.json`.
- CI does not check that the `ui/` copies match `bench/` and `doc/`.

## 3. Updated verdict

**Advance to the loop.** Pass 1's concern was over-claiming; the docs now state the unflattering facts first (noise at n=50, 0% Qwen cache, 7.57x on a constant card, zero live escalations, the $187.50 error). That section is the strongest part of the project. The one thing I would fix before anyone else sees it is the self-declared Pass 2 sign-off pointing at a missing file.

**Fix now (docs/UI, no token needed):**
1. Create `doc/fable52_review.md` or remove the four references, and reword `index.html:951-956`. I could not write files in this session.
2. Replace "~3.2k" in `pipeline.py`, `make_architecture.py` and the regenerated SVGs; fix `pipeline.py:76,280`.
3. Change ">94%" to ">99%" in both places.
4. Fix the 5M drift, the preset highlight, the dynamic cap label, the clipped bar labels and the `onclick` escaping.
5. Commit `ui/data/` and `ui/architecture.*`, add a generator for `traces.json`, and add a CI `cmp` step.

**Needs a live re-benchmark (`HF_TOKEN`):**
1. Three to five replicates with randomized stage order, to separate the cache lift from stage ordering and to tighten the ±10 pp intervals.
2. Pin or log the upstream provider per call so Stage 0 variance is measured rather than inferred.
3. The "~3.2k" Stage 0 description inside `results.json` should only change on a re-run, not by hand.
4. Exercise the escalation path live, and add a held-out paraphrase set for the router.
5. Find out why Qwen-72B returned zero cached tokens.

---

## Post-Pass 2 Polish Applied (All Immediate Doc & UI Fixes Completed)

Every immediate non-`HF_TOKEN` item flagged in Pass 2 was resolved before commit:

1. **Created `doc/fable52_review.md`** (this file) preserving both verbatim Pass 1 and Pass 2 reviews, and updated the UI summary card to reflect the real Pass 1 (10 items) + Pass 2 ("Advance to the loop") outcomes accurately.
2. **Replaced remaining `~3.2k` handbook labels** with `~4.0k` across `src/cost_sprint/pipeline.py`, `doc/make_architecture.py`, `doc/architecture.excalidraw`, `doc/architecture.svg`, and the synced `ui/architecture.*` copies, and cleaned up `pipeline.py:76` and `pipeline.py:280`. (`bench/results/results.json` remains untouched as recorded live telemetry.)
3. **Corrected savings attribution from `>94%` to `>99%`** in `doc/system_design.md` and `ui/index.html` (8B cache discount ~$0.0005 is ~5.6% of Stage 4 spend and ~0.5% of total savings), and named the paired exact McNemar test for `p ≈ 0.03`.
4. **Fixed all Pass 2 UI bugs in `ui/index.html` & `src/cost_sprint/server.py`:**
   - Eliminated 5M volume preset drift (explicit `activeMonthlyVolume` state + active preset button highlight).
   - Computed the complex-share break-even cap dynamically from the editable `CI Min Stage 4 Cost Cut` threshold instead of hardcoding `38.3%`.
   - Fixed narrow-bar label clipping across cost and latency charts by rendering readable captions alongside compact bars.
   - Replaced inline `onclick` string interpolation with `data-task-id` event delegation, added safe `—` rendering for missing traces, preserved `Const flagship: 7.57×` on SVG hydration, aligned the `router.py` snippet verbatim with `src/cost_sprint/router.py`, honored `prefers-reduced-motion`, and added `routine_count` / `complex_count` to `server.py`'s fallback `/data/traces.json`.
5. **Added deterministic static bundle generator & CI sync check:** Added `bench/build_static_ui_data.py` and `cmp -s` verification in `.github/workflows/ci.yml` ensuring `ui/data/results.json`, `ui/architecture.svg`, and `ui/architecture.excalidraw` stay byte-identical to `bench/results/` and `doc/`.
