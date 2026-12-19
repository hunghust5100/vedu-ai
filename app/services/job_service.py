"""Tầng Service thực thi dịch vụ AI (/run, /jobs) và tra cứu/quản lý Jobs."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.database import AsyncSessionLocal
from app.core.storage import get_storage_client
from app.models.enums import JobStatus, OutboxEventType
from app.models.job import Job
from app.models.provider import Provider
from app.models.service_config import ServiceConfig
from app.repositories import (
    JobLogRepository,
    JobRepository,
    OutboxRepository,
    ProviderRepository,
    ServiceConfigRepository,
)
from app.schemas.common import PaginatedResponse
from app.schemas.job import (
    JobDetailResponse,
    JobLogResponse,
    JobResponse,
    ServiceRunRequest,
)
from app.services import SERVICE_REGISTRY
from app.services.helpers import merge_config_dict as _merge_config_dict
from app.services.interfaces import IJobService
from app.workers.executor import JobExecutor
from app.workers.queue import RedisQueueClient


def _ensure_provider_ready(provider: Provider | None, provider_id: UUID, *, label: str) -> Provider:
    if provider is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Không tìm thấy provider '{provider_id}' ({label})",
        )
    if not provider.is_active:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Provider '{provider.code}' đang bị vô hiệu hóa",
        )
    if not provider.encrypted_api_key:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Provider '{provider.code}' chưa được cấu hình API key",
        )
    return provider


class JobService(IJobService):
    """Cài đặt nghiệp vụ chạy dịch vụ AI (sync/async) và quản lý lịch sử jobs."""

    def __init__(
        self,
        session: AsyncSession,
        queue_client: RedisQueueClient | None = None,
        session_factory: async_sessionmaker[AsyncSession] | None = None,
    ) -> None:
        self.session = session
        self.queue_client = queue_client
        self._session_factory = session_factory
        self.job_repo = JobRepository(session)
        self.log_repo = JobLogRepository(session)
        self.outbox_repo = OutboxRepository(session)
        self.config_repo = ServiceConfigRepository(session)
        self.provider_repo = ProviderRepository(session)

    def _resolve_session_factory(self) -> async_sessionmaker[AsyncSession]:
        if self._session_factory is not None:
            return self._session_factory
        bind = self.session.bind
        if bind is not None:
            return async_sessionmaker(bind=bind, class_=AsyncSession, expire_on_commit=False)
        return AsyncSessionLocal

    async def _resolve_config_and_create_job(
        self,
        service_code: str,
        payload: ServiceRunRequest,
        *,
        require_registered_service: bool,
        client_only: bool = False,
        commit: bool = True,
    ) -> Job:
        cleaned_service = service_code.strip()
        if require_registered_service and cleaned_service not in SERVICE_REGISTRY:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Dịch vụ '{cleaned_service}' chưa được đăng ký trong SERVICE_REGISTRY",
            )

        cfg: ServiceConfig | None
        if payload.config_code is not None and payload.config_code.strip():
            cfg = await self.config_repo.get_by_service_and_code(
                cleaned_service,
                payload.config_code.strip(),
            )
            if cfg is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail=f"Không tìm thấy cấu hình '{cleaned_service}/{payload.config_code.strip()}'",
                )
            if not cfg.is_active:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Cấu hình '{cfg.service_code}/{cfg.code}' đang bị vô hiệu hóa",
                )
            if client_only and not cfg.expose_to_client:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail=f"Cấu hình '{cfg.service_code}/{cfg.code}' chỉ dành cho quản trị nội bộ",
                )
        else:
            cfg = await self.config_repo.get_default(cleaned_service, active_only=True)
            if cfg is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail=f"Không tìm thấy cấu hình mặc định đang hoạt động cho dịch vụ '{cleaned_service}'",
                )
            if client_only and not cfg.expose_to_client:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail=f"Cấu hình mặc định '{cfg.service_code}/{cfg.code}' chỉ dành cho quản trị nội bộ",
                )

        overrides = payload.overrides
        override_fields = overrides.model_dump(exclude_unset=True) if overrides is not None else {}

        effective_model = cfg.model
        if "model" in override_fields and override_fields["model"] is not None:
            cleaned_model = str(override_fields["model"]).strip()
            if not cleaned_model:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail="Trường 'overrides.model' không được để trống",
                )
            effective_model = cleaned_model

        effective_thinking = cfg.default_thinking
        if "thinking" in override_fields:
            raw_t = override_fields["thinking"]
            effective_thinking = str(raw_t).strip() or None if raw_t is not None else None

        merged_config = _merge_config_dict(cfg.config, override_fields.get("config"))

        provider_ids: list[UUID] = [cfg.provider_id]
        parse_provider_id: UUID | None = None
        raw_parse_pid = merged_config.get("parse_provider_id")
        if raw_parse_pid is not None and str(raw_parse_pid).strip():
            try:
                parse_provider_id = UUID(str(raw_parse_pid).strip())
            except ValueError as exc:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail="Trường 'config.parse_provider_id' không phải UUID hợp lệ",
                ) from exc
            provider_ids.append(parse_provider_id)

        provider_map = await self.provider_repo.get_map_by_ids(provider_ids)
        primary_provider = _ensure_provider_ready(
            provider_map.get(cfg.provider_id),
            cfg.provider_id,
            label="provider_id",
        )
        if parse_provider_id is not None:
            _ensure_provider_ready(
                provider_map.get(parse_provider_id),
                parse_provider_id,
                label="config.parse_provider_id",
            )

        # Tuyệt đối không lưu API key trong config_snapshot.
        config_snapshot: dict[str, Any] = {
            "service_config_id": str(cfg.id),
            "service_config_code": cfg.code,
            "pipeline_type": cfg.pipeline_type,
            "provider_id": str(primary_provider.id),
            "provider_code": primary_provider.code,
            "provider_type": primary_provider.provider_type,
            "base_url": primary_provider.base_url,
            "model": effective_model,
            "thinking": effective_thinking,
            "config": merged_config,
        }

        external_id = payload.external_id.strip() if payload.external_id else None
        job = Job(
            external_id=external_id or None,
            service_code=cleaned_service,
            service_config_id=cfg.id,
            pipeline_type=cfg.pipeline_type,
            model=effective_model,
            status=JobStatus.QUEUED.value,
            input=dict(payload.input),
            config_snapshot=config_snapshot,
        )
        await self.job_repo.create(job)
        if commit:
            await self.session.commit()
        return job

    async def run_sync(
        self,
        service_code: str,
        payload: ServiceRunRequest,
        *,
        client_only: bool = False,
    ) -> JobDetailResponse:
        job = await self._resolve_config_and_create_job(
            service_code,
            payload,
            require_registered_service=True,
            client_only=client_only,
        )
        session_factory = self._resolve_session_factory()
        executor = JobExecutor(session_factory=session_factory, queue_client=None)
        await executor.execute_job(job.id, dispatch_webhooks=False)

        async with session_factory() as read_session:
            finished_job = await JobRepository(read_session).get_by_id(job.id)
            if finished_job is None:
                raise HTTPException(
                    status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                    detail=f"Không thể đọc lại job '{job.id}' sau khi thực thi",
                )
            logs = await JobLogRepository(read_session).list_by_job_id(job.id)
            return JobDetailResponse.from_model(finished_job, logs)

    async def enqueue_job(
        self,
        service_code: str,
        payload: ServiceRunRequest,
        *,
        client_only: bool = False,
    ) -> JobResponse:
        """Tạo Job(queued) và sự kiện outbox job.enqueue trong cùng 1 transaction DB."""
        job = await self._resolve_config_and_create_job(
            service_code,
            payload,
            require_registered_service=False,
            client_only=client_only,
            commit=False,
        )
        await self.outbox_repo.publish(
            aggregate_type="job",
            aggregate_id=job.id,
            event_type=OutboxEventType.JOB_ENQUEUE.value,
            payload={
                "job_id": str(job.id),
                "service_code": job.service_code,
            },
        )
        await self.session.commit()
        return JobResponse.model_validate(job)

    async def list_jobs(
        self,
        *,
        service_code: str | None = None,
        status: str | None = None,
        external_id: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> PaginatedResponse[JobResponse]:
        cleaned_service = service_code.strip() if service_code and service_code.strip() else None
        cleaned_status = status.strip() if status and status.strip() else None
        cleaned_ext = external_id.strip() if external_id and external_id.strip() else None

        items = await self.job_repo.list_jobs(
            service_code=cleaned_service,
            status=cleaned_status,
            external_id=cleaned_ext,
            limit=limit,
            offset=offset,
        )
        total = await self.job_repo.count_jobs(
            service_code=cleaned_service,
            status=cleaned_status,
            external_id=cleaned_ext,
        )
        return PaginatedResponse(
            items=[JobResponse.model_validate(item) for item in items],
            total=total,
            limit=limit,
            offset=offset,
        )

    async def get_job_detail(self, job_id: UUID) -> JobDetailResponse:
        job = await self.job_repo.get_by_id(job_id)
        if job is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Không tìm thấy job '{job_id}'",
            )
        logs = await self.log_repo.list_by_job_id(job_id)
        return JobDetailResponse.from_model(job, logs)

    async def list_job_logs(
        self,
        job_id: UUID,
        *,
        limit: int | None = None,
    ) -> list[JobLogResponse]:
        job = await self.job_repo.get_by_id(job_id)
        if job is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Không tìm thấy job '{job_id}'",
            )
        logs = await self.log_repo.list_by_job_id(job_id, limit=limit)
        return [JobLogResponse.model_validate(log) for log in logs]

    async def delete_job(
        self,
        job_id: UUID,
        *,
        delete_storage_objects: bool = False,
    ) -> None:
        job = await self.job_repo.get_by_id(job_id)
        if job is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Không tìm thấy job '{job_id}'",
            )
        await self.log_repo.delete_by_job_id(job_id)
        await self.job_repo.delete(job)

        if delete_storage_objects:
            storage = get_storage_client()
            if storage.is_configured():
                await self.outbox_repo.publish(
                    aggregate_type="job",
                    aggregate_id=job_id,
                    event_type=OutboxEventType.STORAGE_DELETE_PREFIX.value,
                    payload={"prefix": storage.build_job_image_prefix(job_id)},
                )

        await self.session.commit()
