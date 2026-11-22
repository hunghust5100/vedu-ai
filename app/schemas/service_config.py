"""Pydantic schemas cho cấu hình dịch vụ (ServiceConfig) và đổi nhanh model."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.models.provider import Provider
from app.models.service_config import ServiceConfig
from app.schemas.common import ProviderSummary


class ServiceConfigCreate(BaseModel):
    service_code: str = Field(min_length=1, max_length=64)
    code: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=120)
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


class ServiceConfigUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    pipeline_type: str | None = Field(default=None, min_length=1, max_length=32)
    provider_id: UUID | None = None
    model: str | None = Field(default=None, min_length=1, max_length=128)
    default_thinking: str | None = Field(default=None, max_length=32)
    is_default: bool | None = None
    config: dict[str, Any] | None = None
    is_active: bool | None = None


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
