"""Ghép kết quả nhiều đoạn trang liên tiếp thành một đề thi hoàn chỉnh và đánh lại ID."""

from __future__ import annotations

import copy
from typing import Any


def _norm_label(value: Any) -> str:
    return " ".join(str(value or "").upper().replace(".", " ").split())


def _as_list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else ([] if value is None else [value])


def _merge_keyed(a: Any, b: Any, key: str) -> list[dict[str, Any]]:
    out = {x.get(key): x for x in _as_list(a) if isinstance(x, dict)}
    for item in _as_list(b):
        if isinstance(item, dict) and (item.get(key) not in out or not out[item.get(key)].get("content")):
            out[item.get(key)] = item
    return list(out.values())


def merge_question(a: dict[str, Any], b: dict[str, Any]) -> dict[str, Any]:
    q = copy.deepcopy(a)
    a_content = _as_list(a.get("content"))
    q["content"] = a_content + [blk for blk in _as_list(b.get("content")) if blk not in a_content]
    for field, key in (("options", "key"), ("statements", "key"), ("parts", "label")):
        if a.get(field) or b.get(field):
            q[field] = _merge_keyed(a.get(field), b.get(field), key)
    if a.get("solution") or b.get("solution"):
        q["solution"] = _as_list(a.get("solution")) + _as_list(b.get("solution"))
    if not q.get("answer") and b.get("answer"):
        q["answer"] = b["answer"]
    return q


def _merge_items(a: Any, b: Any) -> list[Any]:
    left, right = list(_as_list(a)), list(_as_list(b))
    if left and right and isinstance(left[-1], dict) and isinstance(right[0], dict):
        x, y = left[-1], right[0]
        if (
            x.get("type") == "group"
            and y.get("type") == "group"
            and (_norm_label(x.get("label")) == _norm_label(y.get("label")) or not y.get("label"))
        ):
            grp = copy.deepcopy(x)
            grp["questions"] = _merge_items(x.get("questions"), y.get("questions"))
            return left[:-1] + [grp] + right[1:]
        if x.get("type") == "group" and y.get("type") != "group" and x.get("questions"):
            last = x["questions"][-1]
            if isinstance(last, dict) and str(last.get("number")) == str(y.get("number")):
                grp = copy.deepcopy(x)
                grp["questions"][-1] = merge_question(last, y)
                return left[:-1] + [grp] + right[1:]
        if (
            x.get("type") != "group"
            and y.get("type") != "group"
            and str(x.get("number")) == str(y.get("number"))
        ):
            return left[:-1] + [merge_question(x, y)] + right[1:]
    return left + right


def merge_exams(parts: list[dict[str, Any]]) -> dict[str, Any]:
    valid_parts = [p for p in parts if isinstance(p, dict)]
    if not valid_parts:
        return {"meta": {"title": "", "totalQuestions": 0}, "sections": []}
    exam = copy.deepcopy(valid_parts[0])
    exam["sections"] = [s for s in _as_list(exam.get("sections")) if isinstance(s, dict)]
    for part in valid_parts[1:]:
        meta = exam.setdefault("meta", {})
        for k, v in (part.get("meta") or {}).items():
            if meta.get(k) in (None, "", []) and v not in (None, "", []):
                meta[k] = v
        secs = [s for s in _as_list(part.get("sections")) if isinstance(s, dict)]
        if secs and exam["sections"]:
            last, first = exam["sections"][-1], secs[0]
            if not first.get("label") or _norm_label(first.get("label")) == _norm_label(
                last.get("label")
            ):
                last["items"] = _merge_items(last.get("items"), first.get("items"))
                if not last.get("introduction") and first.get("introduction"):
                    last["introduction"] = first["introduction"]
                secs = secs[1:]
        exam["sections"] += secs
        if part.get("closing"):
            exam["closing"] = part["closing"]
    return renumber(exam)


def renumber(exam: dict[str, Any]) -> dict[str, Any]:
    """Đánh lại id duy nhất (`p1`, `p1-q1`, `p1-g1`...) và `meta.totalQuestions`."""
    total = 0
    for si, section in enumerate(exam.get("sections") or [], 1):
        if not isinstance(section, dict):
            continue
        section["id"] = f"p{si}"
        qn = 0
        gn = 0
        for item in _as_list(section.get("items")):
            if not isinstance(item, dict):
                continue
            if item.get("type") == "group":
                gn += 1
                item["id"] = f"p{si}-g{gn}"
                qs = [q for q in _as_list(item.get("questions")) if isinstance(q, dict)]
            else:
                qs = [item]
            for q in qs:
                qn += 1
                q["id"] = f"p{si}-q{qn}"
            total += len(qs)
    if isinstance(exam.get("meta"), dict):
        exam["meta"]["totalQuestions"] = total
    return exam
