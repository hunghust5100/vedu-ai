"""Interface tầng Service cho quản trị Webhooks (chưa cài đặt logic nghiệp vụ)."""

from __future__ import annotations

from abc import ABC, abstractmethod
from uuid import UUID

from app.schemas.webhook import WebhookCreate, WebhookResponse, WebhookUpdate


class IWebhookService(ABC):
    """Hợp đồng nghiệp vụ quản trị webhook."""

    @abstractmethod
    async def list_webhooks(
        self,
        *,
        service_code: str | None = None,
        is_active: bool | None = None,
    ) -> list[WebhookResponse]:
        """Liệt kê danh sách webhooks."""

    @abstractmethod
    async def get_webhook(self, webhook_id: UUID) -> WebhookResponse:
        """Lấy chi tiết webhook theo ID."""

    @abstractmethod
    async def create_webhook(self, payload: WebhookCreate) -> WebhookResponse:
        """Tạo mới webhook."""

    @abstractmethod
    async def update_webhook(
        self,
        webhook_id: UUID,
        payload: WebhookUpdate,
    ) -> WebhookResponse:
        """Cập nhật một phần webhook."""

    @abstractmethod
    async def delete_webhook(self, webhook_id: UUID) -> None:
        """Xóa webhook."""
