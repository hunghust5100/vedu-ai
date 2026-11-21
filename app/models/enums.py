"""Các hằng số Enum lưu dạng VARCHAR trong PostgreSQL (dễ mở rộng không cần ALTER TYPE)."""

from enum import StrEnum


class ProviderType(StrEnum):
    GEMINI = "gemini"
    OPENAI_COMPATIBLE = "openai_compatible"
    LLAMACLOUD = "llamacloud"


class JobStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


class WebhookStatus(StrEnum):
    PENDING = "pending"
    DELIVERED = "delivered"
    FAILED = "failed"


class JobLogStatus(StrEnum):
    OK = "ok"
    FAILED = "failed"
    RETRYING = "retrying"
