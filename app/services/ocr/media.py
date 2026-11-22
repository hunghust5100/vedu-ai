"""Xử lý PDF đầu vào, render ảnh trang (PyMuPDF) và cắt hình theo bbox (Pillow) an toàn async."""

from __future__ import annotations

import asyncio
import base64
import os
from pathlib import Path
from typing import Any

import httpx
from PIL import Image
import pymupdf

from app.core.config import settings

MAX_DOWNLOAD_BYTES = 100 * 1024 * 1024


async def resolve_input_pdf(
    job_input: dict[str, Any],
    job_dir: Path,
    *,
    http_client: httpx.AsyncClient | None = None,
    timeout_s: float = 60.0,
    max_bytes: int = MAX_DOWNLOAD_BYTES,
) -> Path:
    """Lấy file PDF cục bộ từ `file_path`, `file_url` hoặc `file_base64` trong job_input."""
    job_dir.mkdir(parents=True, exist_ok=True)

    raw_path = job_input.get("file_path")
    if raw_path is not None and str(raw_path).strip():
        candidate = Path(str(raw_path).strip())
        if not candidate.is_absolute():
            candidate = (settings.storage_dir / candidate).resolve()
        if not candidate.is_file():
            raise FileNotFoundError(f"Không tìm thấy file PDF đầu vào: {candidate}")
        return candidate

    raw_b64 = job_input.get("file_base64")
    if raw_b64 is not None and str(raw_b64).strip():
        filename = str(job_input.get("filename") or "input.pdf").strip()
        safe_name = Path(filename).name or "input.pdf"
        if not safe_name.lower().endswith(".pdf"):
            safe_name = f"{safe_name}.pdf"
        dest = job_dir / safe_name
        pdf_bytes = base64.b64decode(str(raw_b64).strip())
        await asyncio.to_thread(dest.write_bytes, pdf_bytes)
        return dest

    raw_url = job_input.get("file_url")
    if raw_url is not None and str(raw_url).strip():
        url = str(raw_url).strip()
        filename = str(job_input.get("filename") or "input.pdf").strip()
        safe_name = Path(filename).name or "input.pdf"
        if not safe_name.lower().endswith(".pdf"):
            safe_name = f"{safe_name}.pdf"
        dest = job_dir / safe_name

        async def _download(client: httpx.AsyncClient) -> bytes:
            async with client.stream("GET", url, timeout=timeout_s, follow_redirects=True) as resp:
                resp.raise_for_status()
                chunks: list[bytes] = []
                total = 0
                async for chunk in resp.aiter_bytes():
                    total += len(chunk)
                    if total > max_bytes:
                        raise ValueError(f"File PDF vượt quá giới hạn dung lượng ({max_bytes} bytes)")
                    chunks.append(chunk)
                return b"".join(chunks)

        if http_client is not None:
            data = await _download(http_client)
        else:
            async with httpx.AsyncClient(timeout=timeout_s) as client:
                data = await _download(client)
        await asyncio.to_thread(dest.write_bytes, data)
        return dest

    raise ValueError("job_input cho dịch vụ OCR phải có một trong các trường: file_path, file_url, file_base64")


def _inspect_pdf_sync(pdf_path: Path) -> tuple[int, list[tuple[float, float]]]:
    with pymupdf.open(pdf_path) as doc:
        dims = [(float(page.rect.width), float(page.rect.height)) for page in doc]
        return len(doc), dims


async def inspect_pdf(pdf_path: Path) -> tuple[int, list[tuple[float, float]]]:
    """Trả về `(num_pages, [(width, height), ...])`."""
    return await asyncio.to_thread(_inspect_pdf_sync, pdf_path)


def _render_pages_sync(pdf_path: Path, out_dir: Path, dpi: int, fmt: str) -> list[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    files: list[Path] = []
    with pymupdf.open(pdf_path) as doc:
        for i, page in enumerate(doc, 1):
            target = out_dir / f"p-{i:02d}.{fmt}"
            if not target.exists():
                tmp = out_dir / f".p-{i:02d}.{os.getpid()}.{fmt}"
                page.get_pixmap(dpi=dpi).save(tmp)
                os.replace(tmp, target)
            files.append(target)
    return files


async def render_pdf_pages(
    pdf_path: Path,
    out_dir: Path,
    *,
    dpi: int = 150,
    fmt: str = "png",
) -> list[Path]:
    """Render mọi trang PDF ra PNG/JPEG theo thứ tự trang (chạy trong thread pool)."""
    return await asyncio.to_thread(_render_pages_sync, pdf_path, out_dir, dpi, fmt)


def _crop_sync(page_image: Path, bbox: list[float], out_path: Path) -> None:
    with Image.open(page_image) as im:
        w, h = im.size
        x0, y0, x1, y1 = (max(0.0, min(1.0, float(v))) for v in bbox)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        left = int(x0 * w)
        top = int(y0 * h)
        right = max(int(x1 * w), left + 1)
        bottom = max(int(y1 * h), top + 1)
        im.crop((left, top, right, bottom)).save(out_path)


async def crop_image(page_image: Path, bbox: list[float], out_path: Path) -> None:
    """Cắt ảnh theo bbox chuẩn hóa `[x0, y0, x1, y1]` (0–1)."""
    await asyncio.to_thread(_crop_sync, page_image, bbox, out_path)
