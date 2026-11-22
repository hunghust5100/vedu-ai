"""Webhook Dispatcher xử lý gửi callback và đẩy retry sang queue riêng."""

from __future__ import annotations

import json
import logging
import time
import uuid
from typing import Any

import httpx
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import settings
from app.core.database import AsyncSessionLocal
from app.core.security import sign_webhook_payload
from app.models.enums import JobLogStatus, WebhookStatus
from app.models.job import Job
from app.models.webhook import Webhook
from app.repositories import JobLogRepository, JobRepository, WebhookRepository
from app.workers.queue import RedisQueueClient, WebhookTaskMessage

logger = logging.getLogger(__name__)


def build_webhook_payload(job: Job, event: str) -> dict[str, Any]:
    """Chuẩn hóa payload JSON gửi về Backend."""
    return {
        "event": event,
        "job_id": str(job.id),
        "external_id": job.external_id,
        "service_code": job.service_code,
        "pipeline_type": job.pipeline_type,
        "model": job.model,
        "status": job.status,
        "output": job.output,
        "error": job.error,
        "usage": {
            "input_tokens": job.input_tokens,
            "output_tokens": job.output_tokens,
            "cached_tokens": job.cached_tokens,
            "credits": str(job.credits),
            "cost_usd": str(job.cost_usd),
            "usage_meta": dict(job.usage_meta or {}),
            "duration_ms": job.duration_ms,
        },
        "created_at": job.created_at.isoformat() if job.created_at else None,
        "finished_at": job.finished_at.isoformat() if job.finished_at else None,
    }


def is_retryable_http_status(status_code: int) -> bool:
    return status_code in {408, 429} or status_code >= 500


