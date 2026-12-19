"""Controller mỏng quản trị sự kiện Transactional Outbox."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query

from app.api.deps import get_outbox_service
from app.schemas.common import PaginatedResponse
from app.schemas.outbox import OutboxEventResponse
from app.services.interfaces import IOutboxService

router = APIRouter(prefix="/outbox", tags=["outbox"])


@router.get("", response_model=PaginatedResponse[OutboxEventResponse])
async def list_outbox_events(
    status_filter: str | None = Query(default=None, alias="status"),
    event_type: str | None = None,
    aggregate_id: uuid.UUID | None = None,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    service: IOutboxService = Depends(get_outbox_service),
) -> PaginatedResponse[OutboxEventResponse]:
    return await service.list_events(
        status=status_filter,
        event_type=event_type,
        aggregate_id=aggregate_id,
        limit=limit,
        offset=offset,
    )


@router.get("/{event_id}", response_model=OutboxEventResponse)
async def get_outbox_event(
    event_id: uuid.UUID,
    service: IOutboxService = Depends(get_outbox_service),
) -> OutboxEventResponse:
    return await service.get_event(event_id)


@router.post("/{event_id}/retry", response_model=OutboxEventResponse)
async def retry_outbox_event(
    event_id: uuid.UUID,
    service: IOutboxService = Depends(get_outbox_service),
) -> OutboxEventResponse:
    return await service.retry_event(event_id)
