"""Controller mỏng phục vụ Client Service Catalog dành cho Backend."""

from __future__ import annotations

from fastapi import APIRouter, Depends

from app.api.deps import get_service_config_service
from app.schemas.catalog import CatalogServiceResponse
from app.services.interfaces import IServiceConfigService

router = APIRouter()


@router.get(
    "/catalog/services",
    response_model=list[CatalogServiceResponse],
    tags=["catalog"],
)
async def list_catalog_services(
    service: IServiceConfigService = Depends(get_service_config_service),
) -> list[CatalogServiceResponse]:
    """Liệt kê các dịch vụ AI công khai kèm danh sách tùy chọn khả dụng cho Backend."""
    return await service.list_catalog_services()


@router.get(
    "/catalog/services/{service_code}",
    response_model=CatalogServiceResponse,
    tags=["catalog"],
)
async def get_catalog_service(
    service_code: str,
    service: IServiceConfigService = Depends(get_service_config_service),
) -> CatalogServiceResponse:
    """Lấy thông tin công khai và các tùy chọn khả dụng của một dịch vụ AI."""
    return await service.get_catalog_service(service_code)
