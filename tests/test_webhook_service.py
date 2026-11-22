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
from app.models import Webhook
from app.repositories import WebhookRepository

TEST_ADMIN_KEY = "test-webhook-service-key"


def _auth_headers() -> dict[str, str]:
    return {"X-API-Key": TEST_ADMIN_KEY}


async def _get_db_or_skip():
    engine = create_async_engine(settings.database_url, pool_pre_ping=True)
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
    except Exception as exc:
        await engine.dispose()
        pytest.skip(f"PostgreSQL chưa sẵn sàng để chạy webhook service test: {exc}")

    session_factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    return engine, session_factory


async def test_webhook_api_crud_and_secret_lifecycle(monkeypatch: pytest.MonkeyPatch):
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
    svc_code = f"wh_svc_{suffix}"
    hook_ids: list[uuid.UUID] = []

    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test",
        ) as client:
            created = await client.post(
                "/api/v1/webhooks",
                headers=_auth_headers(),
                json={
                    "service_code": svc_code,
                    "url": "https://backend.example/hooks/ocr",
                    "secret": "whsec_initial_123",
                    "events": ["job.completed"],
                    "is_active": True,
                },
            )
            assert created.status_code == 201
            body = created.json()
            hook_id = uuid.UUID(body["id"])
            hook_ids.append(hook_id)
            assert body["has_secret"] is True
            assert "secret" not in body
            assert "encrypted_secret" not in body

            async with session_factory() as session:
                stored = await WebhookRepository(session).get_by_id(hook_id)
                assert stored is not None
                assert stored.get_secret() == "whsec_initial_123"

            # PATCH không truyền secret -> giữ nguyên secret
            p_keep = await client.patch(
                f"/api/v1/webhooks/{hook_id}",
                headers=_auth_headers(),
                json={"events": ["job.completed", "job.failed"]},
            )
            assert p_keep.status_code == 200
            assert p_keep.json()["has_secret"] is True
            assert p_keep.json()["events"] == ["job.completed", "job.failed"]

            # PATCH truyền secret=null -> xóa secret
            p_clear = await client.patch(
                f"/api/v1/webhooks/{hook_id}",
                headers=_auth_headers(),
                json={"secret": None, "is_active": False},
            )
            assert p_clear.status_code == 200
            assert p_clear.json()["has_secret"] is False
            assert p_clear.json()["is_active"] is False

            listed = await client.get(
                "/api/v1/webhooks",
                headers=_auth_headers(),
                params={"service_code": svc_code, "is_active": "false"},
            )
            assert listed.status_code == 200
            assert [item["id"] for item in listed.json()] == [str(hook_id)]

            assert (
                await client.delete(f"/api/v1/webhooks/{hook_id}", headers=_auth_headers())
            ).status_code == 204
            assert (
                await client.get(f"/api/v1/webhooks/{hook_id}", headers=_auth_headers())
            ).status_code == 404
    finally:
        app.dependency_overrides.clear()
        async with session_factory() as cleanup:
            if hook_ids:
                await cleanup.execute(delete(Webhook).where(Webhook.id.in_(hook_ids)))
            await cleanup.commit()
        await engine.dispose()
