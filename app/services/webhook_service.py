"""Tầng Service quản trị Webhooks."""

from __future__ import annotations

from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.webhook import Webhook
from app.repositories import WebhookRepository
from app.schemas.webhook import WebhookCreate, WebhookResponse, WebhookUpdate
from app.services.interfaces import IWebhookService


def _normalize_optional_text(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = value.strip()
    return cleaned or None


def _apply_secret(webhook: Webhook, raw_secret: str | None) -> None:
    try:
        webhook.set_secret(raw_secret)
    except (RuntimeError, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Không thể mã hóa webhook secret: {exc}",
        ) from exc


class WebhookService(IWebhookService):
    """Cài đặt nghiệp vụ quản trị bảng webhooks."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.webhook_repo = WebhookRepository(session)

    async def list_webhooks(
        self,
        *,
        service_code: str | None = None,
        is_active: bool | None = None,
    ) -> list[WebhookResponse]:
        conditions = []
        if service_code is not None and service_code.strip():
            conditions.append(Webhook.service_code == service_code.strip())
        if is_active is not None:
            conditions.append(Webhook.is_active.is_(is_active))

        hooks = await self.webhook_repo.list(
            *conditions,
            order_by=[Webhook.created_at.asc()],
        )
        return [WebhookResponse.from_model(h) for h in hooks]

    async def get_webhook(self, webhook_id: UUID) -> WebhookResponse:
        hook = await self.webhook_repo.get_by_id(webhook_id)
        if hook is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Không tìm thấy webhook '{webhook_id}'",
            )
        return WebhookResponse.from_model(hook)

    async def create_webhook(self, payload: WebhookCreate) -> WebhookResponse:
        hook = Webhook(
            service_code=_normalize_optional_text(payload.service_code),
            url=payload.url,
            encrypted_secret=None,
            events=list(payload.events),
            is_active=payload.is_active,
        )
        _apply_secret(hook, payload.secret)

        await self.webhook_repo.create(hook)
        await self.session.commit()
        return WebhookResponse.from_model(hook)

    async def update_webhook(
        self,
        webhook_id: UUID,
        payload: WebhookUpdate,
    ) -> WebhookResponse:
        hook = await self.webhook_repo.get_by_id(webhook_id)
        if hook is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Không tìm thấy webhook '{webhook_id}'",
            )

        data = payload.model_dump(exclude_unset=True)
        if "service_code" in data:
            hook.service_code = _normalize_optional_text(data["service_code"])
        if "url" in data:
            cleaned_url = _normalize_optional_text(data["url"])
            if not cleaned_url:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail="Trường 'url' không được để trống",
                )
            hook.url = cleaned_url
        if "events" in data:
            if not data["events"]:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail="Trường 'events' không được rỗng",
                )
            hook.events = list(data["events"])
        if "is_active" in data:
            if data["is_active"] is None:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail="Trường 'is_active' không được null",
                )
            hook.is_active = bool(data["is_active"])
        if "secret" in data:
            _apply_secret(hook, data["secret"])

        await self.session.flush()
        await self.session.refresh(hook)
        await self.session.commit()
        return WebhookResponse.from_model(hook)

    async def delete_webhook(self, webhook_id: UUID) -> None:
        hook = await self.webhook_repo.get_by_id(webhook_id)
        if hook is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Không tìm thấy webhook '{webhook_id}'",
            )
        await self.webhook_repo.delete(hook)
        await self.session.commit()
