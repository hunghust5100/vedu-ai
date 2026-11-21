"""Repository cho bảng providers."""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.provider import Provider
from app.repositories.base import BaseRepository


class ProviderRepository(BaseRepository[Provider]):
    """Truy vấn và quản lý nhà cung cấp AI."""

    def __init__(self, session: AsyncSession) -> None:
        super().__init__(session, Provider)

    async def get_by_code(self, code: str) -> Provider | None:
        """Tìm provider theo mã duy nhất (vd: 'gemini', 'llamacloud')."""
        return await self.get_one(Provider.code == code)

    async def list_active(self) -> list[Provider]:
        """Lấy danh sách các provider đang bật, sắp xếp theo mã."""
        return await self.list(
            Provider.is_active.is_(True),
            order_by=[Provider.code.asc()],
        )
