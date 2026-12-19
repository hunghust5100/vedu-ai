"""Interface tầng Service cho quản trị ServiceConfig và cấu hình model theo dịch vụ."""

from __future__ import annotations

from abc import ABC, abstractmethod
from uuid import UUID

from app.schemas.catalog import CatalogServiceResponse
from app.schemas.service_config import (
    ServiceConfigCreate,
    ServiceConfigResponse,
    ServiceConfigUpdate,
    ServiceModelPatch,
)


class IServiceConfigService(ABC):
    """Hợp đồng nghiệp vụ quản trị cấu hình dịch vụ AI."""

    @abstractmethod
    async def list_configs(
        self,
        *,
        service_code: str | None = None,
        is_active: bool | None = None,
    ) -> list[ServiceConfigResponse]:
        """Liệt kê danh sách cấu hình dịch vụ."""

    @abstractmethod
    async def get_config(self, config_id: UUID) -> ServiceConfigResponse:
        """Lấy chi tiết một cấu hình theo ID."""

    @abstractmethod
    async def create_config(self, payload: ServiceConfigCreate) -> ServiceConfigResponse:
        """Tạo mới cấu hình dịch vụ."""

    @abstractmethod
    async def update_config(
        self,
        config_id: UUID,
        payload: ServiceConfigUpdate,
    ) -> ServiceConfigResponse:
        """Cập nhật một phần cấu hình dịch vụ."""

    @abstractmethod
    async def delete_config(self, config_id: UUID) -> None:
        """Xóa cấu hình dịch vụ."""

    @abstractmethod
    async def list_by_service(
        self,
        service_code: str,
        *,
        active_only: bool = False,
    ) -> list[ServiceConfigResponse]:
        """Liệt kê cấu hình của một service_code cụ thể."""

    @abstractmethod
    async def patch_service_model(
        self,
        service_code: str,
        payload: ServiceModelPatch,
    ) -> ServiceConfigResponse:
        """Cập nhật nhanh provider/model/thinking cho dịch vụ."""

    @abstractmethod
    async def list_catalog_services(self) -> list[CatalogServiceResponse]:
        """Liệt kê danh sách dịch vụ và tùy chọn công khai sẵn sàng cho Backend."""

    @abstractmethod
    async def get_catalog_service(self, service_code: str) -> CatalogServiceResponse:
        """Lấy thông tin công khai và các tùy chọn khả dụng của một dịch vụ."""
