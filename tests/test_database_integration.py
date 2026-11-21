from __future__ import annotations

import uuid
from decimal import Decimal

from cryptography.fernet import Fernet
import pytest
from sqlalchemy import delete, select, text
from sqlalchemy.exc import IntegrityError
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


async def _get_session_or_skip():
    engine = create_async_engine(settings.database_url, pool_pre_ping=True)
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
    except Exception as exc:
        await engine.dispose()
        pytest.skip(f"PostgreSQL chưa sẵn sàng để chạy integration test: {exc}")

    session_factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    return engine, session_factory


async def test_database_schema_has_no_foreign_keys_and_seeded_data():
    engine, session_factory = await _get_session_or_skip()
    try:
        async with session_factory() as session:
            fk_count = await session.scalar(
                text(
                    """
                    SELECT count(*)
                    FROM information_schema.table_constraints
                    WHERE constraint_schema = 'public'
                      AND constraint_type = 'FOREIGN KEY'
                    """
                )
            )
            assert fk_count == 0

            seeded_providers = (await session.scalars(select(Provider.code))).all()
            assert {"gemini", "llamacloud", "openai"}.issubset(set(seeded_providers))

            seeded_ocr_configs = (
                await session.scalars(
                    select(ServiceConfig.code).where(ServiceConfig.service_code == "ocr")
                )
            ).all()
            assert {"llm", "llama_extract", "llama_parse"}.issubset(set(seeded_ocr_configs))
    finally:
        await engine.dispose()


async def test_crud_constraints_and_no_fk_behavior(monkeypatch: pytest.MonkeyPatch):
    engine, session_factory = await _get_session_or_skip()
    monkeypatch.setattr(
        settings,
        "encryption_master_key",
        Fernet.generate_key().decode("utf-8"),
    )

    test_suffix = uuid.uuid4().hex[:8]
    test_service_code = f"solve_{test_suffix}"
    provider_id: uuid.UUID | None = None
    config_ids: list[uuid.UUID] = []
    webhook_id: uuid.UUID | None = None
    job_id: uuid.UUID | None = None

    try:
        async with session_factory() as session:
            # 1. Tạo Provider kèm API Key mã hóa Fernet
            provider = Provider(
                code=f"prov_{test_suffix}",
                name="Test Provider",
                provider_type=ProviderType.GEMINI.value,
                encrypted_api_key="",
                key_hint="",
            )
            provider.set_api_key("AIzaTestKey12345678")
            session.add(provider)
            await session.commit()
            await session.refresh(provider)
            provider_id = provider.id
            assert provider.created_at is not None
            assert provider.updated_at is not None
            assert provider.get_api_key() == "AIzaTestKey12345678"

            # 2. Kiểm tra UNIQUE(service_code, code) và Partial Unique Index(is_default = true)
            cfg1 = ServiceConfig(
                service_code=test_service_code,
                code="fast",
                name="Solve Fast",
                pipeline_type="llm",
                provider_id=provider.id,
                model="gemini-2.5-flash",
                default_thinking="low",
                is_default=True,
                config={"temperature": 0.2},
            )
            cfg2 = ServiceConfig(
                service_code=test_service_code,
                code="deep",
                name="Solve Deep",
                pipeline_type="llm",
                provider_id=provider.id,
                model="gemini-2.5-pro",
                default_thinking="high",
                is_default=False,
            )
            session.add_all([cfg1, cfg2])
            await session.commit()
            config_ids.extend([cfg1.id, cfg2.id])

            # Thử thêm cấu hình thứ 2 có is_default = true cho cùng service_code -> phải lỗi
            cfg_dup_default = ServiceConfig(
                service_code=test_service_code,
                code="another",
                name="Another Default",
                pipeline_type="llm",
                provider_id=provider.id,
                model="gemini-2.5-flash",
                is_default=True,
            )
            session.add(cfg_dup_default)
            with pytest.raises(IntegrityError):
                await session.commit()
            await session.rollback()

            # 3. Kiểm tra không có FK: lưu Job + JobLog với UUID bất kỳ không bị DB chặn
            orphan_config_id = uuid.uuid4()
            job = Job(
                external_id=f"ext_{test_suffix}",
                service_code=test_service_code,
                service_config_id=orphan_config_id,
                pipeline_type="llm",
                model="gemini-2.5-flash",
                status=JobStatus.SUCCEEDED.value,
                input={"question": "1 + 1 = ?"},
                config_snapshot={"model": "gemini-2.5-flash"},
                output={"answer": "2"},
                input_tokens=100,
                output_tokens=20,
                cost_usd=Decimal("0.000080"),
                webhook_status=WebhookStatus.DELIVERED.value,
            )
            session.add(job)
            await session.commit()
            await session.refresh(job)
            job_id = job.id

            log = JobLog(
                job_id=job.id,
                step="llm_call",
                status=JobLogStatus.OK.value,
                attempt=1,
                duration_ms=250,
                tokens_in=100,
                tokens_out=20,
                cost_usd=Decimal("0.000080"),
                detail={"finish_reason": "STOP"},
            )
            session.add(log)

            webhook = Webhook(
                service_code=test_service_code,
                url="https://example.com/webhook",
            )
            webhook.set_secret("whsec_sample_999")
            session.add(webhook)
            await session.commit()
            await session.refresh(webhook)
            webhook_id = webhook.id
            assert webhook.get_secret() == "whsec_sample_999"
    finally:
        # Dọn dữ liệu test
        async with session_factory() as cleanup:
            if job_id is not None:
                await cleanup.execute(delete(JobLog).where(JobLog.job_id == job_id))
                await cleanup.execute(delete(Job).where(Job.id == job_id))
            if webhook_id is not None:
                await cleanup.execute(delete(Webhook).where(Webhook.id == webhook_id))
            if config_ids:
                await cleanup.execute(delete(ServiceConfig).where(ServiceConfig.id.in_(config_ids)))
            if provider_id is not None:
                await cleanup.execute(delete(Provider).where(Provider.id == provider_id))
            await cleanup.commit()
        await engine.dispose()
