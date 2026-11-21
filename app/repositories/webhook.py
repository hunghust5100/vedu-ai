"""Repository cho bảng webhooks."""

from __future__ import annotations

from sqlalchemy import or_
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.webhook import Webhook
from app.repositories.base import BaseRepository


class WebhookRepository(BaseRepository[Webhook]):
    """Truy vấn cấu hình callback webhook."""

    def __init__(self, session: AsyncSession) -> None:
        super().__init__(session, Webhook)

    async def list_active_for_service(
        self,
        service_code: str,
        *,
        event: str | None = None,
    ) -> list[Webhook]:
        """Lấy các webhook đang bật cho service_code hoặc áp dụng toàn cục (service_code IS NULL)."""
        hooks = await self.list(
            Webhook.is_active.is_(True),
            or_(
                Webhook.service_code == service_code,
                Webhook.service_code.is_(None),
            ),
            order_by=[Webhook.created_at.asc()],
        )
        if event is None:
            return hooks
        return [hook for hook in hooks if event in (hook.events or [])]