class WebhookDispatcher:
    """Tiêu thụ task từ ai:queue:webhook, ký HMAC-SHA256 và lập lịch retry qua ZSET."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession] = AsyncSessionLocal,
        queue_client: RedisQueueClient | None = None,
        http_client: httpx.AsyncClient | None = None,
        *,
        timeout_seconds: float | None = None,
        max_retries: int | None = None,
        retry_base_delay_seconds: float | None = None,
    ) -> None:
        self.session_factory = session_factory
        self.queue_client = queue_client
        self._external_http_client = http_client
        self.timeout_seconds = (
            settings.webhook_timeout_seconds if timeout_seconds is None else timeout_seconds
        )
        self.max_retries = settings.webhook_max_retries if max_retries is None else max_retries
        self.retry_base_delay_seconds = (
            settings.webhook_retry_base_delay_seconds
            if retry_base_delay_seconds is None
            else retry_base_delay_seconds
        )

    async def _post_webhook(
        self,
        url: str,
        body_bytes: bytes,
        headers: dict[str, str],
    ) -> httpx.Response:
        if self._external_http_client is not None:
            return await self._external_http_client.post(
                url,
                content=body_bytes,
                headers=headers,
                timeout=self.timeout_seconds,
            )
        async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
            return await client.post(url, content=body_bytes, headers=headers)

    async def _recompute_job_webhook_status(
        self,
        session: AsyncSession,
        job: Job,
        event: str,
    ) -> str | None:
        active_hooks = await WebhookRepository(session).list_active_for_service(
            job.service_code,
            event=event,
        )
        logs = await JobLogRepository(session).list_by_job_id(job.id)
        latest_by_hook: dict[str, str] = {}
        for entry in logs:
            if entry.step != "webhook":
                continue
            hook_id = (entry.detail or {}).get("webhook_id")
            if hook_id:
                latest_by_hook[str(hook_id)] = entry.status

        if any(status == JobLogStatus.FAILED.value for status in latest_by_hook.values()):
            new_status: str | None = WebhookStatus.FAILED.value
        elif not active_hooks:
            if latest_by_hook and all(
                status == JobLogStatus.OK.value for status in latest_by_hook.values()
            ):
                new_status = WebhookStatus.DELIVERED.value
            else:
                new_status = None
        elif all(
            latest_by_hook.get(str(hook.id)) == JobLogStatus.OK.value for hook in active_hooks
        ):
            new_status = WebhookStatus.DELIVERED.value
        else:
            new_status = WebhookStatus.PENDING.value

        await JobRepository(session).update_webhook_status(job.id, new_status)
        return new_status

    async def process_task(self, task: WebhookTaskMessage) -> str:
        """Gửi một webhook task. Trả về: 'delivered' | 'retrying' | 'failed' | 'skipped'."""
        async with self.session_factory() as session:
            job = await JobRepository(session).get_by_id(task.job_id)
            webhook: Webhook | None = await WebhookRepository(session).get_by_id(task.webhook_id)
            if job is None:
                logger.warning("Bỏ qua webhook task vì job %s không tồn tại", task.job_id)
                return "skipped"
            if webhook is None or not webhook.is_active:
                logger.info(
                    "Bỏ qua webhook %s cho job %s (không tồn tại hoặc đã tắt)",
                    task.webhook_id,
                    task.job_id,
                )
                await self._recompute_job_webhook_status(session, job, task.event)
                await session.commit()
                return "skipped"

            secret = webhook.get_secret()
            payload_dict = build_webhook_payload(job, task.event)
            url = webhook.url

        body_bytes = json.dumps(
            payload_dict,
            ensure_ascii=False,
            separators=(",", ":"),
        ).encode("utf-8")

        headers: dict[str, str] = {
            "Content-Type": "application/json",
            "X-Webhook-Event": task.event,
            "X-Job-Id": str(task.job_id),
            "X-Webhook-Attempt": str(task.attempt),
        }
        if secret:
            headers["X-Webhook-Signature"] = sign_webhook_payload(secret, body_bytes)

        started = time.perf_counter()
        http_status: int | None = None
        error_text: str | None = None
        response_snippet: str | None = None
        retryable = False

        try:
            resp = await self._post_webhook(url, body_bytes, headers)
            http_status = resp.status_code
            response_snippet = resp.text[:300] if resp.text else ""
            if 200 <= resp.status_code < 300:
                duration_ms = int((time.perf_counter() - started) * 1000)
                async with self.session_factory() as session:
                    await JobLogRepository(session).append_log(
                        job_id=task.job_id,
                        step="webhook",
                        status=JobLogStatus.OK.value,
                        attempt=task.attempt,
                        duration_ms=duration_ms,
                        detail={
                            "webhook_id": str(task.webhook_id),
                            "event": task.event,
                            "url": url,
                            "http_status": http_status,
                        },
                    )
                    current_job = await JobRepository(session).get_by_id(task.job_id)
                    if current_job is not None:
                        await self._recompute_job_webhook_status(session, current_job, task.event)
                    await session.commit()
                return "delivered"

            error_text = f"HTTP {resp.status_code}"
            retryable = is_retryable_http_status(resp.status_code)
        except httpx.RequestError as exc:
            error_text = str(exc)
            retryable = True

        duration_ms = int((time.perf_counter() - started) * 1000)
        max_attempts = 1 + max(0, self.max_retries)
        should_retry = retryable and task.attempt < max_attempts and self.queue_client is not None

        if should_retry:
            delay_seconds = self.retry_base_delay_seconds * (2 ** (task.attempt - 1))
            next_task = WebhookTaskMessage(
                job_id=task.job_id,
                webhook_id=task.webhook_id,
                event=task.event,
                attempt=task.attempt + 1,
            )
            try:
                assert self.queue_client is not None
                await self.queue_client.schedule_webhook_retry(
                    next_task,
                    delay_seconds=delay_seconds,
                )
                log_status = JobLogStatus.RETRYING.value
                outcome = "retrying"
            except Exception as sched_exc:
                logger.exception(
                    "Không thể đưa webhook task job=%s vào retry queue: %s",
                    task.job_id,
                    sched_exc,
                )
                log_status = JobLogStatus.FAILED.value
                outcome = "failed"
                error_text = f"{error_text}; schedule retry failed: {sched_exc}"
        else:
            log_status = JobLogStatus.FAILED.value
            outcome = "failed"

        detail: dict[str, Any] = {
            "webhook_id": str(task.webhook_id),
            "event": task.event,
            "url": url,
            "error": error_text,
        }
        if http_status is not None:
            detail["http_status"] = http_status
        if response_snippet:
            detail["response"] = response_snippet

        async with self.session_factory() as session:
            await JobLogRepository(session).append_log(
                job_id=task.job_id,
                step="webhook",
                status=log_status,
                attempt=task.attempt,
                duration_ms=duration_ms,
                detail=detail,
            )
            current_job = await JobRepository(session).get_by_id(task.job_id)
            if current_job is not None:
                await self._recompute_job_webhook_status(session, current_job, task.event)
            await session.commit()

        return outcome
