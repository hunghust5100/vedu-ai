"""Outbox Relay chuyển tiếp sự kiện từ outbox_events sang Redis/S3 theo cơ chế at-least-once."""

from __future__ import annotations

import logging
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import settings
from app.core.database import AsyncSessionLocal
from app.core.storage import S3StorageClient, get_storage_client
from app.models.enums import JobLogStatus, OutboxEventType, OutboxStatus, WebhookStatus
from app.models.outbox import OutboxEvent
from app.repositories import JobLogRepository, JobRepository, OutboxRepository
from app.workers.queue import RedisQueueClient, WebhookTaskMessage

logger = logging.getLogger(__name__)


class OutboxRelay:
    """Tiêu thụ outbox_events bằng FOR UPDATE SKIP LOCKED và thực thi bên ngoài transaction DB."""

    def __init__(
        self,
        *,
        session_factory: async_sessionmaker[AsyncSession] = AsyncSessionLocal,
        queue_client: RedisQueueClient,
        storage_client: S3StorageClient | None = None,
        batch_size: int | None = None,
        retry_base_delay_seconds: float | None = None,
        retry_max_delay_seconds: float | None = None,
        stale_lock_timeout_seconds: int | None = None,
        processed_retention_days: int | None = None,
    ) -> None:
        self.session_factory = session_factory
        self.queue_client = queue_client
        self.storage_client = storage_client
        self.batch_size = settings.outbox_batch_size if batch_size is None else max(1, int(batch_size))
        self.retry_base_delay_seconds = (
            settings.outbox_retry_base_delay_seconds
            if retry_base_delay_seconds is None
            else float(retry_base_delay_seconds)
        )
        self.retry_max_delay_seconds = (
            settings.outbox_retry_max_delay_seconds
            if retry_max_delay_seconds is None
            else float(retry_max_delay_seconds)
        )
        self.stale_lock_timeout_seconds = (
            settings.outbox_stale_lock_timeout_seconds
            if stale_lock_timeout_seconds is None
            else int(stale_lock_timeout_seconds)
        )
        self.processed_retention_days = (
            settings.outbox_processed_retention_days
            if processed_retention_days is None
            else int(processed_retention_days)
        )

    async def _dispatch_event(self, event: OutboxEvent) -> None:
        payload = event.payload or {}
        if event.event_type == OutboxEventType.JOB_ENQUEUE.value:
            job_id = uuid.UUID(str(payload["job_id"]))
            service_code = str(payload["service_code"]).strip()
            if not service_code:
                raise ValueError("Outbox payload job.enqueue thiếu 'service_code'")
            await self.queue_client.enqueue_job(service_code, job_id)
            return

        if event.event_type == OutboxEventType.WEBHOOK_ENQUEUE.value:
            task = WebhookTaskMessage(
                job_id=uuid.UUID(str(payload["job_id"])),
                webhook_id=uuid.UUID(str(payload["webhook_id"])),
                event=str(payload["event"]),
                attempt=int(payload.get("attempt", 1)),
            )
            await self.queue_client.enqueue_webhook(task)
            return

        if event.event_type == OutboxEventType.STORAGE_DELETE_PREFIX.value:
            prefix = str(payload.get("prefix") or "").strip()
            if not prefix:
                raise ValueError("Outbox payload storage.delete_prefix thiếu 'prefix'")
            storage = self.storage_client or get_storage_client()
            if storage.is_configured():
                await storage.delete_prefix(prefix)
            else:
                logger.warning("Bỏ qua xóa S3 prefix '%s' vì S3 storage chưa được cấu hình", prefix)
            return

        raise ValueError(f"Không hỗ trợ outbox event_type='{event.event_type}'")

    async def _on_permanent_failure(
        self,
        session: AsyncSession,
        event: OutboxEvent,
        error_text: str,
    ) -> None:
        payload = event.payload or {}
        if event.event_type == OutboxEventType.JOB_ENQUEUE.value:
            raw_job_id = payload.get("job_id")
            if raw_job_id:
                job_id = uuid.UUID(str(raw_job_id))
                await JobRepository(session).mark_failed(
                    job_id,
                    error=f"Outbox enqueue thất bại: {error_text}",
                )
                await JobLogRepository(session).append_log(
                    job_id=job_id,
                    step="outbox",
                    status=JobLogStatus.FAILED.value,
                    attempt=event.retry_count,
                    detail={"event_type": event.event_type, "error": error_text},
                )
            return

        if event.event_type == OutboxEventType.WEBHOOK_ENQUEUE.value:
            raw_job_id = payload.get("job_id")
            if raw_job_id:
                job_id = uuid.UUID(str(raw_job_id))
                await JobRepository(session).update_webhook_status(
                    job_id,
                    WebhookStatus.FAILED.value,
                )
                await JobLogRepository(session).append_log(
                    job_id=job_id,
                    step="webhook",
                    status=JobLogStatus.FAILED.value,
                    attempt=event.retry_count,
                    detail={
                        "webhook_id": str(payload.get("webhook_id") or ""),
                        "event": str(payload.get("event") or ""),
                        "error": f"Outbox webhook enqueue thất bại: {error_text}",
                    },
                )

    async def process_due_batch(self) -> int:
        """Claim và chuyển tiếp một lô sự kiện outbox tới hạn. Trả về số sự kiện đã claim."""
        async with self.session_factory() as session:
            claimed = await OutboxRepository(session).claim_due_batch(self.batch_size)
            if not claimed:
                return 0
            await session.commit()

        for event in claimed:
            try:
                await self._dispatch_event(event)
            except Exception as exc:
                error_text = str(exc)
                logger.warning(
                    "Outbox event %s (%s) lỗi: %s",
                    event.id,
                    event.event_type,
                    error_text,
                )
                async with self.session_factory() as session:
                    updated = await OutboxRepository(session).mark_retry_or_failed(
                        event.id,
                        error=error_text,
                        base_delay_seconds=self.retry_base_delay_seconds,
                        max_delay_seconds=self.retry_max_delay_seconds,
                    )
                    if updated is not None and updated.status == OutboxStatus.FAILED.value:
                        await self._on_permanent_failure(session, updated, error_text)
                    await session.commit()
            else:
                async with self.session_factory() as session:
                    await OutboxRepository(session).mark_processed(event.id)
                    await session.commit()

        return len(claimed)

    async def run_maintenance(self) -> tuple[int, int]:
        """Thu hồi lock processing bị kẹt và dọn các sự kiện đã processed quá hạn retention."""
        now = datetime.now(timezone.utc)
        recovered = 0
        purged = 0
        async with self.session_factory() as session:
            repo = OutboxRepository(session)
            if self.stale_lock_timeout_seconds > 0:
                lock_cutoff = now - timedelta(seconds=self.stale_lock_timeout_seconds)
                recovered = await repo.recover_stale_locks(lock_cutoff)
            if self.processed_retention_days > 0:
                retention_cutoff = now - timedelta(days=self.processed_retention_days)
                purged = await repo.purge_processed_before(retention_cutoff)
            await session.commit()
        return recovered, purged
