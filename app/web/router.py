"""Router phục vụ giao diện quản trị Web UI (Jinja2) với metadata động từ hệ thống."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates

from app.core.config import settings
from app.models.enums import JobStatus, ProviderType, QualityTier, WebhookStatus
from app.models.webhook import DEFAULT_WEBHOOK_EVENTS
from app.providers.gemini import THINKING_LEVELS
from app.providers.llamacloud import (
    DEFAULT_EXTRACT_CREDITS_PER_PAGE,
    DEFAULT_PARSE_CREDITS_PER_PAGE,
)
from app.services import SERVICE_REGISTRY, get_service_metadata
from app.services.ocr.service import PIPELINE_MAP

WEB_DIR = Path(__file__).resolve().parent
TEMPLATES_DIR = WEB_DIR / "templates"
STATIC_DIR = WEB_DIR / "static"

templates = Jinja2Templates(directory=str(TEMPLATES_DIR))
router = APIRouter(include_in_schema=False)

_PREFERRED_PIPELINE_ORDER = ("llm", "llama_parse", "llama_extract")
_PIPELINE_PROVIDER_TYPES: dict[str, list[str]] = {
    "llm": [ProviderType.GEMINI.value, ProviderType.OPENAI_COMPATIBLE.value],
    "llama_parse": [ProviderType.GEMINI.value, ProviderType.OPENAI_COMPATIBLE.value],
    "llama_extract": [ProviderType.LLAMACLOUD.value],
}
_PREFERRED_THINKING_ORDER = ("0", "minimal", "low", "medium", "high")


def build_ui_meta() -> dict[str, Any]:
    """Tổng hợp metadata động từ Enum, Registry và Settings (không hard code ở frontend)."""
    discovered_pipelines = {cls.name for cls in PIPELINE_MAP.values() if cls.name}
    ordered_pipelines = [p for p in _PREFERRED_PIPELINE_ORDER if p in discovered_pipelines]
    extra_pipelines = sorted(discovered_pipelines - set(ordered_pipelines))
    canonical_pipelines = ordered_pipelines + extra_pipelines

    registered_services = sorted(SERVICE_REGISTRY.keys())
    service_catalog_meta: dict[str, dict[str, Any]] = {}
    for svc_code in registered_services:
        meta = get_service_metadata(svc_code)
        service_catalog_meta[svc_code] = {
            "display_name": meta.display_name,
            "description": meta.description,
            "input_modes": list(meta.input_modes),
        }

    thinking_levels = [
        lvl for lvl in _PREFERRED_THINKING_ORDER if lvl == "0" or lvl in THINKING_LEVELS
    ]

    return {
        "app_name": settings.app_name,
        "app_env": settings.app_env,
        "app_version": settings.app_version,
        "provider_types": [item.value for item in ProviderType],
        "quality_tiers": [item.value for item in QualityTier],
        "job_statuses": [item.value for item in JobStatus],
        "webhook_statuses": [item.value for item in WebhookStatus],
        "webhook_events": list(DEFAULT_WEBHOOK_EVENTS),
        "registered_services": registered_services,
        "service_catalog_meta": service_catalog_meta,
        "pipeline_types": canonical_pipelines,
        "pipeline_provider_types": _PIPELINE_PROVIDER_TYPES,
        "thinking_levels": thinking_levels,
        "llama_parse_tiers": list(DEFAULT_PARSE_CREDITS_PER_PAGE.keys()),
        "llama_extract_tiers": list(DEFAULT_EXTRACT_CREDITS_PER_PAGE.keys()),
        "llama_extract_targets": ["per_doc", "per_page"],
        "api_prefix": "/api/v1",
        "health_url": "/health",
        "docs_url": "/docs",
    }


@router.get("/", response_class=HTMLResponse)
async def admin_index(request: Request) -> HTMLResponse:
    now = datetime.now()
    return templates.TemplateResponse(
        request=request,
        name="index.html",
        context={
            "app_name": settings.app_name,
            "app_env": settings.app_env,
            "app_version": settings.app_version,
            "current_year": now.year,
            "ui_meta": build_ui_meta(),
        },
    )


@router.get("/admin")
async def admin_redirect() -> RedirectResponse:
    return RedirectResponse(url="/", status_code=307)
