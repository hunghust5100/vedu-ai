from __future__ import annotations

from decimal import Decimal
import uuid

from cryptography.fernet import Fernet
import httpx
import pytest
from redis.asyncio import Redis
from sqlalchemy import delete, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.api.deps import get_queue_client
from app.core.config import settings
from app.core.database import get_db
from app.core.redis import queue_name_for
from app.main import app
from app.models import Job, JobLog, JobStatus, Provider, ProviderType, ServiceConfig
from app.repositories import ProviderRepository, ServiceConfigRepository
from app.services import SERVICE_REGISTRY, BaseAIService, ServiceExecutionResult, StepLogData
from app.workers import RedisQueueClient

TEST_ADMIN_KEY = "test-job-service-key"


def _auth_headers() -> dict[str, str]:
    return {"X-API-Key": TEST_ADMIN_KEY}


async def _get_db_or_skip():
    engine = create_async_engine(settings.database_url, pool_pre_ping=True)
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
    except Exception as exc:
        await engine.dispose()
        pytest.skip(f"PostgreSQL chưa sẵn sàng để chạy job service test: {exc}")

    session_factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    return engine, session_factory


async def _get_redis_or_skip() -> Redis:
    client = Redis.from_url(settings.redis_url, decode_responses=True)
    try:
        await client.ping()
    except Exception as exc:
        await client.aclose()
        pytest.skip(f"Redis chưa sẵn sàng để chạy job service test: {exc}")
    return client


