"""Service Registry cho kiến trúc Multi-AI-Service (OCR, Solve, Grading, ...)."""

from abc import ABC, abstractmethod
from typing import Any


class BaseAIService(ABC):
    service_code: str

    @abstractmethod
    async def execute(self, job_input: dict[str, Any], config: dict[str, Any]) -> dict[str, Any]:
        """Thực thi một job của AI service và trả về kết quả + thông tin usage."""


SERVICE_REGISTRY: dict[str, type[BaseAIService]] = {}


def register_service(cls: type[BaseAIService]) -> type[BaseAIService]:
    SERVICE_REGISTRY[cls.service_code] = cls
    return cls


def get_service_class(service_code: str) -> type[BaseAIService]:
    if service_code not in SERVICE_REGISTRY:
        raise KeyError(f"Service '{service_code}' chưa được đăng ký")
    return SERVICE_REGISTRY[service_code]
