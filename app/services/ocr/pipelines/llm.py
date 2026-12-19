"""Pipeline OCR `llm`: PDF bytes trong RAM → Vision LLM → JSON đề thi + upload ảnh cắt lên S3."""

from __future__ import annotations

from collections.abc import Callable
from decimal import Decimal
import json
import math
from typing import Any

from app.models.enums import JobLogStatus
from app.providers.base import BaseLLMProvider, LLMResponse, create_llm_provider, quantize_usd
from app.services import ServiceExecutionResult, StepLogData
from app.services.ocr.assets import load_schema_text, render_prompt
from app.services.ocr.json_utils import iter_image_blocks, parse_json
from app.services.ocr.media import crop_image, render_pdf_pages
from app.services.ocr.merge import merge_exams, renumber
from app.services.ocr.output_schema import (
    block_enums,
    content_fields,
    drop_extra_nulls,
    nullable_fields,
    output_schema,
)
from app.services.ocr.pipelines.base import BaseOCRPipeline, OCRJobContext
from app.services.ocr.rich_text import content_to_blocks
from app.services.ocr.validation import validate_exam_schema


class ContentError(ValueError):
    """Model trả về nhưng không dùng được (từ chối, rỗng, JSON hỏng hoặc dừng sớm)."""


def split_pages(num_pages: int, max_per_call: int) -> list[range]:
    """Chia đều trang thành các chunk sao cho mỗi chunk tối đa `max_per_call` trang."""
    if num_pages <= 0:
        return []
    limit = max(1, int(max_per_call))
    if num_pages <= limit:
        return [range(0, num_pages)]
    n_chunks = math.ceil(num_pages / limit)
    base_size, remainder = divmod(num_pages, n_chunks)
    chunks: list[range] = []
    start = 0
    for idx in range(n_chunks):
        size = base_size + (1 if idx < remainder else 0)
        end = start + size
        chunks.append(range(start, end))
        start = end
    return chunks


def chunk_prompt(num_pages: int, idx: range, part: int, parts: int) -> str:
    if parts == 1:
        return f"Đề thi gồm {num_pages} trang. Chép thành JSON theo hướng dẫn."
    first, last = idx.start + 1, idx.stop
    if part == 1:
        return (
            f"Đề thi gồm {num_pages} trang, được gửi làm {parts} lần. Đây là lần {part}/{parts}: "
            f"trang {first}–{last}. Chỉ chép các trang này. Câu hỏi bị cắt ở cuối trang {last} "
            "thì chép phần nhìn thấy, giữ đúng số câu."
        )
    if part < parts:
        return (
            f"Đề thi gồm {num_pages} trang, được gửi làm {parts} lần. Đây là lần {part}/{parts}: "
            f"trang {first}–{last} (nối tiếp trang {first - 1}). Chỉ chép các trang này. "
            "`meta` chỉ cần ghi những gì có trên các trang này (có thể để title rỗng). "
            f"Nếu trang {first} bắt đầu giữa một phần / một câu đang dở thì vẫn ghi `section.label` "
            f"và `number` của phần / câu đó như trên đề. Câu hỏi bị cắt ở cuối trang {last} "
            "thì chép phần nhìn thấy, giữ đúng số câu."
        )
    return (
        f"Đề thi gồm {num_pages} trang, được gửi làm {parts} lần. Đây là lần {part}/{parts}: "
        f"trang {first}–{last} (nối tiếp trang {first - 1}). Chỉ chép các trang này. "
        "`meta` chỉ cần ghi những gì có trên các trang này (có thể để title rỗng). "
        f"Nếu trang {first} bắt đầu giữa một phần / một câu đang dở thì vẫn ghi `section.label` "
        "và `number` của phần / câu đó như trên đề."
    )


async def place_images(
    exam: dict[str, Any],
    pages: list[bytes],
    ctx: OCRJobContext,
) -> tuple[int, list[dict[str, Any]]]:
    """box_2d [ymin,xmin,ymax,xmax] 0–1000 + page → cắt ảnh trong RAM, upload S3, ghi src + source.bbox."""
    cropped = 0
    uploaded_images: list[dict[str, Any]] = []
    for idx, img in enumerate(iter_image_blocks(exam), 1):
        page_raw = img.pop("page", None)
        box = img.pop("box_2d", None)
        try:
            page = int(page_raw)
            if not isinstance(box, list) or len(box) != 4 or page < 1 or page > len(pages):
                raise ValueError("bbox/page không hợp lệ")
            y0, x0, y1, x1 = (float(v) / 1000.0 for v in box)
            bbox = [round(x0, 4), round(y0, 4), round(x1, 4), round(y1, 4)]
            name = f"p{page:02d}_f{idx}.png"
            png_bytes = await crop_image(pages[page - 1], bbox)
        except (TypeError, ValueError, IndexError):
            img.setdefault("src", "")
            continue
        object_key = ctx.storage.build_job_image_key(ctx.job_id, name)
        uploaded = await ctx.storage.put_bytes(
            object_key,
            png_bytes,
            content_type="image/png",
            metadata={"job-id": ctx.job_id, "source-page": str(page)},
        )
        img["src"] = uploaded.object_key
        img["source"] = {"pages": [page], "bbox": bbox}
        uploaded_images.append(uploaded.to_dict())
        cropped += 1
    return cropped, uploaded_images


