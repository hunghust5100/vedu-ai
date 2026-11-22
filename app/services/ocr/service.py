"""OCRService: dịch vụ AI chuẩn hóa OCR đề thi (đăng ký vào SERVICE_REGISTRY với service_code='ocr')."""

from __future__ import annotations

from typing import Any
import uuid

from app.core.config import settings
from app.services import BaseAIService, ServiceExecutionResult, register_service
from app.services.ocr.media import resolve_input_pdf
from app.services.ocr.pipelines import (
    BaseOCRPipeline,
    LLMPipeline,
    LlamaExtractPipeline,
    LlamaParsePipeline,
    OCRJobContext,
)

PIPELINE_MAP: dict[str, type[BaseOCRPipeline]] = {
    "llm": LLMPipeline,
    "llama_extract": LlamaExtractPipeline,
    "llama_parse": LlamaParsePipeline,
    "parse_llm": LlamaParsePipeline,
}


def resolve_ocr_pipeline(pipeline_type: str) -> BaseOCRPipeline:
    key = pipeline_type.strip().lower()
    pipeline_cls = PIPELINE_MAP.get(key)
    if pipeline_cls is None:
        supported = ", ".join(sorted(PIPELINE_MAP))
        raise ValueError(f"Không hỗ trợ OCR pipeline_type='{pipeline_type}'. Hỗ trợ: {supported}")
    return pipeline_cls()


@register_service
class OCRService(BaseAIService):
    """Dịch vụ OCR đề thi hỗ trợ 3 pipeline: `llm`, `llama_extract`, `llama_parse`."""

    service_code = "ocr"

    async def execute(
        self,
        job_input: dict[str, Any],
        config: dict[str, Any],
    ) -> ServiceExecutionResult:
        pipeline_type = str(config.get("pipeline_type") or "llm").strip()
        pipeline = resolve_ocr_pipeline(pipeline_type)

        job_id = str(config.get("job_id") or uuid.uuid4())
        exam_id = str(job_input.get("exam_id") or job_input.get("filename") or job_id)
        job_dir = settings.storage_dir / "jobs" / job_id
        pdf_path = await resolve_input_pdf(job_input, job_dir)

        ctx = OCRJobContext(
            job_id=job_id,
            exam_id=exam_id,
            pdf_path=pdf_path,
            job_dir=job_dir,
            images_dir=job_dir / "images",
            images_prefix=f"jobs/{job_id}/images",
            raw_dir=job_dir / "raw",
            pages_dir=job_dir / "pages",
            runtime_config=config,
            params=dict(config.get("config") or {}),
            model=str(config.get("model") or ""),
            thinking=config.get("thinking"),
        )
        return await pipeline.run(ctx)
