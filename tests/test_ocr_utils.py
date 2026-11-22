from __future__ import annotations

import base64
from pathlib import Path

import httpx
import pymupdf
import pytest

from app.services.ocr.assets import load_schema, render_prompt
from app.services.ocr.json_utils import parse_json
from app.services.ocr.media import crop_image, inspect_pdf, render_pdf_pages, resolve_input_pdf
from app.services.ocr.merge import merge_exams, renumber
from app.services.ocr.output_schema import (
    block_enums,
    content_fields,
    drop_extra_nulls,
    nullable_fields,
    output_schema,
)
from app.services.ocr.rich_text import content_to_blocks, to_blocks
from app.services.ocr.validation import all_blocks, extract_questions, plain_text, validate_exam_schema


def _make_sample_pdf(dest: Path, pages: int = 2) -> Path:
    doc = pymupdf.open()
    for idx in range(pages):
        page = doc.new_page(width=400, height=600)
        page.insert_text((40, 60), f"Cau {idx + 1}. Sample question page {idx + 1}")
    doc.save(dest)
    doc.close()
    return dest


def test_assets_and_output_schema():
    schema = load_schema()
    assert "$defs" in schema

    compact = output_schema()
    assert compact["$defs"]["Content"]["type"] == "array"
    assert "points" not in compact.get("properties", {})

    prompt = render_prompt("ocr/image-to-exam.v5.md", schema_text='{"type":"object"}')
    assert '{"type":"object"}' in prompt
    assert "{formula_conventions}" not in prompt
    assert "{schema}" not in prompt

    with pytest.raises(ValueError):
        render_prompt("../../etc/passwd")


def test_rich_text_json_parse_and_merge():
    raw = r'```json{"meta":{"title":"Test"},"sections":[{"id":"p1","label":"PHẦN I","items":[{"type":"single_choice","id":"p1-q1","number":"1","content":["Tính $\dfrac{1}{2}$","[[image page=1 box_2d=100,200,400,500 kind=chemical alt=\"Hinh\"]]","| A | B |","|---|---|","| 1 | $x|y$ |"]}]}]}```'
    parsed, repaired = parse_json(raw)
    assert repaired is True
    converted = content_to_blocks(
        drop_extra_nulls(parsed, nullable_fields()),
        content_fields(),
        block_enums(),
    )
    blocks = converted["sections"][0]["items"][0]["content"]
    assert blocks[0]["type"] == "text"
    assert r"\dfrac{1}{2}" in blocks[0]["text"]
    assert blocks[1]["type"] == "image"
    assert blocks[1]["kind"] == "other"
    assert blocks[1]["box_2d"] == [100.0, 200.0, 400.0, 500.0]
    assert blocks[2]["type"] == "table"
    assert blocks[2]["header"] is True
    assert blocks[2]["rows"][1][1]["content"][0]["text"] == "$x|y$"

    # Merge 2 chunks with split question
    p1 = {
        "meta": {"title": "De 1"},
        "sections": [
            {
                "label": "PHẦN I",
                "items": [
                    {
                        "type": "single_choice",
                        "number": "1",
                        "content": to_blocks("Câu 1 phần đầu"),
                        "options": [{"key": "A", "content": to_blocks("1")}],
                    }
                ],
            }
        ],
    }
    p2 = {
        "meta": {"title": "", "subject": "Toán"},
        "sections": [
            {
                "label": "PHẦN I",
                "items": [
                    {
                        "type": "single_choice",
                        "number": "1",
                        "content": to_blocks("Câu 1 phần sau"),
                        "options": [{"key": "B", "content": to_blocks("2")}],
                        "answer": {"key": "A"},
                    },
                    {
                        "type": "short_answer",
                        "number": "2",
                        "content": to_blocks("Tính $x^2$"),
                        "answer": None,
                    },
                ],
            }
        ],
    }
    merged = merge_exams([p1, p2])
    assert merged["meta"]["title"] == "De 1"
    assert merged["meta"]["subject"] == "Toán"
    assert merged["meta"]["totalQuestions"] == 2
    assert len(merged["sections"]) == 1
    assert len(merged["sections"][0]["items"]) == 2
    assert [o["key"] for o in merged["sections"][0]["items"][0]["options"]] == ["A", "B"]
    assert len(extract_questions(merged)) == 2
    assert "x2" in plain_text(all_blocks(merged))

    renumbered = renumber(merged)
    assert renumbered["sections"][0]["items"][1]["id"] == "p1-q2"
    assert isinstance(validate_exam_schema(renumbered), list)


async def test_ocr_media_resolve_render_and_crop(tmp_path: Path):
    src_pdf = _make_sample_pdf(tmp_path / "source.pdf", pages=2)
    job_dir = tmp_path / "job_1"

    # 1. Resolve qua file_path
    resolved_path = await resolve_input_pdf({"file_path": str(src_pdf)}, job_dir)
    assert resolved_path == src_pdf

    # 2. Resolve qua file_base64
    b64_data = base64.b64encode(src_pdf.read_bytes()).decode("ascii")
    resolved_b64 = await resolve_input_pdf(
        {"file_base64": b64_data, "filename": "inline_exam.pdf"},
        tmp_path / "job_b64",
    )
    assert resolved_b64.is_file()

    # 3. Resolve qua file_url (mock HTTP)
    pdf_bytes = src_pdf.read_bytes()
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda req: httpx.Response(200, content=pdf_bytes))
    ) as http_client:
        resolved_url = await resolve_input_pdf(
            {"file_url": "https://files.example/exam.pdf"},
            tmp_path / "job_url",
            http_client=http_client,
        )
    assert resolved_url.is_file()

    # 4. Inspect, render pages, crop image
    n_pages, dims = await inspect_pdf(resolved_url)
    assert n_pages == 2
    assert len(dims) == 2

    page_images = await render_pdf_pages(resolved_url, job_dir / "pages", dpi=72)
    assert len(page_images) == 2
    assert all(p.is_file() for p in page_images)

    crop_out = job_dir / "images" / "p01_f1.png"
    await crop_image(page_images[0], [0.1, 0.1, 0.5, 0.5], crop_out)
    assert crop_out.is_file()
    assert crop_out.stat().st_size > 0
