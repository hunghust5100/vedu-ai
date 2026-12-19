from fastapi import APIRouter, Depends

from app.api.deps import require_admin_api_key
from app.api.v1 import health, jobs, outbox, providers, service_configs, webhooks

api_router = APIRouter()
api_router.include_router(health.router)

v1_router = APIRouter(
    prefix="/api/v1",
    dependencies=[Depends(require_admin_api_key)],
)
v1_router.include_router(providers.router)
v1_router.include_router(service_configs.router)
v1_router.include_router(webhooks.router)
v1_router.include_router(jobs.router)
v1_router.include_router(outbox.router)

api_router.include_router(v1_router)
