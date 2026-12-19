"""Repository cho bảng jobs."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any

from sqlalchemy import ColumnElement, func, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.enums import JobStatus
from app.models.job import Job
from app.repositories.base import BaseRepository


class JobRepository(BaseRepository[Job]):
    """Truy vấn và cập nhật vòng đời job AI."""

    def __init__(self, session: AsyncSession) -> None:
        super().__init__(session, Job)

    @staticmethod
    def _build_filters(
        *,
        service_code: str | None = None,
        status: str | None = None,
        external_id: str | None = None,
    ) -> list[ColumnElement[bool]]:
        conditions: list[ColumnElement[bool]] = []
        if service_code is not None:
            conditions.append(Job.service_code == service_code)
        if status is not None:
            conditions.append(Job.status == status)
        if external_id is not None:
            conditions.append(Job.external_id == external_id)
        return conditions

    async def list_jobs(
        self,
        *,
        service_code: str | None = None,
        status: str | None = None,
        external_id: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[Job]:
        """Liệt kê jobs theo bộ lọc, sắp xếp mới nhất trước."""
        conditions = self._build_filters(
            service_code=service_code,
            status=status,
            external_id=external_id,
        )
        return await self.list(
            *conditions,
            order_by=[Job.created_at.desc()],
            limit=limit,
            offset=offset,
        )

    async def count_jobs(
        self,
        *,
        service_code: str | None = None,
        status: str | None = None,
        external_id: str | None = None,
    ) -> int:
        """Đếm số jobs khớp bộ lọc."""
        conditions = self._build_filters(
            service_code=service_code,
            status=status,
            external_id=external_id,
        )
        return await self.count(*conditions)

    async def get_by_external_id(
        self,
        external_id: str,
        *,
        service_code: str | None = None,
    ) -> list[Job]:
        """Tìm các job gắn với một external_id từ Backend."""
        return await self.list_jobs(
            service_code=service_code,
            external_id=external_id,
            limit=100,
        )

    async def mark_running(self, job_id: uuid.UUID) -> Job | None:
        """Chuyển trạng thái job sang running và ghi nhận thời điểm started_at."""
        job = await self.get_by_id(job_id)
        if job is None:
            return None
        return await self.update_fields(
            job,
            status=JobStatus.RUNNING.value,
            started_at=datetime.now(timezone.utc),
        )

    async def claim_queued_job(self, job_id: uuid.UUID) -> Job | None:
        """Nhận xử lý job nguyên tử (chỉ chuyển sang running nếu đang queued)."""
        stmt = (
            update(Job)
            .where(
                Job.id == job_id,
                Job.status == JobStatus.QUEUED.value,
            )
            .values(
                status=JobStatus.RUNNING.value,
                started_at=datetime.now(timezone.utc),
            )
            .returning(Job)
        )
        claimed = await self.session.scalar(stmt)
        if claimed is not None:
            await self.session.flush()
        return claimed

    async def update_webhook_status(
        self,
        job_id: uuid.UUID,
        webhook_status: str | None,
    ) -> bool:
        """Cập nhật trạng thái gửi webhook của job."""
        stmt = (
            update(Job)
            .where(Job.id == job_id)
            .values(webhook_status=webhook_status)
        )
        result = await self.session.execute(stmt)
        await self.session.flush()
        return (result.rowcount or 0) > 0

    async def list_stale_running_jobs(
        self,
        older_than: datetime,
        *,
        limit: int = 100,
    ) -> list[Job]:
        """Tìm các job đang ở trạng thái running quá lâu dựa trên started_at (fallback created_at)."""
        effective_start = func.coalesce(Job.started_at, Job.created_at)
        return await self.list(
            Job.status == JobStatus.RUNNING.value,
            effective_start < older_than,
            order_by=[effective_start.asc()],
            limit=limit,
        )

    async def mark_succeeded(
        self,
        job_id: uuid.UUID,
        *,
        output: dict[str, Any],
        model: str | None = None,
        input_tokens: int = 0,
        output_tokens: int = 0,
        cached_tokens: int = 0,
        credits: Decimal = Decimal("0"),
        cost_usd: Decimal = Decimal("0"),
        usage_meta: dict[str, Any] | None = None,
        duration_ms: int | None = None,
        webhook_status: str | None = None,
    ) -> Job | None:
        """Đánh dấu job hoàn thành và lưu kết quả + usage."""
        job = await self.get_by_id(job_id)
        if job is None:
            return None
        fields: dict[str, Any] = {
            "status": JobStatus.SUCCEEDED.value,
            "output": output,
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "cached_tokens": cached_tokens,
            "credits": credits,
            "cost_usd": cost_usd,
            "usage_meta": usage_meta if usage_meta is not None else {},
            "duration_ms": duration_ms,
            "error": None,
            "webhook_status": webhook_status,
            "finished_at": datetime.now(timezone.utc),
        }
        if model is not None:
            fields["model"] = model
        return await self.update_fields(job, **fields)

    async def mark_failed(
        self,
        job_id: uuid.UUID,
        *,
        error: str,
        duration_ms: int | None = None,
        webhook_status: str | None = None,
    ) -> Job | None:
        """Đánh dấu job thất bại và lưu thông tin lỗi."""
        job = await self.get_by_id(job_id)
        if job is None:
            return None
        return await self.update_fields(
            job,
            status=JobStatus.FAILED.value,
            error=error,
            duration_ms=duration_ms,
            webhook_status=webhook_status,
            finished_at=datetime.now(timezone.utc),
        )

    async def clear_service_config_ref(
        self,
        service_config_id: uuid.UUID,
        *,
        flush: bool = True,
    ) -> int:
        """Đặt service_config_id = NULL trên jobs khi xóa cấu hình (thay thế FK SET NULL)."""
        stmt = (
            update(Job)
            .where(Job.service_config_id == service_config_id)
            .values(service_config_id=None)
        )
        result = await self.session.execute(stmt)
        if flush:
            await self.session.flush()
        return int(result.rowcount or 0)
