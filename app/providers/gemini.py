"""Adapter bất đồng bộ cho Google Gemini REST API (generateContent)."""

from __future__ import annotations

import asyncio
import base64
from pathlib import Path
import time
from typing import Any

import httpx

from app.providers.base import (
    BaseLLMProvider,
    LLMResponse,
    LLMUsage,
    calculate_token_cost_usd,
    image_mime_type,
)

DEFAULT_GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta"
RETRY_STATUS_CODES = {429, 500, 502, 503, 504}
THINKING_LEVELS = {"minimal", "low", "medium", "high"}


def _build_thinking_config(thinking: str | None) -> dict[str, Any] | None:
    if thinking is None:
        return None
    cleaned = str(thinking).strip()
    if not cleaned:
        return None
    lowered = cleaned.lower()
    if lowered in THINKING_LEVELS:
        return {"thinkingLevel": lowered}
    try:
        return {"thinkingBudget": int(cleaned)}
    except ValueError:
        return {"thinkingLevel": lowered}


class GeminiProvider(BaseLLMProvider):
    """Gọi Gemini `generateContent` bất đồng bộ (hỗ trợ Vision, Text, Structured Output & Thinking)."""

    def _endpoint_url(self) -> str:
        base = self.base_url or DEFAULT_GEMINI_BASE_URL
        if "{model}" in base:
            return base.format(model=self.model)
        return f"{base}/models/{self.model}:generateContent"

    async def _post(
        self,
        url: str,
        body: dict[str, Any],
        timeout_s: float,
    ) -> httpx.Response:
        headers = {
            "x-goog-api-key": self.api_key,
            **dict(self.extra_config.get("headers") or {}),
        }
        if self.http_client is not None:
            return await self.http_client.post(url, headers=headers, json=body, timeout=timeout_s)
        async with httpx.AsyncClient(timeout=timeout_s) as client:
            return await client.post(url, headers=headers, json=body)

    async def generate(
        self,
        *,
        system: str,
        prompt: str,
        images: list[Path] | None = None,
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
        parts: list[dict[str, Any]] = [{"text": prompt}]
        for idx, img_path in enumerate(images or [], 1):
            label = labels[idx - 1] if labels and idx - 1 < len(labels) else str(idx)
            raw_bytes = await asyncio.to_thread(Path(img_path).read_bytes)
            parts.append({"text": f"Trang {label}:"})
            parts.append(
                {
                    "inline_data": {
                        "mime_type": image_mime_type(Path(img_path)),
                        "data": base64.b64encode(raw_bytes).decode("ascii"),
                    }
                }
            )

        gen_cfg: dict[str, Any] = {"maxOutputTokens": max_output_tokens}
        if json_output:
            gen_cfg["responseMimeType"] = "application/json"
        if response_json_schema is not None:
            gen_cfg["responseJsonSchema"] = response_json_schema
        if temperature is not None:
            gen_cfg["temperature"] = temperature
        thinking_cfg = _build_thinking_config(thinking)
        if thinking_cfg is not None:
            gen_cfg["thinkingConfig"] = thinking_cfg

        body = {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": parts}],
            "generationConfig": gen_cfg,
        }

        url = self._endpoint_url()
        t0 = time.perf_counter()
        attempts = max(1, int(retries) + 1)
        errors: list[str] = []
        response: httpx.Response | None = None
        used_attempts = 0

        for attempt in range(attempts):
            used_attempts = attempt + 1
            try:
                resp = await self._post(url, body, timeout_s)
            except httpx.TransportError as exc:
                errors.append(f"{type(exc).__name__}: {exc}")
            else:
                if resp.status_code == 200:
                    response = resp
                    break
                errors.append(f"{resp.status_code}: {resp.text[:200]}")
                if resp.status_code not in RETRY_STATUS_CODES:
                    raise RuntimeError(f"Gemini {resp.status_code}: {resp.text[:500]}")

            if attempt + 1 < attempts and retry_wait_s > 0:
                await asyncio.sleep(retry_wait_s * (attempt + 1))

        if response is None:
            raise RuntimeError(f"Gemini lỗi sau {attempts} lần gọi: {errors}")

        data = response.json()
        cand = (data.get("candidates") or [{}])[0]
        text = "".join(
            pt.get("text", "")
            for pt in (cand.get("content") or {}).get("parts", [])
            if not pt.get("thought")
        )
        um = data.get("usageMetadata") or {}
        prompt_tokens = int(um.get("promptTokenCount") or 0)
        cached_tokens = int(um.get("cachedContentTokenCount") or 0)
        candidates_tokens = int(um.get("candidatesTokenCount") or 0)
        thoughts_tokens = int(um.get("thoughtsTokenCount") or 0)
        output_tokens = candidates_tokens + thoughts_tokens

        cost_usd = calculate_token_cost_usd(
            input_tokens=prompt_tokens,
            output_tokens=output_tokens,
            cached_tokens=cached_tokens,
            pricing=self.pricing,
        )
        duration_ms = int((time.perf_counter() - t0) * 1000)

        usage = LLMUsage(
            input_tokens=prompt_tokens,
            output_tokens=output_tokens,
            cached_tokens=cached_tokens,
            thinking_tokens=thoughts_tokens,
            cost_usd=cost_usd,
            duration_ms=duration_ms,
        )
        raw_meta = {
            "usageMetadata": um,
            "finishReason": cand.get("finishReason"),
            "modelVersion": data.get("modelVersion"),
            "attempts": used_attempts,
            "retryErrors": errors,
        }
        return LLMResponse(
            text=text,
            usage=usage,
            raw=raw_meta,
            finish_reason=cand.get("finishReason"),
            model_version=data.get("modelVersion"),
        )
