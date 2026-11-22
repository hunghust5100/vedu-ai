"""Redis Queue client sử dụng Simple List (RPUSH/BLPOP) và Retry Sorted Set cho webhook."""

from __future__ import annotations

import json
import time
import uuid
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from datetime import datetime, timezone

from redis.asyncio import Redis

from app.core.redis import (
    WEBHOOK_QUEUE_NAME,
    WEBHOOK_RETRY_ZSET_NAME,
    queue_name_for,
)

_PROMOTE_DUE_RETRIES_LUA = """
local items = redis.call('ZRANGEBYSCORE', KEYS[1], '-inf', ARGV[1], 'LIMIT', 0, tonumber(ARGV[2]))
for _, item in ipairs(items) do
    redis.call('ZREM', KEYS[1], item)
    redis.call('RPUSH', KEYS[2], item)
end
return #items
"""


@dataclass(slots=True)
class JobQueueMessage:
    """Thông điệp job được đẩy vào hàng đợi ai:queue:{service_code}."""

    job_id: uuid.UUID
    service_code: str
    enqueued_at: str | None = None

    def to_json(self) -> str:
        return json.dumps(
            {
                "job_id": str(self.job_id),
                "service_code": self.service_code,
                "enqueued_at": self.enqueued_at or datetime.now(timezone.utc).isoformat(),
            },
            separators=(",", ":"),
        )

    @classmethod
    def from_raw(cls, queue_key: str, raw: str) -> JobQueueMessage:
        inferred_service = queue_key.removeprefix("ai:queue:")
        stripped = raw.strip()
        if stripped.startswith("{"):
            data = json.loads(stripped)
            return cls(
                job_id=uuid.UUID(str(data["job_id"])),
                service_code=str(data.get("service_code") or inferred_service),
                enqueued_at=data.get("enqueued_at"),
            )
        return cls(
            job_id=uuid.UUID(stripped),
            service_code=inferred_service,
        )


@dataclass(slots=True)
class WebhookTaskMessage:
    """Thông điệp gửi/thử lại webhook nằm trong queue riêng ai:queue:webhook."""

    job_id: uuid.UUID
    webhook_id: uuid.UUID
    event: str
    attempt: int = 1
    enqueued_at: str | None = None

    def to_json(self) -> str:
        payload = asdict(self)
        payload["job_id"] = str(self.job_id)
        payload["webhook_id"] = str(self.webhook_id)
        payload["enqueued_at"] = self.enqueued_at or datetime.now(timezone.utc).isoformat()
        return json.dumps(payload, separators=(",", ":"))

    @classmethod
    def from_raw(cls, raw: str) -> WebhookTaskMessage:
        data = json.loads(raw)
        return cls(
            job_id=uuid.UUID(str(data["job_id"])),
            webhook_id=uuid.UUID(str(data["webhook_id"])),
            event=str(data["event"]),
            attempt=int(data.get("attempt", 1)),
            enqueued_at=data.get("enqueued_at"),
        )


class RedisQueueClient:
    """Giao tiếp Redis queue đơn giản (RPUSH/BLPOP) và ZSET delay retry cho webhook."""

    def __init__(self, redis: Redis) -> None:
        self.redis = redis
        self._rr_cursor = 0

    async def ping(self) -> bool:
        return bool(await self.redis.ping())

    async def enqueue_job(self, service_code: str, job_id: uuid.UUID) -> None:
        msg = JobQueueMessage(job_id=job_id, service_code=service_code)
        await self.redis.rpush(queue_name_for(service_code), msg.to_json())

    async def dequeue_job(
        self,
        service_codes: Sequence[str],
        *,
        timeout: int = 5,
    ) -> JobQueueMessage | None:
        codes = [code.strip() for code in service_codes if code and code.strip()]
        if not codes:
            return None

        # Xoay vòng thứ tự queue để tránh một dịch vụ bận chiếm hết lượt pop của dịch vụ khác.
        offset = self._rr_cursor % len(codes)
        ordered_codes = codes[offset:] + codes[:offset]
        self._rr_cursor = (self._rr_cursor + 1) % len(codes)

        keys = [queue_name_for(code) for code in ordered_codes]
        result = await self.redis.blpop(keys, timeout=timeout)
        if result is None:
            return None
        queue_key, raw = result
        return JobQueueMessage.from_raw(queue_key, raw)

    async def enqueue_webhook(self, task: WebhookTaskMessage) -> None:
        await self.redis.rpush(WEBHOOK_QUEUE_NAME, task.to_json())

    async def dequeue_webhook(self, *, timeout: int = 5) -> WebhookTaskMessage | None:
        result = await self.redis.blpop([WEBHOOK_QUEUE_NAME], timeout=timeout)
        if result is None:
            return None
        _, raw = result
        return WebhookTaskMessage.from_raw(raw)

    async def schedule_webhook_retry(
        self,
        task: WebhookTaskMessage,
        *,
        delay_seconds: float,
    ) -> float:
        due_ts = time.time() + max(0.0, delay_seconds)
        await self.redis.zadd(WEBHOOK_RETRY_ZSET_NAME, {task.to_json(): due_ts})
        return due_ts

    async def promote_due_webhook_retries(
        self,
        *,
        now_ts: float | None = None,
        limit: int = 50,
    ) -> int:
        cutoff = time.time() if now_ts is None else now_ts
        promoted = await self.redis.eval(
            _PROMOTE_DUE_RETRIES_LUA,
            2,
            WEBHOOK_RETRY_ZSET_NAME,
            WEBHOOK_QUEUE_NAME,
            str(cutoff),
            str(limit),
        )
        return int(promoted or 0)
