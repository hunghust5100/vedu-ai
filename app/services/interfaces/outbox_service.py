"""Interface tầng Service cho quản trị sự kiện Transactional Outbox."""

from __future__ import annotations

from abc import ABC, abstractmethod
from uuid import UUID

from app.schemas.common import PaginatedResponse
from app.schemas.outbox import OutboxEventResponse


class IOutboxService(ABC):
    """Hợp đồng nghiệp vụ tra cứu và kích hoạt retry thủ công sự kiện outbox."""

    @abstractmethod
    async def list_events(
        self,
        *,
        status: str | None = None,
        event_type: str | None = None,
        aggregate_id: UUID | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> PaginatedResponse[OutboxEventResponse]:
        """Liệt kê các sự kiện outbox có lọc và phân trang."""

    @abstractmethod
    async def get_event(self, event_id: UUID) -> OutboxEventResponse:
        """Xem chi tiết một sự kiện outbox."""

    @abstractmethod
    async def retry_event(self, event_id: UUID) -> OutboxEventResponse:
        """Đưa một sự kiện outbox (failed/pending) về pending để chạy lại ngay."""
