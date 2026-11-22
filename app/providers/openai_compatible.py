"""Adapter bất đồng bộ cho các API tương thích OpenAI (/chat/completions)."""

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

DEFAULT_OPENAI_BASE_URL = "https://api.openai.com/v1"
RETRY_STATUS_CODES = {429, 500, 502, 503, 504}
REASONING_EFFORTS = {"minimal", "low", "medium", "high"}


class OpenAICompatibleProvider(BaseLLMProvider):
    """Hỗ trợ OpenAI, OpenRouter, vLLM hoặc proxy chuẩn `/chat/completions`."""

    def _endpoint_url(self) -> str:
        base = self.base_url or DEFAULT_OPENAI_BASE_URL
        if base.endswith("/chat/completions"):
            return base
        return f"{base}/chat/completions"

    async def _post(
        self,
        url: str,
        body: dict[str, Any],
        timeout_s: float,
    ) -> httpx.Response:
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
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
        if images:
            user_content: Any = [{"type": "text", "text": prompt}]
            for idx, img_path in enumerate(images, 1):
                label = labels[idx - 1] if labels and idx - 1 < len(labels) else str(idx)
                raw_bytes = await asyncio.to_thread(Path(img_path).read_bytes)
                mime = image_mime_type(Path(img_path))
                b64 = base64.b64encode(raw_bytes).decode("ascii")
                user_content.append({"type": "text", "text": f"Trang {label}:"})
                user_content.append(
                    {
                        "type": "image_url",
                        "image_url": {"url": f"data:{mime};base64,{b64}"},
                    }
                )
        else:
            user_content = prompt

        body: dict[str, Any] = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user_content},
            ],
            "max_tokens": max_output_tokens,
        }
        if temperature is not None:
            body["temperature"] = temperature
        if thinking and thinking.strip().lower() in REASONING_EFFORTS:
            body["reasoning_effort"] = thinking.strip().lower()

        if response_json_schema is not None and self.extra_config.get("use_json_schema_format"):
            body["response_format"] = {
                "type": "json_schema",
                "json_schema": {
                    "name": "exam_output",
                    "schema": response_json_schema,
                },
            }
        elif json_output:
            body["response_format"] = {"type": "json_object"}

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
                    raise RuntimeError(f"OpenAI-compatible {resp.status_code}: {resp.text[:500]}")

            if attempt + 1 < attempts and retry_wait_s > 0:
                await asyncio.sleep(retry_wait_s * (attempt + 1))

        if response is None:
            raise RuntimeError(f"OpenAI-compatible lỗi sau {attempts} lần gọi: {errors}")

        data = response.json()
        choice = (data.get("choices") or [{}])[0]
        message = choice.get("message") or {}
        content = message.get("content")
        if isinstance(content, list):
            text = "".join(
                str(part.get("text") or "") for part in content if isinstance(part, dict)
            )
        else:
            text = str(content or "")

        usage_raw = data.get("usage") or {}
        prompt_tokens = int(usage_raw.get("prompt_tokens") or 0)
        completion_tokens = int(usage_raw.get("completion_tokens") or 0)
        cached_tokens = int(
            (usage_raw.get("prompt_tokens_details") or {}).get("cached_tokens") or 0
        )
        thinking_tokens = int(
            (usage_raw.get("completion_tokens_details") or {}).get("reasoning_tokens") or 0
        )

        cost_usd = calculate_token_cost_usd(
            input_tokens=prompt_tokens,
            output_tokens=completion_tokens,
            cached_tokens=cached_tokens,
            pricing=self.pricing,
        )
        duration_ms = int((time.perf_counter() - t0) * 1000)

        usage = LLMUsage(
            input_tokens=prompt_tokens,
            output_tokens=completion_tokens,
            cached_tokens=cached_tokens,
            thinking_tokens=thinking_tokens,
            cost_usd=cost_usd,
            duration_ms=duration_ms,
        )
        raw_meta = {
            "usage": usage_raw,
            "finishReason": choice.get("finish_reason"),
            "modelVersion": data.get("model"),
            "attempts": used_attempts,
            "retryErrors": errors,
        }
        return LLMResponse(
            text=text,
            usage=usage,
            raw=raw_meta,
            finish_reason=choice.get("finish_reason"),
            model_version=data.get("model"),
        )
