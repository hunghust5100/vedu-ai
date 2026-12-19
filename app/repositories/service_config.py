"""Repository cho bảng service_configs."""

from __future__ import annotations

import uuid

from sqlalchemy import or_, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.service_config import ServiceConfig
from app.repositories.base import BaseRepository


class ServiceConfigRepository(BaseRepository[ServiceConfig]):
    """Truy vấn và quản lý cấu hình model/pipeline theo service_code."""

    def __init__(self, session: AsyncSession) -> None:
        super().__init__(session, ServiceConfig)

    async def get_by_service_and_code(
        self,
        service_code: str,
        code: str,
    ) -> ServiceConfig | None:
        """Tìm cấu hình theo cặp (service_code, code)."""
        return await self.get_one(
            ServiceConfig.service_code == service_code,
            ServiceConfig.code == code,
        )

    async def get_default(
        self,
        service_code: str,
        *,
        active_only: bool = True,
    ) -> ServiceConfig | None:
        """Lấy cấu hình mặc định (is_default = True) của một dịch vụ."""
        conditions = [
            ServiceConfig.service_code == service_code,
            ServiceConfig.is_default.is_(True),
        ]
        if active_only:
            conditions.append(ServiceConfig.is_active.is_(True))
        return await self.get_one(*conditions)

    async def list_by_service(
        self,
        service_code: str,
        *,
        active_only: bool = False,
    ) -> list[ServiceConfig]:
        """Liệt kê cấu hình của một dịch vụ, ưu tiên cấu hình mặc định lên đầu."""
        conditions = [ServiceConfig.service_code == service_code]
        if active_only:
            conditions.append(ServiceConfig.is_active.is_(True))
        return await self.list(
            *conditions,
            order_by=[
                ServiceConfig.display_order.asc(),
                ServiceConfig.is_default.desc(),
                ServiceConfig.code.asc(),
            ],
        )

    async def list_public_catalog(
        self,
        service_code: str | None = None,
    ) -> list[ServiceConfig]:
        """Liệt kê cấu hình công khai đang bật dành cho Client Catalog."""
        conditions = [
            ServiceConfig.is_active.is_(True),
            ServiceConfig.expose_to_client.is_(True),
        ]
        if service_code is not None and service_code.strip():
            conditions.append(ServiceConfig.service_code == service_code.strip())
        return await self.list(
            *conditions,
            order_by=[
                ServiceConfig.service_code.asc(),
                ServiceConfig.display_order.asc(),
                ServiceConfig.is_default.desc(),
                ServiceConfig.code.asc(),
            ],
        )

    async def exists_for_provider(self, provider_id: uuid.UUID) -> bool:
        """Kiểm tra có cấu hình nào đang trỏ tới provider_id (kể cả config.parse_provider_id)."""
        return await self.exists(
            or_(
                ServiceConfig.provider_id == provider_id,
                ServiceConfig.config["parse_provider_id"].astext == str(provider_id),
            )
        )

    async def clear_default(
        self,
        service_code: str,
        *,
        exclude_id: uuid.UUID | None = None,
        flush: bool = True,
    ) -> int:
        """Gỡ cờ is_default của các cấu hình cùng service_code trước khi đặt default mới."""
        stmt = (
            update(ServiceConfig)
            .where(
                ServiceConfig.service_code == service_code,
                ServiceConfig.is_default.is_(True),
            )
            .values(is_default=False)
        )
        if exclude_id is not None:
            stmt = stmt.where(ServiceConfig.id != exclude_id)
        result = await self.session.execute(stmt)
        if flush:
            await self.session.flush()
        return int(result.rowcount or 0)
