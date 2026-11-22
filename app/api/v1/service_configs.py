"""Controller mỏng quản trị cấu hình dịch vụ (Service Configs)."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Response, status

from app.api.deps import get_service_config_service
from app.schemas.service_config import (
    ServiceConfigCreate,
    ServiceConfigResponse,
    ServiceConfigUpdate,
    ServiceModelPatch,
)
from app.services.interfaces import IServiceConfigService

router = APIRouter()


@router.get(
    "/service-configs",
    response_model=list[ServiceConfigResponse],
    tags=["service-configs"],
)
async def list_service_configs(
    service_code: str | None = None,
    is_active: bool | None = None,
    service: IServiceConfigService = Depends(get_service_config_service),
) -> list[ServiceConfigResponse]:
    return await service.list_configs(service_code=service_code, is_active=is_active)


@router.get(
    "/service-configs/{config_id}",
    response_model=ServiceConfigResponse,
    tags=["service-configs"],
)
async def get_service_config(
    config_id: uuid.UUID,
    service: IServiceConfigService = Depends(get_service_config_service),
) -> ServiceConfigResponse:
    return await service.get_config(config_id)


@router.post(
    "/service-configs",
    response_model=ServiceConfigResponse,
    status_code=status.HTTP_201_CREATED,
    tags=["service-configs"],
)
async def create_service_config(
    payload: ServiceConfigCreate,
    service: IServiceConfigService = Depends(get_service_config_service),
) -> ServiceConfigResponse:
    return await service.create_config(payload)


@router.patch(
    "/service-configs/{config_id}",
    response_model=ServiceConfigResponse,
    tags=["service-configs"],
)
async def update_service_config(
    config_id: uuid.UUID,
    payload: ServiceConfigUpdate,
    service: IServiceConfigService = Depends(get_service_config_service),
) -> ServiceConfigResponse:
    return await service.update_config(config_id, payload)


@router.delete(
    "/service-configs/{config_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    tags=["service-configs"],
)
async def delete_service_config(
    config_id: uuid.UUID,
    service: IServiceConfigService = Depends(get_service_config_service),
) -> Response:
    await service.delete_config(config_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get(
    "/services/{service_code}/configs",
    response_model=list[ServiceConfigResponse],
    tags=["services"],
)
async def list_service_configs_by_service(
    service_code: str,
    active_only: bool = False,
    service: IServiceConfigService = Depends(get_service_config_service),
) -> list[ServiceConfigResponse]:
    return await service.list_by_service(service_code, active_only=active_only)


@router.patch(
    "/services/{service_code}/model",
    response_model=ServiceConfigResponse,
    tags=["services"],
)
async def patch_service_model(
    service_code: str,
    payload: ServiceModelPatch,
    service: IServiceConfigService = Depends(get_service_config_service),
) -> ServiceConfigResponse:
    return await service.patch_service_model(service_code, payload)
