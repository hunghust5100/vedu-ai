"""Các schema dùng chung trên toàn hệ thống."""

from __future__ import annotations

from typing import Generic, TypeVar
from uuid import UUID

from pydantic import BaseModel, ConfigDict

T = TypeVar("T")


class PaginatedResponse(BaseModel, Generic[T]):
    """Định dạng phản hồi có phân trang."""

    items: list[T]
    total: int
    limit: int
    offset: int


class ProviderSummary(BaseModel):
    """Thông tin rút gọn của Provider khi nhúng vào ServiceConfigResponse."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    code: str
    name: str
    provider_type: str
    is_active: bool
