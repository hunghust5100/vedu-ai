"""Các FastAPI dependencies dùng chung cho tầng Controller."""

from __future__ import annotations

import hmac

from fastapi import Depends, HTTPException, status
from fastapi.security import APIKeyHeader, HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import get_db
from app.core.redis import get_redis
from app.services.interfaces import (
    IJobService,
    IOutboxService,
    IProviderService,
    IServiceConfigService,
    IWebhookService,
)
from app.services.job_service import JobService
from app.services.outbox_service import OutboxService
from app.services.provider_service import ProviderService
from app.services.service_config_service import ServiceConfigService
from app.services.webhook_service import WebhookService
from app.workers.queue import RedisQueueClient

_api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)
_bearer_scheme = HTTPBearer(auto_error=False)


def _extract_api_token(
    x_api_key: str | None,
    bearer: HTTPAuthorizationCredentials | None,
) -> str:
    if x_api_key is not None:
        return x_api_key.strip()
    if bearer is not None:
        return bearer.credentials.strip()
    return ""


def require_admin_api_key(
    x_api_key: str | None = Depends(_api_key_header),
    bearer: HTTPAuthorizationCredentials | None = Depends(_bearer_scheme),
) -> str:
    """Xác thực ADMIN_API_KEY qua header X-API-Key hoặc Authorization: Bearer."""
    expected = settings.admin_api_key.strip()
    if not expected:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="ADMIN_API_KEY chưa được cấu hình",
        )

    token = _extract_api_token(x_api_key, bearer)
    if not token or not hmac.compare_digest(token, expected):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing API key",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return token


def require_client_or_admin_api_key(
    x_api_key: str | None = Depends(_api_key_header),
    bearer: HTTPAuthorizationCredentials | None = Depends(_bearer_scheme),
) -> str:
    """Xác thực CLIENT_API_KEY hoặc ADMIN_API_KEY, trả về role ('client' | 'admin')."""
    admin_expected = settings.admin_api_key.strip()
    client_expected = settings.client_api_key.strip()
    if not admin_expected and not client_expected:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="ADMIN_API_KEY chưa được cấu hình",
        )

    token = _extract_api_token(x_api_key, bearer)
    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing API key",
            headers={"WWW-Authenticate": "Bearer"},
        )
    if admin_expected and hmac.compare_digest(token, admin_expected):
        return "admin"
    if client_expected and hmac.compare_digest(token, client_expected):
        return "client"

    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Invalid or missing API key",
        headers={"WWW-Authenticate": "Bearer"},
    )


def get_queue_client() -> RedisQueueClient:
    """Dependency cung cấp RedisQueueClient."""
    return RedisQueueClient(get_redis())


def get_provider_service(
    session: AsyncSession = Depends(get_db),
) -> IProviderService:
    """Dependency cung cấp ProviderService gắn với AsyncSession hiện tại."""
    return ProviderService(session)


def get_service_config_service(
    session: AsyncSession = Depends(get_db),
) -> IServiceConfigService:
    """Dependency cung cấp ServiceConfigService gắn với AsyncSession hiện tại."""
    return ServiceConfigService(session)


def get_webhook_service(
    session: AsyncSession = Depends(get_db),
) -> IWebhookService:
    """Dependency cung cấp WebhookService gắn với AsyncSession hiện tại."""
    return WebhookService(session)


def get_job_service(
    session: AsyncSession = Depends(get_db),
    queue_client: RedisQueueClient = Depends(get_queue_client),
) -> IJobService:
    """Dependency cung cấp JobService gắn với AsyncSession và RedisQueueClient."""
    return JobService(session, queue_client=queue_client)


def get_outbox_service(
    session: AsyncSession = Depends(get_db),
) -> IOutboxService:
    """Dependency cung cấp OutboxService gắn với AsyncSession hiện tại."""
    return OutboxService(session)