class LLMPipeline(BaseOCRPipeline):
    name = "llm"

    def __init__(
        self,
        *,
        llm_factory: Callable[[OCRJobContext], BaseLLMProvider] | None = None,
    ) -> None:
        self._llm_factory = llm_factory

    def _is_structured(self, ctx: OCRJobContext) -> bool:
        return bool(ctx.params.get("structured_output", True))

    def _schema_for_model(self, ctx: OCRJobContext) -> dict[str, Any]:
        drop = tuple(ctx.params.get("schema_drop_fields", ("points", "tags", "source", "flags")))
        require_all = bool(ctx.params.get("schema_require_all", True))
        return output_schema(drop, require_all=require_all)

    def _system_prompt(self, ctx: OCRJobContext, default_prompt: str) -> str:
        if self._is_structured(ctx):
            schema_text = json.dumps(self._schema_for_model(ctx), ensure_ascii=False, indent=1)
        else:
            schema_text = load_schema_text()
        prompt_path = str(ctx.params.get("prompt") or default_prompt)
        return render_prompt(prompt_path, schema_text=schema_text)

    def _build_llm(self, ctx: OCRJobContext) -> BaseLLMProvider:
        if self._llm_factory is not None:
            return self._llm_factory(ctx)
        provider_payload = ctx.runtime_config.get("provider")
        if not isinstance(provider_payload, dict):
            raise RuntimeError("Thiếu thông tin provider đã giải mã trong runtime_config")
        return create_llm_provider(
            provider_payload,
            model=ctx.model,
            pricing=ctx.params.get("pricing"),
        )

    def _post_parse(self, ctx: OCRJobContext, exam: dict[str, Any]) -> dict[str, Any]:
        if not self._is_structured(ctx):
            return exam
        cleaned = drop_extra_nulls(exam, nullable_fields())
        return content_to_blocks(cleaned, content_fields(), block_enums())

    async def _request_chunk(
        self,
        ctx: OCRJobContext,
        llm: BaseLLMProvider,
        system: str,
        items: list[Any],
        idx: range,
        chunk_index: int,
        num_chunks: int,
    ) -> LLMResponse:
        page_slice = [items[i] for i in idx]
        labels = [str(i + 1) for i in idx]
        schema = self._schema_for_model(ctx) if self._is_structured(ctx) else None
        return await llm.generate(
            system=system,
            prompt=chunk_prompt(len(items), idx, chunk_index, num_chunks),
            images=page_slice,
            image_mime_type="image/png",
            labels=labels,
            thinking=ctx.thinking,
            temperature=ctx.params.get("temperature"),
            max_output_tokens=int(ctx.params.get("max_output_tokens", 65536)),
            json_output=bool(ctx.params.get("json_output", True)),
            response_json_schema=schema,
            timeout_s=float(ctx.params.get("timeout_s", 900.0)),
            retries=int(ctx.params.get("retries", 3)),
            retry_wait_s=float(ctx.params.get("retry_wait_s", 20.0)),
        )

    def _validate_chunk(self, ctx: OCRJobContext, exam: dict[str, Any], items: list[Any], idx: range) -> None:
        """Hook cho pipeline con (vd: llama_parse kiểm tra early_stop_ratio / min_text_ratio)."""

    async def _call_chunk(
        self,
        ctx: OCRJobContext,
        llm: BaseLLMProvider,
        system: str,
        items: list[Any],
        idx: range,
        chunk_index: int,
        num_chunks: int,
        totals: dict[str, Any],
        step_logs: list[StepLogData],
    ) -> dict[str, Any]:
        attempts = int(ctx.params.get("content_retries", 2)) + 1
        last_errors: list[str] = []

        for attempt in range(1, attempts + 1):
            resp = await self._request_chunk(ctx, llm, system, items, idx, chunk_index, num_chunks)
            tag = f"c{chunk_index}_a{attempt}"

            totals["input_tokens"] += resp.usage.input_tokens
            totals["output_tokens"] += resp.usage.output_tokens
            totals["cached_tokens"] += resp.usage.cached_tokens
            totals["thinking_tokens"] += resp.usage.thinking_tokens
            totals["cost_usd"] += resp.usage.cost_usd
            totals["calls"] += 1

            try:
                if not resp.text.strip():
                    raise ContentError(f"Model không trả nội dung (finishReason={resp.finish_reason})")
                exam, repaired = parse_json(resp.text)
                if not isinstance(exam, dict):
                    raise ContentError("JSON trả về không phải object")
                exam = self._post_parse(ctx, exam)
                self._validate_chunk(ctx, exam, items, idx)
                totals["json_repaired"] = bool(totals["json_repaired"] or repaired)

                step_logs.append(
                    StepLogData(
                        step="llm_call",
                        status=JobLogStatus.OK.value,
                        attempt=attempt,
                        duration_ms=resp.usage.duration_ms,
                        tokens_in=resp.usage.input_tokens,
                        tokens_out=resp.usage.output_tokens,
                        cost_usd=resp.usage.cost_usd,
                        detail={
                            "chunk": chunk_index,
                            "chunks": num_chunks,
                            "pages": [idx.start + 1, idx.stop],
                            "finish_reason": resp.finish_reason,
                            "json_repaired": repaired,
                        },
                    )
                )
                return exam
            except (ContentError, json.JSONDecodeError) as exc:
                err_msg = f"{type(exc).__name__}: {str(exc)[:200]}"
                last_errors.append(f"{tag}: {err_msg}")
                totals["failed_calls"].append(f"{tag}: {err_msg}")
                step_logs.append(
                    StepLogData(
                        step="llm_call",
                        status=(
                            JobLogStatus.RETRYING.value
                            if attempt < attempts
                            else JobLogStatus.FAILED.value
                        ),
                        attempt=attempt,
                        duration_ms=resp.usage.duration_ms,
                        tokens_in=resp.usage.input_tokens,
                        tokens_out=resp.usage.output_tokens,
                        cost_usd=resp.usage.cost_usd,
                        detail={
                            "chunk": chunk_index,
                            "finish_reason": resp.finish_reason,
                            "error": err_msg,
                        },
                    )
                )

        raise ContentError(
            f"Đoạn trang {idx.start + 1}–{idx.stop} lỗi sau {attempts} lần gọi: {last_errors}"
        )

    async def run(self, ctx: OCRJobContext) -> ServiceExecutionResult:
        dpi = int(ctx.params.get("dpi", 150))
        pages = await render_pdf_pages(ctx.pdf_bytes, dpi=dpi)
        if not pages:
            raise ValueError("File PDF không có trang nào")

        system = self._system_prompt(ctx, "ocr/image-to-exam.v5.md")
        llm = self._build_llm(ctx)
        chunks = split_pages(len(pages), int(ctx.params.get("max_pages_per_call", 15)))

        totals: dict[str, Any] = {
            "input_tokens": 0,
            "output_tokens": 0,
            "cached_tokens": 0,
            "thinking_tokens": 0,
            "cost_usd": Decimal("0"),
            "calls": 0,
            "failed_calls": [],
            "json_repaired": False,
        }
        step_logs: list[StepLogData] = []
        results: list[dict[str, Any]] = []

        for chunk_idx, page_range in enumerate(chunks, 1):
            chunk_exam = await self._call_chunk(
                ctx,
                llm,
                system,
                pages,
                page_range,
                chunk_idx,
                len(chunks),
                totals,
                step_logs,
            )
            results.append(chunk_exam)

        exam = merge_exams(results) if len(results) > 1 else renumber(results[0])
        cropped, uploaded_images = await place_images(exam, pages, ctx)
        schema_errors = validate_exam_schema(exam)

        total_cost = quantize_usd(totals["cost_usd"])
        usage_meta = {
            "pages": len(pages),
            "chunks": len(chunks),
            "calls": totals["calls"],
            "thinking_tokens": totals["thinking_tokens"],
            "json_repaired": totals["json_repaired"],
            "failed_calls": totals["failed_calls"],
            "figures_cropped": cropped,
            "schema_errors_count": len(schema_errors),
        }

        return ServiceExecutionResult(
            output={
                "exam": exam,
                "artifacts": {
                    "storage": "s3",
                    "bucket": ctx.storage.bucket,
                    "images": uploaded_images,
                },
                "schema_errors": schema_errors,
            },
            model=ctx.model,
            input_tokens=totals["input_tokens"],
            output_tokens=totals["output_tokens"],
            cached_tokens=totals["cached_tokens"],
            credits=Decimal("0"),
            cost_usd=total_cost,
            usage_meta=usage_meta,
            step_logs=step_logs,
        )
