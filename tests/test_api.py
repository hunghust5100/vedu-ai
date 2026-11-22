from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
import uuid

import httpx
import pytest

from app.api.deps import (
    get_job_service,
    get_provider_service,
    get_service_config_service,
    get_webhook_service,
)
from app.core.config import settings
from app.main import app
from app.schemas.common import PaginatedResponse
from app.schemas.job import (
    JobDetailResponse,
    JobLogResponse,
    JobResponse,
    ServiceRunRequest,
)
from app.schemas.provider import ProviderCreate, ProviderResponse, ProviderUpdate
from app.schemas.service_config import (
    ServiceConfigCreate,
    ServiceConfigResponse,
    ServiceConfigUpdate,
    ServiceModelPatch,
)
from app.schemas.webhook import WebhookCreate, WebhookResponse, WebhookUpdate
from app.services.interfaces import (
    IJobService,
    IProviderService,
    IServiceConfigService,
    IWebhookService,
)

TEST_ADMIN_KEY = "test-controller-admin-key"
NOW = datetime(2026, 11, 21, 15, 0, 0, tzinfo=timezone.utc)


def _auth_headers(key: str = TEST_ADMIN_KEY) -> dict[str, str]:
    return {"X-API-Key": key}


class FakeProviderService(IProviderService):
    def __init__(self) -> None:
        self.calls: list[tuple[str, object]] = []
        self.sample = ProviderResponse(
            id=uuid.UUID("11111111-1111-4111-8111-111111111101"),
            code="gemini",
            name="Google Gemini",
            provider_type="gemini",
            base_url=None,
            key_hint="AIza...1234",
            has_api_key=True,
            extra_config={},
            is_active=True,
            created_at=NOW,
            updated_at=NOW,
        )

    async def list_providers(
        self,
        *,
        is_active: bool | None = None,
        provider_type: str | None = None,
    ) -> list[ProviderResponse]:
        self.calls.append(("list_providers", (is_active, provider_type)))
        return [self.sample]

    async def get_provider(self, provider_id: uuid.UUID) -> ProviderResponse:
        self.calls.append(("get_provider", provider_id))
        return self.sample.model_copy(update={"id": provider_id})

    async def create_provider(self, payload: ProviderCreate) -> ProviderResponse:
        self.calls.append(("create_provider", payload))
        return self.sample.model_copy(update={"code": payload.code, "name": payload.name})

    async def update_provider(
        self,
        provider_id: uuid.UUID,
        payload: ProviderUpdate,
    ) -> ProviderResponse:
        self.calls.append(("update_provider", (provider_id, payload)))
        return self.sample.model_copy(
            update={"id": provider_id, "name": payload.name or self.sample.name}
        )

    async def delete_provider(self, provider_id: uuid.UUID) -> None:
        self.calls.append(("delete_provider", provider_id))


class FakeServiceConfigService(IServiceConfigService):
    def __init__(self) -> None:
        self.calls: list[tuple[str, object]] = []
        self.sample = ServiceConfigResponse(
            id=uuid.UUID("22222222-2222-4222-8222-222222222201"),
            service_code="ocr",
            code="llm",
            name="OCR LLM",
            pipeline_type="llm",
            provider_id=uuid.UUID("11111111-1111-4111-8111-111111111101"),
            provider=None,
            model="gemini-2.5-flash",
            default_thinking="low",
            is_default=True,
            config={"dpi": 150},
            is_active=True,
            created_at=NOW,
            updated_at=NOW,
        )

    async def list_configs(
        self,
        *,
        service_code: str | None = None,
        is_active: bool | None = None,
    ) -> list[ServiceConfigResponse]:
        self.calls.append(("list_configs", (service_code, is_active)))
        return [self.sample]

    async def get_config(self, config_id: uuid.UUID) -> ServiceConfigResponse:
        self.calls.append(("get_config", config_id))
        return self.sample.model_copy(update={"id": config_id})

    async def create_config(self, payload: ServiceConfigCreate) -> ServiceConfigResponse:
        self.calls.append(("create_config", payload))
        return self.sample.model_copy(
            update={"service_code": payload.service_code, "code": payload.code}
        )

    async def update_config(
        self,
        config_id: uuid.UUID,
        payload: ServiceConfigUpdate,
    ) -> ServiceConfigResponse:
        self.calls.append(("update_config", (config_id, payload)))
        return self.sample.model_copy(
            update={"id": config_id, "model": payload.model or self.sample.model}
        )

    async def delete_config(self, config_id: uuid.UUID) -> None:
        self.calls.append(("delete_config", config_id))

    async def list_by_service(
        self,
        service_code: str,
        *,
        active_only: bool = False,
    ) -> list[ServiceConfigResponse]:
        self.calls.append(("list_by_service", (service_code, active_only)))
        return [self.sample.model_copy(update={"service_code": service_code})]

    async def patch_service_model(
        self,
        service_code: str,
        payload: ServiceModelPatch,
    ) -> ServiceConfigResponse:
        self.calls.append(("patch_service_model", (service_code, payload)))
        return self.sample.model_copy(
            update={
                "service_code": service_code,
                "model": payload.model or self.sample.model,
            }
        )


