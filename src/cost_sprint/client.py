"""Async Hugging Face Inference Router client with retries and exact usage telemetry."""

from __future__ import annotations

import asyncio
import os
import time
from dataclasses import dataclass
from typing import Any, Protocol

import httpx

from cost_sprint.pricing import compute_enterprise_cost, resolve_hf_cost

HF_ROUTER_URL = "https://router.huggingface.co/v1/chat/completions"


@dataclass(frozen=True)
class CompletionResult:
    """Normalized result of one chat completion call."""

    model: str
    content: str
    prompt_tokens: int
    cached_tokens: int
    completion_tokens: int
    total_tokens: int
    live_hf_cost_usd: float
    enterprise_cost_usd: float
    latency_ms: float
    error: str | None = None


class LLMClient(Protocol):
    """Protocol implemented by both live HF client and offline test fakes."""

    async def complete(
        self,
        *,
        model: str,
        system_prompt: str,
        user_prompt: str,
        max_tokens: int = 256,
        temperature: float = 0.0,
    ) -> CompletionResult: ...


class HFRouterClient:
    """Async httpx client targeting HF Inference Router OpenAI-compatible API."""

    def __init__(
        self,
        api_key: str | None = None,
        endpoint: str = HF_ROUTER_URL,
        timeout_seconds: float = 90.0,
        max_retries: int = 4,
    ) -> None:
        token = api_key or os.environ.get("HF_TOKEN")
        if not token:
            raise RuntimeError("HF_TOKEN environment variable is required for live calls.")
        self._endpoint = endpoint
        self._max_retries = max_retries
        self._client = httpx.AsyncClient(
            timeout=httpx.Timeout(timeout_seconds, connect=20.0),
            headers={
                "Authorization": f"Bearer {token}",
                "Content-Type": "application/json",
            },
            limits=httpx.Limits(max_connections=32, max_keepalive_connections=20),
        )

    async def aclose(self) -> None:
        await self._client.aclose()

    async def __aenter__(self) -> HFRouterClient:
        return self

    async def __aexit__(self, *_: Any) -> None:
        await self.aclose()

    async def complete(
        self,
        *,
        model: str,
        system_prompt: str,
        user_prompt: str,
        max_tokens: int = 256,
        temperature: float = 0.0,
    ) -> CompletionResult:
        payload: dict[str, Any] = {
            "model": model,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }

        last_error = "unknown_error"
        for attempt in range(self._max_retries + 1):
            t0 = time.perf_counter()
            try:
                resp = await self._client.post(self._endpoint, json=payload)
                dt_ms = (time.perf_counter() - t0) * 1000.0
                if resp.status_code in {429, 500, 502, 503, 504}:
                    last_error = f"http_{resp.status_code}:{resp.text[:160]}"
                    if attempt < self._max_retries:
                        backoff = min(12.0, (1.5**attempt) + 0.5)
                        await asyncio.sleep(backoff)
                        continue
                    return CompletionResult(
                        model=model,
                        content="",
                        prompt_tokens=0,
                        cached_tokens=0,
                        completion_tokens=0,
                        total_tokens=0,
                        live_hf_cost_usd=0.0,
                        enterprise_cost_usd=0.0,
                        latency_ms=round(dt_ms, 2),
                        error=last_error,
                    )

                resp.raise_for_status()
                body = resp.json()
                choices = body.get("choices") or []
                content = ""
                if choices:
                    msg = choices[0].get("message") or {}
                    content = msg.get("content") or ""

                usage = body.get("usage") or {}
                prompt_tokens = int(usage.get("prompt_tokens") or 0)
                completion_tokens = int(usage.get("completion_tokens") or 0)
                total_tokens = int(usage.get("total_tokens") or (prompt_tokens + completion_tokens))
                pt_details = usage.get("prompt_tokens_details") or {}
                cached_tokens = int(pt_details.get("cached_tokens") or 0)

                hf_cost = resolve_hf_cost(
                    model=model,
                    usage=usage,
                    prompt_tokens=prompt_tokens,
                    cached_tokens=cached_tokens,
                    completion_tokens=completion_tokens,
                )
                ent_cost = compute_enterprise_cost(
                    model=model,
                    prompt_tokens=prompt_tokens,
                    cached_tokens=cached_tokens,
                    completion_tokens=completion_tokens,
                )

                return CompletionResult(
                    model=model,
                    content=content,
                    prompt_tokens=prompt_tokens,
                    cached_tokens=cached_tokens,
                    completion_tokens=completion_tokens,
                    total_tokens=total_tokens,
                    live_hf_cost_usd=hf_cost,
                    enterprise_cost_usd=ent_cost,
                    latency_ms=round(dt_ms, 2),
                    error=None,
                )
            except (httpx.HTTPError, ValueError) as exc:
                dt_ms = (time.perf_counter() - t0) * 1000.0
                last_error = f"transport_error:{type(exc).__name__}:{exc}"
                if attempt < self._max_retries:
                    backoff = min(12.0, (1.5**attempt) + 0.5)
                    await asyncio.sleep(backoff)
                    continue
                return CompletionResult(
                    model=model,
                    content="",
                    prompt_tokens=0,
                    cached_tokens=0,
                    completion_tokens=0,
                    total_tokens=0,
                    live_hf_cost_usd=0.0,
                    enterprise_cost_usd=0.0,
                    latency_ms=round(dt_ms, 2),
                    error=last_error,
                )

        return CompletionResult(
            model=model,
            content="",
            prompt_tokens=0,
            cached_tokens=0,
            completion_tokens=0,
            total_tokens=0,
            live_hf_cost_usd=0.0,
            enterprise_cost_usd=0.0,
            latency_ms=0.0,
            error=last_error,
        )
