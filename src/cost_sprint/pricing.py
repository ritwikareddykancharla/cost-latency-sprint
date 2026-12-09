"""Cost accounting: exact live HF Inference Router cost + normalized enterprise pricing.

Every live benchmark call records the exact `usage.cost` returned by Hugging Face
Inference Router (`live_hf_cost_usd`). In addition, we compute a transparent
normalized enterprise API equivalent (`enterprise_cost_usd`) from the exact live
token counts (`prompt_tokens`, `cached_tokens`, `completion_tokens`) using standard
cloud flagship vs. compact tier list pricing (e.g., Claude Sonnet / Bedrock flagship
at $3.00 / $15.00 per 1M with 90% cache-read discount vs. Haiku / Nova Lite tier at
$0.25 / $1.25 per 1M with 90% cache-read discount).
"""

from __future__ import annotations

from dataclasses import dataclass

FLAGSHIP_70B_MODEL = "meta-llama/Llama-3.3-70B-Instruct"
FLAGSHIP_72B_MODEL = "Qwen/Qwen2.5-72B-Instruct"
FAST_8B_MODEL = "meta-llama/Llama-3.1-8B-Instruct"


@dataclass(frozen=True)
class RateCard:
    """USD per 1,000,000 tokens."""

    input_per_1m: float
    cached_input_per_1m: float
    output_per_1m: float


# Measured fallback HF Router rates (used ONLY if upstream omits usage.cost or in offline tests).
HF_FALLBACK_RATES: dict[str, RateCard] = {
    FLAGSHIP_70B_MODEL: RateCard(input_per_1m=0.72, cached_input_per_1m=0.36, output_per_1m=0.72),
    FLAGSHIP_72B_MODEL: RateCard(input_per_1m=0.36, cached_input_per_1m=0.18, output_per_1m=0.40),
    FAST_8B_MODEL: RateCard(input_per_1m=0.05, cached_input_per_1m=0.025, output_per_1m=0.08),
}

# Enterprise cloud API list pricing equivalent (flagship Sonnet-class vs fast Haiku/Nova-class).
ENTERPRISE_RATES: dict[str, RateCard] = {
    FLAGSHIP_70B_MODEL: RateCard(input_per_1m=3.00, cached_input_per_1m=0.30, output_per_1m=15.00),
    FLAGSHIP_72B_MODEL: RateCard(input_per_1m=2.50, cached_input_per_1m=0.25, output_per_1m=10.00),
    FAST_8B_MODEL: RateCard(input_per_1m=0.25, cached_input_per_1m=0.025, output_per_1m=1.25),
}


def compute_rate_card_cost(
    rate: RateCard,
    prompt_tokens: int,
    cached_tokens: int,
    completion_tokens: int,
) -> float:
    """Compute exact USD cost given uncached input, cached input, and output tokens."""
    clamped_cached = max(0, min(cached_tokens, prompt_tokens))
    uncached_input = max(0, prompt_tokens - clamped_cached)
    cost = (
        uncached_input * rate.input_per_1m
        + clamped_cached * rate.cached_input_per_1m
        + max(0, completion_tokens) * rate.output_per_1m
    ) / 1_000_000.0
    return round(cost, 8)


def compute_enterprise_cost(
    model: str,
    prompt_tokens: int,
    cached_tokens: int,
    completion_tokens: int,
) -> float:
    """Compute normalized enterprise cloud API cost from exact live token counts."""
    rate = ENTERPRISE_RATES.get(model, ENTERPRISE_RATES[FLAGSHIP_70B_MODEL])
    return compute_rate_card_cost(rate, prompt_tokens, cached_tokens, completion_tokens)


def resolve_hf_cost(
    model: str,
    usage: dict,
    prompt_tokens: int,
    cached_tokens: int,
    completion_tokens: int,
) -> float:
    """Extract exact upstream usage.cost from HF Inference Router, with rate-card fallback."""
    raw_cost = usage.get("cost")
    if isinstance(raw_cost, (int, float)) and raw_cost >= 0:
        return round(float(raw_cost), 8)
    cost_details = usage.get("cost_details") or {}
    upstream_cost = cost_details.get("upstream_inference_cost")
    if isinstance(upstream_cost, (int, float)) and upstream_cost >= 0:
        return round(float(upstream_cost), 8)
    rate = HF_FALLBACK_RATES.get(model, HF_FALLBACK_RATES[FLAGSHIP_70B_MODEL])
    return compute_rate_card_cost(rate, prompt_tokens, cached_tokens, completion_tokens)


def pricing_assumptions_dict() -> dict:
    """Return machine-readable pricing documentation stored in results.json."""
    return {
        "live_hf_router": {
            "source": "Exact usage.cost returned per request by https://router.huggingface.co/v1/chat/completions",
            "observed_reference_rates_usd_per_1m": {
                model: {
                    "input": rc.input_per_1m,
                    "cached_input": rc.cached_input_per_1m,
                    "output": rc.output_per_1m,
                }
                for model, rc in HF_FALLBACK_RATES.items()
            },
        },
        "enterprise_normalized_equivalent": {
            "description": "Normalized cloud API list-price equivalent applied to exact live token counts (90% prompt-cache read discount)",
            "rates_usd_per_1m": {
                model: {
                    "input": rc.input_per_1m,
                    "cached_input": rc.cached_input_per_1m,
                    "output": rc.output_per_1m,
                }
                for model, rc in ENTERPRISE_RATES.items()
            },
        },
    }
