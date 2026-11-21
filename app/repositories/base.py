"""Base Repository dùng chung cho các thao tác SQLAlchemy async."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from typing import Any, Generic, TypeVar

from sqlalchemy import ColumnElement, delete as sa_delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import Base

ModelT = TypeVar("ModelT", bound=Base)


class BaseRepository(Generic[ModelT]):
    """Cung cấp các thao tác CRUD & truy vấn cơ bản trên AsyncSession.

    Lưu ý: Repository chỉ gọi ``flush()``/``refresh()``, không tự ``commit()``
    để tầng Service kiểm soát ranh giới transaction.
    """

    def __init__(self, session: AsyncSession, model: type[ModelT]) -> None:
        self.session = session
        self.model = model

    async def get_by_id(self, entity_id: Any) -> ModelT | None:
        """Tìm bản ghi theo khóa chính."""
        return await self.session.get(self.model, entity_id)

    async def get_one(self, *conditions: ColumnElement[bool]) -> ModelT | None:
        """Lấy một bản ghi đầu tiên khớp điều kiện."""
        stmt = select(self.model).where(*conditions).limit(1)
        return await self.session.scalar(stmt)

    async def list(
        self,
        *conditions: ColumnElement[bool],
        order_by: Sequence[ColumnElement[Any]] | None = None,
        limit: int | None = None,
        offset: int = 0,
    ) -> list[ModelT]:
        """Truy vấn danh sách bản ghi có lọc, sắp xếp và phân trang."""
        stmt = select(self.model)
        if conditions:
            stmt = stmt.where(*conditions)
        if order_by:
            stmt = stmt.order_by(*order_by)
        if offset > 0:
            stmt = stmt.offset(offset)
        if limit is not None:
            stmt = stmt.limit(limit)
        result = await self.session.scalars(stmt)
        return list(result.all())

    async def get_map_by_ids(self, entity_ids: Iterable[Any]) -> dict[Any, ModelT]:
        """Lấy map {id: entity} bằng một query IN để tránh N+1 khi ghép bảng không FK."""
        unique_ids = list({eid for eid in entity_ids if eid is not None})
        if not unique_ids:
            return {}
        id_col = getattr(self.model, "id")
        stmt = select(self.model).where(id_col.in_(unique_ids))
        rows = (await self.session.scalars(stmt)).all()
        return {getattr(row, "id"): row for row in rows}

    async def count(self, *conditions: ColumnElement[bool]) -> int:
        """Đếm số lượng bản ghi khớp điều kiện."""
        stmt = select(func.count()).select_from(self.model)
        if conditions:
            stmt = stmt.where(*conditions)
        total = await self.session.scalar(stmt)
        return int(total or 0)

    async def exists(self, *conditions: ColumnElement[bool]) -> bool:
        """Kiểm tra có tồn tại ít nhất một bản ghi khớp điều kiện hay không."""
        stmt = select(1).select_from(self.model).where(*conditions).limit(1)
        return (await self.session.scalar(stmt)) is not None

    async def create(
        self,
        obj: ModelT,
        *,
        flush: bool = True,
        refresh: bool = True,
    ) -> ModelT:
        """Thêm một bản ghi mới vào session."""
        self.session.add(obj)
        if flush:
            await self.session.flush()
            if refresh:
                await self.session.refresh(obj)
        return obj

    async def create_many(
        self,
        objs: Sequence[ModelT],
        *,
        flush: bool = True,
    ) -> list[ModelT]:
        """Thêm nhiều bản ghi mới vào session."""
        items = list(objs)
        if not items:
            return []
        self.session.add_all(items)
        if flush:
            await self.session.flush()
        return items

    async def update_fields(
        self,
        obj: ModelT,
        *,
        flush: bool = True,
        refresh: bool = True,
        **fields: Any,
    ) -> ModelT:
        """Cập nhật các trường trên instance ORM hiện có."""
        for key, value in fields.items():
            if not hasattr(obj, key):
                raise AttributeError(f"{self.model.__name__} không có thuộc tính '{key}'")
            setattr(obj, key, value)
        if flush:
            await self.session.flush()
            if refresh:
                await self.session.refresh(obj)
        return obj

    async def delete(self, obj: ModelT, *, flush: bool = True) -> None:
        """Xóa một bản ghi đã load."""
        await self.session.delete(obj)
        if flush:
            await self.session.flush()

    async def delete_by_id(self, entity_id: Any, *, flush: bool = True) -> bool:
        """Xóa bản ghi theo khóa chính, trả về True nếu có bản ghi bị xóa."""
        id_col = getattr(self.model, "id")
        stmt = sa_delete(self.model).where(id_col == entity_id)
        result = await self.session.execute(stmt)
        if flush:
            await self.session.flush()
        return (result.rowcount or 0) > 0

    async def delete_where(
        self,
        *conditions: ColumnElement[bool],
        flush: bool = True,
    ) -> int:
        """Xóa hàng loạt theo điều kiện và trả về số dòng đã xóa."""
        stmt = sa_delete(self.model).where(*conditions)
        result = await self.session.execute(stmt)
        if flush:
            await self.session.flush()
        return int(result.rowcount or 0)
