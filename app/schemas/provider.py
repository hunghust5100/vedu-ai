"""Pydantic schemas cho quản trị Providers."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.models.enums import ProviderType
from app.models.provider import Provider

_ALLOWED_PROVIDER_TYPES = {t.value for t in ProviderType}


def _validate_provider_type(v: str) -> str:
    cleaned = v.strip().lower()
    if cleaned not in _ALLOWED_PROVIDER_TYPES:
        allowed = ", ".join(sorted(_ALLOWED_PROVIDER_TYPES))
        raise ValueError(f"Loại provider không hợp lệ. Chỉ chấp nhận: {allowed}")
    return cleaned


class ProviderCreate(BaseModel):
    code: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=100)
    provider_type: str = Field(min_length=1, max_length=32)
    base_url: str | None = Field(default=None, max_length=512)
    api_key: str | None = None
    extra_config: dict[str, Any] = Field(default_factory=dict)
    is_active: bool = True

    @field_validator("code", "name")
    @classmethod
    def _strip_required(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("Giá trị không được để trống")
        return cleaned

    @field_validator("provider_type")
    @classmethod
    def _check_provider_type(cls, v: str) -> str:
        return _validate_provider_type(v)


class ProviderUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    provider_type: str | None = Field(default=None, min_length=1, max_length=32)
    base_url: str | None = Field(default=None, max_length=512)
    api_key: str | None = None
    extra_config: dict[str, Any] | None = None
    is_active: bool | None = None

    @field_validator("provider_type")
    @classmethod
    def _check_provider_type(cls, v: str | None) -> str | None:
        if v is None:
            return None
        return _validate_provider_type(v)


class ProviderResponse(BaseModel):
    """Thông tin Provider trả về API (chỉ hiển thị key_hint, tuyệt đối không lộ API key)."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    code: str
    name: str
    provider_type: str
    base_url: str | None
    key_hint: str
    has_api_key: bool
    extra_config: dict[str, Any]
    is_active: bool
    created_at: datetime
    updated_at: datetime

    @classmethod
    def from_model(cls, obj: Provider) -> ProviderResponse:
        return cls(
            id=obj.id,
            code=obj.code,
            name=obj.name,
            provider_type=obj.provider_type,
            base_url=obj.base_url,
            key_hint=obj.key_hint,
            has_api_key=bool(obj.encrypted_api_key),
            extra_config=obj.extra_config or {},
            is_active=obj.is_active,
            created_at=obj.created_at,
            updated_at=obj.updated_at,
        )
