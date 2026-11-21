from __future__ import annotations

import uuid
from decimal import Decimal

from cryptography.fernet import Fernet
import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import settings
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
from app.repositories import (
    JobLogRepository,
    JobRepository,
    ProviderRepository,
    ServiceConfigRepository,
    WebhookRepository,
)


async def _get_session_or_skip():
    engine = create_async_engine(settings.database_url, pool_pre_ping=True)
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
    except Exception as exc:
        await engine.dispose()
        pytest.skip(f"PostgreSQL chưa sẵn sàng để chạy repository test: {exc}")

    session_factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    return engine, session_factory


async def test_provider_and_service_config_repositories(monkeypatch: pytest.MonkeyPatch):
    engine, session_factory = await _get_session_or_skip()
    monkeypatch.setattr(
        settings,
        "encryption_master_key",
        Fernet.generate_key().decode("utf-8"),
    )

    suffix = uuid.uuid4().hex[:8]
    svc_code = f"solve_{suffix}"
    provider_ids: list[uuid.UUID] = []
    config_ids: list[uuid.UUID] = []

    try:
        async with session_factory() as session:
            provider_repo = ProviderRepository(session)
            config_repo = ServiceConfigRepository(session)

            p1 = Provider(
                code=f"gem_{suffix}",
                name="Gemini Test",
                provider_type=ProviderType.GEMINI.value,
                encrypted_api_key="",
                key_hint="",
                is_active=True,
            )
            p1.set_api_key("AIzaRepoKey12345")
            p2 = Provider(
                code=f"off_{suffix}",
                name="Inactive Provider",
                provider_type=ProviderType.OPENAI_COMPATIBLE.value,
                encrypted_api_key="",
                key_hint="not-set",
                is_active=False,
            )
            await provider_repo.create(p1)
            await provider_repo.create(p2)
            provider_ids.extend([p1.id, p2.id])

            fetched = await provider_repo.get_by_code(p1.code)
            assert fetched is not None and fetched.id == p1.id

            active_codes = {p.code for p in await provider_repo.list_active()}
            assert p1.code in active_codes
            assert p2.code not in active_codes

            pmap = await provider_repo.get_map_by_ids([p1.id, p2.id, None])
            assert set(pmap.keys()) == {p1.id, p2.id}

            with pytest.raises(AttributeError):
                await provider_repo.update_fields(p1, non_existent_field="abc")

            c1 = ServiceConfig(
                service_code=svc_code,
                code="fast",
                name="Fast",
                pipeline_type="llm",
                provider_id=p1.id,
                model="gemini-2.5-flash",
                is_default=True,
            )
            c2 = ServiceConfig(
                service_code=svc_code,
                code="deep",
                name="Deep",
                pipeline_type="llm",
                provider_id=p1.id,
                model="gemini-2.5-pro",
                is_default=False,
            )
            await config_repo.create_many([c1, c2])
            config_ids.extend([c1.id, c2.id])

            assert await config_repo.exists_for_provider(p1.id) is True
            assert await config_repo.exists_for_provider(p2.id) is False

            default_cfg = await config_repo.get_default(svc_code)
            assert default_cfg is not None and default_cfg.code == "fast"

            by_pair = await config_repo.get_by_service_and_code(svc_code, "deep")
            assert by_pair is not None and by_pair.id == c2.id

            # Chuyển default từ fast sang deep bằng clear_default -> không vi phạm partial unique index
            cleared = await config_repo.clear_default(svc_code, exclude_id=c2.id)
            assert cleared == 1
            await config_repo.update_fields(c2, is_default=True)

            listed = await config_repo.list_by_service(svc_code)
            assert [c.code for c in listed] == ["deep", "fast"]
            await session.commit()
    finally:
        async with session_factory() as cleanup:
            if config_ids:
                await ServiceConfigRepository(cleanup).delete_where(ServiceConfig.id.in_(config_ids))
            if provider_ids:
                await ProviderRepository(cleanup).delete_where(Provider.id.in_(provider_ids))
            await cleanup.commit()
        await engine.dispose()


