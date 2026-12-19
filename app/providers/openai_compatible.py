"""Adapter bất đồng bộ cho các API tương thích OpenAI (/chat/completions)."""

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

DEFAULT_OPENAI_BASE_URL = "https://api.openai.com/v1"
REASONING_EFFORTS = {"minimal", "low", "medium", "high"}


class OpenAICompatibleProvider(BaseLLMProvider):
    """Hỗ trợ OpenAI, OpenRouter, vLLM hoặc proxy chuẩn `/chat/completions`."""

    def _endpoint_url(self) -> str:
        base = self.base_url or DEFAULT_OPENAI_BASE_URL
        if base.endswith("/chat/completions"):
            return base
        return f"{base}/chat/completions"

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
        if images:
            user_content: Any = [{"type": "text", "text": prompt}]
            for idx, img_bytes in enumerate(images, 1):
                label = labels[idx - 1] if labels and idx - 1 < len(labels) else str(idx)
                b64 = base64.b64encode(img_bytes).decode("ascii")
                user_content.append({"type": "text", "text": f"Trang {label}:"})
                user_content.append(
                    {
                        "type": "image_url",
                        "image_url": {"url": f"data:{image_mime_type};base64,{b64}"},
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

        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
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
            provider_label="OpenAI-compatible",
            http_client=self.http_client,
        )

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