async def test_job_api_run_sync_enqueue_list_logs_and_delete(monkeypatch: pytest.MonkeyPatch):
    engine, session_factory = await _get_db_or_skip()
    redis = await _get_redis_or_skip()
    monkeypatch.setattr(settings, "admin_api_key", TEST_ADMIN_KEY)
    monkeypatch.setattr(
        settings,
        "encryption_master_key",
        Fernet.generate_key().decode("utf-8"),
    )

    suffix = uuid.uuid4().hex[:8]
    svc_code = f"job_svc_{suffix}"

    class FakeSyncService(BaseAIService):
        service_code = svc_code

        async def execute(self, job_input: dict, config: dict) -> ServiceExecutionResult:
            return ServiceExecutionResult(
                output={
                    "received_text": job_input.get("text"),
                    "used_model": config.get("model"),
                    "used_thinking": config.get("thinking"),
                    "has_api_key": bool(config.get("api_key")),
                },
                model=config.get("model"),
                input_tokens=40,
                output_tokens=15,
                cost_usd=Decimal("0.000050"),
                step_logs=[
                    StepLogData(
                        step="llm_call",
                        tokens_in=40,
                        tokens_out=15,
                        cost_usd=Decimal("0.000050"),
                    )
                ],
            )

    SERVICE_REGISTRY[svc_code] = FakeSyncService
    queue_client = RedisQueueClient(redis)

    async def _override_get_db():
        async with session_factory() as session:
            yield session

    app.dependency_overrides[get_db] = _override_get_db
    app.dependency_overrides[get_queue_client] = lambda: queue_client

    provider_ids: list[uuid.UUID] = []
    config_ids: list[uuid.UUID] = []
    job_ids: list[uuid.UUID] = []

    try:
        await redis.delete(queue_name_for(svc_code))

        async with session_factory() as session:
            provider = Provider(
                code=f"gem_{suffix}",
                name="Gemini Job Test",
                provider_type=ProviderType.GEMINI.value,
                encrypted_api_key="",
                key_hint="",
                is_active=True,
            )
            provider.set_api_key("AIzaJobSecret123456")
            await ProviderRepository(session).create(provider)
            provider_ids.append(provider.id)

            cfg = ServiceConfig(
                service_code=svc_code,
                code="default",
                name="Default",
                pipeline_type="llm",
                provider_id=provider.id,
                model="gemini-2.5-flash",
                default_thinking="low",
                is_default=True,
                config={"dpi": 150},
                is_active=True,
            )
            await ServiceConfigRepository(session).create(cfg)
            config_ids.append(cfg.id)
            await session.commit()

        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test",
        ) as client:
            # 1. POST /services/{code}/run (sync) kèm overrides
            run_resp = await client.post(
                f"/api/v1/services/{svc_code}/run",
                headers=_auth_headers(),
                json={
                    "external_id": f"ext_sync_{suffix}",
                    "input": {"text": "ping"},
                    "overrides": {"model": "gemini-3.5-flash-lite", "thinking": "high"},
                },
            )
            assert run_resp.status_code == 200
            run_body = run_resp.json()
            sync_job_id = uuid.UUID(run_body["id"])
            job_ids.append(sync_job_id)
            assert run_body["status"] == JobStatus.SUCCEEDED.value
            assert run_body["webhook_status"] is None
            assert run_body["output"] == {
                "received_text": "ping",
                "used_model": "gemini-3.5-flash-lite",
                "used_thinking": "high",
                "has_api_key": True,
            }
            # Tuyệt đối không lộ API key trong config_snapshot
            assert "AIzaJobSecret123456" not in str(run_body["config_snapshot"])
            assert "api_key" not in run_body["config_snapshot"]
            assert len(run_body["logs"]) == 1
            assert run_body["logs"][0]["step"] == "llm_call"

            # 2. POST /services/{code}/jobs (async 202) -> đẩy vào Redis queue
            enqueue_resp = await client.post(
                f"/api/v1/services/{svc_code}/jobs",
                headers=_auth_headers(),
                json={
                    "external_id": f"ext_async_{suffix}",
                    "input": {"text": "queued"},
                },
            )
            assert enqueue_resp.status_code == 202
            enq_body = enqueue_resp.json()
            async_job_id = uuid.UUID(enq_body["id"])
            job_ids.append(async_job_id)
            assert enq_body["status"] == JobStatus.QUEUED.value

            popped = await queue_client.dequeue_job([svc_code], timeout=1)
            assert popped is not None
            assert popped.job_id == async_job_id

            # 3. GET /jobs (phân trang & lọc), GET /jobs/{id}, GET /jobs/{id}/logs
            listed = await client.get(
                "/api/v1/jobs",
                headers=_auth_headers(),
                params={"service_code": svc_code, "limit": 10, "offset": 0},
            )
            assert listed.status_code == 200
            assert listed.json()["total"] == 2

            detail = await client.get(
                f"/api/v1/jobs/{sync_job_id}",
                headers=_auth_headers(),
            )
            assert detail.status_code == 200
            assert len(detail.json()["logs"]) == 1

            logs_resp = await client.get(
                f"/api/v1/jobs/{sync_job_id}/logs",
                headers=_auth_headers(),
            )
            assert logs_resp.status_code == 200
            assert len(logs_resp.json()) == 1

            # 4. DELETE /jobs/{id} xóa luôn job_logs
            assert (
                await client.delete(f"/api/v1/jobs/{sync_job_id}", headers=_auth_headers())
            ).status_code == 204
            assert (
                await client.get(f"/api/v1/jobs/{sync_job_id}", headers=_auth_headers())
            ).status_code == 404
    finally:
        SERVICE_REGISTRY.pop(svc_code, None)
        app.dependency_overrides.clear()
        await redis.delete(queue_name_for(svc_code))
        await redis.aclose()
        async with session_factory() as cleanup:
            if job_ids:
                await cleanup.execute(delete(JobLog).where(JobLog.job_id.in_(job_ids)))
                await cleanup.execute(delete(Job).where(Job.id.in_(job_ids)))
            if config_ids:
                await cleanup.execute(
                    delete(ServiceConfig).where(ServiceConfig.id.in_(config_ids))
                )
            if provider_ids:
                await cleanup.execute(delete(Provider).where(Provider.id.in_(provider_ids)))
            await cleanup.commit()
        await engine.dispose()
