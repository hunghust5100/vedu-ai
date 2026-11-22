from __future__ import annotations

from decimal import Decimal
import json
from pathlib import Path
from types import SimpleNamespace

import httpx
from PIL import Image
import pytest

from app.providers import (
    GeminiProvider,
    LlamaExtractClient,
    LlamaParseClient,
    OpenAICompatibleProvider,
    calculate_credit_cost_usd,
    calculate_token_cost_usd,
    create_llm_provider,
)


def test_cost_calculation_helpers():
    cost = calculate_token_cost_usd(
        input_tokens=1_000_000,
        output_tokens=500_000,
        cached_tokens=200_000,
        pricing={"input_per_m": 0.30, "output_per_m": 2.50, "cached_per_m": 0.03},
    )
    # 0.8M * 0.30 + 0.2M * 0.03 + 0.5M * 2.50 = 0.24 + 0.006 + 1.25 = 1.496
    assert cost == Decimal("1.496000")

    cr_cost = calculate_credit_cost_usd(Decimal("16.00"), {"usd_per_credit": 0.0015})
    assert cr_cost == Decimal("0.024000")


async def test_gemini_provider_vision_thinking_retry_and_cost(tmp_path: Path):
    img_path = tmp_path / "p-01.png"
    Image.new("RGB", (20, 20), color=(255, 255, 255)).save(img_path)

    captured: list[dict] = []
    calls = 0

    async def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        assert request.headers["x-goog-api-key"] == "AIzaMockKey"
        captured.append(json.loads(request.content.decode("utf-8")))
        if calls == 1:
            return httpx.Response(429, text="rate limited")
        return httpx.Response(
            200,
            json={
                "modelVersion": "gemini-3.5-flash-lite-001",
                "candidates": [
                    {
                        "finishReason": "STOP",
                        "content": {
                            "parts": [
                                {"text": "internal thought", "thought": True},
                                {"text": '{"ok": true}'},
                            ]
                        },
                    }
                ],
                "usageMetadata": {
                    "promptTokenCount": 1000,
                    "cachedContentTokenCount": 200,
                    "candidatesTokenCount": 300,
                    "thoughtsTokenCount": 100,
                },
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        provider = create_llm_provider(
            {"provider_type": "gemini", "api_key": "AIzaMockKey"},
            model="gemini-3.5-flash-lite",
            pricing={"input_per_m": 0.30, "output_per_m": 2.50, "cached_per_m": 0.03},
            http_client=client,
        )
        assert isinstance(provider, GeminiProvider)

        resp = await provider.generate(
            system="sys",
            prompt="hello",
            images=[img_path],
            labels=["1"],
            thinking="low",
            response_json_schema={"type": "object"},
            retries=2,
            retry_wait_s=0.0,
        )

    assert calls == 2
    assert resp.text == '{"ok": true}'
    assert resp.finish_reason == "STOP"
    assert resp.usage.input_tokens == 1000
    assert resp.usage.cached_tokens == 200
    assert resp.usage.thinking_tokens == 100
    assert resp.usage.output_tokens == 400
    assert resp.usage.cost_usd == Decimal("0.001246")
    assert captured[0]["generationConfig"]["thinkingConfig"] == {"thinkingLevel": "low"}
    assert captured[0]["generationConfig"]["responseJsonSchema"] == {"type": "object"}

    # Numeric thinking string -> thinkingBudget
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(
            lambda req: httpx.Response(
                200,
                json={
                    "candidates": [{"content": {"parts": [{"text": "{}"}]}}],
                    "usageMetadata": {},
                },
            )
        )
    ) as client2:
        captured_budget: dict = {}

        async def budget_handler(req: httpx.Request) -> httpx.Response:
            captured_budget.update(json.loads(req.content.decode("utf-8")))
            return httpx.Response(
                200,
                json={
                    "candidates": [{"content": {"parts": [{"text": "{}"}]}}],
                    "usageMetadata": {},
                },
            )

        async with httpx.AsyncClient(transport=httpx.MockTransport(budget_handler)) as c3:
            p2 = GeminiProvider(api_key="k", model="gemini-2.5-flash", http_client=c3)
            await p2.generate(system="s", prompt="p", thinking="1024", retry_wait_s=0.0)
        assert captured_budget["generationConfig"]["thinkingConfig"] == {"thinkingBudget": 1024}


async def test_openai_compatible_provider(tmp_path: Path):
    img_path = tmp_path / "p-01.png"
    Image.new("RGB", (10, 10), color=(0, 0, 0)).save(img_path)

    captured_body: dict = {}

    async def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["authorization"] == "Bearer sk-mock"
        captured_body.update(json.loads(request.content.decode("utf-8")))
        return httpx.Response(
            200,
            json={
                "model": "gpt-4.1-mini",
                "choices": [
                    {"finish_reason": "stop", "message": {"content": '{"meta":{"title":"T"}}'}}
                ],
                "usage": {
                    "prompt_tokens": 500,
                    "completion_tokens": 200,
                    "prompt_tokens_details": {"cached_tokens": 100},
                },
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        provider = create_llm_provider(
            {
                "provider_type": "openai_compatible",
                "api_key": "sk-mock",
                "base_url": "https://proxy.example/v1",
            },
            model="gpt-4.1-mini",
            pricing={"input_per_m": 0.40, "output_per_m": 1.60, "cached_per_m": 0.10},
            http_client=client,
        )
        assert isinstance(provider, OpenAICompatibleProvider)

        resp = await provider.generate(
            system="sys",
            prompt="parse",
            images=[img_path],
            thinking="medium",
            retries=1,
            retry_wait_s=0.0,
        )

    assert resp.text == '{"meta":{"title":"T"}}'
    assert resp.usage.input_tokens == 500
    assert resp.usage.output_tokens == 200
    assert resp.usage.cached_tokens == 100
    assert captured_body["reasoning_effort"] == "medium"
    assert captured_body["response_format"] == {"type": "json_object"}
    assert isinstance(captured_body["messages"][1]["content"], list)


async def test_llamacloud_parse_and_extract_clients(tmp_path: Path):
    pdf_file = tmp_path / "exam.pdf"
    pdf_file.write_bytes(b"%PDF-1.4 fake content")

    class FakeModel:
        def __init__(self, payload: dict):
            self._payload = payload

        def model_dump(self, mode: str = "json") -> dict:
            return self._payload

    class FakeParseAPI:
        def __init__(self):
            self.calls = 0

        def parse(self, **kwargs):
            self.calls += 1
            return FakeModel(
                {
                    "job": {"id": "pjob-1", "status": "COMPLETED", "tier": kwargs["tier"], "usage": {}},
                    "items": {"pages": [{"page_number": 1, "items": []}, {"page_number": 2, "items": []}]},
                }
            )

    parse_api = FakeParseAPI()
    parse_client = LlamaParseClient(
        api_key="llx-test",
        pricing={"usd_per_credit": 0.0015, "parse_credits_per_page": 3},
        cache_dir=tmp_path / "cache_parse",
        client_factory=lambda **kw: SimpleNamespace(parsing=parse_api),
    )

    p_res1 = await parse_client.parse(pdf_file, tier="cost_effective", use_cache=True)
    assert p_res1.cached is False
    assert p_res1.credits == Decimal("6.00")
    assert p_res1.cost_usd == Decimal("0.009000")

    p_res2 = await parse_client.parse(pdf_file, tier="cost_effective", use_cache=True)
    assert p_res2.cached is True
    assert parse_api.calls == 1

    # LlamaExtract polling + parse_credits fallback
    poll_count = 0

    class FakeExtractAPI:
        def create(self, **kwargs):
            return SimpleNamespace(id="ejob-1", status="PENDING")

        def get(self, job_id: str, expand=None):
            nonlocal poll_count
            if expand:
                return FakeModel(
                    {
                        "id": job_id,
                        "status": "COMPLETED",
                        "extract_result": {"meta": {"title": "Exam"}, "sections": []},
                        "extract_metadata": {"field_metadata": {}},
                        "usage": {"credits": 10, "extract_credits": 10, "parse_credits": None},
                    }
                )
            poll_count += 1
            return SimpleNamespace(id=job_id, status="COMPLETED" if poll_count >= 1 else "PENDING")

    class FakeFilesAPI:
        def create(self, **kwargs):
            return SimpleNamespace(id="file-1")

    extract_client = LlamaExtractClient(
        api_key="llx-test",
        pricing={"usd_per_credit": 0.0015, "credits_per_page": 5, "parse_credits_per_page": 3},
        cache_dir=tmp_path / "cache_extract",
        client_factory=lambda **kw: SimpleNamespace(files=FakeFilesAPI(), extract=FakeExtractAPI()),
    )

    e_res = await extract_client.extract(
        pdf_file,
        data_schema={"type": "object"},
        system_prompt="sys",
        tier="cost_effective",
        parse_tier="cost_effective",
        poll_interval_s=0.0,
        n_pages=2,
    )
    # 10 extract_credits + 2 pages * 3 parse_credits = 16 credits
    assert e_res.credits == Decimal("16.00")
    assert e_res.cost_usd == Decimal("0.024000")
    assert e_res.extract_result["meta"]["title"] == "Exam"
