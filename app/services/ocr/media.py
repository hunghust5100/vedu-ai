"""Xử lý PDF đầu vào, render ảnh trang (PyMuPDF) và cắt hình theo bbox (Pillow) hoàn toàn trong RAM."""

from __future__ import annotations

import asyncio
import base64
import binascii
import io
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx
from PIL import Image
import pymupdf

from app.core.config import settings
from app.core.http import get_http_client


def _sanitize_pdf_filename(raw_name: Any, default: str = "input.pdf") -> str:
    candidate = str(raw_name or default).strip()
    safe_name = Path(candidate).name.strip() or default
    if not safe_name.lower().endswith(".pdf"):
        safe_name = f"{safe_name}.pdf"
    return safe_name


def _validate_http_url(url: str) -> str:
    parsed = urlparse(url)
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc:
        raise ValueError("Trường 'file_url' phải là URL http hoặc https hợp lệ")
    return url


def _decode_base64_pdf(raw_b64: str, max_bytes: int) -> bytes:
    cleaned = raw_b64.strip()
    # Hỗ trợ chuỗi Data URL (data:application/pdf;base64,...)
    if cleaned.startswith("data:") and "," in cleaned:
        cleaned = cleaned.split(",", 1)[1].strip()
    compact = "".join(cleaned.split())
    if not compact:
        raise ValueError("Trường 'file_base64' không được để trống")

    # Ước lượng dung lượng trước khi cấp phát bộ nhớ decode
    padding = compact.count("=", max(0, len(compact) - 2))
    estimated_size = (len(compact) * 3) // 4 - padding
    if estimated_size > max_bytes:
        raise ValueError(f"File PDF vượt quá giới hạn dung lượng ({max_bytes} bytes)")

    try:
        pdf_bytes = base64.b64decode(compact, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ValueError(f"Nội dung 'file_base64' không hợp lệ: {exc}") from exc

    if not pdf_bytes:
        raise ValueError("File PDF giải mã từ 'file_base64' bị rỗng")
    if len(pdf_bytes) > max_bytes:
        raise ValueError(f"File PDF vượt quá giới hạn dung lượng ({max_bytes} bytes)")
    return pdf_bytes


async def resolve_input_pdf_bytes(
    job_input: dict[str, Any],
    *,
    http_client: httpx.AsyncClient | None = None,
    timeout_s: float = 60.0,
    max_bytes: int | None = None,
) -> tuple[str, bytes]:
    """Tải hoặc giải mã PDF hoàn toàn trong RAM từ `file_url` hoặc `file_base64`."""
    limit_bytes = settings.ocr_max_file_bytes if max_bytes is None else int(max_bytes)

    raw_b64 = job_input.get("file_base64")
    if raw_b64 is not None and str(raw_b64).strip():
        filename = _sanitize_pdf_filename(job_input.get("filename"))
        pdf_bytes = await asyncio.to_thread(_decode_base64_pdf, str(raw_b64), limit_bytes)
        return filename, pdf_bytes

    raw_url = job_input.get("file_url")
    if raw_url is not None and str(raw_url).strip():
        url = _validate_http_url(str(raw_url).strip())
        parsed_path = Path(urlparse(url).path).name
        filename = _sanitize_pdf_filename(job_input.get("filename") or parsed_path or "input.pdf")
        client = http_client or get_http_client()

        async with client.stream("GET", url, timeout=timeout_s, follow_redirects=True) as resp:
            resp.raise_for_status()
            content_length = resp.headers.get("content-length")
            if content_length and content_length.isdigit() and int(content_length) > limit_bytes:
                raise ValueError(f"File PDF vượt quá giới hạn dung lượng ({limit_bytes} bytes)")

            chunks: list[bytes] = []
            total = 0
            async for chunk in resp.aiter_bytes():
                total += len(chunk)
                if total > limit_bytes:
                    raise ValueError(f"File PDF vượt quá giới hạn dung lượng ({limit_bytes} bytes)")
                chunks.append(chunk)
            data = b"".join(chunks)

        if not data:
            raise ValueError("File PDF tải về từ 'file_url' bị rỗng")
        return filename, data

    raise ValueError("job_input cho dịch vụ OCR phải có một trong các trường: file_url hoặc file_base64")


def _inspect_pdf_sync(pdf_bytes: bytes) -> tuple[int, list[tuple[float, float]]]:
    with pymupdf.open(stream=pdf_bytes, filetype="pdf") as doc:
        dims = [(float(page.rect.width), float(page.rect.height)) for page in doc]
        return len(doc), dims


async def inspect_pdf(pdf_bytes: bytes) -> tuple[int, list[tuple[float, float]]]:
    """Trả về `(num_pages, [(width, height), ...])` trực tiếp từ bytes trong RAM."""
    return await asyncio.to_thread(_inspect_pdf_sync, pdf_bytes)


def _render_pages_sync(pdf_bytes: bytes, dpi: int, fmt: str) -> list[bytes]:
    rendered: list[bytes] = []
    with pymupdf.open(stream=pdf_bytes, filetype="pdf") as doc:
        for page in doc:
            rendered.append(page.get_pixmap(dpi=dpi).tobytes(fmt))
    return rendered


async def render_pdf_pages(
    pdf_bytes: bytes,
    *,
    dpi: int = 150,
    fmt: str = "png",
) -> list[bytes]:
    """Render mọi trang PDF ra danh sách bytes ảnh (PNG/JPEG) hoàn toàn trong RAM."""
    return await asyncio.to_thread(_render_pages_sync, pdf_bytes, dpi, fmt)


def _crop_sync(page_bytes: bytes, bbox: list[float], fmt: str) -> bytes:
    with Image.open(io.BytesIO(page_bytes)) as im:
        w, h = im.size
        x0, y0, x1, y1 = (max(0.0, min(1.0, float(v))) for v in bbox)
        left = int(x0 * w)
        top = int(y0 * h)
        right = max(int(x1 * w), left + 1)
        bottom = max(int(y1 * h), top + 1)
        buf = io.BytesIO()
        im.crop((left, top, right, bottom)).save(buf, format=fmt)
        return buf.getvalue()


async def crop_image(page_bytes: bytes, bbox: list[float], *, fmt: str = "PNG") -> bytes:
    """Cắt ảnh theo bbox chuẩn hóa `[x0, y0, x1, y1]` (0–1) và trả bytes ảnh trong RAM."""
    return await asyncio.to_thread(_crop_sync, page_bytes, bbox, fmt)
