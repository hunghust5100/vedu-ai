"""Chuyển chuỗi / mảng dòng nội dung giàu (do model sinh theo schema gọn) → mảng block đề thi."""

from __future__ import annotations

import re
from typing import Any

_ATTR = re.compile(r'(\w+)=("([^"]*)"|\S+)')
_MARKER = re.compile(r"^\[\[(image|audio)\b(.*)\]\]$")
_BR = re.compile(r"<br\s*/?>", re.I)
_CTRL = {"\b": "\\b", "\f": "\\f", "\t": "\\t", "\r": "\\r"}
_CTRL_RE = re.compile(r"[\b\f\t\r](?=[a-zA-Z])")
_MATH_N = re.compile(r"\$[^$]*\$")
_LATEX_N = re.compile(
    r"\n(?=(?:e(?:q|g)?|u|ot|abla|mid|leq|geq|parallel|subseteq|exists|i)(?![a-zA-Z]))"
)
_SEP = re.compile(r"^\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?$")


def fix_control_escapes(text: str) -> str:
    text = _CTRL_RE.sub(lambda m: _CTRL[m.group()], text)
    return _MATH_N.sub(lambda m: _LATEX_N.sub(r"\\n", m.group()), text) if "\n" in text else text


def _attrs(raw: str) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for match in _ATTR.finditer(raw):
        key = match.group(1)
        val: Any = match.group(3) if match.group(3) is not None else match.group(2)
        if key == "box_2d":
            try:
                val = [float(x) for x in str(val).strip("[]").split(",")]
            except ValueError:
                continue
        elif key == "page":
            try:
                val = int(val)
            except ValueError:
                continue
        out[key] = val
    return out


def _cells(line: str) -> list[str]:
    """Tách ô bảng theo `|` nằm ngoài `$...$`."""
    line = line.strip()
    line = line[1:] if line.startswith("|") else line
    line = line[:-1] if line.endswith("|") and not line.endswith("\\|") else line
    cells: list[str] = []
    cur = ""
    in_math = False
    for ch in line:
        if ch == "$":
            in_math = not in_math
        if ch == "|" and not in_math:
            cells.append(cur.strip())
            cur = ""
        else:
            cur += ch
    cells.append(cur.strip())
    return cells


def _table(lines: list[str]) -> dict[str, Any]:
    rows: list[list[dict[str, Any]]] = []
    header = False
    for i, ln in enumerate(lines):
        if _SEP.match(ln.strip()):
            header = header or i == 1
            continue
        rows.append([{"content": to_blocks(_BR.sub("\n", c), tables=False)} for c in _cells(ln)])
    block: dict[str, Any] = {"type": "table", "rows": rows}
    if header:
        block["header"] = True
    return block


def to_blocks(text: Any, *, tables: bool = True) -> Any:
    if isinstance(text, list) and all(isinstance(x, str) for x in text):
        text = "\n".join(text)
    if not isinstance(text, str):
        return text
    text = fix_control_escapes(text.replace("\r\n", "\n"))
    blocks: list[dict[str, Any]] = []
    para: list[str] = []

    def flush() -> None:
        if para:
            joined = "\n".join(para).strip("\n")
            if joined.strip():
                blocks.append({"type": "text", "text": joined})
            para.clear()

    lines = [
        part
        for ln in text.split("\n")
        for part in ([ln] if ln.strip().startswith("|") else _BR.split(ln))
    ]
    i = 0
    while i < len(lines):
        ln, s = lines[i], lines[i].strip()
        marker = _MARKER.match(s)
        if marker:
            flush()
            kind = marker.group(1)
            blocks.append(
                {
                    "type": kind,
                    **({"src": ""} if kind == "image" else {}),
                    **_attrs(marker.group(2)),
                }
            )
        elif s.startswith("$$"):
            body, j = s[2:], i
            while not body.rstrip().endswith("$$") and j + 1 < len(lines):
                j += 1
                body += "\n" + lines[j]
            if (body.rstrip().endswith("$$") and body.strip() != "$$") or (
                s.endswith("$$") and len(s) > 4
            ):
                flush()
                blocks.append({"type": "math", "latex": body.rstrip()[:-2].strip()})
                i = j
            else:
                para.append(ln)
        elif tables and s.startswith("|"):
            flush()
            j = i
            while j < len(lines) and lines[j].strip().startswith("|"):
                j += 1
            blocks.append(_table(lines[i:j]))
            i = j - 1
        elif not s:
            flush()
        else:
            para.append(ln)
        i += 1
    flush()
    return blocks


def _fix_enums(blocks: list[dict[str, Any]], enums: dict[str, dict[str, list[Any]]]) -> list[dict[str, Any]]:
    for block in blocks:
        for key, allowed in enums.get(block.get("type", ""), {}).items():
            if key in block and block[key] not in allowed:
                if "other" in allowed:
                    block[key] = "other"
                else:
                    del block[key]
        for row in block.get("rows") or []:
            for cell in row:
                _fix_enums(cell.get("content") or [], enums)
    return blocks


def _is_lines(value: Any) -> bool:
    return isinstance(value, list) and all(isinstance(item, str) for item in value)


def content_to_blocks(
    value: Any,
    fields: set[str],
    enums: dict[str, dict[str, list[Any]]] | None = None,
) -> Any:
    """Chuyển các trường Content (chuỗi / mảng dòng) trong JSON đề thi thành mảng block."""
    enums = enums or {}
    if isinstance(value, list):
        return [content_to_blocks(item, fields, enums) for item in value]
    if isinstance(value, dict):
        return {
            key: (
                _fix_enums(to_blocks(val), enums)
                if key in fields and (isinstance(val, str) or _is_lines(val))
                else content_to_blocks(val, fields, enums)
            )
            for key, val in value.items()
        }
    return value