async def test_webhook_job_and_job_log_repositories():
    engine, session_factory = await _get_session_or_skip()

    suffix = uuid.uuid4().hex[:8]
    svc_code = f"ocr_{suffix}"
    webhook_ids: list[uuid.UUID] = []
    job_ids: list[uuid.UUID] = []

    try:
        async with session_factory() as session:
            wh_repo = WebhookRepository(session)
            job_repo = JobRepository(session)
            log_repo = JobLogRepository(session)

            wh_service = Webhook(
                service_code=svc_code,
                url="https://example.com/service",
                events=["job.completed"],
                is_active=True,
            )
            wh_global = Webhook(
                service_code=None,
                url="https://example.com/global",
                events=["job.completed", "job.failed"],
                is_active=True,
            )
            wh_inactive = Webhook(
                service_code=svc_code,
                url="https://example.com/inactive",
                events=["job.completed"],
                is_active=False,
            )
            await wh_repo.create_many([wh_service, wh_global, wh_inactive])
            webhook_ids.extend([wh_service.id, wh_global.id, wh_inactive.id])

            completed_hooks = await wh_repo.list_active_for_service(svc_code, event="job.completed")
            completed_urls = {h.url for h in completed_hooks}
            assert "https://example.com/service" in completed_urls
            assert "https://example.com/global" in completed_urls
            assert "https://example.com/inactive" not in completed_urls

            failed_hooks = await wh_repo.list_active_for_service(svc_code, event="job.failed")
            failed_urls = {h.url for h in failed_hooks}
            assert "https://example.com/global" in failed_urls
            assert "https://example.com/service" not in failed_urls

            cfg_id = uuid.uuid4()
            job1 = await job_repo.create(
                Job(
                    external_id=f"exam_{suffix}",
                    service_code=svc_code,
                    service_config_id=cfg_id,
                    pipeline_type="llm",
                    model="gemini-2.5-flash",
                    input={"file": "a.pdf"},
                    config_snapshot={"model": "gemini-2.5-flash"},
                )
            )
            job2 = await job_repo.create(
                Job(
                    external_id=f"exam_{suffix}_2",
                    service_code=svc_code,
                    service_config_id=cfg_id,
                    pipeline_type="llm",
                    model="gemini-2.5-flash",
                    input={"file": "b.pdf"},
                    config_snapshot={"model": "gemini-2.5-flash"},
                )
            )
            job_ids.extend([job1.id, job2.id])

            await job_repo.mark_running(job1.id)
            await log_repo.append_log(
                job_id=job1.id,
                step="llm_call",
                status=JobLogStatus.OK.value,
                tokens_in=500,
                tokens_out=120,
                cost_usd=Decimal("0.000450"),
                detail={"chunk": 1},
            )
            await job_repo.mark_succeeded(
                job1.id,
                output={"questions": 10},
                input_tokens=500,
                output_tokens=120,
                cost_usd=Decimal("0.000450"),
                duration_ms=800,
                webhook_status=WebhookStatus.DELIVERED.value,
            )
            await job_repo.mark_failed(
                job2.id,
                error="Timeout",
                duration_ms=3000,
                webhook_status=WebhookStatus.FAILED.value,
            )

            assert await job_repo.count_jobs(service_code=svc_code) == 2
            assert await job_repo.count_jobs(service_code=svc_code, status=JobStatus.SUCCEEDED.value) == 1
            by_ext = await job_repo.get_by_external_id(f"exam_{suffix}", service_code=svc_code)
            assert len(by_ext) == 1 and by_ext[0].status == JobStatus.SUCCEEDED.value

            logs = await log_repo.list_by_job_id(job1.id)
            assert len(logs) == 1 and logs[0].step == "llm_call"

            cleared_refs = await job_repo.clear_service_config_ref(cfg_id)
            assert cleared_refs == 2
            await session.refresh(job1)
            assert job1.service_config_id is None

            deleted_logs = await log_repo.delete_by_job_id(job1.id)
            assert deleted_logs == 1
            await session.commit()
    finally:
        async with session_factory() as cleanup:
            if job_ids:
                await JobLogRepository(cleanup).delete_where(JobLog.job_id.in_(job_ids))
                await JobRepository(cleanup).delete_where(Job.id.in_(job_ids))
            if webhook_ids:
                await WebhookRepository(cleanup).delete_where(Webhook.id.in_(webhook_ids))
            await cleanup.commit()
        await engine.dispose()
