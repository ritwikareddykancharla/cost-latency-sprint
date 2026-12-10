"""Generate clean Excalidraw architecture diagram for Cost & Latency Sprint."""

from __future__ import annotations

import sys
from pathlib import Path

DOC_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(DOC_DIR))

from excal import (  # noqa: E402
    BG_BLUE,
    BG_GRAY,
    BG_GREEN,
    BG_ORANGE,
    BG_RED,
    BG_VIOLET,
    BG_YELLOW,
    GRAY,
    RED,
    STROKE_BLUE,
    STROKE_GREEN,
    STROKE_VIOLET,
    STROKE_YELLOW,
    Diagram,
)


def main() -> None:
    d = Diagram()
    d.title(
        "Cost & Latency Sprint — 4-Stage LLM Optimization Pipeline",
        "Prefix Caching + Compact Policy Retrieval + Async Micro-Batching + Complexity Routing & 1x Escalation",
        x=40,
        y=20,
    )

    # Left: Inputs
    d.group(40, 115, 250, 350, "Inputs & Policy Corpus", color=GRAY)
    d.box(
        "dataset",
        60,
        155,
        210,
        125,
        "50-Task Eval Suite\ntasks_50.jsonl\n35 Routine + 15 Complex\n(Deterministic Ground Truth)",
        bg=BG_GRAY,
        size=14,
    )
    d.box(
        "handbook",
        60,
        310,
        210,
        130,
        "Enterprise Handbook\n6 Policy Chapters (~4.0k tok)\nTriage · Billing · SLA\nRefunds · Compliance · Legal",
        bg=BG_GRAY,
        size=14,
    )

    # Center-left: Optimization Stage Pipeline
    d.group(340, 115, 310, 350, "Optimization Engine (src/cost_sprint)", color=STROKE_BLUE)
    d.box(
        "retriever",
        365,
        155,
        260,
        85,
        "Stage 1: Prefix Cache & Retriever\nStatic canonical prefix + domain\nsection injection (no dyn header)",
        bg=BG_BLUE,
        stroke=STROKE_BLUE,
        size=14,
    )
    d.box(
        "batcher",
        365,
        265,
        260,
        80,
        "Stage 2: Async Micro-Batcher\nPrefix-grouped dispatch\nasyncio.Semaphore(10)",
        bg=BG_VIOLET,
        stroke=STROKE_VIOLET,
        size=14,
    )
    d.box(
        "router",
        365,
        370,
        260,
        75,
        "Stage 3: Complexity Router\nRuntime text + CRM metadata\n(Zero label leakage)",
        bg=BG_YELLOW,
        stroke=STROKE_YELLOW,
        size=14,
    )

    # Center-right: HF Inference Router & Escalation Guard
    d.group(710, 115, 355, 350, "HF Inference Router (Live API)", color=STROKE_GREEN)
    d.box(
        "flagship",
        735,
        155,
        305,
        90,
        "Flagship Reasoning Tier (15/50)\nQwen2.5-72B ($0.36/1M) or\nLlama-3.3-70B ($0.72/1M)\nMulti-clause & legal conflicts",
        bg=BG_ORANGE,
        stroke=STROKE_YELLOW,
        size=14,
    )
    d.box(
        "fast8b",
        735,
        275,
        305,
        75,
        "Fast Cheap Tier (35/50)\nLlama-3.1-8B-Instruct ($0.05/1M)\nPrefix KV cache hits (50% off)",
        bg=BG_GREEN,
        stroke=STROKE_GREEN,
        size=14,
    )
    d.box(
        "guard",
        735,
        375,
        305,
        70,
        "Pydantic + Invariant Guard\nSchema check · Dual-control $5k\n1x auto-escalation on failure",
        bg=BG_BLUE,
        stroke=STROKE_BLUE,
        size=14,
    )

    # Bottom: Deterministic Evaluator, CI Gate, Telemetry & Dashboard
    d.group(40, 505, 1025, 165, "Telemetry, Deterministic Evaluation & Blocking CI Gate", color=GRAY)
    d.box(
        "eval",
        65,
        545,
        255,
        105,
        "Deterministic Evaluator\n6-field exact match + Pydantic\nExact usage.cost & cached_tokens\nresults.json + traces.jsonl",
        bg=BG_GRAY,
        size=14,
    )
    d.box(
        "gate_pass",
        375,
        545,
        215,
        105,
        "CI Gate: PASS (exit 0)\nStage 4 Full Sprint\n>= 10x cost cut\nZero eval accuracy drop",
        bg=BG_GREEN,
        stroke=STROKE_GREEN,
        size=14,
    )
    d.box(
        "gate_fail",
        625,
        545,
        215,
        105,
        "CI Gate: REJECT (exit 1)\nStage 4b Unchecked 8B\nComplex accuracy drops\nBlocked automatically",
        bg=BG_RED,
        stroke=RED,
        size=14,
    )
    d.box(
        "ui",
        875,
        545,
        170,
        105,
        "FastAPI Dashboard\nui/index.html\nWaterfall · ROI Sim\nTrace Inspector",
        bg=BG_VIOLET,
        stroke=STROKE_VIOLET,
        size=14,
    )

    # Arrows: Left -> Pipeline
    d.arrow([(270, 200), (365, 200)], start="dataset", end="retriever", label="ticket", label_at=(288, 178))
    d.arrow([(270, 375), (315, 375), (315, 220), (365, 220)], start="handbook", end="retriever", label="sections", label_at=(275, 348))

    # Vertical arrows inside Pipeline
    d.arrow([(495, 240), (495, 265)], start="retriever", end="batcher")
    d.arrow([(495, 345), (495, 370)], start="batcher", end="router")

    # Router -> Models
    d.arrow(
        [(625, 395), (675, 395), (675, 200), (735, 200)],
        start="router",
        end="flagship",
        label="complex",
        label_at=(650, 175),
        color=STROKE_YELLOW,
    )
    d.arrow(
        [(625, 415), (695, 415), (695, 312), (735, 312)],
        start="router",
        end="fast8b",
        label="routine",
        label_at=(655, 290),
        color=STROKE_GREEN,
    )

    # Fast8b -> Guard -> Flagship (1x escalation)
    d.arrow([(888, 350), (888, 375)], start="fast8b", end="guard")
    d.arrow(
        [(1040, 410), (1085, 410), (1085, 200), (1040, 200)],
        start="guard",
        end="flagship",
        label="1x escalate",
        label_at=(1050, 285),
        color=RED,
        dashed=True,
    )

    # Models / Guard -> Evaluator (clean routing below right group)
    d.arrow(
        [(888, 445), (888, 485), (192, 485), (192, 545)],
        start="guard",
        end="eval",
        label="verified JSON + live usage.cost + cached_tokens",
        label_at=(385, 463),
    )

    # Evaluator -> Gates & UI
    d.arrow([(320, 597), (375, 597)], start="eval", end="gate_pass")
    d.arrow([(320, 622), (350, 622), (350, 660), (732, 660), (732, 650)], start="eval", end="gate_fail", color=RED, dashed=True)
    d.arrow([(590, 597), (610, 597), (610, 525), (960, 525), (960, 545)], start="gate_pass", end="ui", color=STROKE_VIOLET)

    out_path = DOC_DIR / "architecture.excalidraw"
    d.save(str(out_path))
    print(f"Wrote {out_path}")


if __name__ == "__main__":
    main()
