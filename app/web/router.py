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
from app.services import SERVICE_REGISTRY
from app.services.ocr.service import PIPELINE_MAP

WEB_DIR = Path(__file__).resolve().parent
TEMPLATES_DIR = WEB_DIR / "templates"
STATIC_DIR = WEB_DIR / "static"

templates = Jinja2Templates(directory=str(TEMPLATES_DIR))
router = APIRouter(include_in_schema=False)


def build_ui_meta() -> dict[str, Any]:
    """Tổng hợp metadata động từ Enum, Registry và Settings (không hard code ở frontend)."""
    canonical_pipelines = sorted({cls.name for cls in PIPELINE_MAP.values() if cls.name})
    return {
        "app_name": settings.app_name,
        "app_env": settings.app_env,
        "app_version": settings.app_version,
        "provider_types": [item.value for item in ProviderType],
        "quality_tiers": [item.value for item in QualityTier],
        "job_statuses": [item.value for item in JobStatus],
        "webhook_statuses": [item.value for item in WebhookStatus],
        "webhook_events": list(DEFAULT_WEBHOOK_EVENTS),
        "registered_services": sorted(SERVICE_REGISTRY.keys()),
        "pipeline_types": canonical_pipelines,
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
