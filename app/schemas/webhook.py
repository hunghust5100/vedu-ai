"""Pydantic schemas cho quản trị Webhooks."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.models.webhook import DEFAULT_WEBHOOK_EVENTS, Webhook


def _validate_events_list(events: list[str]) -> list[str]:
    cleaned = [e.strip() for e in events if e and e.strip()]
    if not cleaned:
        raise ValueError("Danh sách events không được để trống")
    return cleaned


class WebhookCreate(BaseModel):
    service_code: str | None = Field(default=None, max_length=64)
    url: str = Field(min_length=1, max_length=1024)
    secret: str | None = None
    events: list[str] = Field(default_factory=lambda: list(DEFAULT_WEBHOOK_EVENTS), min_length=1)
    is_active: bool = True

    @field_validator("url")
    @classmethod
    def _strip_url(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("URL webhook không được để trống")
        return cleaned

    @field_validator("events")
    @classmethod
    def _validate_events(cls, v: list[str]) -> list[str]:
        return _validate_events_list(v)


class WebhookUpdate(BaseModel):
    service_code: str | None = Field(default=None, max_length=64)
    url: str | None = Field(default=None, min_length=1, max_length=1024)
    secret: str | None = None
    events: list[str] | None = Field(default=None, min_length=1)
    is_active: bool | None = None

    @field_validator("events")
    @classmethod
    def _validate_events(cls, v: list[str] | None) -> list[str] | None:
        if v is None:
            return None
        return _validate_events_list(v)


class WebhookResponse(BaseModel):
    """Thông tin Webhook trả về API (chỉ trả has_secret, không lộ secret)."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    service_code: str | None
    url: str
    has_secret: bool
    events: list[str]
    is_active: bool
    created_at: datetime
    updated_at: datetime

    @classmethod
    def from_model(cls, obj: Webhook) -> WebhookResponse:
        return cls(
            id=obj.id,
            service_code=obj.service_code,
            url=obj.url,
            has_secret=bool(obj.encrypted_secret),
            events=list(obj.events or []),
            is_active=obj.is_active,
            created_at=obj.created_at,
            updated_at=obj.updated_at,
        )
