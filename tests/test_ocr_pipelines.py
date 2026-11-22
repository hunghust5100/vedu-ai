from __future__ import annotations

from decimal import Decimal
import json
from pathlib import Path
from types import SimpleNamespace
import uuid

from cryptography.fernet import Fernet
import httpx
import pymupdf
import pytest
from redis.asyncio import Redis
from sqlalchemy import delete, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.api.deps import get_queue_client
from app.core.config import settings
from app.core.database import get_db
from app.core.redis import WEBHOOK_QUEUE_NAME, WEBHOOK_RETRY_ZSET_NAME, queue_name_for
from app.core.security import sign_webhook_payload
from app.main import app
from app.models import (
    Job,
    JobLog,
    JobLogStatus,
    JobStatus,
    Provider,
    ProviderType,
    ServiceConfig,
    Webhook,
    WebhookStatus,
)
from app.providers.base import BaseLLMProvider, LLMResponse, LLMUsage
from app.providers.gemini import GeminiProvider
from app.providers.llamacloud import LlamaExtractClient, LlamaParseClient
from app.repositories import ProviderRepository, ServiceConfigRepository, WebhookRepository
from app.services import SERVICE_REGISTRY
from app.services.ocr.pipelines import (
    LLMPipeline,
    LlamaExtractPipeline,
    LlamaParsePipeline,
    OCRJobContext,
)
from app.workers import RedisQueueClient, WebhookDispatcher, WorkerRunner

TEST_ADMIN_KEY = "test-ocr-e2e-key"


def _auth_headers() -> dict[str, str]:
    return {"X-API-Key": TEST_ADMIN_KEY}


def _make_pdf(path: Path, pages: int = 2) -> Path:
    doc = pymupdf.open()
    for i in range(pages):
        pg = doc.new_page(width=400, height=600)
        pg.insert_text((40, 60), f"Cau {i + 1}. Noi dung trang {i + 1}")
    doc.save(path)
    doc.close()
    return path


class _SequenceLLM(BaseLLMProvider):
    def __init__(self, responses: list[LLMResponse]) -> None:
        super().__init__(api_key="fake", model="gemini-2.5-flash")
        self._iter = iter(responses)
        self.calls: list[dict] = []

    async def generate(self, **kwargs) -> LLMResponse:
        self.calls.append(kwargs)
        return next(self._iter)


def _ctx(
    tmp_path: Path,
    pdf_path: Path,
    *,
    params: dict | None = None,
    runtime_config: dict | None = None,
    model: str = "gemini-2.5-flash",
) -> OCRJobContext:
    job_id = "job-test-1"
    job_dir = tmp_path / "jobs" / job_id
    return OCRJobContext(
        job_id=job_id,
        exam_id="sample-exam",
        pdf_path=pdf_path,
        job_dir=job_dir,
        images_dir=job_dir / "images",
        images_prefix=f"jobs/{job_id}/images",
        raw_dir=job_dir / "raw",
        pages_dir=job_dir / "pages",
        runtime_config=runtime_config or {},
        params=params or {},
        model=model,
        thinking="low",
    )


