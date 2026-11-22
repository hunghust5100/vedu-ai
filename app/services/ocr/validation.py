"""Kiểm tra JSON Schema đề thi và trích xuất số câu / văn bản phẳng để kiểm tra dừng sớm."""

from __future__ import annotations

from dataclasses import dataclass, field
import re
from typing import Any
import unicodedata

import jsonschema

from app.services.ocr.assets import load_schema

MATH_INLINE = re.compile(r"(?<!\\)\$(.+?)(?<!\\)\$", re.S)
_SUB = str.maketrans("₀₁₂₃₄₅₆₇₈₉₊₋", "0123456789+-")
_SUP = str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻", "0123456789+-")
_WRAPPER = re.compile(r"\\(?:mathrm|text|textrm|textnormal|mathit|mathnormal|rm|operatorname)(?![a-zA-Z])\s*\{")
_FORMULA_RULES = [
    (r"\\(?:d|t)frac", r"\\frac"),
    (r"\\(?:left|right|displaystyle|limits|big|Big|bigg|Bigg)(?![a-zA-Z])", ""),
    (r"\\(?:long)?rightarrow(?![a-zA-Z])", r"\\to"),
    (r"\\[,;:! ]|\\q?quad", ""),
    (r"\{,\}", ","),
    (r"\\mathrm\{d\}", "d"),
    (r"\^\{\\circ\}", r"^\\circ"),
    (r"\\le(?![a-z])", r"\\leq"),
    (r"\\ge(?![a-z])", r"\\geq"),
    (r"\\ne(?![a-z])", r"\\neq"),
]


def _dicts(value: Any) -> list[dict[str, Any]]:
    return [x for x in value if isinstance(x, dict)] if isinstance(value, list) else []


def content_blocks(content: Any) -> list[dict[str, Any]]:
    if isinstance(content, (str, dict)):
        content = [content]
    out: list[dict[str, Any]] = []
    for block in content if isinstance(content, list) else []:
        if isinstance(block, str):
            block = {"type": "text", "text": block}
        if not isinstance(block, dict):
            continue
        if block.get("type") == "table":
            for row in block.get("rows") if isinstance(block.get("rows"), list) else []:
                for cell in _dicts(row):
                    out += content_blocks(cell.get("content"))
        else:
            out.append(block)
    return out


@dataclass
class ExtractedQuestion:
    key: str
    q: dict[str, Any]
    fields: dict[str, list[dict[str, Any]]] = field(default_factory=dict)


def extract_questions(exam: dict[str, Any]) -> list[ExtractedQuestion]:
    out: list[ExtractedQuestion] = []
    for sec in _dicts(exam.get("sections")):
        for item in _dicts(sec.get("items")):
            is_group = item.get("type") == "group"
            qs = _dicts(item.get("questions")) if is_group else [item]
            for i, q in enumerate(qs):
                fields: dict[str, list[dict[str, Any]]] = {"content": content_blocks(q.get("content"))}
                for opt in _dicts(q.get("options")):
                    fields[f"option:{opt.get('key')}"] = content_blocks(opt.get("content"))
                for st in _dicts(q.get("statements")):
                    fields[f"statement:{st.get('key')}"] = content_blocks(st.get("content"))
                for part in _dicts(q.get("parts")):
                    fields[f"part:{part.get('label')}"] = (
                        content_blocks(part.get("content"))
                        + content_blocks(part.get("answer"))
                        + content_blocks(part.get("solution"))
                    )
                ans = q.get("answer")
                if q.get("type") == "essay" and isinstance(ans, dict):
                    fields["answer"] = content_blocks(ans.get("content"))
                for rub in _dicts(q.get("rubric")):
                    fields.setdefault("rubric", []).extend(content_blocks(rub.get("criterion")))
                fields["solution"] = content_blocks(q.get("solution"))
                if is_group and i == 0:
                    fields["context"] = content_blocks(item.get("introduction"))
                out.append(ExtractedQuestion(key=str(q.get("number") or "").strip(), q=q, fields=fields))
    return out


def all_blocks(exam: dict[str, Any]) -> list[dict[str, Any]]:
    meta = exam.get("meta") if isinstance(exam.get("meta"), dict) else {}
    out = content_blocks(meta.get("instructions"))
    for sec in _dicts(exam.get("sections")):
        out += content_blocks(sec.get("introduction"))
        for item in _dicts(sec.get("items")):
            if item.get("type") == "group":
                out += content_blocks(item.get("introduction"))
                qs = _dicts(item.get("questions"))
            else:
                qs = [item]
            for q in qs:
                for blocks in extract_questions({"sections": [{"items": [q]}]})[0].fields.values():
                    out += blocks
    out += content_blocks(exam.get("closing"))
    return out


def _strip_wrappers(text: str) -> str:
    while (match := _WRAPPER.search(text)):
        depth = 1
        i = match.end()
        while i < len(text) and depth:
            depth += {"{": 1, "}": -1}.get(text[i], 0) if text[i - 1] != "\\" else 0
            i += 1
        if depth:
            text = text[: match.start()] + text[match.end() :]
        else:
            text = text[: match.start()] + text[match.end() : i - 1] + text[i:]
    return text


def normalize_formula(tex: str) -> str:
    s = unicodedata.normalize("NFC", tex)
    s = re.sub(r"[₀-₉₊₋]+", lambda m: "_{" + m.group().translate(_SUB) + "}", s)
    s = re.sub(r"[⁰¹²³⁴-⁹⁺⁻]+", lambda m: "^{" + m.group().translate(_SUP) + "}", s)
    for pat, rep in _FORMULA_RULES:
        s = re.sub(pat, rep, s)
    s = _strip_wrappers(s)
    s = re.sub(r"\s+", "", s)
    s = re.sub(r"([_^])\{([^{}\\])\}", r"\1\2", s)
    s = s.replace("{}", "")
    return s.rstrip(".,;")


def linearize_formula(tex: str) -> str:
    return re.sub(r"[\\{}_^]", "", normalize_formula(tex))


def normalize_text(text: str) -> str:
    s = unicodedata.normalize("NFC", text)
    s = re.sub(r"\*\*(.+?)\*\*", r"\1", s, flags=re.S)
    s = s.replace("\\$", "$").translate(_SUB).translate(_SUP)
    return re.sub(r"\s+", " ", s).strip()


def plain_text(blocks: list[dict[str, Any]]) -> str:
    parts: list[str] = []
    for block in blocks:
        btype = block.get("type")
        if btype == "text":
            parts.append(
                MATH_INLINE.sub(
                    lambda m: " " + linearize_formula(m.group(1)) + " ",
                    block.get("text", ""),
                )
            )
        elif btype == "math":
            parts.append(linearize_formula(block.get("latex", "")))
        elif btype == "audio" and block.get("transcript"):
            parts.append(str(block["transcript"]))
    return normalize_text(" ".join(parts))


def validate_exam_schema(exam: dict[str, Any], schema: dict[str, Any] | None = None) -> list[str]:
    """Kiểm tra JSON đề thi theo Draft 2020-12 schema và trả danh sách lỗi rút gọn."""
    validator = jsonschema.Draft202012Validator(schema or load_schema())
    return [f"{list(err.absolute_path)}: {err.message[:200]}" for err in validator.iter_errors(exam)]
