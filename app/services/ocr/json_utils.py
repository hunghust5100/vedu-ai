"""Tiện ích parse JSON an toàn cho đầu ra LLM (khôi phục LaTeX escape & gỡ schema echo)."""

from __future__ import annotations

from collections.abc import Iterator
import json
import re
from typing import Any

_LATEX_N = r"n(?:e(?:q|g)?|u|ot|abla|mid|leq|geq|parallel|subseteq|exists|i)(?![a-zA-Z])"


def repair_latex_escapes(text: str) -> str:
    """Nhân đôi dấu `\\` của lệnh LaTeX không phải escape JSON hợp lệ."""
    text = re.sub(r"(?<!\\)((?:\\\\)*)\\(?![\\\"/bfnrtu])", r"\1\\\\", text)
    text = re.sub(r"(?<!\\)((?:\\\\)*)\\(?=[bfrt][a-zA-Z])", r"\1\\\\", text)
    return re.sub(r"(?<!\\)((?:\\\\)*)\\(?=" + _LATEX_N + ")", r"\1\\\\", text)


def unwrap_schema_echo(value: Any) -> Any:
    """Gỡ mẫu `{\"type\": \"array\", \"items\": [...]}` về `[...]` nếu model lặp lại JSON Schema."""
    if isinstance(value, list):
        return [unwrap_schema_echo(x) for x in value]
    if isinstance(value, dict):
        if value.get("type") == "array" and len(value) == 2:
            inner = next(
                (value[k] for k in ("items", "blocks", "value", "values") if isinstance(value.get(k), list)),
                None,
            )
            if inner is not None:
                return unwrap_schema_echo(inner)
        return {k: unwrap_schema_echo(x) for k, x in value.items()}
    return value


def parse_json(text: str) -> tuple[Any, bool]:
    """Trả về `(parsed_obj, repaired_escapes)`."""
    cleaned = text.strip()
    match = re.match(r"^```(?:json)?\s*(.*?)\s*```$", cleaned, re.S)
    cleaned = match.group(1) if match else cleaned
    try:
        return unwrap_schema_echo(json.loads(cleaned, strict=False)), False
    except json.JSONDecodeError:
        return unwrap_schema_echo(json.loads(repair_latex_escapes(cleaned), strict=False)), True


def iter_image_blocks(node: Any) -> Iterator[dict[str, Any]]:
    """Duyệt mọi block `{\"type\": \"image\", ...}` trong JSON đề thi."""
    if isinstance(node, list):
        for item in node:
            yield from iter_image_blocks(item)
    elif isinstance(node, dict):
        if node.get("type") == "image":
            yield node
        for val in node.values():
            yield from iter_image_blocks(val)
