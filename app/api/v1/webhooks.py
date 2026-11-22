"""Controller mỏng quản trị Webhooks."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Response, status

from app.api.deps import get_webhook_service
from app.schemas.webhook import WebhookCreate, WebhookResponse, WebhookUpdate
from app.services.interfaces import IWebhookService

router = APIRouter(prefix="/webhooks", tags=["webhooks"])


@router.get("", response_model=list[WebhookResponse])
async def list_webhooks(
    service_code: str | None = None,
    is_active: bool | None = None,
    service: IWebhookService = Depends(get_webhook_service),
) -> list[WebhookResponse]:
    return await service.list_webhooks(service_code=service_code, is_active=is_active)


@router.get("/{webhook_id}", response_model=WebhookResponse)
async def get_webhook(
    webhook_id: uuid.UUID,
    service: IWebhookService = Depends(get_webhook_service),
) -> WebhookResponse:
    return await service.get_webhook(webhook_id)


@router.post("", response_model=WebhookResponse, status_code=status.HTTP_201_CREATED)
async def create_webhook(
    payload: WebhookCreate,
    service: IWebhookService = Depends(get_webhook_service),
) -> WebhookResponse:
    return await service.create_webhook(payload)


@router.patch("/{webhook_id}", response_model=WebhookResponse)
async def update_webhook(
    webhook_id: uuid.UUID,
    payload: WebhookUpdate,
    service: IWebhookService = Depends(get_webhook_service),
) -> WebhookResponse:
    return await service.update_webhook(webhook_id, payload)


@router.delete("/{webhook_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_webhook(
    webhook_id: uuid.UUID,
    service: IWebhookService = Depends(get_webhook_service),
) -> Response:
    await service.delete_webhook(webhook_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
