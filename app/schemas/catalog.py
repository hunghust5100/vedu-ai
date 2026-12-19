"""Pydantic schemas công khai cho Backend (Client Service Catalog).

Tuyệt đối không trả các trường kỹ thuật nội bộ như provider, model,
pipeline_type, default_thinking hoặc config JSON.
"""

from __future__ import annotations

from pydantic import BaseModel, Field

from app.models.service_config import ServiceConfig


class CatalogOptionResponse(BaseModel):
    """Một tùy chọn (preset) công khai của dịch vụ AI dành cho Backend."""

    code: str
    name: str
    description: str | None = None
    tier: str | None = None
    is_default: bool = False
    display_order: int = 0

    @classmethod
    def from_model(cls, obj: ServiceConfig) -> CatalogOptionResponse:
        public_label = (obj.public_name or "").strip() or obj.name
        return cls(
            code=obj.code,
            name=public_label,
            description=obj.description,
            tier=obj.tier,
            is_default=bool(obj.is_default),
            display_order=int(obj.display_order or 0),
        )


class CatalogServiceResponse(BaseModel):
    """Thông tin một dịch vụ AI công khai kèm danh sách tùy chọn khả dụng."""

    service_code: str
    name: str
    description: str = ""
    supports_sync: bool = True
    supports_async: bool = True
    input_modes: list[str] = Field(default_factory=list)
    default_option_code: str | None = None
    options: list[CatalogOptionResponse] = Field(default_factory=list)
