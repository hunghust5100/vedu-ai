"""Pydantic schemas cho cấu hình dịch vụ (ServiceConfig) và đổi nhanh model."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.models.enums import QualityTier
from app.models.provider import Provider
from app.models.service_config import ServiceConfig
from app.schemas.common import ProviderSummary

_ALLOWED_TIERS = {tier.value for tier in QualityTier}


def _normalize_tier(v: str | None) -> str | None:
    if v is None:
        return None
    cleaned = v.strip().lower()
    if not cleaned:
        return None
    if cleaned not in _ALLOWED_TIERS:
        allowed = ", ".join(sorted(_ALLOWED_TIERS))
        raise ValueError(f"Trường 'tier' không hợp lệ. Chỉ chấp nhận: {allowed}")
    return cleaned


class ServiceConfigCreate(BaseModel):
    service_code: str = Field(min_length=1, max_length=64)
    code: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=120)
    public_name: str | None = Field(default=None, max_length=120)
    description: str | None = Field(default=None, max_length=300)
    tier: str | None = Field(default=None, max_length=32)
    expose_to_client: bool = True
    display_order: int = Field(default=0, ge=0, le=9999)
    pipeline_type: str = Field(min_length=1, max_length=32)
    provider_id: UUID
    model: str = Field(min_length=1, max_length=128)
    default_thinking: str | None = Field(default=None, max_length=32)
    is_default: bool = False
    config: dict[str, Any] = Field(default_factory=dict)
    is_active: bool = True

    @field_validator("service_code", "code", "name", "pipeline_type", "model")
    @classmethod
    def _strip_required(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("Giá trị không được để trống")
        return cleaned

    @field_validator("tier")
    @classmethod
    def _validate_tier(cls, v: str | None) -> str | None:
        return _normalize_tier(v)


class ServiceConfigUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    public_name: str | None = Field(default=None, max_length=120)
    description: str | None = Field(default=None, max_length=300)
    tier: str | None = Field(default=None, max_length=32)
    expose_to_client: bool | None = None
    display_order: int | None = Field(default=None, ge=0, le=9999)
    pipeline_type: str | None = Field(default=None, min_length=1, max_length=32)
    provider_id: UUID | None = None
    model: str | None = Field(default=None, min_length=1, max_length=128)
    default_thinking: str | None = Field(default=None, max_length=32)
    is_default: bool | None = None
    config: dict[str, Any] | None = None
    is_active: bool | None = None

    @field_validator("tier")
    @classmethod
    def _validate_tier(cls, v: str | None) -> str | None:
        return _normalize_tier(v)


class ServiceModelPatch(BaseModel):
    """Payload cho PATCH /api/v1/services/{service_code}/model."""

    config_code: str | None = Field(default=None, min_length=1, max_length=64)
    provider_id: UUID | None = None
    model: str | None = Field(default=None, min_length=1, max_length=128)
    default_thinking: str | None = Field(default=None, max_length=32)
    config: dict[str, Any] | None = None


class ServiceConfigResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    service_code: str
    code: str
    name: str
    public_name: str | None = None
    description: str | None = None
    tier: str | None = None
    expose_to_client: bool = True
    display_order: int = 0
    pipeline_type: str
    provider_id: UUID
    provider: ProviderSummary | None = None
    model: str
    default_thinking: str | None
    is_default: bool
    config: dict[str, Any]
    is_active: bool
    created_at: datetime
    updated_at: datetime

    @classmethod
    def from_model(
        cls,
        obj: ServiceConfig,
        provider: Provider | None = None,
    ) -> ServiceConfigResponse:
        return cls(
            id=obj.id,
            service_code=obj.service_code,
            code=obj.code,
            name=obj.name,
            public_name=obj.public_name,
            description=obj.description,
            tier=obj.tier,
            expose_to_client=bool(obj.expose_to_client),
            display_order=int(obj.display_order or 0),
            pipeline_type=obj.pipeline_type,
            provider_id=obj.provider_id,
            provider=ProviderSummary.model_validate(provider) if provider is not None else None,
            model=obj.model,
            default_thinking=obj.default_thinking,
            is_default=obj.is_default,
            config=obj.config or {},
            is_active=obj.is_active,
            created_at=obj.created_at,
            updated_at=obj.updated_at,
        )
