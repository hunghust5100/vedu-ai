"""Pipeline OCR `llama_parse` (alias `parse_llm`): LlamaParse v2 → Markdown + mốc hình → LLM → S3."""

from __future__ import annotations

from collections.abc import Callable
from decimal import Decimal
import re
from typing import Any

from app.models.enums import JobLogStatus
from app.providers.base import BaseLLMProvider, LLMResponse, quantize_usd
from app.providers.llamacloud import LlamaParseClient
from app.services import ServiceExecutionResult, StepLogData
from app.services.ocr.json_utils import iter_image_blocks
from app.services.ocr.media import crop_image, render_pdf_pages
from app.services.ocr.merge import merge_exams, renumber
from app.services.ocr.pipelines.base import OCRJobContext
from app.services.ocr.pipelines.llm import ContentError, LLMPipeline, chunk_prompt, split_pages
from app.services.ocr.validation import all_blocks, extract_questions, plain_text, validate_exam_schema


def page_texts(
    result: dict[str, Any],
    *,
    figure_types: tuple[str, ...] = ("image",),
    min_side: float = 0.06,
    margin: float = 0.07,
    skip_types: tuple[str, ...] = ("header", "footer"),
    figure_labels: tuple[str, ...] = ("image",),
) -> tuple[list[str], dict[str, tuple[int, list[float]]]]:
    """Chuyển items của LlamaParse thành văn bản từng trang có mốc `[HÌNH hP_K]` + map bbox."""
    texts: list[str] = []
    figures: dict[str, tuple[int, list[float]]] = {}
    for pg in (result.get("items") or {}).get("pages") or []:
        n = int(pg["page_number"])
        w = float(pg.get("page_width") or 1)
        h = float(pg.get("page_height") or 1)
        parts: list[str] = []
        k = 0
        for item in pg.get("items") or []:
            if item.get("type") in skip_types:
                continue
            box = (item.get("bbox") or [None])[0]
            if box and (item.get("type") in figure_types or box.get("label") in figure_labels):
                b = [
                    float(box["x"]) / w,
                    float(box["y"]) / h,
                    (float(box["x"]) + float(box["w"])) / w,
                    (float(box["y"]) + float(box["h"])) / h,
                ]
                small = (b[2] - b[0] < min_side) and (b[3] - b[1] < min_side)
                in_margin = (b[3] <= margin) or (b[1] >= 1.0 - margin)
                if small or in_margin or b[2] <= b[0] or b[3] <= b[1]:
                    continue
                k += 1
                fid = f"h{n}_{k}"
                figures[fid] = (n, [round(max(0.0, min(1.0, v)), 4) for v in b])
                parts.append(f"[HÌNH {fid}]")
                continue
            md = (item.get("md") or item.get("value") or "").strip()
            if md:
                parts.append(md)
        texts.append(f"===== Trang {n} =====\n\n" + "\n\n".join(parts))
    return texts, figures


async def place_figures(
    exam: dict[str, Any],
    figures: dict[str, tuple[int, list[float]]],
    pages: list[bytes],
    ctx: OCRJobContext,
) -> tuple[int, list[str], list[dict[str, Any]]]:
    """Cắt ảnh trong RAM theo mốc `figure=hP_K` từ bbox của LlamaParse và upload thẳng lên S3."""
    cropped = 0
    unknown: list[str] = []
    uploaded_images: list[dict[str, Any]] = []
    for img in iter_image_blocks(exam):
        fid = img.pop("figure", None)
        img.pop("page", None)
        img.pop("box_2d", None)
        img.setdefault("src", "")
        if fid not in figures:
            if fid:
                unknown.append(str(fid))
            continue
        page, bbox = figures[fid]
        if page < 1 or page > len(pages):
            unknown.append(str(fid))
            continue
        name = f"p{page:02d}_{fid}.png"
        png_bytes = await crop_image(pages[page - 1], bbox)
        object_key = ctx.storage.build_job_image_key(ctx.job_id, name)
        uploaded = await ctx.storage.put_bytes(
            object_key,
            png_bytes,
            content_type="image/png",
            metadata={"job-id": ctx.job_id, "source-page": str(page), "figure-id": str(fid)},
        )
        img["src"] = uploaded.object_key
        img["source"] = {"pages": [page], "bbox": bbox}
        uploaded_images.append(uploaded.to_dict())
        cropped += 1
    return cropped, unknown, uploaded_images


