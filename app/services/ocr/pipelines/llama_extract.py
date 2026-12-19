"""Pipeline OCR `llama_extract`: PDF bytes trong RAM → LlamaExtract v2 → cắt ảnh citation upload S3."""

from __future__ import annotations

from collections.abc import Callable
import copy
from typing import Any

from app.models.enums import JobLogStatus
from app.providers.llamacloud import LlamaExtractClient
from app.services import ServiceExecutionResult, StepLogData
from app.services.ocr.assets import load_prompt, load_schema
from app.services.ocr.json_utils import iter_image_blocks
from app.services.ocr.media import crop_image, inspect_pdf, render_pdf_pages
from app.services.ocr.merge import renumber
from app.services.ocr.output_schema import (
    block_enums,
    content_fields,
    drop_extra_nulls,
    nullable_fields,
)
from app.services.ocr.pipelines.base import BaseOCRPipeline, OCRJobContext
from app.services.ocr.rich_text import content_to_blocks
from app.services.ocr.validation import validate_exam_schema


def _valid_page(val: Any) -> int | None:
    if isinstance(val, bool) or val is None:
        return None
    try:
        p = int(val)
    except (TypeError, ValueError):
        return None
    return p if p >= 1 else None


def _valid_bbox(val: Any) -> list[float] | None:
    if isinstance(val, str):
        parts = val.strip("[] ").split(",")
        if len(parts) != 4:
            return None
        val = parts
    if not isinstance(val, list) or len(val) != 4:
        return None
    try:
        nums = [round(max(0.0, min(1.0, float(v))), 4) for v in val]
    except (TypeError, ValueError):
        return None
    return nums if nums[2] > nums[0] and nums[3] > nums[1] else None


def _citation_bbox_norm(
    cits: list[Any],
    page_dims: list[tuple[float, float]] | None = None,
) -> tuple[int, list[float]] | None:
    for cit in cits or []:
        if not isinstance(cit, dict):
            continue
        bbs = [b for b in (cit.get("bounding_boxes") or []) if isinstance(b, dict)]
        page = _valid_page(cit.get("page"))
        if not bbs or not page:
            continue
        pd = cit.get("page_dimensions") or {}
        w, h = float(pd.get("width") or 0), float(pd.get("height") or 0)
        if (w <= 0 or h <= 0) and page_dims and 1 <= page <= len(page_dims):
            w, h = page_dims[page - 1]
        if w <= 0 or h <= 0:
            continue
        x0 = min(float(b["x"]) for b in bbs) / w
        y0 = min(float(b["y"]) for b in bbs) / h
        x1 = max(float(b["x"]) + float(b["w"]) for b in bbs) / w
        y1 = max(float(b["y"]) + float(b["h"]) for b in bbs) / h
        norm = [round(max(0.0, min(1.0, v)), 4) for v in (x0, y0, x1, y1)]
        if norm[2] > norm[0] and norm[3] > norm[1]:
            return page, norm
    return None


def _attach_citation_bboxes(
    exam: dict[str, Any],
    extract_metadata: dict[str, Any] | None,
    page_dims: list[tuple[float, float]] | None = None,
) -> None:
    dm = ((extract_metadata or {}).get("field_metadata") or {}).get("document_metadata")
    if not isinstance(dm, dict):
        return

    def walk(er_node: Any, dm_node: Any) -> None:
        if isinstance(er_node, list) and isinstance(dm_node, list):
            for idx, (er_item, dm_item) in enumerate(zip(er_node, dm_node)):
                if isinstance(er_item, str):
                    s = er_item.strip()
                    if (
                        s.startswith("[[image")
                        and s.endswith("]]")
                        and "bbox=" not in s
                        and isinstance(dm_item, dict)
                    ):
                        hit = _citation_bbox_norm(dm_item.get("citation") or [], page_dims)
                        if hit:
                            c_page, norm = hit
                            extra: list[str] = []
                            if "page=" not in s:
                                extra.append(f"page={c_page}")
                            extra.append("bbox=" + ",".join(f"{v:.4f}" for v in norm))
                            er_node[idx] = s[:-2].rstrip() + " " + " ".join(extra) + "]]"
                else:
                    walk(er_item, dm_item)
        elif isinstance(er_node, dict) and isinstance(dm_node, dict):
            for k, er_val in er_node.items():
                if k in dm_node:
                    walk(er_val, dm_node[k])

    walk(exam, dm)


