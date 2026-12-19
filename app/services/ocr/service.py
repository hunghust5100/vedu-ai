"""OCRService: dịch vụ AI chuẩn hóa OCR đề thi (Zero Local Disk, ảnh cắt upload thẳng lên S3)."""

from __future__ import annotations

from typing import Any
import uuid

from app.core.storage import get_storage_client
from app.services import BaseAIService, ServiceExecutionResult, register_service
from app.services.ocr.media import resolve_input_pdf_bytes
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
    display_name = "Trích xuất đề thi (OCR)"
    description = "Chuyển đổi tệp PDF đề thi thành dữ liệu câu hỏi có cấu trúc và hình ảnh minh họa"
    supports_sync = True
    supports_async = True
    input_modes = ("file_url", "file_base64")

    async def execute(
        self,
        job_input: dict[str, Any],
        config: dict[str, Any],
    ) -> ServiceExecutionResult:
        pipeline_type = str(config.get("pipeline_type") or "llm").strip()
        pipeline = resolve_ocr_pipeline(pipeline_type)

        job_id = str(config.get("job_id") or uuid.uuid4())
        filename, pdf_bytes = await resolve_input_pdf_bytes(job_input)
        exam_id = str(job_input.get("exam_id") or filename or job_id)

        ctx = OCRJobContext(
            job_id=job_id,
            exam_id=exam_id,
            filename=filename,
            pdf_bytes=pdf_bytes,
            storage=get_storage_client(),
            runtime_config=config,
            params=dict(config.get("config") or {}),
            model=str(config.get("model") or ""),
            thinking=config.get("thinking"),
        )
        return await pipeline.run(ctx)
