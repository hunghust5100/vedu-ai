"""Tầng Service quản trị sự kiện Transactional Outbox."""

from __future__ import annotations

from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.enums import OutboxStatus
from app.repositories import OutboxRepository
from app.schemas.common import PaginatedResponse
from app.schemas.outbox import OutboxEventResponse
from app.services.helpers import normalize_optional_text
from app.services.interfaces import IOutboxService


class OutboxService(IOutboxService):
    """Tra cứu và kích hoạt thử lại thủ công các sự kiện trong bảng outbox_events."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.outbox_repo = OutboxRepository(session)

    async def list_events(
        self,
        *,
        status: str | None = None,
        event_type: str | None = None,
        aggregate_id: UUID | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> PaginatedResponse[OutboxEventResponse]:
        cleaned_status = normalize_optional_text(status)
        cleaned_type = normalize_optional_text(event_type)
        items = await self.outbox_repo.list_events(
            status=cleaned_status,
            event_type=cleaned_type,
            aggregate_id=aggregate_id,
            limit=limit,
            offset=offset,
        )
        total = await self.outbox_repo.count_events(
            status=cleaned_status,
            event_type=cleaned_type,
            aggregate_id=aggregate_id,
        )
        return PaginatedResponse(
            items=[OutboxEventResponse.model_validate(item) for item in items],
            total=total,
            limit=limit,
            offset=offset,
        )

    async def get_event(self, event_id: UUID) -> OutboxEventResponse:
        event = await self.outbox_repo.get_by_id(event_id)
        if event is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Không tìm thấy outbox event '{event_id}'",
            )
        return OutboxEventResponse.model_validate(event)

    async def retry_event(self, event_id: UUID) -> OutboxEventResponse:
        event = await self.outbox_repo.get_by_id(event_id)
        if event is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Không tìm thấy outbox event '{event_id}'",
            )
        if event.status in {OutboxStatus.PROCESSED.value, OutboxStatus.PROCESSING.value}:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Không thể retry outbox event đang ở trạng thái '{event.status}'",
            )
        updated = await self.outbox_repo.reset_for_manual_retry(event_id)
        await self.session.commit()
        return OutboxEventResponse.model_validate(updated)
