"""Nạp prompt và JSON schema OCR từ thư mục ai-service/assets/."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from app.core.config import BASE_DIR

ASSETS_DIR = BASE_DIR / "assets"
PROMPTS_DIR = ASSETS_DIR / "prompts"
SCHEMAS_DIR = ASSETS_DIR / "schemas"

DEFAULT_EXAM_SCHEMA = "ocr/exam.schema.json"
DEFAULT_FORMULA_CONVENTIONS = "ocr/formula-conventions.md"


def _safe_resolve(root: Path, rel_path: str, *, default_subdir: str | None = None) -> Path:
    cleaned = rel_path.strip().lstrip("/")
    if not cleaned:
        raise ValueError("Đường dẫn tài nguyên không được để trống")

    root_resolved = root.resolve()
    candidates = [root_resolved / cleaned]
    if default_subdir and "/" not in cleaned:
        candidates.append(root_resolved / default_subdir / cleaned)

    for candidate in candidates:
        resolved = candidate.resolve()
        if not resolved.is_relative_to(root_resolved):
            raise ValueError(f"Đường dẫn tài nguyên không hợp lệ: {rel_path!r}")
        if resolved.is_file():
            return resolved

    raise FileNotFoundError(f"Không tìm thấy tài nguyên '{rel_path}' trong {root_resolved}")


def load_prompt(rel_path: str) -> str:
    path = _safe_resolve(PROMPTS_DIR, rel_path, default_subdir="ocr")
    return path.read_text(encoding="utf-8")


def load_schema_text(rel_path: str = DEFAULT_EXAM_SCHEMA) -> str:
    path = _safe_resolve(SCHEMAS_DIR, rel_path, default_subdir="ocr")
    return path.read_text(encoding="utf-8")


def load_schema(rel_path: str = DEFAULT_EXAM_SCHEMA) -> dict[str, Any]:
    return json.loads(load_schema_text(rel_path))


def load_formula_conventions(rel_path: str = DEFAULT_FORMULA_CONVENTIONS) -> str:
    path = _safe_resolve(SCHEMAS_DIR, rel_path, default_subdir="ocr")
    return path.read_text(encoding="utf-8")


def render_prompt(
    prompt_rel_path: str,
    *,
    schema_text: str | None = None,
    formula_conventions: str | None = None,
) -> str:
    text = load_prompt(prompt_rel_path)
    if "{schema}" in text:
        text = text.replace("{schema}", schema_text if schema_text is not None else load_schema_text())
    if "{formula_conventions}" in text:
        conventions = (
            formula_conventions
            if formula_conventions is not None
            else load_formula_conventions()
        )
        text = text.replace("{formula_conventions}", conventions)
    return text
