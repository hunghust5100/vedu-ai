"""Khung kết nối Redis bất đồng bộ & quy ước tên queue theo service_code."""

from redis.asyncio import Redis

from app.core.config import settings

_redis_client: Redis | None = None


def queue_name_for(service_code: str) -> str:
    return f"ai:queue:{service_code}"


def get_redis() -> Redis:
    global _redis_client
    if _redis_client is None:
        _redis_client = Redis.from_url(settings.redis_url, decode_responses=True)
    return _redis_client


async def close_redis() -> None:
    global _redis_client
    if _redis_client is not None:
        await _redis_client.aclose()
        _redis_client = None
