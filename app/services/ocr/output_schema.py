"""Sinh JSON Schema gọn cho Structured Output từ assets/schemas/ocr/exam.schema.json."""

from __future__ import annotations

import copy
from typing import Any

from app.services.ocr.assets import load_schema

KEEP_KEYWORDS = {
    "type",
    "properties",
    "required",
    "additionalProperties",
    "items",
    "enum",
    "anyOf",
    "$ref",
    "$defs",
    "minItems",
    "maxItems",
    "minimum",
    "maximum",
    "description",
    "title",
}
CONTENT_DEF = "Content"


def _deref(ref: str, defs: dict[str, Any]) -> dict[str, Any]:
    return defs[ref.split("/")[-1]]


def _merge_allof(node: dict[str, Any], defs: dict[str, Any]) -> dict[str, Any]:
    out = {k: v for k, v in node.items() if k != "allOf"}
    props: dict[str, Any] = {}
    req: list[str] = []
    for sub in node["allOf"]:
        sub = _deref(sub["$ref"], defs) if "$ref" in sub else sub
        sub = _merge_allof(sub, defs) if "allOf" in sub else sub
        props.update(sub.get("properties", {}))
        req += sub.get("required", [])
        out.setdefault("type", sub.get("type"))
    props.update(node.get("properties", {}))
    out["properties"] = props
    out["required"] = list(dict.fromkeys(req + node.get("required", [])))
    return out


def _convert(node: Any, defs: dict[str, Any], drop: set[str]) -> Any:
    if isinstance(node, list):
        return [_convert(x, defs, drop) for x in node]
    if not isinstance(node, dict):
        return node
    if "allOf" in node:
        node = _merge_allof(node, defs)
    node = dict(node)
    if "oneOf" in node:
        node["anyOf"] = node.pop("oneOf")
    if "const" in node:
        node["enum"] = [node.pop("const")]
    if node.pop("unevaluatedProperties", None) is False:
        node["additionalProperties"] = False

    out: dict[str, Any] = {}
    for k, v in node.items():
        if k not in KEEP_KEYWORDS:
            continue
        if k == "properties":
            out[k] = {p: _convert(x, defs, drop) for p, x in v.items() if p not in drop}
        elif k == "$defs":
            out[k] = {p: _convert(x, defs, drop) for p, x in v.items()}
        elif k == "required":
            out[k] = [r for r in v if r not in drop]
        else:
            out[k] = _convert(v, defs, drop)
    return out


def content_fields(schema: dict[str, Any] | None = None) -> set[str]:
    """Tên các thuộc tính có kiểu Content trong schema gốc."""
    schema = schema or load_schema()
    ref = f"#/$defs/{CONTENT_DEF}"
    names: set[str] = set()

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            for prop, sub in (node.get("properties") or {}).items():
                if isinstance(sub, dict) and sub.get("$ref") == ref:
                    names.add(prop)
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)

    walk(schema)
    return names


def block_enums(schema: dict[str, Any] | None = None) -> dict[str, dict[str, list[Any]]]:
    """{loại block: {thuộc tính: [giá trị hợp lệ]}} cho các block trong Content."""
    schema = schema or load_schema()
    defs = schema["$defs"]
    out: dict[str, dict[str, list[Any]]] = {}
    for alt in defs[CONTENT_DEF]["items"].get("oneOf", []):
        d = _deref(alt["$ref"], defs) if "$ref" in alt else alt
        props = d.get("properties", {})
        btype = props.get("type", {}).get("const")
        en = {k: v["enum"] for k, v in props.items() if isinstance(v, dict) and "enum" in v}
        if btype and en:
            out[btype] = en
    return out


def _nullable(prop: dict[str, Any]) -> dict[str, Any]:
    if "$ref" in prop or "anyOf" in prop:
        alts = prop.get("anyOf", [prop])
        return prop if any(a.get("type") == "null" for a in alts) else {"anyOf": [*alts, {"type": "null"}]}
    if "enum" in prop:
        return prop if None in prop["enum"] else {**prop, "enum": [*prop["enum"], None]}
    t = prop.get("type")
    if t:
        t_list = t if isinstance(t, list) else [t]
        return {**prop, "type": t_list if "null" in t_list else [*t_list, "null"]}
    return prop


def _require_all(node: Any) -> Any:
    if isinstance(node, list):
        return [_require_all(x) for x in node]
    if not isinstance(node, dict):
        return node
    out = {
        k: (
            {p: _require_all(v) for p, v in node[k].items()}
            if k in ("properties", "$defs")
            else _require_all(v)
        )
        for k, v in node.items()
    }
    if isinstance(out.get("properties"), dict):
        req = set(out.get("required", []))
        out["properties"] = {
            k: (v if k in req else _nullable(v)) for k, v in out["properties"].items()
        }
        out["required"] = list(out["properties"])
    return out


def nullable_fields(schema: dict[str, Any] | None = None) -> set[str]:
    """Tên thuộc tính mà schema gốc cho phép null ở đâu đó."""
    schema = schema or load_schema()
    names: set[str] = set()

    def allows_null(prop: dict[str, Any]) -> bool:
        t = prop.get("type")
        return (
            t == "null"
            or (isinstance(t, list) and "null" in t)
            or any(allows_null(a) for a in prop.get("oneOf", []) + prop.get("anyOf", []))
        )

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            for k, p in (node.get("properties") or {}).items():
                if isinstance(p, dict) and allows_null(p):
                    names.add(k)
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)

    walk(schema)
    return names


def drop_extra_nulls(value: Any, keep: set[str]) -> Any:
    if isinstance(value, list):
        return [drop_extra_nulls(x, keep) for x in value]
    if isinstance(value, dict):
        return {k: drop_extra_nulls(x, keep) for k, x in value.items() if x is not None or k in keep}
    return value


def output_schema(
    drop_fields: tuple[str, ...] = ("points", "tags", "source", "flags"),
    *,
    require_all: bool = True,
    schema: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Sinh schema gọn cho model (Content → mảng dòng string)."""
    src = copy.deepcopy(schema) if schema is not None else load_schema()
    src["$defs"][CONTENT_DEF] = {
        "type": "array",
        "items": {"type": "string"},
        "description": (
            "Các DÒNG nội dung, chép NGUYÊN VĂN và ĐẦY ĐỦ từng dòng của đề (không tóm tắt), "
            'mỗi phần tử một dòng; "" = dòng trống tách đoạn. Quy ước dòng: công thức $...$ / $$...$$, '
            "hàng bảng markdown |...|, hình [[image ...]]."
        ),
    }
    out = _convert(copy.deepcopy(src), src["$defs"], set(drop_fields))
    return _require_all(out) if require_all else out
