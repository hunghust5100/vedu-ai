"""Interface tầng Service cho thực thi dịch vụ AI (/run, /jobs) và tra cứu Jobs."""

from __future__ import annotations

from abc import ABC, abstractmethod
from uuid import UUID

from app.schemas.common import PaginatedResponse
from app.schemas.job import (
    JobDetailResponse,
    JobLogResponse,
    JobResponse,
    ServiceRunRequest,
)


class IJobService(ABC):
    """Hợp đồng nghiệp vụ thực thi dịch vụ AI và quản lý lịch sử jobs."""

    @abstractmethod
    async def run_sync(
        self,
        service_code: str,
        payload: ServiceRunRequest,
        *,
        client_only: bool = False,
    ) -> JobDetailResponse:
        """Chạy ngay dịch vụ AI đồng bộ và trả kết quả trực tiếp."""

    @abstractmethod
    async def enqueue_job(
        self,
        service_code: str,
        payload: ServiceRunRequest,
        *,
        client_only: bool = False,
    ) -> JobResponse:
        """Tạo job bất đồng bộ (queued) để đưa vào hàng đợi xử lý."""

    @abstractmethod
    async def list_jobs(
        self,
        *,
        service_code: str | None = None,
        status: str | None = None,
        external_id: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> PaginatedResponse[JobResponse]:
        """Liệt kê lịch sử jobs có lọc và phân trang."""

    @abstractmethod
    async def get_job_detail(self, job_id: UUID) -> JobDetailResponse:
        """Xem chi tiết một job kèm logs."""

    @abstractmethod
    async def list_job_logs(
        self,
        job_id: UUID,
        *,
        limit: int | None = None,
    ) -> list[JobLogResponse]:
        """Lấy danh sách logs của một job."""

    @abstractmethod
    async def delete_job(
        self,
        job_id: UUID,
        *,
        delete_storage_objects: bool = False,
    ) -> None:
        """Xóa một job, logs liên quan và (tùy chọn) xóa ảnh cắt trên S3."""
