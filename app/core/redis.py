"""Khung kết nối Redis bất đồng bộ & quy ước tên queue theo service_code."""

from redis.asyncio import Redis

from app.core.config import settings

WEBHOOK_QUEUE_NAME = "ai:queue:webhook"
WEBHOOK_RETRY_ZSET_NAME = "ai:zset:webhook:retry"

_redis_client: Redis | None = None


def queue_name_for(service_code: str) -> str:
    return f"ai:queue:{service_code}"


def get_redis() -> Redis:
    global _redis_client
    if _redis_client is None:
        socket_timeout = max(30, settings.worker_poll_timeout_seconds + 15)
        _redis_client = Redis.from_url(
            settings.redis_url,
            decode_responses=True,
            socket_connect_timeout=5,
            socket_timeout=socket_timeout,
        )
    return _redis_client


async def close_redis() -> None:
    global _redis_client
    if _redis_client is not None:
        await _redis_client.aclose()
        _redis_client = None
