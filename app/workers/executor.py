"""Bộ thực thi Job AI dùng chung cho Worker và đường chạy đồng bộ."""

from __future__ import annotations

import logging
import time
import uuid
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.database import AsyncSessionLocal
from app.models.enums import JobLogStatus, JobStatus, OutboxEventType, WebhookStatus
from app.models.job import Job
from app.models.provider import Provider
from app.repositories import (
    JobLogRepository,
    JobRepository,
    OutboxRepository,
    ProviderRepository,
    ServiceConfigRepository,
    WebhookRepository,
)
from app.services import ServiceExecutionResult, get_service_class, normalize_service_result
from app.workers.queue import RedisQueueClient

logger = logging.getLogger(__name__)


def _parse_uuid(value: Any) -> uuid.UUID | None:
    if value is None:
        return None
    if isinstance(value, uuid.UUID):
        return value
    text = str(value).strip()
    if not text:
        return None
    return uuid.UUID(text)


def _extract_provider_ids(
    config_snapshot: dict[str, Any],
    fallback_provider_id: uuid.UUID | None,
) -> tuple[uuid.UUID | None, dict[str, uuid.UUID]]:
    """Tách provider chính và các provider phụ (vd: parse_provider_id trong llama_parse)."""
    primary_id = _parse_uuid(config_snapshot.get("provider_id")) or fallback_provider_id
    extra_ids: dict[str, uuid.UUID] = {}

    nested_cfg = config_snapshot.get("config")
    if isinstance(nested_cfg, dict):
        parse_pid = _parse_uuid(nested_cfg.get("parse_provider_id"))
        if parse_pid is not None:
            extra_ids["parse_provider_id"] = parse_pid

    return primary_id, extra_ids


def _provider_runtime_payload(provider: Provider) -> dict[str, Any]:
    if not provider.is_active:
        raise RuntimeError(f"Provider '{provider.code}' đang bị vô hiệu hóa")
    return {
        "id": str(provider.id),
        "code": provider.code,
        "name": provider.name,
        "provider_type": provider.provider_type,
        "base_url": provider.base_url,
        "api_key": provider.get_api_key(),
        "extra_config": dict(provider.extra_config or {}),
    }


