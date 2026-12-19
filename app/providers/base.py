"""Giao diện chung cho các AI Provider adapters, HTTP retry helper và hàm tính chi phí."""

from __future__ import annotations

import asyncio
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from decimal import Decimal, ROUND_HALF_UP
from typing import Any

import httpx

from app.core.http import get_http_client
from app.models.enums import ProviderType

RETRY_STATUS_CODES = {429, 500, 502, 503, 504}

_SIX_PLACES = Decimal("0.000001")
_TWO_PLACES = Decimal("0.01")


def _dec(value: Any, default: str = "0") -> Decimal:
    if value is None:
        return Decimal(default)
    if isinstance(value, Decimal):
        return value
    return Decimal(str(value))


def quantize_usd(amount: Decimal) -> Decimal:
    return amount.quantize(_SIX_PLACES, rounding=ROUND_HALF_UP)


def quantize_credits(credits: Decimal) -> Decimal:
    return credits.quantize(_TWO_PLACES, rounding=ROUND_HALF_UP)


def calculate_token_cost_usd(
    *,
    input_tokens: int,
    output_tokens: int,
    cached_tokens: int = 0,
    pricing: dict[str, Any] | None = None,
) -> Decimal:
    """Tính chi phí USD theo đơn giá USD / 1 triệu token trong service_config.config.pricing."""
    if not pricing:
        return Decimal("0")
    input_per_m = _dec(pricing.get("input_per_m"))
    output_per_m = _dec(pricing.get("output_per_m"))
    raw_cached = pricing.get("cached_per_m")
    if raw_cached is None:
        raw_cached = pricing.get("cached_input_per_m")
    cached_per_m = _dec(raw_cached) if raw_cached is not None else input_per_m

    non_cached_in = max(0, int(input_tokens) - int(cached_tokens))
    cached_in = max(0, int(cached_tokens))
    out_tok = max(0, int(output_tokens))

    total = (
        Decimal(non_cached_in) * input_per_m
        + Decimal(cached_in) * cached_per_m
        + Decimal(out_tok) * output_per_m
    ) / Decimal("1000000")
    return quantize_usd(total)


def calculate_credit_cost_usd(
    credits: Decimal | float | int,
    pricing: dict[str, Any] | None = None,
) -> Decimal:
    """Tính chi phí USD từ số credits LlamaCloud × usd_per_credit."""
    usd_per_credit = _dec((pricing or {}).get("usd_per_credit"), default="0.0015")
    return quantize_usd(_dec(credits) * usd_per_credit)


async def post_json_with_retry(
    *,
    url: str,
    headers: dict[str, str],
    body: dict[str, Any],
    timeout_s: float,
    retries: int,
    retry_wait_s: float,
    provider_label: str,
    http_client: httpx.AsyncClient | None = None,
) -> tuple[httpx.Response, int, list[str]]:
    """POST JSON qua shared httpx.AsyncClient kèm retry tuyến tính cho 429/5xx và lỗi mạng."""
    client = http_client or get_http_client()
    attempts = max(1, int(retries) + 1)
    errors: list[str] = []

    for attempt in range(attempts):
        used_attempts = attempt + 1
        try:
            resp = await client.post(url, headers=headers, json=body, timeout=timeout_s)
        except httpx.TransportError as exc:
            errors.append(f"{type(exc).__name__}: {exc}")
        else:
            if resp.status_code == 200:
                return resp, used_attempts, errors
            errors.append(f"{resp.status_code}: {resp.text[:200]}")
            if resp.status_code not in RETRY_STATUS_CODES:
                raise RuntimeError(f"{provider_label} {resp.status_code}: {resp.text[:500]}")

        if attempt + 1 < attempts and retry_wait_s > 0:
            await asyncio.sleep(retry_wait_s * (attempt + 1))

    raise RuntimeError(f"{provider_label} lỗi sau {attempts} lần gọi: {errors}")


@dataclass(slots=True)
class LLMUsage:
    input_tokens: int = 0
    output_tokens: int = 0
    cached_tokens: int = 0
    thinking_tokens: int = 0
    cost_usd: Decimal = Decimal("0")
    duration_ms: int = 0


@dataclass(slots=True)
class LLMResponse:
    text: str
    usage: LLMUsage = field(default_factory=LLMUsage)
    raw: dict[str, Any] = field(default_factory=dict)
    finish_reason: str | None = None
    model_version: str | None = None


@dataclass(slots=True)
class ParseResult:
    result: dict[str, Any]
    credits: Decimal
    cost_usd: Decimal
    cached: bool
    cache_key: str
    duration_ms: int


@dataclass(slots=True)
class ExtractResult:
    raw_job: dict[str, Any]
    extract_result: dict[str, Any]
    extract_metadata: dict[str, Any] | None
    credits: Decimal
    cost_usd: Decimal
    cached: bool
    duration_ms: int


class BaseLLMProvider(ABC):
    """Giao diện bất đồng bộ cho Vision/Text LLM providers (ảnh truyền trực tiếp dạng bytes)."""

    def __init__(
        self,
        *,
        api_key: str,
        model: str,
        base_url: str | None = None,
        pricing: dict[str, Any] | None = None,
        extra_config: dict[str, Any] | None = None,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self.api_key = api_key
        self.model = model
        self.base_url = base_url.rstrip("/") if base_url else None
        self.pricing = dict(pricing or {})
        self.extra_config = dict(extra_config or {})
        self.http_client = http_client

    @abstractmethod
    async def generate(
        self,
        *,
        system: str,
        prompt: str,
        images: list[bytes] | None = None,
        image_mime_type: str = "image/png",
        labels: list[str] | None = None,
        thinking: str | None = None,
        temperature: float | None = None,
        max_output_tokens: int = 65536,
        json_output: bool = True,
        response_json_schema: dict[str, Any] | None = None,
        timeout_s: float = 900.0,
        retries: int = 4,
        retry_wait_s: float = 20.0,
    ) -> LLMResponse:
        """Gọi model sinh văn bản/JSON từ prompt và (tùy chọn) danh sách bytes ảnh trang."""


def create_llm_provider(
    provider_payload: dict[str, Any],
    *,
    model: str,
    pricing: dict[str, Any] | None = None,
    http_client: httpx.AsyncClient | None = None,
) -> BaseLLMProvider:
    """Factory tạo adapter LLM từ payload provider đã giải mã trong runtime_config."""
    provider_type = str(provider_payload.get("provider_type") or "").strip().lower()
    api_key = str(provider_payload.get("api_key") or "").strip()
    if not api_key:
        raise RuntimeError(f"Thiếu API key cho provider '{provider_payload.get('code', provider_type)}'")

    common = {
        "api_key": api_key,
        "model": model,
        "base_url": provider_payload.get("base_url"),
        "pricing": pricing,
        "extra_config": provider_payload.get("extra_config"),
        "http_client": http_client,
    }
    if provider_type == ProviderType.GEMINI.value:
        from app.providers.gemini import GeminiProvider

        return GeminiProvider(**common)
    if provider_type == ProviderType.OPENAI_COMPATIBLE.value:
        from app.providers.openai_compatible import OpenAICompatibleProvider

        return OpenAICompatibleProvider(**common)

    raise KeyError(f"Chưa hỗ trợ LLM provider_type='{provider_type}'")
