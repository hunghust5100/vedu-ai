"""Pydantic schemas cho thực thi dịch vụ AI (/run, /jobs) và tra cứu lịch sử Job."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.models.job import Job
from app.models.job_log import JobLog


class JobOverrides(BaseModel):
    """Tham số ghi đè cho một lần gọi dịch vụ."""

    model: str | None = Field(default=None, min_length=1, max_length=128)
    thinking: str | None = Field(default=None, max_length=32)
    config: dict[str, Any] | None = None


class ServiceRunRequest(BaseModel):
    """Payload JSON dùng chung cho cả đầu chạy ngay (/run) và đầu tạo job (/jobs)."""

    external_id: str | None = Field(default=None, max_length=128)
    config_code: str | None = Field(default=None, max_length=64)
    input: dict[str, Any]
    overrides: JobOverrides | None = None


class JobLogResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    job_id: UUID
    step: str
    status: str
    attempt: int
    duration_ms: int | None
    tokens_in: int
    tokens_out: int
    credits: Decimal
    cost_usd: Decimal
    detail: dict[str, Any]
    created_at: datetime


class JobResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    external_id: str | None
    service_code: str
    service_config_id: UUID | None
    pipeline_type: str
    model: str | None
    status: str
    input: dict[str, Any]
    config_snapshot: dict[str, Any]
    output: dict[str, Any] | None
    input_tokens: int
    output_tokens: int
    cached_tokens: int
    credits: Decimal
    cost_usd: Decimal
    usage_meta: dict[str, Any]
    duration_ms: int | None
    error: str | None
    webhook_status: str | None
    created_at: datetime
    started_at: datetime | None = None
    finished_at: datetime | None


class JobDetailResponse(JobResponse):
    logs: list[JobLogResponse] = Field(default_factory=list)

    @classmethod
    def from_model(cls, job: Job, logs: Sequence[JobLog]) -> JobDetailResponse:
        base_data = JobResponse.model_validate(job).model_dump()
        return cls(
            **base_data,
            logs=[JobLogResponse.model_validate(log) for log in logs],
        )
