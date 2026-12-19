"""Controller mỏng thực thi dịch vụ AI (/run, /jobs) và tra cứu lịch sử Jobs."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status

from app.api.deps import get_job_service, require_admin_api_key, require_client_or_admin_api_key
from app.core.storage import get_storage_client
from app.schemas.common import PaginatedResponse
from app.schemas.job import (
    JobDetailResponse,
    JobLogResponse,
    JobResponse,
    ServiceRunRequest,
)
from app.services.interfaces import IJobService

router = APIRouter()


@router.post(
    "/services/{service_code}/run",
    response_model=JobDetailResponse,
    status_code=status.HTTP_200_OK,
    tags=["services"],
)
async def run_service_sync(
    service_code: str,
    payload: ServiceRunRequest,
    caller_role: str = Depends(require_client_or_admin_api_key),
    service: IJobService = Depends(get_job_service),
) -> JobDetailResponse:
    return await service.run_sync(
        service_code,
        payload,
        client_only=(caller_role == "client"),
    )


@router.post(
    "/services/{service_code}/jobs",
    response_model=JobResponse,
    status_code=status.HTTP_202_ACCEPTED,
    tags=["services"],
)
async def enqueue_service_job(
    service_code: str,
    payload: ServiceRunRequest,
    caller_role: str = Depends(require_client_or_admin_api_key),
    service: IJobService = Depends(get_job_service),
) -> JobResponse:
    return await service.enqueue_job(
        service_code,
        payload,
        client_only=(caller_role == "client"),
    )


@router.get(
    "/jobs",
    response_model=PaginatedResponse[JobResponse],
    tags=["jobs"],
)
async def list_jobs(
    service_code: str | None = None,
    status_filter: str | None = Query(default=None, alias="status"),
    external_id: str | None = None,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    service: IJobService = Depends(get_job_service),
) -> PaginatedResponse[JobResponse]:
    return await service.list_jobs(
        service_code=service_code,
        status=status_filter,
        external_id=external_id,
        limit=limit,
        offset=offset,
    )


@router.get(
    "/jobs/{job_id}",
    response_model=JobDetailResponse,
    tags=["jobs"],
)
async def get_job_detail(
    job_id: uuid.UUID,
    service: IJobService = Depends(get_job_service),
) -> JobDetailResponse:
    return await service.get_job_detail(job_id)


@router.get(
    "/jobs/{job_id}/logs",
    response_model=list[JobLogResponse],
    tags=["jobs"],
)
async def list_job_logs(
    job_id: uuid.UUID,
    limit: int | None = Query(default=None, ge=1, le=500),
    service: IJobService = Depends(get_job_service),
) -> list[JobLogResponse]:
    return await service.list_job_logs(job_id, limit=limit)


@router.get(
    "/jobs/{job_id}/images/{filename}",
    tags=["jobs"],
)
async def download_job_image(
    job_id: uuid.UUID,
    filename: str,
) -> Response:
    storage = get_storage_client()
    if not storage.is_configured():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="S3 storage chưa được cấu hình",
        )
    try:
        object_key = storage.build_job_image_key(job_id, filename)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    fetched = await storage.get_bytes(object_key)
    if fetched is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job image not found")

    data, content_type = fetched
    return Response(
        content=data,
        media_type=content_type,
        headers={"Cache-Control": "private, max-age=3600"},
    )


@router.delete(
    "/jobs/{job_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    tags=["jobs"],
    dependencies=[Depends(require_admin_api_key)],
)
async def delete_job(
    job_id: uuid.UUID,
    delete_storage_objects: bool = Query(default=False),
    service: IJobService = Depends(get_job_service),
) -> Response:
    await service.delete_job(job_id, delete_storage_objects=delete_storage_objects)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
