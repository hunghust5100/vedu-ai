"""Interface tầng Service cho quản trị Providers (chưa cài đặt logic nghiệp vụ)."""

from __future__ import annotations

from abc import ABC, abstractmethod
from uuid import UUID

from app.schemas.provider import ProviderCreate, ProviderResponse, ProviderUpdate


class IProviderService(ABC):
    """Hợp đồng nghiệp vụ quản trị nhà cung cấp AI."""

    @abstractmethod
    async def list_providers(
        self,
        *,
        is_active: bool | None = None,
        provider_type: str | None = None,
    ) -> list[ProviderResponse]:
        """Liệt kê danh sách providers."""

    @abstractmethod
    async def get_provider(self, provider_id: UUID) -> ProviderResponse:
        """Lấy chi tiết provider theo ID."""

    @abstractmethod
    async def create_provider(self, payload: ProviderCreate) -> ProviderResponse:
        """Tạo mới provider."""

    @abstractmethod
    async def update_provider(
        self,
        provider_id: UUID,
        payload: ProviderUpdate,
    ) -> ProviderResponse:
        """Cập nhật một phần thông tin provider."""

    @abstractmethod
    async def delete_provider(self, provider_id: UUID) -> None:
        """Xóa provider."""