async def test_ocr_pipeline_llm_chunking_content_retry_and_crop(tmp_path: Path):
    pdf_path = _make_pdf(tmp_path / "exam.pdf", pages=2)

    chunk1_json = json.dumps(
        {
            "meta": {"title": "De Thi Mau"},
            "sections": [
                {
                    "id": "p1",
                    "label": "PHẦN I",
                    "items": [
                        {
                            "type": "single_choice",
                            "id": "p1-q1",
                            "number": "1",
                            "content": [
                                "Tính $1+1$",
                                '[[image page=1 box_2d=100,100,400,500 kind=figure alt="Hinh 1"]]',
                            ],
                            "options": [
                                {"key": "A", "content": ["2"]},
                                {"key": "B", "content": ["3"]},
                            ],
                            "answer": {"key": "A"},
                        }
                    ],
                }
            ],
        },
        ensure_ascii=False,
    )
    chunk2_json = json.dumps(
        {
            "meta": {"title": "", "subject": "Toán"},
            "sections": [
                {
                    "id": "p1",
                    "label": "PHẦN I",
                    "items": [
                        {
                            "type": "short_answer",
                            "id": "p1-q2",
                            "number": "2",
                            "content": ["Tìm nghiệm $x=5$"],
                            "answer": {"value": "5"},
                        }
                    ],
                }
            ],
        },
        ensure_ascii=False,
    )

    fake_llm = _SequenceLLM(
        [
            # Chunk 1 attempt 1 -> rỗng (RECITATION) -> retry
            LLMResponse(
                text="",
                usage=LLMUsage(input_tokens=100, output_tokens=0, cost_usd=Decimal("0.000030"), duration_ms=10),
                finish_reason="RECITATION",
            ),
            # Chunk 1 attempt 2 -> thành công
            LLMResponse(
                text=chunk1_json,
                usage=LLMUsage(input_tokens=100, output_tokens=80, cost_usd=Decimal("0.000230"), duration_ms=20),
                finish_reason="STOP",
            ),
            # Chunk 2 attempt 1 -> thành công
            LLMResponse(
                text=chunk2_json,
                usage=LLMUsage(input_tokens=90, output_tokens=60, cost_usd=Decimal("0.000177"), duration_ms=15),
                finish_reason="STOP",
            ),
        ]
    )

    ctx = _ctx(
        tmp_path,
        pdf_path,
        params={"dpi": 72, "max_pages_per_call": 1, "content_retries": 2, "structured_output": True},
    )
    pipeline = LLMPipeline(llm_factory=lambda _: fake_llm)
    res = await pipeline.run(ctx)

    exam = res.output["exam"]
    assert exam["meta"]["title"] == "De Thi Mau"
    assert exam["meta"]["subject"] == "Toán"
    assert exam["meta"]["totalQuestions"] == 2
    assert res.input_tokens == 290
    assert res.output_tokens == 140
    assert res.cost_usd == Decimal("0.000437")
    assert res.usage_meta["figures_cropped"] == 1
    assert len(res.output["artifacts"]["images"]) == 1
    assert (ctx.images_dir / "p01_f1.png").is_file()
    assert [log.status for log in res.step_logs] == [
        JobLogStatus.RETRYING.value,
        JobLogStatus.OK.value,
        JobLogStatus.OK.value,
    ]


async def test_ocr_pipeline_llama_extract_citation_crop_and_true_false(tmp_path: Path):
    pdf_path = _make_pdf(tmp_path / "extract.pdf", pages=1)

    class FakeModel:
        def __init__(self, payload: dict):
            self._payload = payload

        def model_dump(self, mode: str = "json") -> dict:
            return self._payload

    extract_payload = {
        "meta": {"title": "De Extract"},
        "sections": [
            {
                "id": "p1",
                "label": "PHẦN II",
                "items": [
                    {},  # item rỗng sẽ bị lọc bỏ
                    {
                        "type": "true_false",
                        "id": "p1-q1",
                        "number": "1",
                        "content": [
                            "Cho đồ thị sau:",
                            '[[image kind=graph alt="Do thi"]]',
                        ],
                        "statements": [
                            {"key": "a", "content": ["Đúng"]},
                            {"key": "b", "content": ["Sai"]},
                        ],
                        "answer": {
                            "values": [
                                {"key": "a", "value": True},
                                {"key": "b", "value": False},
                            ]
                        },
                    },
                ],
            }
        ],
    }
    extract_meta = {
        "field_metadata": {
            "document_metadata": {
                "sections": [
                    {
                        "items": [
                            {},
                            {
                                "content": [
                                    {},
                                    {
                                        "citation": [
                                            {
                                                "page": 1,
                                                "bounding_boxes": [{"x": 40, "y": 120, "w": 200, "h": 180}],
                                            }
                                        ]
                                    },
                                ]
                            },
                        ]
                    }
                ]
            }
        }
    }

    fake_sdk = SimpleNamespace(
        files=SimpleNamespace(create=lambda **kw: SimpleNamespace(id="f-1")),
        extract=SimpleNamespace(
            create=lambda **kw: SimpleNamespace(id="ex-1", status="COMPLETED"),
            get=lambda jid, expand=None: FakeModel(
                {
                    "id": jid,
                    "status": "COMPLETED",
                    "extract_result": extract_payload,
                    "extract_metadata": extract_meta,
                    "usage": {"credits": 8},
                }
            ),
        ),
    )

    ctx = _ctx(
        tmp_path,
        pdf_path,
        params={
            "dpi": 72,
            "extract_tier": "cost_effective",
            "parse_tier": "cost_effective",
            "pricing": {"usd_per_credit": 0.0015},
        },
        model="cost_effective",
    )
    pipeline = LlamaExtractPipeline(
        extract_client_factory=lambda c: LlamaExtractClient(
            api_key="llx-fake",
            pricing=c.params.get("pricing"),
            client_factory=lambda **kw: fake_sdk,
        )
    )

    res = await pipeline.run(ctx)
    exam = res.output["exam"]
    items = exam["sections"][0]["items"]
    assert len(items) == 1
    assert items[0]["answer"]["values"] == {"a": True, "b": False}
    img_block = items[0]["content"][1]
    assert img_block["type"] == "image"
    assert img_block["src"] == "jobs/job-test-1/images/p01_f1.png"
    assert img_block["source"]["pages"] == [1]
    assert (ctx.images_dir / "p01_f1.png").is_file()
    assert res.credits == Decimal("8.00")
    assert res.cost_usd == Decimal("0.012000")
    assert res.step_logs[0].step == "llama_extract"