class JobExecutor:
    """Nhận job từ queue, giải mã credentials trong RAM, chạy service và ghi DB."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession] = AsyncSessionLocal,
        queue_client: RedisQueueClient | None = None,
    ) -> None:
        self.session_factory = session_factory
        self.queue_client = queue_client

    async def _build_runtime_config(self, job: Job) -> dict[str, Any]:
        snapshot = deepcopy(job.config_snapshot or {})
        runtime_config: dict[str, Any] = {
            **snapshot,
            "job_id": str(job.id),
            "service_code": job.service_code,
            "pipeline_type": job.pipeline_type,
            "model": job.model or snapshot.get("model"),
        }

        async with self.session_factory() as session:
            fallback_provider_id: uuid.UUID | None = None
            if snapshot.get("provider_id") is None and job.service_config_id is not None:
                cfg = await ServiceConfigRepository(session).get_by_id(job.service_config_id)
                if cfg is not None:
                    fallback_provider_id = cfg.provider_id

            primary_id, extra_ids = _extract_provider_ids(snapshot, fallback_provider_id)
            all_ids = [pid for pid in [primary_id, *extra_ids.values()] if pid is not None]
            if not all_ids:
                return runtime_config

            provider_map = await ProviderRepository(session).get_map_by_ids(all_ids)

        resolved_providers: dict[str, dict[str, Any]] = {}
        if primary_id is not None:
            primary_provider = provider_map.get(primary_id)
            if primary_provider is None:
                raise RuntimeError(f"Không tìm thấy provider '{primary_id}'")
            primary_payload = _provider_runtime_payload(primary_provider)
            runtime_config["provider"] = primary_payload
            runtime_config["api_key"] = primary_payload["api_key"]
            resolved_providers[str(primary_id)] = primary_payload

        for key_name, extra_pid in extra_ids.items():
            extra_provider = provider_map.get(extra_pid)
            if extra_provider is None:
                raise RuntimeError(f"Không tìm thấy provider '{extra_pid}' ({key_name})")
            extra_payload = _provider_runtime_payload(extra_provider)
            resolved_providers[str(extra_pid)] = extra_payload
            runtime_config[key_name.removesuffix("_id")] = extra_payload

        runtime_config["resolved_providers"] = resolved_providers
        return runtime_config

    async def _finalize_success(
        self,
        job: Job,
        result: ServiceExecutionResult,
        duration_ms: int,
        *,
        dispatch_webhooks: bool = True,
    ) -> Job | None:
        event = "job.completed"
        async with self.session_factory() as session:
            hooks = (
                await WebhookRepository(session).list_active_for_service(
                    job.service_code,
                    event=event,
                )
                if dispatch_webhooks
                else []
            )
            webhook_status = WebhookStatus.PENDING.value if hooks else None

            log_repo = JobLogRepository(session)
            if result.step_logs:
                for step_log in result.step_logs:
                    await log_repo.append_log(
                        job_id=job.id,
                        step=step_log.step,
                        status=step_log.status,
                        attempt=step_log.attempt,
                        duration_ms=step_log.duration_ms,
                        tokens_in=step_log.tokens_in,
                        tokens_out=step_log.tokens_out,
                        credits=step_log.credits,
                        cost_usd=step_log.cost_usd,
                        detail=step_log.detail,
                    )
            else:
                await log_repo.append_log(
                    job_id=job.id,
                    step=job.pipeline_type or "execute",
                    status=JobLogStatus.OK.value,
                    attempt=1,
                    duration_ms=duration_ms,
                    tokens_in=result.input_tokens,
                    tokens_out=result.output_tokens,
                    credits=result.credits,
                    cost_usd=result.cost_usd,
                    detail={"model": result.model or job.model},
                )

            updated = await JobRepository(session).mark_succeeded(
                job.id,
                output=result.output,
                model=result.model,
                input_tokens=result.input_tokens,
                output_tokens=result.output_tokens,
                cached_tokens=result.cached_tokens,
                credits=result.credits,
                cost_usd=result.cost_usd,
                usage_meta=result.usage_meta,
                duration_ms=duration_ms,
                webhook_status=webhook_status,
            )

            outbox_repo = OutboxRepository(session)
            for hook in hooks:
                await outbox_repo.publish(
                    aggregate_type="job",
                    aggregate_id=job.id,
                    event_type=OutboxEventType.WEBHOOK_ENQUEUE.value,
                    payload={
                        "job_id": str(job.id),
                        "webhook_id": str(hook.id),
                        "event": event,
                        "attempt": 1,
                    },
                )

            await session.commit()
            return updated

    async def _finalize_failure(
        self,
        job: Job,
        error_message: str,
        duration_ms: int,
        *,
        step: str = "error",
        dispatch_webhooks: bool = True,
    ) -> Job | None:
        event = "job.failed"
        async with self.session_factory() as session:
            hooks = (
                await WebhookRepository(session).list_active_for_service(
                    job.service_code,
                    event=event,
                )
                if dispatch_webhooks
                else []
            )
            webhook_status = WebhookStatus.PENDING.value if hooks else None

            await JobLogRepository(session).append_log(
                job_id=job.id,
                step=step,
                status=JobLogStatus.FAILED.value,
                attempt=1,
                duration_ms=duration_ms,
                detail={"error": error_message},
            )
            updated = await JobRepository(session).mark_failed(
                job.id,
                error=error_message,
                duration_ms=duration_ms,
                webhook_status=webhook_status,
            )

            outbox_repo = OutboxRepository(session)
            for hook in hooks:
                await outbox_repo.publish(
                    aggregate_type="job",
                    aggregate_id=job.id,
                    event_type=OutboxEventType.WEBHOOK_ENQUEUE.value,
                    payload={
                        "job_id": str(job.id),
                        "webhook_id": str(hook.id),
                        "event": event,
                        "attempt": 1,
                    },
                )

            await session.commit()
            return updated

    async def execute_job(
        self,
        job_id: uuid.UUID,
        *,
        dispatch_webhooks: bool = True,
    ) -> Job | None:
        """Claim nguyên tử một job đang queued, chạy service và ghi webhook event vào Outbox."""
        async with self.session_factory() as session:
            job = await JobRepository(session).claim_queued_job(job_id)
            if job is None:
                logger.info("Bỏ qua job %s (không tồn tại hoặc không ở trạng thái queued)", job_id)
                return None
            await session.commit()

        started = time.perf_counter()
        try:
            service_cls = get_service_class(job.service_code)
            runtime_config = await self._build_runtime_config(job)
            raw_result = await service_cls().execute(dict(job.input or {}), runtime_config)
            result = normalize_service_result(raw_result)
        except Exception as exc:
            duration_ms = int((time.perf_counter() - started) * 1000)
            logger.exception("Job %s (%s) thất bại: %s", job.id, job.service_code, exc)
            return await self._finalize_failure(
                job,
                str(exc),
                duration_ms,
                dispatch_webhooks=dispatch_webhooks,
            )

        duration_ms = int((time.perf_counter() - started) * 1000)
        return await self._finalize_success(
            job,
            result,
            duration_ms,
            dispatch_webhooks=dispatch_webhooks,
        )

    async def recover_stale_running_jobs(
        self,
        *,
        stale_after_seconds: int,
    ) -> int:
        """Đánh dấu failed các job bị kẹt trạng thái running quá ngưỡng cho phép."""
        if stale_after_seconds <= 0:
            return 0
        cutoff = datetime.now(timezone.utc) - timedelta(seconds=stale_after_seconds)
        async with self.session_factory() as session:
            stale_jobs = await JobRepository(session).list_stale_running_jobs(cutoff)

        recovered = 0
        for job in stale_jobs:
            await self._finalize_failure(
                job,
                f"Job bị kẹt ở trạng thái running quá {stale_after_seconds}s",
                duration_ms=0,
                step="recovery",
            )
            recovered += 1
        return recovered
