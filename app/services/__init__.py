"""Service Registry cho kiến trúc Multi-AI-Service và các Service Interfaces."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Mapping
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from app.models.enums import JobLogStatus
from app.services.interfaces import (
    IJobService,
    IOutboxService,
    IProviderService,
    IServiceConfigService,
    IWebhookService,
)


@dataclass(slots=True)
class StepLogData:
    """Thông tin log của một bước xử lý bên trong dịch vụ AI."""

    step: str
    status: str = JobLogStatus.OK.value
    attempt: int = 1
    duration_ms: int | None = None
    tokens_in: int = 0
    tokens_out: int = 0
    credits: Decimal = Decimal("0")
    cost_usd: Decimal = Decimal("0")
    detail: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class ServiceExecutionResult:
    """Kết quả chuẩn hóa từ BaseAIService.execute()."""

    output: dict[str, Any]
    model: str | None = None
    input_tokens: int = 0
    output_tokens: int = 0
    cached_tokens: int = 0
    credits: Decimal = Decimal("0")
    cost_usd: Decimal = Decimal("0")
    usage_meta: dict[str, Any] = field(default_factory=dict)
    step_logs: list[StepLogData] = field(default_factory=list)


def _to_decimal(value: Any) -> Decimal:
    if value is None:
        return Decimal("0")
    if isinstance(value, Decimal):
        return value
    return Decimal(str(value))


def normalize_service_result(
    raw: ServiceExecutionResult | Mapping[str, Any],
) -> ServiceExecutionResult:
    """Chuẩn hóa dữ liệu trả về từ BaseAIService.execute() sang ServiceExecutionResult."""
    if isinstance(raw, ServiceExecutionResult):
        return raw
    if not isinstance(raw, Mapping):
        raise TypeError(
            f"BaseAIService.execute() phải trả về ServiceExecutionResult hoặc dict, nhận {type(raw).__name__}"
        )

    envelope_keys = {
        "output",
        "model",
        "input_tokens",
        "output_tokens",
        "cached_tokens",
        "credits",
        "cost_usd",
        "usage_meta",
        "step_logs",
    }
    if "output" in raw and isinstance(raw["output"], Mapping) and set(raw.keys()).issubset(envelope_keys):
        step_logs: list[StepLogData] = []
        for item in raw.get("step_logs") or []:
            if isinstance(item, StepLogData):
                step_logs.append(item)
            elif isinstance(item, Mapping):
                step_logs.append(
                    StepLogData(
                        step=str(item.get("step", "execute")),
                        status=str(item.get("status", JobLogStatus.OK.value)),
                        attempt=int(item.get("attempt", 1)),
                        duration_ms=item.get("duration_ms"),
                        tokens_in=int(item.get("tokens_in", 0)),
                        tokens_out=int(item.get("tokens_out", 0)),
                        credits=_to_decimal(item.get("credits")),
                        cost_usd=_to_decimal(item.get("cost_usd")),
                        detail=dict(item.get("detail") or {}),
                    )
                )
        return ServiceExecutionResult(
            output=dict(raw["output"]),
            model=raw.get("model"),
            input_tokens=int(raw.get("input_tokens", 0)),
            output_tokens=int(raw.get("output_tokens", 0)),
            cached_tokens=int(raw.get("cached_tokens", 0)),
            credits=_to_decimal(raw.get("credits")),
            cost_usd=_to_decimal(raw.get("cost_usd")),
            usage_meta=dict(raw.get("usage_meta") or {}),
            step_logs=step_logs,
        )

    return ServiceExecutionResult(output=dict(raw))


@dataclass(frozen=True, slots=True)
class ServiceMetadata:
    """Metadata hướng khách hàng/backend cho một dịch vụ AI đã đăng ký."""

    service_code: str
    display_name: str
    description: str
    supports_sync: bool = True
    supports_async: bool = True
    input_modes: tuple[str, ...] = ()


class BaseAIService(ABC):
    service_code: str
    display_name: str = ""
    description: str = ""
    supports_sync: bool = True
    supports_async: bool = True
    input_modes: tuple[str, ...] = ()

    @abstractmethod
    async def execute(
        self,
        job_input: dict[str, Any],
        config: dict[str, Any],
    ) -> ServiceExecutionResult | dict[str, Any]:
        """Thực thi một job của AI service và trả về kết quả + thông tin usage."""


SERVICE_REGISTRY: dict[str, type[BaseAIService]] = {}


def register_service(cls: type[BaseAIService]) -> type[BaseAIService]:
    SERVICE_REGISTRY[cls.service_code] = cls
    return cls


def get_service_class(service_code: str) -> type[BaseAIService]:
    if service_code not in SERVICE_REGISTRY:
        raise KeyError(f"Service '{service_code}' chưa được đăng ký")
    return SERVICE_REGISTRY[service_code]


def get_service_metadata(service_code: str) -> ServiceMetadata:
    """Đọc metadata chuẩn hóa của một dịch vụ trong SERVICE_REGISTRY."""
    cls = get_service_class(service_code)
    display_name = (cls.display_name or "").strip() or service_code.upper()
    description = (cls.description or "").strip()
    return ServiceMetadata(
        service_code=service_code,
        display_name=display_name,
        description=description,
        supports_sync=bool(cls.supports_sync),
        supports_async=bool(cls.supports_async),
        input_modes=tuple(cls.input_modes or ()),
    )


__all__ = [
    "BaseAIService",
    "IJobService",
    "IOutboxService",
    "IProviderService",
    "IServiceConfigService",
    "IWebhookService",
    "SERVICE_REGISTRY",
    "ServiceExecutionResult",
    "ServiceMetadata",
    "StepLogData",
    "get_service_class",
    "get_service_metadata",
    "normalize_service_result",
    "register_service",
]