class FakeWebhookService(IWebhookService):
    def __init__(self) -> None:
        self.calls: list[tuple[str, object]] = []
        self.sample = WebhookResponse(
            id=uuid.UUID("33333333-3333-4333-8333-333333333301"),
            service_code="ocr",
            url="https://example.com/webhook",
            has_secret=True,
            events=["job.completed", "job.failed"],
            is_active=True,
            created_at=NOW,
            updated_at=NOW,
        )

    async def list_webhooks(
        self,
        *,
        service_code: str | None = None,
        is_active: bool | None = None,
    ) -> list[WebhookResponse]:
        self.calls.append(("list_webhooks", (service_code, is_active)))
        return [self.sample]

    async def get_webhook(self, webhook_id: uuid.UUID) -> WebhookResponse:
        self.calls.append(("get_webhook", webhook_id))
        return self.sample.model_copy(update={"id": webhook_id})

    async def create_webhook(self, payload: WebhookCreate) -> WebhookResponse:
        self.calls.append(("create_webhook", payload))
        return self.sample.model_copy(update={"url": payload.url, "events": payload.events})

    async def update_webhook(
        self,
        webhook_id: uuid.UUID,
        payload: WebhookUpdate,
    ) -> WebhookResponse:
        self.calls.append(("update_webhook", (webhook_id, payload)))
        return self.sample.model_copy(update={"id": webhook_id})

    async def delete_webhook(self, webhook_id: uuid.UUID) -> None:
        self.calls.append(("delete_webhook", webhook_id))


class FakeJobService(IJobService):
    def __init__(self) -> None:
        self.calls: list[tuple[str, object]] = []
        self.job_id = uuid.UUID("44444444-4444-4444-8444-444444444401")
        self.sample_job = JobResponse(
            id=self.job_id,
            external_id="exam_1",
            service_code="ocr",
            service_config_id=uuid.UUID("22222222-2222-4222-8222-222222222201"),
            pipeline_type="llm",
            model="gemini-2.5-flash",
            status="queued",
            input={"file_url": "https://example.com/a.pdf"},
            config_snapshot={"model": "gemini-2.5-flash"},
            output=None,
            input_tokens=0,
            output_tokens=0,
            cached_tokens=0,
            credits=Decimal("0"),
            cost_usd=Decimal("0"),
            usage_meta={},
            duration_ms=None,
            error=None,
            webhook_status="pending",
            created_at=NOW,
            finished_at=None,
        )
        self.sample_log = JobLogResponse(
            id=1,
            job_id=self.job_id,
            step="llm_call",
            status="ok",
            attempt=1,
            duration_ms=100,
            tokens_in=50,
            tokens_out=10,
            credits=Decimal("0"),
            cost_usd=Decimal("0.000100"),
            detail={"chunk": 1},
            created_at=NOW,
        )

    async def run_sync(
        self,
        service_code: str,
        payload: ServiceRunRequest,
    ) -> JobDetailResponse:
        self.calls.append(("run_sync", (service_code, payload)))
        return JobDetailResponse(
            **self.sample_job.model_copy(
                update={
                    "service_code": service_code,
                    "status": "succeeded",
                    "output": {"ok": True},
                    "webhook_status": None,
                }
            ).model_dump(),
            logs=[self.sample_log],
        )

    async def enqueue_job(
        self,
        service_code: str,
        payload: ServiceRunRequest,
    ) -> JobResponse:
        self.calls.append(("enqueue_job", (service_code, payload)))
        return self.sample_job.model_copy(update={"service_code": service_code})

    async def list_jobs(
        self,
        *,
        service_code: str | None = None,
        status: str | None = None,
        external_id: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> PaginatedResponse[JobResponse]:
        self.calls.append(("list_jobs", (service_code, status, external_id, limit, offset)))
        return PaginatedResponse(items=[self.sample_job], total=1, limit=limit, offset=offset)

    async def get_job_detail(self, job_id: uuid.UUID) -> JobDetailResponse:
        self.calls.append(("get_job_detail", job_id))
        return JobDetailResponse(
            **self.sample_job.model_copy(update={"id": job_id}).model_dump(),
            logs=[self.sample_log],
        )

    async def list_job_logs(
        self,
        job_id: uuid.UUID,
        *,
        limit: int | None = None,
    ) -> list[JobLogResponse]:
        self.calls.append(("list_job_logs", (job_id, limit)))
        return [self.sample_log]

    async def delete_job(self, job_id: uuid.UUID) -> None:
        self.calls.append(("delete_job", job_id))


async def test_openapi_schema_contains_expected_paths():
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
    ) as client:
        resp = await client.get("/openapi.json")
    assert resp.status_code == 200
    paths = set(resp.json()["paths"].keys())
    expected = {
        "/health",
        "/api/v1/providers",
        "/api/v1/providers/{provider_id}",
        "/api/v1/service-configs",
        "/api/v1/service-configs/{config_id}",
        "/api/v1/webhooks",
        "/api/v1/webhooks/{webhook_id}",
        "/api/v1/services/{service_code}/configs",
        "/api/v1/services/{service_code}/model",
        "/api/v1/services/{service_code}/run",
        "/api/v1/services/{service_code}/jobs",
        "/api/v1/jobs",
        "/api/v1/jobs/{job_id}",
        "/api/v1/jobs/{job_id}/logs",
    }
    assert expected.issubset(paths)


