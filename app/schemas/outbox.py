"""Pydantic schemas cho quản trị sự kiện Transactional Outbox."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class OutboxEventResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    aggregate_type: str
    aggregate_id: UUID
    event_type: str
    payload: dict[str, Any]
    status: str
    retry_count: int
    max_retries: int
    next_retry_at: datetime
    locked_at: datetime | None
    processed_at: datetime | None
    last_error: str | None
    created_at: datetime
    updated_at: datetime
