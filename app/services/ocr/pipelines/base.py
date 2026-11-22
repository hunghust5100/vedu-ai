"""Lớp cơ sở và ngữ cảnh thực thi cho các pipeline OCR."""

from __future__ import annotations

from abc import ABC, abstractmethod
import asyncio
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.services import ServiceExecutionResult


@dataclass(slots=True)
class OCRJobContext:
    job_id: str
    exam_id: str
    pdf_path: Path
    job_dir: Path
    images_dir: Path
    images_prefix: str
    raw_dir: Path
    pages_dir: Path
    runtime_config: dict[str, Any]
    params: dict[str, Any]
    model: str
    thinking: str | None


async def write_raw_text(raw_dir: Path, filename: str, content: str) -> Path:
    def _write() -> Path:
        raw_dir.mkdir(parents=True, exist_ok=True)
        dest = raw_dir / filename
        dest.write_text(content, encoding="utf-8")
        return dest

    return await asyncio.to_thread(_write)


class BaseOCRPipeline(ABC):
    name: str = ""

    @abstractmethod
    async def run(self, ctx: OCRJobContext) -> ServiceExecutionResult:
        """Thực thi pipeline OCR và trả về ServiceExecutionResult."""