async def test_auth_enforcement(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(settings, "admin_api_key", TEST_ADMIN_KEY)
    fake_providers = FakeProviderService()
    fake_jobs = FakeJobService()
    app.dependency_overrides[get_provider_service] = lambda: fake_providers
    app.dependency_overrides[get_job_service] = lambda: fake_jobs

    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test",
        ) as client:
            assert (await client.get("/health")).status_code == 200
            assert (await client.get("/api/v1/providers")).status_code == 401
            assert (
                await client.get("/api/v1/providers", headers={"X-API-Key": "wrong"})
            ).status_code == 401

            # Auth hợp lệ qua cả X-API-Key và Authorization: Bearer
            assert (
                await client.get("/api/v1/providers", headers=_auth_headers())
            ).status_code == 200
            assert (
                await client.get(
                    "/api/v1/jobs",
                    headers={"Authorization": f"Bearer {TEST_ADMIN_KEY}"},
                )
            ).status_code == 200

            monkeypatch.setattr(settings, "admin_api_key", "")
            assert (
                await client.get("/api/v1/providers", headers=_auth_headers())
            ).status_code == 500
    finally:
        app.dependency_overrides.clear()


async def test_controllers_delegate_to_service_interfaces(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(settings, "admin_api_key", TEST_ADMIN_KEY)
    fake_providers = FakeProviderService()
    fake_configs = FakeServiceConfigService()
    fake_webhooks = FakeWebhookService()
    fake_jobs = FakeJobService()

    app.dependency_overrides[get_provider_service] = lambda: fake_providers
    app.dependency_overrides[get_service_config_service] = lambda: fake_configs
    app.dependency_overrides[get_webhook_service] = lambda: fake_webhooks
    app.dependency_overrides[get_job_service] = lambda: fake_jobs

    sample_uuid = uuid.UUID("11111111-1111-4111-8111-111111111101")

    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test",
        ) as client:
            # --- Providers ---
            assert (
                await client.get(
                    "/api/v1/providers",
                    headers=_auth_headers(),
                    params={"is_active": "true", "provider_type": "gemini"},
                )
            ).status_code == 200
            assert (
                await client.get(f"/api/v1/providers/{sample_uuid}", headers=_auth_headers())
            ).status_code == 200
            assert (
                await client.post(
                    "/api/v1/providers",
                    headers=_auth_headers(),
                    json={"code": "gem", "name": "Gemini", "provider_type": "gemini"},
                )
            ).status_code == 201
            assert (
                await client.patch(
                    f"/api/v1/providers/{sample_uuid}",
                    headers=_auth_headers(),
                    json={"name": "Gemini New"},
                )
            ).status_code == 200
            assert (
                await client.delete(f"/api/v1/providers/{sample_uuid}", headers=_auth_headers())
            ).status_code == 204

            # --- Service Configs & Service Model ---
            assert (
                await client.get("/api/v1/service-configs", headers=_auth_headers())
            ).status_code == 200
            assert (
                await client.get(
                    f"/api/v1/service-configs/{sample_uuid}",
                    headers=_auth_headers(),
                )
            ).status_code == 200
            assert (
                await client.post(
                    "/api/v1/service-configs",
                    headers=_auth_headers(),
                    json={
                        "service_code": "ocr",
                        "code": "llm",
                        "name": "OCR",
                        "pipeline_type": "llm",
                        "provider_id": str(sample_uuid),
                        "model": "gemini-2.5-flash",
                    },
                )
            ).status_code == 201
            assert (
                await client.patch(
                    f"/api/v1/service-configs/{sample_uuid}",
                    headers=_auth_headers(),
                    json={"model": "gemini-2.5-pro"},
                )
            ).status_code == 200
            assert (
                await client.delete(
                    f"/api/v1/service-configs/{sample_uuid}",
                    headers=_auth_headers(),
                )
            ).status_code == 204
            assert (
                await client.get(
                    "/api/v1/services/ocr/configs",
                    headers=_auth_headers(),
                    params={"active_only": "true"},
                )
            ).status_code == 200
            assert (
                await client.patch(
                    "/api/v1/services/ocr/model",
                    headers=_auth_headers(),
                    json={"model": "gemini-2.5-pro"},
                )
            ).status_code == 200

            # --- Webhooks ---
            assert (
                await client.get("/api/v1/webhooks", headers=_auth_headers())
            ).status_code == 200
            assert (
                await client.get(f"/api/v1/webhooks/{sample_uuid}", headers=_auth_headers())
            ).status_code == 200
            assert (
                await client.post(
                    "/api/v1/webhooks",
                    headers=_auth_headers(),
                    json={"url": "https://example.com/hook"},
                )
            ).status_code == 201
            assert (
                await client.patch(
                    f"/api/v1/webhooks/{sample_uuid}",
                    headers=_auth_headers(),
                    json={"is_active": False},
                )
            ).status_code == 200
            assert (
                await client.delete(f"/api/v1/webhooks/{sample_uuid}", headers=_auth_headers())
            ).status_code == 204

            # Validation 422 check
            bad_wh = await client.post(
                "/api/v1/webhooks",
                headers=_auth_headers(),
                json={"url": "https://example.com/hook", "events": []},
            )
            assert bad_wh.status_code == 422

            # --- Services /run, /jobs & Jobs CRUD ---
            run_resp = await client.post(
                "/api/v1/services/ocr/run",
                headers=_auth_headers(),
                json={"input": {"file": "a.pdf"}},
            )
            assert run_resp.status_code == 200
            assert run_resp.json()["status"] == "succeeded"

            queue_resp = await client.post(
                "/api/v1/services/ocr/jobs",
                headers=_auth_headers(),
                json={"input": {"file": "a.pdf"}},
            )
            assert queue_resp.status_code == 202
            assert queue_resp.json()["status"] == "queued"

            jobs_page = await client.get(
                "/api/v1/jobs",
                headers=_auth_headers(),
                params={"service_code": "ocr", "status": "queued", "limit": 10, "offset": 0},
            )
            assert jobs_page.status_code == 200
            assert jobs_page.json()["total"] == 1

            bad_limit = await client.get(
                "/api/v1/jobs",
                headers=_auth_headers(),
                params={"limit": 0},
            )
            assert bad_limit.status_code == 422

            assert (
                await client.get(f"/api/v1/jobs/{sample_uuid}", headers=_auth_headers())
            ).status_code == 200
            assert (
                await client.get(
                    f"/api/v1/jobs/{sample_uuid}/logs",
                    headers=_auth_headers(),
                    params={"limit": 5},
                )
            ).status_code == 200
            assert (
                await client.delete(f"/api/v1/jobs/{sample_uuid}", headers=_auth_headers())
            ).status_code == 204

        assert [name for name, _ in fake_providers.calls] == [
            "list_providers",
            "get_provider",
            "create_provider",
            "update_provider",
            "delete_provider",
        ]
        assert [name for name, _ in fake_configs.calls] == [
            "list_configs",
            "get_config",
            "create_config",
            "update_config",
            "delete_config",
            "list_by_service",
            "patch_service_model",
        ]
        assert [name for name, _ in fake_webhooks.calls] == [
            "list_webhooks",
            "get_webhook",
            "create_webhook",
            "update_webhook",
            "delete_webhook",
        ]
        assert [name for name, _ in fake_jobs.calls] == [
            "run_sync",
            "enqueue_job",
            "list_jobs",
            "get_job_detail",
            "list_job_logs",
            "delete_job",
        ]
    finally:
        app.dependency_overrides.clear()
