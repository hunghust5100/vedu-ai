"""Lớp cơ sở và ngữ cảnh thực thi in-memory + S3 cho các pipeline OCR."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any

from app.core.storage import S3StorageClient
from app.services import ServiceExecutionResult


@dataclass(slots=True)
class OCRJobContext:
    job_id: str
    exam_id: str
    filename: str
    pdf_bytes: bytes
    storage: S3StorageClient
    runtime_config: dict[str, Any]
    params: dict[str, Any]
    model: str
    thinking: str | None


class BaseOCRPipeline(ABC):
    name: str = ""

    @abstractmethod
    async def run(self, ctx: OCRJobContext) -> ServiceExecutionResult:
        """Thực thi pipeline OCR hoàn toàn trong RAM, upload ảnh cắt lên S3 và trả ServiceExecutionResult."""
