from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from app.api.router import api_router
from app.core.config import settings
from app.core.database import engine
from app.core.http import close_http_client
from app.core.redis import close_redis
from app.core.storage import close_storage_client, get_storage_client
import app.services.ocr  # noqa: F401 - Đăng ký OCRService vào SERVICE_REGISTRY
from app.web import STATIC_DIR, router as web_router


@asynccontextmanager
async def lifespan(_app: FastAPI):
    storage = get_storage_client()
    if settings.s3_auto_create_bucket and storage.is_configured():
        await storage.ensure_bucket()
    yield
    await close_http_client()
    close_storage_client()
    await close_redis()
    await engine.dispose()


def create_app() -> FastAPI:
    app = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        debug=settings.debug,
        lifespan=lifespan,
    )

    configured_origins = settings.cors_origin_list
    if configured_origins:
        allow_origins = configured_origins
        allow_credentials = "*" not in configured_origins
    else:
        allow_origins = ["*"]
        allow_credentials = False

    app.add_middleware(
        CORSMiddleware,
        allow_origins=allow_origins,
        allow_credentials=allow_credentials,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
    app.include_router(web_router)
    app.include_router(api_router)
    return app


app = create_app()