class LlamaParsePipeline(LLMPipeline):
    name = "llama_parse"

    def __init__(
        self,
        *,
        llm_factory: Callable[[OCRJobContext], BaseLLMProvider] | None = None,
        parse_client_factory: Callable[[OCRJobContext], LlamaParseClient] | None = None,
    ) -> None:
        super().__init__(llm_factory=llm_factory)
        self._parse_client_factory = parse_client_factory

    def _build_parse_client(self, ctx: OCRJobContext) -> LlamaParseClient:
        if self._parse_client_factory is not None:
            return self._parse_client_factory(ctx)
        parse_provider = ctx.runtime_config.get("parse_provider")
        if not isinstance(parse_provider, dict) or not parse_provider.get("api_key"):
            raise RuntimeError(
                "Thiếu thông tin provider LlamaCloud (`config.parse_provider_id`) cho pipeline llama_parse"
            )
        return LlamaParseClient(
            api_key=str(parse_provider["api_key"]),
            base_url=parse_provider.get("base_url"),
            pricing=ctx.params.get("pricing"),
        )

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
        body = "\n\n".join(str(items[i]) for i in idx)
        prompt = chunk_prompt(len(items), idx, chunk_index, num_chunks) + "\n\n" + body
        schema = self._schema_for_model(ctx) if self._is_structured(ctx) else None
        return await llm.generate(
            system=system,
            prompt=prompt,
            images=None,
            thinking=ctx.thinking,
            temperature=ctx.params.get("temperature"),
            max_output_tokens=int(ctx.params.get("max_output_tokens", 65536)),
            json_output=bool(ctx.params.get("json_output", True)),
            response_json_schema=schema,
            timeout_s=float(ctx.params.get("timeout_s", 900.0)),
            retries=int(ctx.params.get("retries", 3)),
            retry_wait_s=float(ctx.params.get("retry_wait_s", 20.0)),
        )

    def _validate_chunk(
        self,
        ctx: OCRJobContext,
        exam: dict[str, Any],
        items: list[Any],
        idx: range,
    ) -> None:
        src = "\n".join(str(items[i]) for i in idx)
        expected = len(set(re.findall(r"Câu\s*(\d+)", src)))
        got = len(extract_questions(exam))
        early_stop_ratio = float(ctx.params.get("early_stop_ratio", 0.9))
        if expected and got < early_stop_ratio * expected:
            raise ContentError(f"Model dừng sớm: {got} câu, văn bản có {expected} số câu khác nhau")

        src_chars = len(re.sub(r"\s+|\[HÌNH [^\]]+\]|=+ Trang \d+ =+", "", src))
        out_chars = len(re.sub(r"\s+", "", plain_text(all_blocks(exam))))
        min_text_ratio = float(ctx.params.get("min_text_ratio", 0.6))
        if src_chars and out_chars < min_text_ratio * src_chars:
            raise ContentError(
                f"Nội dung bị bỏ trống: {out_chars} ký tự, văn bản Parse có {src_chars}"
            )

    async def run(self, ctx: OCRJobContext) -> ServiceExecutionResult:
        p = ctx.params
        parse_cfg = dict(p.get("parse") or {})
        parse_tier = str(p.get("parse_tier") or parse_cfg.get("tier") or "agentic")
        parse_version = str(parse_cfg.get("version") or "latest")
        parse_options = parse_cfg.get("options") if isinstance(parse_cfg.get("options"), dict) else None

        parse_client = self._build_parse_client(ctx)
        parsed = await parse_client.parse(
            ctx.pdf_bytes,
            filename=ctx.filename,
            tier=parse_tier,
            version=parse_version,
            options=parse_options,
            timeout_s=float(parse_cfg.get("timeout_s", p.get("parse_timeout_s", 1800.0))),
            retries=int(parse_cfg.get("retries", 5)),
            use_cache=bool(p.get("cache", False)),
        )

        texts, figures = page_texts(
            parsed.result,
            figure_types=tuple(p.get("figure_types", ("image",))),
            min_side=float(p.get("figure_min_side", 0.06)),
            margin=float(p.get("figure_margin", 0.07)),
            skip_types=tuple(p.get("skip_types", ("header", "footer"))),
            figure_labels=tuple(p.get("figure_labels", ("image",))),
        )
        if not texts:
            raise ValueError("LlamaParse không trả về trang nội dung nào")

        step_logs: list[StepLogData] = [
            StepLogData(
                step="llama_parse",
                status=JobLogStatus.OK.value,
                attempt=1,
                duration_ms=parsed.duration_ms,
                credits=parsed.credits,
                cost_usd=parsed.cost_usd,
                detail={
                    "tier": parse_tier,
                    "cached": parsed.cached,
                    "parse_job_id": (parsed.result.get("job") or {}).get("id"),
                    "pages": len(texts),
                    "figures_detected": len(figures),
                },
            )
        ]

        system = self._system_prompt(ctx, "ocr/markdown-to-exam.v2.md")
        llm = self._build_llm(ctx)
        chunks = split_pages(len(texts), int(p.get("max_pages_per_call", 15)))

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
        results: list[dict[str, Any]] = []
        for chunk_idx, page_range in enumerate(chunks, 1):
            chunk_exam = await self._call_chunk(
                ctx,
                llm,
                system,
                texts,
                page_range,
                chunk_idx,
                len(chunks),
                totals,
                step_logs,
            )
            results.append(chunk_exam)

        exam = merge_exams(results) if len(results) > 1 else renumber(results[0])

        uploaded_images: list[dict[str, Any]] = []
        cropped = 0
        unknown_figures: list[str] = []
        if figures:
            dpi = int(p.get("dpi", 150))
            pages = await render_pdf_pages(ctx.pdf_bytes, dpi=dpi)
            cropped, unknown_figures, uploaded_images = await place_figures(exam, figures, pages, ctx)

        schema_errors = validate_exam_schema(exam)
        llm_cost = quantize_usd(totals["cost_usd"])
        total_cost = quantize_usd(llm_cost + parsed.cost_usd)

        usage_meta = {
            "pages": len(texts),
            "chunks": len(chunks),
            "calls": totals["calls"],
            "thinking_tokens": totals["thinking_tokens"],
            "json_repaired": totals["json_repaired"],
            "failed_calls": totals["failed_calls"],
            "parse_tier": parse_tier,
            "parse_cached": parsed.cached,
            "parse_cost_usd": str(parsed.cost_usd),
            "llm_cost_usd": str(llm_cost),
            "figures_detected": len(figures),
            "figures_cropped": cropped,
            "figures_unknown": unknown_figures,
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
            credits=parsed.credits,
            cost_usd=total_cost,
            usage_meta=usage_meta,
            step_logs=step_logs,
        )
