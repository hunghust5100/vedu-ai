"""Controller mỏng quản trị nhà cung cấp AI (Providers)."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Response, status

from app.api.deps import get_provider_service
from app.schemas.provider import ProviderCreate, ProviderResponse, ProviderUpdate
from app.services.interfaces import IProviderService

router = APIRouter(prefix="/providers", tags=["providers"])


@router.get("", response_model=list[ProviderResponse])
async def list_providers(
    is_active: bool | None = None,
    provider_type: str | None = None,
    service: IProviderService = Depends(get_provider_service),
) -> list[ProviderResponse]:
    return await service.list_providers(is_active=is_active, provider_type=provider_type)


@router.get("/{provider_id}", response_model=ProviderResponse)
async def get_provider(
    provider_id: uuid.UUID,
    service: IProviderService = Depends(get_provider_service),
) -> ProviderResponse:
    return await service.get_provider(provider_id)


@router.post("", response_model=ProviderResponse, status_code=status.HTTP_201_CREATED)
async def create_provider(
    payload: ProviderCreate,
    service: IProviderService = Depends(get_provider_service),
) -> ProviderResponse:
    return await service.create_provider(payload)


@router.patch("/{provider_id}", response_model=ProviderResponse)
async def update_provider(
    provider_id: uuid.UUID,
    payload: ProviderUpdate,
    service: IProviderService = Depends(get_provider_service),
) -> ProviderResponse:
    return await service.update_provider(provider_id, payload)


@router.delete("/{provider_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_provider(
    provider_id: uuid.UUID,
    service: IProviderService = Depends(get_provider_service),
) -> Response:
    await service.delete_provider(provider_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
