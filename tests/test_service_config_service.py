from __future__ import annotations

import uuid

import httpx
import pytest
from sqlalchemy import delete, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import settings
from app.core.database import get_db
from app.main import app
from app.models import Job, Provider, ProviderType, ServiceConfig
from app.repositories import JobRepository, ProviderRepository

TEST_ADMIN_KEY = "test-service-config-key"


def _auth_headers() -> dict[str, str]:
    return {"X-API-Key": TEST_ADMIN_KEY}


async def _get_db_or_skip():
    engine = create_async_engine(settings.database_url, pool_pre_ping=True)
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
    except Exception as exc:
        await engine.dispose()
        pytest.skip(f"PostgreSQL chưa sẵn sàng để chạy service config test: {exc}")

    session_factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    return engine, session_factory


async def test_service_config_api_crud_default_switch_and_model_patch(
    monkeypatch: pytest.MonkeyPatch,
):
    engine, session_factory = await _get_db_or_skip()
    monkeypatch.setattr(settings, "admin_api_key", TEST_ADMIN_KEY)

    async def _override_get_db():
        async with session_factory() as session:
            yield session

    app.dependency_overrides[get_db] = _override_get_db

    suffix = uuid.uuid4().hex[:8]
    svc_code = f"ocr_cfg_{suffix}"
    provider_ids: list[uuid.UUID] = []
    config_ids: list[uuid.UUID] = []
    job_ids: list[uuid.UUID] = []

    try:
        async with session_factory() as session:
            p1 = Provider(
                code=f"gem_{suffix}",
                name="Gemini One",
                provider_type=ProviderType.GEMINI.value,
                encrypted_api_key="",
                key_hint="not-set",
                is_active=True,
            )
            p2 = Provider(
                code=f"oa_{suffix}",
                name="OpenAI Two",
                provider_type=ProviderType.OPENAI_COMPATIBLE.value,
                encrypted_api_key="",
                key_hint="not-set",
                is_active=True,
            )
            await ProviderRepository(session).create_many([p1, p2])
            provider_ids.extend([p1.id, p2.id])
            await session.commit()

        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test",
        ) as client:
            # 1. Provider không tồn tại -> 404
            bad_prov = await client.post(
                "/api/v1/service-configs",
                headers=_auth_headers(),
                json={
                    "service_code": svc_code,
                    "code": "bad",
                    "name": "Bad",
                    "pipeline_type": "llm",
                    "provider_id": str(uuid.uuid4()),
                    "model": "gemini-2.5-flash",
                },
            )
            assert bad_prov.status_code == 404

            # 2. Tạo config mặc định đầu tiên
            r1 = await client.post(
                "/api/v1/service-configs",
                headers=_auth_headers(),
                json={
                    "service_code": svc_code,
                    "code": "fast",
                    "name": "Fast OCR",
                    "pipeline_type": "llm",
                    "provider_id": str(p1.id),
                    "model": "gemini-2.5-flash",
                    "default_thinking": "low",
                    "is_default": True,
                    "config": {
                        "dpi": 150,
                        "pricing": {"input_per_m": 0.30, "output_per_m": 2.50},
                    },
                },
            )
            assert r1.status_code == 201
            c1 = r1.json()
            c1_id = uuid.UUID(c1["id"])
            config_ids.append(c1_id)
            assert c1["is_default"] is True
            assert c1["provider"]["code"] == p1.code

            # Trùng (service_code, code) -> 409
            dup = await client.post(
                "/api/v1/service-configs",
                headers=_auth_headers(),
                json={
                    "service_code": svc_code,
                    "code": "fast",
                    "name": "Dup",
                    "pipeline_type": "llm",
                    "provider_id": str(p1.id),
                    "model": "gemini-2.5-flash",
                },
            )
            assert dup.status_code == 409

            # 3. Tạo config thứ 2 với is_default=True -> tự clear default ở c1
            r2 = await client.post(
                "/api/v1/service-configs",
                headers=_auth_headers(),
                json={
                    "service_code": svc_code,
                    "code": "deep",
                    "name": "Deep OCR",
                    "pipeline_type": "llm",
                    "provider_id": str(p2.id),
                    "model": "gpt-4.1-mini",
                    "is_default": True,
                    "config": {"dpi": 200},
                },
            )
            assert r2.status_code == 201
            c2 = r2.json()
            c2_id = uuid.UUID(c2["id"])
            config_ids.append(c2_id)
            assert c2["is_default"] is True

            # Kiểm tra list theo service: deep lên đầu, fast không còn default
            by_svc = await client.get(
                f"/api/v1/services/{svc_code}/configs",
                headers=_auth_headers(),
            )
            assert by_svc.status_code == 200
            items = by_svc.json()
            assert [it["code"] for it in items] == ["deep", "fast"]
            assert items[0]["is_default"] is True
            assert items[1]["is_default"] is False
            assert items[0]["provider"]["code"] == p2.code

            # 4. PATCH /services/{service_code}/model trên config mặc định và merge config/pricing
            patch_default = await client.patch(
                f"/api/v1/services/{svc_code}/model",
                headers=_auth_headers(),
                json={
                    "provider_id": str(p1.id),
                    "model": "gemini-3.5-flash-lite",
                    "default_thinking": "medium",
                    "config": {"max_pages_per_call": 20},
                },
            )
            assert patch_default.status_code == 200
            patched = patch_default.json()
            assert patched["code"] == "deep"
            assert patched["model"] == "gemini-3.5-flash-lite"
            assert patched["default_thinking"] == "medium"
            assert patched["provider"]["code"] == p1.code
            assert patched["config"] == {"dpi": 200, "max_pages_per_call": 20}

            # PATCH /services/{service_code}/model chỉ định config_code="fast"
            patch_fast = await client.patch(
                f"/api/v1/services/{svc_code}/model",
                headers=_auth_headers(),
                json={
                    "config_code": "fast",
                    "config": {"pricing": {"cached_per_m": 0.03}},
                },
            )
            assert patch_fast.status_code == 200
            assert patch_fast.json()["config"]["pricing"] == {
                "input_per_m": 0.30,
                "output_per_m": 2.50,
                "cached_per_m": 0.03,
            }

            # 5. Xóa config tự gỡ jobs.service_config_id về NULL (No-FK SET NULL)
            async with session_factory() as session:
                job = Job(
                    service_code=svc_code,
                    service_config_id=c1_id,
                    pipeline_type="llm",
                    model="gemini-2.5-flash",
                    input={"file_path": "a.pdf"},
                    config_snapshot={},
                )
                await JobRepository(session).create(job)
                job_ids.append(job.id)
                await session.commit()

            del_resp = await client.delete(
                f"/api/v1/service-configs/{c1_id}",
                headers=_auth_headers(),
            )
            assert del_resp.status_code == 204
            async with session_factory() as session:
                reloaded_job = await JobRepository(session).get_by_id(job_ids[0])
                assert reloaded_job is not None
                assert reloaded_job.service_config_id is None
    finally:
        app.dependency_overrides.clear()
        async with session_factory() as cleanup:
            if job_ids:
                await cleanup.execute(delete(Job).where(Job.id.in_(job_ids)))
            if config_ids:
                await cleanup.execute(
                    delete(ServiceConfig).where(ServiceConfig.id.in_(config_ids))
                )
            if provider_ids:
                await cleanup.execute(delete(Provider).where(Provider.id.in_(provider_ids)))
            await cleanup.commit()
        await engine.dispose()
