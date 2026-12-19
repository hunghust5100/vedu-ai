"""Adapter bất đồng bộ cho Google Gemini REST API (generateContent)."""

from __future__ import annotations

import base64
import time
from typing import Any

from app.providers.base import (
    BaseLLMProvider,
    LLMResponse,
    LLMUsage,
    calculate_token_cost_usd,
    post_json_with_retry,
)

DEFAULT_GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta"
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
    """Gọi Gemini `generateContent` bất đồng bộ (hỗ trợ Vision bytes, Text, Structured Output & Thinking)."""

    def _endpoint_url(self) -> str:
        base = self.base_url or DEFAULT_GEMINI_BASE_URL
        if "{model}" in base:
            return base.format(model=self.model)
        return f"{base}/models/{self.model}:generateContent"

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
        parts: list[dict[str, Any]] = [{"text": prompt}]
        for idx, img_bytes in enumerate(images or [], 1):
            label = labels[idx - 1] if labels and idx - 1 < len(labels) else str(idx)
            parts.append({"text": f"Trang {label}:"})
            parts.append(
                {
                    "inline_data": {
                        "mime_type": image_mime_type,
                        "data": base64.b64encode(img_bytes).decode("ascii"),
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
        headers = {
            "x-goog-api-key": self.api_key,
            **dict(self.extra_config.get("headers") or {}),
        }

        t0 = time.perf_counter()
        response, used_attempts, errors = await post_json_with_retry(
            url=self._endpoint_url(),
            headers=headers,
            body=body,
            timeout_s=timeout_s,
            retries=retries,
            retry_wait_s=retry_wait_s,
            provider_label="Gemini",
            http_client=self.http_client,
        )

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
