"""Endpoint kiểm tra tình trạng sống (liveness) và sẵn sàng (readiness)."""

from __future__ import annotations

from fastapi import APIRouter, status
from fastapi.responses import JSONResponse
from sqlalchemy import text

from app.core.config import settings
from app.core.database import AsyncSessionLocal
from app.core.redis import get_redis
from app.core.storage import get_storage_client

router = APIRouter(tags=["health"])


@router.get("/health")
async def health_check() -> dict[str, str]:
    return {
        "status": "ok",
        "service": settings.app_name,
        "env": settings.app_env,
        "version": settings.app_version,
    }


@router.get("/ready")
async def readiness_check() -> JSONResponse:
    checks: dict[str, str] = {}

    try:
        async with AsyncSessionLocal() as session:
            await session.execute(text("SELECT 1"))
        checks["database"] = "ok"
    except Exception:
        checks["database"] = "error"

    try:
        pong = await get_redis().ping()
        checks["redis"] = "ok" if pong else "error"
    except Exception:
        checks["redis"] = "error"

    storage = get_storage_client()
    if storage.is_configured():
        checks["s3"] = "ok" if await storage.check_ready() else "error"
    else:
        checks["s3"] = "unconfigured"

    is_ready = (
        checks["database"] == "ok"
        and checks["redis"] == "ok"
        and checks["s3"] in {"ok", "unconfigured"}
    )
    payload = {
        "status": "ready" if is_ready else "not_ready",
        "service": settings.app_name,
        "version": settings.app_version,
        "checks": checks,
    }
    return JSONResponse(
        content=payload,
        status_code=status.HTTP_200_OK if is_ready else status.HTTP_503_SERVICE_UNAVAILABLE,
    )
