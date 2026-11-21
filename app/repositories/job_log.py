"""Repository cho bảng job_logs."""

from __future__ import annotations

import uuid
from decimal import Decimal
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.job_log import JobLog
from app.repositories.base import BaseRepository


class JobLogRepository(BaseRepository[JobLog]):
    """Ghi và truy vấn log từng bước xử lý của job."""

    def __init__(self, session: AsyncSession) -> None:
        super().__init__(session, JobLog)

    async def append_log(
        self,
        *,
        job_id: uuid.UUID,
        step: str,
        status: str,
        attempt: int = 1,
        duration_ms: int | None = None,
        tokens_in: int = 0,
        tokens_out: int = 0,
        credits: Decimal = Decimal("0"),
        cost_usd: Decimal = Decimal("0"),
        detail: dict[str, Any] | None = None,
    ) -> JobLog:
        """Ghi thêm một dòng log cho job."""
        entry = JobLog(
            job_id=job_id,
            step=step,
            status=status,
            attempt=attempt,
            duration_ms=duration_ms,
            tokens_in=tokens_in,
            tokens_out=tokens_out,
            credits=credits,
            cost_usd=cost_usd,
            detail=detail if detail is not None else {},
        )
        return await self.create(entry)

    async def list_by_job_id(
        self,
        job_id: uuid.UUID,
        *,
        limit: int | None = None,
    ) -> list[JobLog]:
        """Lấy toàn bộ log của một job theo thứ tự thời gian tăng dần."""
        return await self.list(
            JobLog.job_id == job_id,
            order_by=[JobLog.created_at.asc(), JobLog.id.asc()],
            limit=limit,
        )

    async def delete_by_job_id(self, job_id: uuid.UUID, *, flush: bool = True) -> int:
        """Xóa toàn bộ log của một job (thay thế FK ON DELETE CASCADE ở tầng code)."""
        return await self.delete_where(JobLog.job_id == job_id, flush=flush)
