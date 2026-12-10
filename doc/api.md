# CLI & HTTP API Reference

## CLI (`cost-sprint`)

Installed via `uv sync` (`pyproject.toml` script entrypoint `cost-sprint = "cost_sprint.cli:main"`).

### `cost-sprint summary`

Prints the Markdown optimization waterfall scorecard from `bench/results/results.json`.

```bash
uv run cost-sprint summary
uv run cost-sprint summary --results bench/results/results.json
```

### `cost-sprint gate`

Runs the deterministic offline CI quality and cost gate for a single stage by replaying recorded metrics from `bench/results/results.json` against `stage_0_baseline` (zero live LLM calls in PR CI).

```bash
uv run cost-sprint gate --stage stage_4_full_sprint --min-cost-cut 10.0 --max-drop-pp 0.0
uv run cost-sprint gate --stage stage_4b_unchecked_8b --max-drop-pp 0.0
```

| Flag | Default | Description |
| --- | --- | --- |
| `--stage` | *(required)* | Stage ID from `results.json` (`stage_0_baseline` .. `stage_4_full_sprint`, `stage_4b_unchecked_8b`) |
| `--results` | `bench/results/results.json` | Path to serialized `SprintResults` JSON |
| `--max-drop-pp` | `0.0` | Maximum allowed accuracy drop in percentage points vs Stage 0 baseline |
| `--min-schema-pct` | `98.0` | Minimum required Pydantic JSON schema validity % |
| `--min-cost-cut` | `10.0` | Minimum required live HF cost reduction multiplier for `stage_4_full_sprint` |

**Exit Codes:**
- `0` — `PASS` (or `BASELINE`)
- `1` — `FAIL_QUALITY_REGRESSION` (accuracy dropped below baseline floor or schema validity below threshold)
- `2` — `FAIL_COST_TARGET` (`stage_4_full_sprint` failed to meet the `>= 10x` live cost reduction floor)
- `3` — Missing baseline or unknown stage ID

### `cost-sprint bench`

Executes the full 6-stage × 50-task live sprint against Hugging Face Inference Router (`https://router.huggingface.co/v1/chat/completions`). Requires `HF_TOKEN` in the environment. Writes `bench/results/results.json` and `bench/results/live_sprint_traces.jsonl`.

```bash
export HF_TOKEN=hf_...
uv run cost-sprint bench
```

### `cost-sprint serve`

Launches the FastAPI Cost vs. Latency vs. Quality Sprint Dashboard and REST API.

```bash
uv run cost-sprint serve --host 127.0.0.1 --port 8000
```

---

## HTTP API (`src/cost_sprint/server.py`)

### `GET /health`

Returns service health and artifact availability.

```json
{
  "status": "ok",
  "results_available": true,
  "traces_available": true
}
```

### `GET /`

Serves the interactive Warm Paper Editorial Blueprint dashboard (`ui/index.html`). All frontend fetches use strictly relative paths (`./data/results.json`, `./data/traces.json`, `./architecture.svg`, `./architecture.excalidraw`), so the exact same `ui/` directory works identically on local FastAPI and static AWS CloudFront/S3 hosting.

### `GET /architecture.svg` · `GET /doc/architecture.svg`

Serves the rendered Excalidraw architecture SVG (`doc/architecture.svg`).

### `GET /architecture.excalidraw`

Serves the editable Excalidraw architecture JSON (`doc/architecture.excalidraw`).

### `GET /data/results.json` · `GET /api/results`

Returns the complete `SprintResults` payload (all 6 stages, exact live HF Router costs, 3-tier normalized enterprise equivalents, cache hit rates, latency p50/p95, accuracy splits, and gate verdicts).

### `GET /data/traces.json`

Serves the static 50-task + 300-trace JSON bundle (`ui/data/traces.json`) consumed by the static UI workbench.

### `GET /api/stages/{stage_id}`

Returns the `StageSummary` for a single stage ID, or `404` if unknown.

### `GET /api/traces`

Returns per-task live execution traces from `bench/results/live_sprint_traces.jsonl`.

| Query Parameter | Type | Description |
| --- | --- | --- |
| `stage_id` | `string` (optional) | Filter by stage ID |
| `complexity` | `routine \| complex` (optional) | Filter by ground-truth task complexity |
| `only_failures` | `bool` (default `false`) | Return only tasks where `exact_match == false` |
| `only_escalated` | `bool` (default `false`) | Return only tasks that triggered 1x escalation |
| `limit` | `int` (default `300`, max `1000`) | Maximum number of traces returned |

### `POST /api/simulate`

Re-evaluates the CI gate with custom thresholds and projects monthly live HF Router + normalized Enterprise API spend at any request volume.

**Request Body:**
```json
{
  "stage_id": "stage_4_full_sprint",
  "monthly_requests": 1000000,
  "max_allowed_drop_pp": 0.0,
  "min_schema_validity_pct": 98.0,
  "min_cost_reduction": 10.0
}
```

**Response (exact output from recorded `bench/results/results.json` at 1,000,000 req/mo):**
```json
{
  "stage_id": "stage_4_full_sprint",
  "stage_name": "Stage 4 — Full Combined Sprint",
  "monthly_requests": 1000000,
  "verdict": {
    "status": "PASS",
    "exit_code": 0,
    "reasons": [
      "Accuracy 92.0% (+4.0 pp vs baseline), schema validity 100.0%, live cost reduction 12.10x."
    ]
  },
  "monthly_hf_baseline_usd": 2248.2,
  "monthly_hf_stage_usd": 185.7,
  "monthly_hf_savings_usd": 2062.5,
  "monthly_enterprise_baseline_usd": 14235.6,
  "monthly_enterprise_stage_usd": 1507.7,
  "monthly_enterprise_savings_usd": 12727.9
}
```
