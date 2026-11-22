from __future__ import annotations

import uuid

from cryptography.fernet import Fernet
import httpx
import pytest
from sqlalchemy import delete, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import settings
from app.core.database import get_db
from app.main import app
from app.models import Provider, ProviderType, ServiceConfig
from app.repositories import ProviderRepository, ServiceConfigRepository

TEST_ADMIN_KEY = "test-provider-service-key"


def _auth_headers() -> dict[str, str]:
    return {"X-API-Key": TEST_ADMIN_KEY}


async def _get_db_or_skip():
    engine = create_async_engine(settings.database_url, pool_pre_ping=True)
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
    except Exception as exc:
        await engine.dispose()
        pytest.skip(f"PostgreSQL chưa sẵn sàng để chạy provider service test: {exc}")

    session_factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    return engine, session_factory


async def test_provider_api_crud_encryption_and_no_fk_restrict(monkeypatch: pytest.MonkeyPatch):
    engine, session_factory = await _get_db_or_skip()
    monkeypatch.setattr(settings, "admin_api_key", TEST_ADMIN_KEY)
    monkeypatch.setattr(
        settings,
        "encryption_master_key",
        Fernet.generate_key().decode("utf-8"),
    )

    async def _override_get_db():
        async with session_factory() as session:
            yield session

    app.dependency_overrides[get_db] = _override_get_db

    suffix = uuid.uuid4().hex[:8]
    created_provider_ids: list[uuid.UUID] = []
    created_config_ids: list[uuid.UUID] = []

    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test",
        ) as client:
            # 1. Tạo provider không kèm api_key -> has_api_key=False, key_hint="not-set"
            resp_no_key = await client.post(
                "/api/v1/providers",
                headers=_auth_headers(),
                json={
                    "code": f"prov_nokey_{suffix}",
                    "name": "No Key Provider",
                    "provider_type": ProviderType.OPENAI_COMPATIBLE.value,
                    "base_url": "  https://api.example.com/v1  ",
                    "is_active": False,
                },
            )
            assert resp_no_key.status_code == 201
            p_no_key = resp_no_key.json()
            p_no_key_id = uuid.UUID(p_no_key["id"])
            created_provider_ids.append(p_no_key_id)
            assert p_no_key["base_url"] == "https://api.example.com/v1"
            assert p_no_key["has_api_key"] is False
            assert p_no_key["key_hint"] == "not-set"
            assert "encrypted_api_key" not in p_no_key
            assert "api_key" not in p_no_key

            # 2. Tạo provider có api_key -> mã hóa Fernet + mask key_hint
            resp_with_key = await client.post(
                "/api/v1/providers",
                headers=_auth_headers(),
                json={
                    "code": f"prov_key_{suffix}",
                    "name": "Gemini Custom",
                    "provider_type": ProviderType.GEMINI.value,
                    "api_key": "  AIzaSuperSecret9876  ",
                    "extra_config": {"timeout_s": 120},
                    "is_active": True,
                },
            )
            assert resp_with_key.status_code == 201
            p_with_key = resp_with_key.json()
            p_with_key_id = uuid.UUID(p_with_key["id"])
            created_provider_ids.append(p_with_key_id)
            assert p_with_key["has_api_key"] is True
            assert p_with_key["key_hint"] == "AIza...9876"
            assert p_with_key["extra_config"] == {"timeout_s": 120}

            # Xác minh giải mã trực tiếp từ DB trả đúng key ban đầu
            async with session_factory() as session:
                stored = await ProviderRepository(session).get_by_id(p_with_key_id)
                assert stored is not None
                assert stored.encrypted_api_key != "AIzaSuperSecret9876"
                assert stored.get_api_key() == "AIzaSuperSecret9876"

            # 3. Trùng code -> 409 Conflict
            dup_resp = await client.post(
                "/api/v1/providers",
                headers=_auth_headers(),
                json={
                    "code": f"prov_key_{suffix}",
                    "name": "Duplicate",
                    "provider_type": ProviderType.GEMINI.value,
                },
            )
            assert dup_resp.status_code == 409

            # 4. Liệt kê có lọc is_active & provider_type + Get by ID / 404
            list_active = await client.get(
                "/api/v1/providers",
                headers=_auth_headers(),
                params={"is_active": "true", "provider_type": "gemini"},
            )
            assert list_active.status_code == 200
            active_ids = {item["id"] for item in list_active.json()}
            assert str(p_with_key_id) in active_ids
            assert str(p_no_key_id) not in active_ids

            get_one = await client.get(
                f"/api/v1/providers/{p_with_key_id}",
                headers=_auth_headers(),
            )
            assert get_one.status_code == 200
            assert get_one.json()["code"] == f"prov_key_{suffix}"

            missing_id = uuid.uuid4()
            assert (
                await client.get(f"/api/v1/providers/{missing_id}", headers=_auth_headers())
            ).status_code == 404

            # 5. PATCH cập nhật một phần: giữ nguyên key khi không gửi api_key
            patch_keep_key = await client.patch(
                f"/api/v1/providers/{p_with_key_id}",
                headers=_auth_headers(),
                json={"name": "Gemini Renamed", "base_url": ""},
            )
            assert patch_keep_key.status_code == 200
            body_keep = patch_keep_key.json()
            assert body_keep["name"] == "Gemini Renamed"
            assert body_keep["base_url"] is None
            assert body_keep["has_api_key"] is True
            assert body_keep["key_hint"] == "AIza...9876"

            # PATCH đổi key và xóa key (api_key=null)
            patch_rotate = await client.patch(
                f"/api/v1/providers/{p_no_key_id}",
                headers=_auth_headers(),
                json={"api_key": "sk-NewSecret4321", "is_active": True},
            )
            assert patch_rotate.status_code == 200
            assert patch_rotate.json()["has_api_key"] is True
            assert patch_rotate.json()["key_hint"] == "sk-N...4321"
            assert patch_rotate.json()["is_active"] is True

            patch_clear = await client.patch(
                f"/api/v1/providers/{p_no_key_id}",
                headers=_auth_headers(),
                json={"api_key": None},
            )
            assert patch_clear.status_code == 200
            assert patch_clear.json()["has_api_key"] is False
            assert patch_clear.json()["key_hint"] == "not-set"

            # PATCH giá trị trắng cho trường bắt buộc -> 422
            bad_patch = await client.patch(
                f"/api/v1/providers/{p_no_key_id}",
                headers=_auth_headers(),
                json={"name": "   "},
            )
            assert bad_patch.status_code == 422

            # 6. Chặn xóa 409 nếu có service_config tham chiếu qua provider_id HOẶC config.parse_provider_id
            async with session_factory() as session:
                cfg = ServiceConfig(
                    service_code=f"ocr_{suffix}",
                    code="parse_ref",
                    name="Ref Check",
                    pipeline_type="llama_parse",
                    provider_id=p_with_key_id,
                    model="gemini-2.5-flash",
                    config={"parse_provider_id": str(p_no_key_id)},
                )
                await ServiceConfigRepository(session).create(cfg)
                created_config_ids.append(cfg.id)
                await session.commit()

            del_primary_blocked = await client.delete(
                f"/api/v1/providers/{p_with_key_id}",
                headers=_auth_headers(),
            )
            assert del_primary_blocked.status_code == 409

            del_secondary_blocked = await client.delete(
                f"/api/v1/providers/{p_no_key_id}",
                headers=_auth_headers(),
            )
            assert del_secondary_blocked.status_code == 409

            # Xóa service_config xong thì xóa provider thành công 204
            async with session_factory() as cleanup_cfg:
                await cleanup_cfg.execute(
                    delete(ServiceConfig).where(ServiceConfig.id.in_(created_config_ids))
                )
                await cleanup_cfg.commit()
            created_config_ids.clear()

            del_ok = await client.delete(
                f"/api/v1/providers/{p_no_key_id}",
                headers=_auth_headers(),
            )
            assert del_ok.status_code == 204
            assert (
                await client.get(f"/api/v1/providers/{p_no_key_id}", headers=_auth_headers())
            ).status_code == 404
            assert (
                await client.delete(f"/api/v1/providers/{p_no_key_id}", headers=_auth_headers())
            ).status_code == 404
    finally:
        app.dependency_overrides.clear()
        async with session_factory() as cleanup:
            if created_config_ids:
                await cleanup.execute(
                    delete(ServiceConfig).where(ServiceConfig.id.in_(created_config_ids))
                )
            if created_provider_ids:
                await cleanup.execute(
                    delete(Provider).where(Provider.id.in_(created_provider_ids))
                )
            await cleanup.commit()
        await engine.dispose()