async def test_ocr_pipeline_llama_parse_figures_and_early_stop_retry(tmp_path: Path):
    pdf_path = _make_pdf(tmp_path / "parse.pdf", pages=1)

    class FakeModel:
        def __init__(self, payload: dict):
            self._payload = payload

        def model_dump(self, mode: str = "json") -> dict:
            return self._payload

    parse_payload = {
        "job": {"id": "lp-1", "status": "COMPLETED", "tier": "agentic", "usage": {"credits": 10}},
        "items": {
            "pages": [
                {
                    "page_number": 1,
                    "page_width": 400,
                    "page_height": 600,
                    "items": [
                        {"type": "header", "md": "Header bi bo qua"},
                        {"type": "text", "md": "PHẦN I\nCâu 1. Quan sát hình sau và trả lời câu hỏi chi tiết."},
                        {
                            "type": "image",
                            "bbox": [{"x": 80, "y": 150, "w": 200, "h": 150, "label": "image"}],
                        },
                        {"type": "text", "md": "Câu 2. Tính giá trị biểu thức toán học sau đây."},
                    ],
                }
            ]
        },
    }

    fake_parse_sdk = SimpleNamespace(
        parsing=SimpleNamespace(parse=lambda **kw: FakeModel(parse_payload))
    )

    # Attempt 1 chỉ trả 1/2 câu -> bị _validate_chunk từ chối (early_stop_ratio=0.9)
    incomplete_json = json.dumps(
        {
            "meta": {"title": "De Parse"},
            "sections": [
                {
                    "id": "p1",
                    "label": "PHẦN I",
                    "items": [
                        {"type": "short_answer", "id": "p1-q1", "number": "1", "content": ["Câu 1."]}
                    ],
                }
            ],
        },
        ensure_ascii=False,
    )
    complete_json = json.dumps(
        {
            "meta": {"title": "De Parse"},
            "sections": [
                {
                    "id": "p1",
                    "label": "PHẦN I",
                    "items": [
                        {
                            "type": "short_answer",
                            "id": "p1-q1",
                            "number": "1",
                            "content": [
                                "Quan sát hình sau và trả lời câu hỏi chi tiết.",
                                '[[image figure=h1_1 kind=figure alt="Hinh parse"]]',
                            ],
                        },
                        {
                            "type": "short_answer",
                            "id": "p1-q2",
                            "number": "2",
                            "content": ["Tính giá trị biểu thức toán học sau đây."],
                        },
                    ],
                }
            ],
        },
        ensure_ascii=False,
    )

    fake_llm = _SequenceLLM(
        [
            LLMResponse(
                text=incomplete_json,
                usage=LLMUsage(input_tokens=100, output_tokens=50, cost_usd=Decimal("0.000155"), duration_ms=10),
                finish_reason="STOP",
            ),
            LLMResponse(
                text=complete_json,
                usage=LLMUsage(input_tokens=100, output_tokens=90, cost_usd=Decimal("0.000255"), duration_ms=15),
                finish_reason="STOP",
            ),
        ]
    )

    ctx = _ctx(
        tmp_path,
        pdf_path,
        params={
            "dpi": 72,
            "parse_tier": "agentic",
            "content_retries": 2,
            "pricing": {"usd_per_credit": 0.0015},
        },
    )
    pipeline = LlamaParsePipeline(
        llm_factory=lambda _: fake_llm,
        parse_client_factory=lambda c: LlamaParseClient(
            api_key="llx-fake",
            pricing=c.params.get("pricing"),
            client_factory=lambda **kw: fake_parse_sdk,
        ),
    )

    res = await pipeline.run(ctx)
    assert res.credits == Decimal("10.00")
    # parse 10 * 0.0015 = 0.015 + llm (0.000155 + 0.000255) = 0.015410
    assert res.cost_usd == Decimal("0.015410")
    assert res.usage_meta["figures_detected"] == 1
    assert res.usage_meta["figures_cropped"] == 1
    assert (ctx.images_dir / "p01_h1_1.png").is_file()
    assert [s.step for s in res.step_logs] == ["llama_parse", "llm_call", "llm_call"]
    assert [s.status for s in res.step_logs] == [
        JobLogStatus.OK.value,
        JobLogStatus.RETRYING.value,
        JobLogStatus.OK.value,
    ]


