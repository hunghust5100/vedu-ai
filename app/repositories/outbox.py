"""Repository cho bảng Transactional Outbox (outbox_events)."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import ColumnElement, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.enums import OutboxStatus
from app.models.outbox import OutboxEvent
from app.repositories.base import BaseRepository


class OutboxRepository(BaseRepository[OutboxEvent]):
    """Quản lý vòng đời sự kiện outbox với FOR UPDATE SKIP LOCKED cho multi-replica."""

    def __init__(self, session: AsyncSession) -> None:
        super().__init__(session, OutboxEvent)

    @staticmethod
    def _build_filters(
        *,
        status: str | None = None,
        event_type: str | None = None,
        aggregate_id: uuid.UUID | None = None,
    ) -> list[ColumnElement[bool]]:
        conditions: list[ColumnElement[bool]] = []
        if status is not None:
            conditions.append(OutboxEvent.status == status)
        if event_type is not None:
            conditions.append(OutboxEvent.event_type == event_type)
        if aggregate_id is not None:
            conditions.append(OutboxEvent.aggregate_id == aggregate_id)
        return conditions

    async def publish(
        self,
        *,
        aggregate_type: str,
        aggregate_id: uuid.UUID,
        event_type: str,
        payload: dict[str, Any],
        max_retries: int | None = None,
        flush: bool = True,
    ) -> OutboxEvent:
        """Ghi sự kiện outbox vào session hiện tại (không tự commit để đi chung transaction nghiệp vụ)."""
        now = datetime.now(timezone.utc)
        event = OutboxEvent(
            aggregate_type=aggregate_type,
            aggregate_id=aggregate_id,
            event_type=event_type,
            payload=dict(payload),
            status=OutboxStatus.PENDING.value,
            retry_count=0,
            max_retries=settings.outbox_max_retries if max_retries is None else max(1, int(max_retries)),
            next_retry_at=now,
        )
        return await self.create(event, flush=flush, refresh=flush)

    async def claim_due_batch(
        self,
        limit: int,
        *,
        now: datetime | None = None,
    ) -> list[OutboxEvent]:
        """Claim nguyên tử một lô sự kiện tới hạn bằng SELECT ... FOR UPDATE SKIP LOCKED."""
        cutoff = now or datetime.now(timezone.utc)
        stmt = (
            select(OutboxEvent)
            .where(
                OutboxEvent.status == OutboxStatus.PENDING.value,
                OutboxEvent.next_retry_at <= cutoff,
            )
            .order_by(OutboxEvent.next_retry_at.asc(), OutboxEvent.created_at.asc())
            .limit(max(1, int(limit)))
            .with_for_update(skip_locked=True)
        )
        events = list((await self.session.scalars(stmt)).all())
        if not events:
            return []
        for event in events:
            event.status = OutboxStatus.PROCESSING.value
            event.locked_at = cutoff
            event.updated_at = cutoff
        await self.session.flush()
        return events

    async def mark_processed(
        self,
        event_id: uuid.UUID,
        *,
        now: datetime | None = None,
    ) -> bool:
        """Đánh dấu sự kiện outbox đã xử lý thành công."""
        ts = now or datetime.now(timezone.utc)
        stmt = (
            update(OutboxEvent)
            .where(OutboxEvent.id == event_id)
            .values(
                status=OutboxStatus.PROCESSED.value,
                processed_at=ts,
                locked_at=None,
                last_error=None,
                updated_at=ts,
            )
        )
        result = await self.session.execute(stmt)
        await self.session.flush()
        return (result.rowcount or 0) > 0

    async def mark_retry_or_failed(
        self,
        event_id: uuid.UUID,
        *,
        error: str,
        base_delay_seconds: float,
        max_delay_seconds: float,
        now: datetime | None = None,
    ) -> OutboxEvent | None:
        """Tăng retry_count, lập lịch retry exponential backoff hoặc đánh dấu failed."""
        event = await self.get_by_id(event_id)
        if event is None:
            return None
        ts = now or datetime.now(timezone.utc)
        next_retry = int(event.retry_count) + 1
        event.retry_count = next_retry
        event.locked_at = None
        event.last_error = str(error)[:2000]
        event.updated_at = ts

        if next_retry < int(event.max_retries):
            delay = min(max_delay_seconds, max(0.0, base_delay_seconds) * (2 ** (next_retry - 1)))
            event.status = OutboxStatus.PENDING.value
            event.next_retry_at = ts + timedelta(seconds=delay)
        else:
            event.status = OutboxStatus.FAILED.value

        await self.session.flush()
        return event

    async def reset_for_manual_retry(
        self,
        event_id: uuid.UUID,
        *,
        now: datetime | None = None,
    ) -> OutboxEvent | None:
        """Đưa sự kiện về trạng thái pending để relay chạy lại ngay."""
        event = await self.get_by_id(event_id)
        if event is None:
            return None
        ts = now or datetime.now(timezone.utc)
        event.status = OutboxStatus.PENDING.value
        event.retry_count = 0
        event.next_retry_at = ts
        event.locked_at = None
        event.processed_at = None
        event.last_error = None
        event.updated_at = ts
        await self.session.flush()
        await self.session.refresh(event)
        return event

    async def recover_stale_locks(self, older_than: datetime) -> int:
        """Đưa các sự kiện kẹt trạng thái processing quá hạn về pending để xử lý lại."""
        stmt = (
            update(OutboxEvent)
            .where(
                OutboxEvent.status == OutboxStatus.PROCESSING.value,
                OutboxEvent.locked_at.is_not(None),
                OutboxEvent.locked_at < older_than,
            )
            .values(
                status=OutboxStatus.PENDING.value,
                locked_at=None,
                next_retry_at=func.now(),
                updated_at=func.now(),
            )
        )
        result = await self.session.execute(stmt)
        await self.session.flush()
        return int(result.rowcount or 0)

    async def purge_processed_before(self, older_than: datetime) -> int:
        """Dọn các sự kiện đã processed quá thời gian retention."""
        return await self.delete_where(
            OutboxEvent.status == OutboxStatus.PROCESSED.value,
            OutboxEvent.processed_at.is_not(None),
            OutboxEvent.processed_at < older_than,
        )

    async def list_events(
        self,
        *,
        status: str | None = None,
        event_type: str | None = None,
        aggregate_id: uuid.UUID | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[OutboxEvent]:
        conditions = self._build_filters(
            status=status,
            event_type=event_type,
            aggregate_id=aggregate_id,
        )
        return await self.list(
            *conditions,
            order_by=[OutboxEvent.created_at.desc()],
            limit=limit,
            offset=offset,
        )

    async def count_events(
        self,
        *,
        status: str | None = None,
        event_type: str | None = None,
        aggregate_id: uuid.UUID | None = None,
    ) -> int:
        conditions = self._build_filters(
            status=status,
            event_type=event_type,
            aggregate_id=aggregate_id,
        )
        return await self.count(*conditions)
