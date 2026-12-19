"""Các hàm tiện ích dùng chung giữa các Service."""

from __future__ import annotations

from typing import Any

from fastapi import HTTPException, status


def normalize_optional_text(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = value.strip()
    return cleaned or None


def require_non_empty(field_name: str, value: str | None) -> str:
    if value is None or not value.strip():
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Trường '{field_name}' không được để trống",
        )
    return value.strip()


def merge_config_dict(base: dict[str, Any] | None, patch: dict[str, Any] | None) -> dict[str, Any]:
    merged = dict(base or {})
    if not patch:
        return merged
    for key, value in patch.items():
        if key == "pricing" and isinstance(merged.get("pricing"), dict) and isinstance(value, dict):
            merged["pricing"] = {**merged["pricing"], **value}
        else:
            merged[key] = value
    return merged