async def test_ocr_service_e2e_via_http_run_and_async_worker_webhook(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
):
    engine = create_async_engine(settings.database_url, pool_pre_ping=True)
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
    except Exception as exc:
        await engine.dispose()
        pytest.skip(f"PostgreSQL chưa sẵn sàng: {exc}")

    redis = Redis.from_url(settings.redis_url, decode_responses=True)
    try:
        await redis.ping()
    except Exception as exc:
        await redis.aclose()
        await engine.dispose()
        pytest.skip(f"Redis chưa sẵn sàng: {exc}")

    assert "ocr" in SERVICE_REGISTRY

    session_factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    monkeypatch.setattr(settings, "admin_api_key", TEST_ADMIN_KEY)
    monkeypatch.setattr(settings, "encryption_master_key", Fernet.generate_key().decode("utf-8"))
    monkeypatch.setattr(settings, "storage_dir", tmp_path / "storage")
    settings.storage_dir.mkdir(parents=True, exist_ok=True)

    pdf_path = _make_pdf(settings.storage_dir / "e2e_exam.pdf", pages=1)
    mock_exam_json = json.dumps(
        {
            "meta": {"title": "De E2E"},
            "sections": [
                {
                    "id": "p1",
                    "label": "PHẦN I",
                    "items": [
                        {
                            "type": "single_choice",
                            "id": "p1-q1",
                            "number": "1",
                            "content": ["$2+2$ bằng mấy?"],
                            "options": [
                                {"key": "A", "content": ["4"]},
                                {"key": "B", "content": ["5"]},
                            ],
                            "answer": {"key": "A"},
                        }
                    ],
                }
            ],
        },
        ensure_ascii=False,
    )

    async def gemini_transport_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "modelVersion": "gemini-2.5-flash",
                "candidates": [{"finishReason": "STOP", "content": {"parts": [{"text": mock_exam_json}]}}],
                "usageMetadata": {
                    "promptTokenCount": 500,
                    "candidatesTokenCount": 120,
                    "thoughtsTokenCount": 30,
                },
            },
        )

    mock_gemini_client = httpx.AsyncClient(transport=httpx.MockTransport(gemini_transport_handler))
    orig_gemini_init = GeminiProvider.__init__

    def _patched_gemini_init(self, *args, **kwargs):
        if kwargs.get("http_client") is None:
            kwargs["http_client"] = mock_gemini_client
        orig_gemini_init(self, *args, **kwargs)

    monkeypatch.setattr(GeminiProvider, "__init__", _patched_gemini_init)

    webhook_deliveries: list[tuple[dict[str, str], bytes]] = []

    async def webhook_handler(request: httpx.Request) -> httpx.Response:
        webhook_deliveries.append((dict(request.headers), request.content))
        return httpx.Response(200, json={"received": True})

    queue_client = RedisQueueClient(redis)

    async def _override_get_db():
        async with session_factory() as session:
            yield session

    app.dependency_overrides[get_db] = _override_get_db
    app.dependency_overrides[get_queue_client] = lambda: queue_client

    suffix = uuid.uuid4().hex[:8]
    provider_ids: list[uuid.UUID] = []
    config_ids: list[uuid.UUID] = []
    webhook_ids: list[uuid.UUID] = []
    job_ids: list[uuid.UUID] = []

    try:
        await redis.delete(queue_name_for("ocr"), WEBHOOK_QUEUE_NAME, WEBHOOK_RETRY_ZSET_NAME)

        async with session_factory() as session:
            provider = Provider(
                code=f"gem_e2e_{suffix}",
                name="Gemini E2E",
                provider_type=ProviderType.GEMINI.value,
                encrypted_api_key="",
                key_hint="",
                is_active=True,
            )
            provider.set_api_key("AIzaE2ESecret9999")
            await ProviderRepository(session).create(provider)
            provider_ids.append(provider.id)

            cfg = ServiceConfig(
                service_code="ocr",
                code=f"llm_e2e_{suffix}",
                name="OCR E2E",
                pipeline_type="llm",
                provider_id=provider.id,
                model="gemini-2.5-flash",
                default_thinking="low",
                is_default=False,
                config={
                    "dpi": 72,
                    "prompt": "ocr/image-to-exam.v5.md",
                    "structured_output": True,
                    "pricing": {"input_per_m": 0.30, "output_per_m": 2.50},
                },
                is_active=True,
            )
            await ServiceConfigRepository(session).create(cfg)
            config_ids.append(cfg.id)

            hook = Webhook(
                service_code="ocr",
                url="https://backend.example/api/webhooks/ocr",
                events=["job.completed", "job.failed"],
                is_active=True,
            )
            hook.set_secret("whsec_e2e_secret")
            await WebhookRepository(session).create(hook)
            webhook_ids.append(hook.id)
            await session.commit()

        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test",
        ) as api_client:
            # 1. Chạy đồng bộ POST /api/v1/services/ocr/run
            sync_resp = await api_client.post(
                "/api/v1/services/ocr/run",
                headers=_auth_headers(),
                json={
                    "external_id": f"exam_sync_{suffix}",
                    "config_code": cfg.code,
                    "input": {"file_path": str(pdf_path)},
                },
            )
            assert sync_resp.status_code == 200
            sync_body = sync_resp.json()
            job_ids.append(uuid.UUID(sync_body["id"]))
            assert sync_body["status"] == JobStatus.SUCCEEDED.value
            assert sync_body["webhook_status"] is None
            assert sync_body["output"]["exam"]["meta"]["title"] == "De E2E"
            assert sync_body["input_tokens"] == 500
            assert sync_body["output_tokens"] == 150
            assert len(sync_body["logs"]) == 1
            assert sync_body["logs"][0]["step"] == "llm_call"

            # 2. Chạy bất đồng bộ POST /api/v1/services/ocr/jobs -> Worker -> Webhook
            async_resp = await api_client.post(
                "/api/v1/services/ocr/jobs",
                headers=_auth_headers(),
                json={
                    "external_id": f"exam_async_{suffix}",
                    "config_code": cfg.code,
                    "input": {"file_path": str(pdf_path)},
                },
            )
            assert async_resp.status_code == 202
            async_job_id = uuid.UUID(async_resp.json()["id"])
            job_ids.append(async_job_id)

            async with httpx.AsyncClient(
                transport=httpx.MockTransport(webhook_handler)
            ) as wh_http:
                runner = WorkerRunner(
                    queue_client=queue_client,
                    session_factory=session_factory,
                    service_codes=["ocr"],
                )
                runner.webhook_dispatcher = WebhookDispatcher(
                    session_factory=session_factory,
                    queue_client=queue_client,
                    http_client=wh_http,
                )

                assert await runner.run_once_job() is True
                assert await runner.run_once_webhook() is True

            # Xác minh kết quả qua GET /api/v1/jobs/{job_id}
            detail_resp = await api_client.get(
                f"/api/v1/jobs/{async_job_id}",
                headers=_auth_headers(),
            )
            assert detail_resp.status_code == 200
            detail = detail_resp.json()
            assert detail["status"] == JobStatus.SUCCEEDED.value
            assert detail["webhook_status"] == WebhookStatus.DELIVERED.value
            assert detail["output"]["exam"]["meta"]["totalQuestions"] == 1
            assert [l["step"] for l in detail["logs"]] == ["llm_call", "webhook"]

            # Xác minh chữ ký HMAC-SHA256 webhook
            assert len(webhook_deliveries) == 1
            wh_headers, wh_body = webhook_deliveries[0]
            assert wh_headers["x-webhook-signature"] == sign_webhook_payload(
                "whsec_e2e_secret", wh_body
            )
            parsed_wh = json.loads(wh_body.decode("utf-8"))
            assert parsed_wh["event"] == "job.completed"
            assert parsed_wh["job_id"] == str(async_job_id)
    finally:
        await mock_gemini_client.aclose()
        app.dependency_overrides.clear()
        await redis.delete(queue_name_for("ocr"), WEBHOOK_QUEUE_NAME, WEBHOOK_RETRY_ZSET_NAME)
        await redis.aclose()
        async with session_factory() as cleanup:
            if job_ids:
                await cleanup.execute(delete(JobLog).where(JobLog.job_id.in_(job_ids)))
                await cleanup.execute(delete(Job).where(Job.id.in_(job_ids)))
            if webhook_ids:
                await cleanup.execute(delete(Webhook).where(Webhook.id.in_(webhook_ids)))
            if config_ids:
                await cleanup.execute(
                    delete(ServiceConfig).where(ServiceConfig.id.in_(config_ids))
                )
            if provider_ids:
                await cleanup.execute(delete(Provider).where(Provider.id.in_(provider_ids)))
            await cleanup.commit()
        await engine.dispose()
