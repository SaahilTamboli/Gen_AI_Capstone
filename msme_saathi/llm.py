"""Shared OpenRouter client wrapper using the official OpenAI SDK.

Provides unified chat completion calls, JSON extraction, sampling settings from `config.py`,
token/cost accounting into `telemetry.py`, and safe offline fallback when `MSME_USE_LLM=0`.
"""

from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
import json
from time import perf_counter
from typing import Any, Iterator

from openai import OpenAI

from msme_saathi.config import (
    MODEL_PRICING_PER_1M,
    SAMPLING_CONFIG,
    get_llm_model,
    get_openrouter_api_key,
    get_openrouter_base_url,
    use_llm,
)
from msme_saathi.prompts import get_prompt
from msme_saathi.telemetry import observe, record_llm_usage


@dataclass
class LLMResult:
    """Structured result returned by `OpenRouterClient.chat`."""

    text: str
    parsed_json: dict[str, Any] | None
    model: str
    prompt_tokens: int
    completion_tokens: int
    cost_usd: float
    latency_s: float
    used_live_llm: bool


@dataclass
class LLMUsageLedger:
    """Mutable per-run accumulator for live LLM token and cost telemetry."""

    prompt_tokens: int = 0
    completion_tokens: int = 0
    cost_usd: float = 0.0
    live_calls: int = 0
    max_tokens_budget: int | None = None

    @property
    def total_tokens(self) -> int:
        return self.prompt_tokens + self.completion_tokens


_ACTIVE_LEDGER: ContextVar[LLMUsageLedger | None] = ContextVar("msme_llm_usage_ledger", default=None)


@contextmanager
def track_llm_usage(*, max_tokens_budget: int | None = None) -> Iterator[LLMUsageLedger]:
    """Track cumulative live LLM token usage and USD cost within a scoped run."""
    ledger = LLMUsageLedger(max_tokens_budget=max_tokens_budget)
    token = _ACTIVE_LEDGER.set(ledger)
    try:
        yield ledger
    finally:
        _ACTIVE_LEDGER.reset(token)


def estimate_cost_usd(model: str, prompt_tokens: int, completion_tokens: int) -> float:
    """Estimate USD cost for OpenRouter usage based on configured per-1M token pricing."""
    in_rate, out_rate = MODEL_PRICING_PER_1M.get(model, (0.30, 1.20))
    return round((prompt_tokens * in_rate + completion_tokens * out_rate) / 1_000_000.0, 6)


class OpenRouterClient:
    """Thin wrapper over OpenRouter (`https://openrouter.ai/api/v1`) with telemetry and offline safety."""

    def __init__(self, *, api_key: str | None = None, base_url: str | None = None) -> None:
        self._api_key = api_key if api_key is not None else get_openrouter_api_key()
        self._base_url = base_url or get_openrouter_base_url()
        self._client: OpenAI | None = None

    def _get_client(self) -> OpenAI | None:
        if not self._api_key:
            return None
        if self._client is None:
            self._client = OpenAI(base_url=self._base_url, api_key=self._api_key, timeout=25.0)
        return self._client

    def chat(
        self,
        *,
        role: str,
        prompt_name: str,
        user_content: str,
        prompt_kwargs: dict[str, str] | None = None,
        json_mode: bool = False,
        force_live: bool = False,
    ) -> LLMResult | None:
        """Execute a versioned 6-slot prompt call when live LLM execution is enabled."""
        if not force_live and not use_llm():
            return None
        client = self._get_client()
        if client is None:
            return None

        ledger = _ACTIVE_LEDGER.get()
        if ledger is not None and ledger.max_tokens_budget is not None:
            if ledger.total_tokens >= ledger.max_tokens_budget:
                return None

        model = get_llm_model(role)
        sampling_key = role if role in SAMPLING_CONFIG else "specialist"
        sampling = SAMPLING_CONFIG[sampling_key]
        system_prompt = get_prompt(prompt_name, **(prompt_kwargs or {}))
        clipped_content = user_content[: int(sampling["max_context_chars"])]

        started = perf_counter()
        try:
            with observe("llm", f"{role}.{prompt_name}"):
                kwargs: dict[str, Any] = {
                    "model": model,
                    "temperature": sampling["temperature"],
                    "max_tokens": sampling["max_tokens"],
                    "messages": [
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": clipped_content},
                    ],
                }
                if json_mode:
                    kwargs["response_format"] = {"type": "json_object"}
                resp = client.chat.completions.create(**kwargs)
        except Exception:
            return None

        latency_s = perf_counter() - started
        text = (resp.choices[0].message.content or "").strip() if resp.choices else ""
        usage = getattr(resp, "usage", None)
        p_tok = int(getattr(usage, "prompt_tokens", 0) or 0)
        c_tok = int(getattr(usage, "completion_tokens", 0) or 0)
        cost = estimate_cost_usd(model, p_tok, c_tok)
        record_llm_usage(role, model, p_tok, c_tok, cost)
        if ledger is not None:
            ledger.prompt_tokens += p_tok
            ledger.completion_tokens += c_tok
            ledger.cost_usd = round(ledger.cost_usd + cost, 6)
            ledger.live_calls += 1

        parsed: dict[str, Any] | None = None
        if json_mode and text:
            try:
                raw_obj = json.loads(text)
                if isinstance(raw_obj, dict):
                    parsed = raw_obj
            except json.JSONDecodeError:
                parsed = None

        return LLMResult(
            text=text,
            parsed_json=parsed,
            model=model,
            prompt_tokens=p_tok,
            completion_tokens=c_tok,
            cost_usd=cost,
            latency_s=round(latency_s, 4),
            used_live_llm=True,
        )


_DEFAULT_LLM: OpenRouterClient | None = None


def get_default_llm() -> OpenRouterClient:
    global _DEFAULT_LLM
    if _DEFAULT_LLM is None:
        _DEFAULT_LLM = OpenRouterClient()
    return _DEFAULT_LLM
