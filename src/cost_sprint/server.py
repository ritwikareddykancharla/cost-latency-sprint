"""FastAPI server for the Cost vs. Latency vs. Quality Sprint Dashboard & REST API."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, HTMLResponse
from pydantic import BaseModel, Field

from cost_sprint.evaluator import evaluate_stage_gate, load_traces_jsonl
from cost_sprint.schemas import SprintResults, TaskTrace

ROOT_DIR = Path(__file__).resolve().parents[2]
DEFAULT_RESULTS_PATH = ROOT_DIR / "bench" / "results" / "results.json"
DEFAULT_TRACES_PATH = ROOT_DIR / "bench" / "results" / "live_sprint_traces.jsonl"
UI_INDEX_PATH = ROOT_DIR / "ui" / "index.html"
UI_TRACES_JSON_PATH = ROOT_DIR / "ui" / "data" / "traces.json"
ARCH_SVG_PATH = ROOT_DIR / "doc" / "architecture.svg"
ARCH_EXCAL_PATH = ROOT_DIR / "doc" / "architecture.excalidraw"


class GateSimulationRequest(BaseModel):
    stage_id: str = "stage_4_full_sprint"
    max_allowed_drop_pp: float = Field(default=0.0, ge=0.0, le=50.0)
    min_schema_validity_pct: float = Field(default=98.0, ge=0.0, le=100.0)
    min_cost_reduction: float = Field(default=10.0, ge=1.0, le=100.0)
    monthly_requests: int = Field(default=1_000_000, ge=1, le=1_000_000_000)


def create_app(
    results_path: Path = DEFAULT_RESULTS_PATH,
    traces_path: Path = DEFAULT_TRACES_PATH,
) -> FastAPI:
    app = FastAPI(
        title="Cost & Latency Sprint Dashboard API",
        version="1.0.0",
        description="Inspect live 6-stage LLM cost, latency, caching, routing, and eval quality results.",
    )

    def _get_results() -> SprintResults:
        if not results_path.exists():
            raise HTTPException(status_code=404, detail=f"Results file not found: {results_path}")
        return SprintResults.model_validate_json(results_path.read_text(encoding="utf-8"))

    def _get_traces() -> list[TaskTrace]:
        if not traces_path.exists():
            return []
        return load_traces_jsonl(str(traces_path))

    @app.get("/health")
    def health() -> dict[str, Any]:
        return {
            "status": "ok",
            "results_available": results_path.exists(),
            "traces_available": traces_path.exists(),
        }

    @app.get("/", response_class=HTMLResponse)
    def index() -> HTMLResponse:
        if not UI_INDEX_PATH.exists():
            raise HTTPException(status_code=404, detail="Dashboard UI not found")
        return HTMLResponse(UI_INDEX_PATH.read_text(encoding="utf-8"))

    @app.get("/doc/architecture.svg")
    @app.get("/architecture.svg")
    def architecture_svg() -> FileResponse:
        if not ARCH_SVG_PATH.exists():
            raise HTTPException(status_code=404, detail="Architecture SVG not found")
        return FileResponse(ARCH_SVG_PATH, media_type="image/svg+xml")

    @app.get("/architecture.excalidraw")
    def architecture_excalidraw() -> FileResponse:
        if not ARCH_EXCAL_PATH.exists():
            raise HTTPException(status_code=404, detail="Architecture Excalidraw not found")
        return FileResponse(ARCH_EXCAL_PATH, media_type="application/json")

    @app.get("/data/results.json")
    def static_results_json() -> dict[str, Any]:
        return _get_results().model_dump(mode="json")

    @app.get("/data/traces.json")
    def static_traces_json() -> Any:
        if traces_path == DEFAULT_TRACES_PATH and UI_TRACES_JSON_PATH.exists():
            return FileResponse(UI_TRACES_JSON_PATH, media_type="application/json")
        traces = _get_traces()
        task_complexities = {t.task_id: t.ground_truth_complexity for t in traces}
        return {
            "dataset_size": len(task_complexities),
            "routine_count": sum(1 for c in task_complexities.values() if c == "routine"),
            "complex_count": sum(1 for c in task_complexities.values() if c == "complex"),
            "tasks": [],
            "traces": [t.model_dump(mode="json") for t in traces],
        }

    @app.get("/api/results")
    def get_results() -> dict[str, Any]:
        return _get_results().model_dump(mode="json")

    @app.get("/api/stages/{stage_id}")
    def get_stage(stage_id: str) -> dict[str, Any]:
        results = _get_results()
        for stage in results.stages:
            if stage.stage_id == stage_id:
                return stage.model_dump(mode="json")
        raise HTTPException(status_code=404, detail=f"Stage '{stage_id}' not found")

    @app.get("/api/traces")
    def get_traces(
        stage_id: str | None = Query(default=None),
        complexity: str | None = Query(default=None),
        only_failures: bool = Query(default=False),
        only_escalated: bool = Query(default=False),
        limit: int = Query(default=300, ge=1, le=1000),
    ) -> dict[str, Any]:
        traces = _get_traces()
        if stage_id:
            traces = [t for t in traces if t.stage_id == stage_id]
        if complexity:
            traces = [t for t in traces if t.ground_truth_complexity == complexity]
        if only_failures:
            traces = [t for t in traces if not t.exact_match]
        if only_escalated:
            traces = [t for t in traces if t.escalated]
        total = len(traces)
        return {
            "total": total,
            "items": [t.model_dump(mode="json") for t in traces[:limit]],
        }

    @app.post("/api/simulate")
    def simulate_gate(req: GateSimulationRequest) -> dict[str, Any]:
        results = _get_results()
        baseline = next((s for s in results.stages if s.stage_id == "stage_0_baseline"), None)
        target = next((s for s in results.stages if s.stage_id == req.stage_id), None)
        if baseline is None or target is None:
            raise HTTPException(status_code=404, detail=f"Stage '{req.stage_id}' not found")

        verdict = evaluate_stage_gate(
            stage_id=target.stage_id,
            accuracy_pct=target.accuracy_pct,
            schema_validity_pct=target.schema_validity_pct,
            cost_reduction_hf=target.cost_reduction_vs_baseline_hf,
            baseline_accuracy_pct=baseline.accuracy_pct,
            max_allowed_drop_pp=req.max_allowed_drop_pp,
            min_schema_validity_pct=req.min_schema_validity_pct,
            min_cost_reduction_for_final=req.min_cost_reduction,
        )

        monthly_hf_baseline = baseline.cost_per_request_hf_usd * req.monthly_requests
        monthly_hf_stage = target.cost_per_request_hf_usd * req.monthly_requests
        monthly_ent_baseline = baseline.cost_per_request_enterprise_usd * req.monthly_requests
        monthly_ent_stage = target.cost_per_request_enterprise_usd * req.monthly_requests

        return {
            "stage_id": target.stage_id,
            "stage_name": target.stage_name,
            "monthly_requests": req.monthly_requests,
            "verdict": verdict.model_dump(mode="json"),
            "monthly_hf_baseline_usd": round(monthly_hf_baseline, 2),
            "monthly_hf_stage_usd": round(monthly_hf_stage, 2),
            "monthly_hf_savings_usd": round(monthly_hf_baseline - monthly_hf_stage, 2),
            "monthly_enterprise_baseline_usd": round(monthly_ent_baseline, 2),
            "monthly_enterprise_stage_usd": round(monthly_ent_stage, 2),
            "monthly_enterprise_savings_usd": round(monthly_ent_baseline - monthly_ent_stage, 2),
        }

    return app


app = create_app()