def _fix_true_false_answers(exam: dict[str, Any]) -> None:
    for sec in exam.get("sections") or []:
        if not isinstance(sec, dict):
            continue
        for item in sec.get("items") or []:
            if not isinstance(item, dict):
                continue
            qs = item.get("questions") if item.get("type") == "group" else [item]
            for q in qs or []:
                if not isinstance(q, dict) or q.get("type") != "true_false":
                    continue
                ans = q.get("answer")
                if isinstance(ans, dict) and isinstance(ans.get("values"), list):
                    ans["values"] = {
                        str(entry["key"]).strip(): bool(entry["value"])
                        for entry in ans["values"]
                        if isinstance(entry, dict)
                        and entry.get("key") is not None
                        and isinstance(entry.get("value"), bool)
                    }


def _is_empty_item(item: dict[str, Any]) -> bool:
    if item.get("type") == "group":
        qs = [
            q
            for q in (item.get("questions") or [])
            if isinstance(q, dict) and not _is_empty_item(q)
        ]
        return not qs and not item.get("introduction")
    return (
        not item.get("number")
        and not item.get("content")
        and not item.get("options")
        and not item.get("statements")
        and not item.get("parts")
        and not item.get("answer")
        and not item.get("solution")
    )


async def _normalize_images(
    exam: dict[str, Any],
    *,
    ctx: OCRJobContext | None = None,
    dpi: int = 150,
    source_pages: int = 0,
) -> tuple[int, list[dict[str, Any]]]:
    cropped = 0
    uploaded_images: list[dict[str, Any]] = []
    pages: list[bytes] | None = None

    for idx, img in enumerate(iter_image_blocks(exam), 1):
        page = _valid_page(img.pop("page", None))
        bbox = _valid_bbox(img.pop("bbox", None))
        img.pop("box_2d", None)
        img.pop("figure", None)
        if not isinstance(img.get("src"), str):
            img["src"] = ""

        if page or bbox:
            src_meta = img.get("source") if isinstance(img.get("source"), dict) else {}
            if page and "pages" not in src_meta:
                src_meta["pages"] = [page]
            if bbox and "bbox" not in src_meta:
                src_meta["bbox"] = bbox
            if src_meta:
                img["source"] = src_meta

        need_crop = (
            ctx is not None
            and page is not None
            and bbox is not None
            and not img["src"]
            and (source_pages <= 0 or page <= source_pages)
        )
        if need_crop:
            assert ctx is not None
            if pages is None:
                pages = await render_pdf_pages(ctx.pdf_bytes, dpi=dpi)
            if 1 <= page <= len(pages):
                name = f"p{page:02d}_f{idx}.png"
                png_bytes = await crop_image(pages[page - 1], bbox)
                object_key = ctx.storage.build_job_image_key(ctx.job_id, name)
                uploaded = await ctx.storage.put_bytes(
                    object_key,
                    png_bytes,
                    content_type="image/png",
                    metadata={"job-id": ctx.job_id, "source-page": str(page)},
                )
                img["src"] = uploaded.object_key
                uploaded_images.append(uploaded.to_dict())
                cropped += 1
    return cropped, uploaded_images


async def postprocess_extract(
    extract_result: dict[str, Any],
    *,
    ctx: OCRJobContext | None = None,
    dpi: int = 150,
    source_pages: int | None = None,
    extract_metadata: dict[str, Any] | None = None,
    page_dims: list[tuple[float, float]] | None = None,
) -> tuple[dict[str, Any], int, list[dict[str, Any]]]:
    exam = copy.deepcopy(extract_result)
    _attach_citation_bboxes(exam, extract_metadata, page_dims=page_dims)
    for sec in exam.get("sections") or []:
        if isinstance(sec, dict) and isinstance(sec.get("items"), list):
            sec["items"] = [
                it for it in sec["items"] if isinstance(it, dict) and not _is_empty_item(it)
            ]
    _fix_true_false_answers(exam)
    exam = drop_extra_nulls(exam, nullable_fields())
    exam = content_to_blocks(exam, content_fields(), block_enums())
    cropped, uploaded_images = await _normalize_images(
        exam,
        ctx=ctx,
        dpi=dpi,
        source_pages=source_pages or 0,
    )
    exam = renumber(exam)

    meta = exam.setdefault("meta", {})
    if not meta.get("title"):
        meta["title"] = ctx.exam_id if ctx else ""
    if source_pages and source_pages >= 1:
        sp = meta.get("sourcePages")
        if not isinstance(sp, int) or sp < 1:
            meta["sourcePages"] = source_pages
    return exam, cropped, uploaded_images


class LlamaExtractPipeline(BaseOCRPipeline):
    name = "llama_extract"

    def __init__(
        self,
        *,
        extract_client_factory: Callable[[OCRJobContext], LlamaExtractClient] | None = None,
    ) -> None:
        self._extract_client_factory = extract_client_factory

    def _build_client(self, ctx: OCRJobContext) -> LlamaExtractClient:
        if self._extract_client_factory is not None:
            return self._extract_client_factory(ctx)
        provider_payload = ctx.runtime_config.get("provider")
        if not isinstance(provider_payload, dict) or not provider_payload.get("api_key"):
            raise RuntimeError("Thiếu API key LlamaCloud trong runtime_config.provider")
        return LlamaExtractClient(
            api_key=str(provider_payload["api_key"]),
            base_url=provider_payload.get("base_url"),
            pricing=ctx.params.get("pricing"),
        )

    async def run(self, ctx: OCRJobContext) -> ServiceExecutionResult:
        p = ctx.params
        schema_rel = str(p.get("schema") or "ocr/exam.extract.v2.schema.json")
        prompt_rel = str(p.get("prompt") or p.get("system_prompt") or "ocr/extract-system.v2.md")
        data_schema = load_schema(schema_rel)
        system_prompt = load_prompt(prompt_rel)

        n_pages, page_dims = await inspect_pdf(ctx.pdf_bytes)
        tier = str(p.get("extract_tier") or p.get("tier") or ctx.model or "cost_effective")
        parse_tier = str(p.get("parse_tier") or "cost_effective")

        client = self._build_client(ctx)
        extracted = await client.extract(
            ctx.pdf_bytes,
            filename=ctx.filename,
            data_schema=data_schema,
            system_prompt=system_prompt,
            tier=tier,
            parse_tier=parse_tier,
            extraction_target=str(p.get("extraction_target") or "per_doc"),
            cite_sources=bool(p.get("cite_sources", True)),
            confidence_scores=bool(p.get("confidence_scores", True)),
            version=p.get("version"),
            advanced_citations=p.get("advanced_citations"),
            timeout_s=float(p.get("timeout_s", 600.0)),
            sdk_retries=int(p.get("sdk_retries", 3)),
            upload_retries=int(p.get("upload_retries", 3)),
            poll_interval_s=float(p.get("poll_interval_s", 5.0)),
            poll_timeout_s=float(p.get("poll_timeout_s", 1800.0)),
            use_cache=bool(p.get("cache", False)),
            n_pages=n_pages,
        )

        dpi = int(p.get("dpi", 150))
        exam, cropped, uploaded_images = await postprocess_extract(
            extracted.extract_result,
            ctx=ctx,
            dpi=dpi,
            source_pages=n_pages,
            extract_metadata=extracted.extract_metadata,
            page_dims=page_dims,
        )
        schema_errors = validate_exam_schema(exam)

        step_logs = [
            StepLogData(
                step="llama_extract",
                status=JobLogStatus.OK.value,
                attempt=1,
                duration_ms=extracted.duration_ms,
                credits=extracted.credits,
                cost_usd=extracted.cost_usd,
                detail={
                    "tier": tier,
                    "parse_tier": parse_tier,
                    "cached": extracted.cached,
                    "llama_job_id": extracted.raw_job.get("id"),
                    "pages": n_pages,
                },
            )
        ]

        usage_meta = {
            "pages": n_pages,
            "parse_tier": parse_tier,
            "extract_tier": tier,
            "cached": extracted.cached,
            "llama_job_id": extracted.raw_job.get("id"),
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
            model=tier,
            credits=extracted.credits,
            cost_usd=extracted.cost_usd,
            usage_meta=usage_meta,
            step_logs=step_logs,
        )
