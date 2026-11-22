"""Tầng Service quản trị cấu hình dịch vụ (ServiceConfig) và đổi nhanh model."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.service_config import ServiceConfig
from app.repositories import JobRepository, ProviderRepository, ServiceConfigRepository
from app.schemas.service_config import (
    ServiceConfigCreate,
    ServiceConfigResponse,
    ServiceConfigUpdate,
    ServiceModelPatch,
)
from app.services.interfaces import IServiceConfigService


def _normalize_optional_text(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = value.strip()
    return cleaned or None


def _require_non_empty(field_name: str, value: str | None) -> str:
    if value is None or not value.strip():
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Trường '{field_name}' không được để trống",
        )
    return value.strip()


def _merge_config_dict(base: dict[str, Any] | None, patch: dict[str, Any]) -> dict[str, Any]:
    merged = dict(base or {})
    for key, value in patch.items():
        if key == "pricing" and isinstance(merged.get("pricing"), dict) and isinstance(value, dict):
            merged["pricing"] = {**merged["pricing"], **value}
        else:
            merged[key] = value
    return merged


class ServiceConfigService(IServiceConfigService):
    """Cài đặt nghiệp vụ quản trị service_configs (kiểm tra No-FK & partial unique default)."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.config_repo = ServiceConfigRepository(session)
        self.provider_repo = ProviderRepository(session)
        self.job_repo = JobRepository(session)

    async def _ensure_provider_exists(self, provider_id: UUID, *, label: str = "provider_id") -> Any:
        provider = await self.provider_repo.get_by_id(provider_id)
        if provider is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Không tìm thấy provider '{provider_id}' cho '{label}'",
            )
        return provider

    async def _validate_config_refs(self, config_dict: dict[str, Any]) -> None:
        raw_parse_pid = config_dict.get("parse_provider_id")
        if raw_parse_pid is None or str(raw_parse_pid).strip() == "":
            return
        try:
            parse_pid = UUID(str(raw_parse_pid).strip())
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Trường 'config.parse_provider_id' phải là UUID hợp lệ",
            ) from exc
        await self._ensure_provider_exists(parse_pid, label="config.parse_provider_id")

    async def _attach_providers(
        self,
        configs: list[ServiceConfig],
    ) -> list[ServiceConfigResponse]:
        if not configs:
            return []
        provider_map = await self.provider_repo.get_map_by_ids(c.provider_id for c in configs)
        return [
            ServiceConfigResponse.from_model(cfg, provider_map.get(cfg.provider_id))
            for cfg in configs
        ]

    async def list_configs(
        self,
        *,
        service_code: str | None = None,
        is_active: bool | None = None,
    ) -> list[ServiceConfigResponse]:
        conditions = []
        if service_code is not None and service_code.strip():
            conditions.append(ServiceConfig.service_code == service_code.strip())
        if is_active is not None:
            conditions.append(ServiceConfig.is_active.is_(is_active))

        configs = await self.config_repo.list(
            *conditions,
            order_by=[
                ServiceConfig.service_code.asc(),
                ServiceConfig.is_default.desc(),
                ServiceConfig.code.asc(),
            ],
        )
        return await self._attach_providers(configs)

    async def get_config(self, config_id: UUID) -> ServiceConfigResponse:
        cfg = await self.config_repo.get_by_id(config_id)
        if cfg is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Không tìm thấy service config '{config_id}'",
            )
        provider = await self.provider_repo.get_by_id(cfg.provider_id)
        return ServiceConfigResponse.from_model(cfg, provider)

    async def create_config(self, payload: ServiceConfigCreate) -> ServiceConfigResponse:
        existing = await self.config_repo.get_by_service_and_code(
            payload.service_code,
            payload.code,
        )
        if existing is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Cấu hình '{payload.service_code}/{payload.code}' đã tồn tại",
            )

        provider = await self._ensure_provider_exists(payload.provider_id)
        config_dict = dict(payload.config or {})
        await self._validate_config_refs(config_dict)

        if payload.is_default:
            await self.config_repo.clear_default(payload.service_code)

        cfg = ServiceConfig(
            service_code=payload.service_code,
            code=payload.code,
            name=payload.name,
            pipeline_type=payload.pipeline_type,
            provider_id=payload.provider_id,
            model=payload.model,
            default_thinking=_normalize_optional_text(payload.default_thinking),
            is_default=payload.is_default,
            config=config_dict,
            is_active=payload.is_active,
        )

        try:
            await self.config_repo.create(cfg)
            await self.session.commit()
        except IntegrityError as exc:
            await self.session.rollback()
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Xung đột dữ liệu khi tạo cấu hình '{payload.service_code}/{payload.code}'",
            ) from exc

        return ServiceConfigResponse.from_model(cfg, provider)

    async def update_config(
        self,
        config_id: UUID,
        payload: ServiceConfigUpdate,
    ) -> ServiceConfigResponse:
        cfg = await self.config_repo.get_by_id(config_id)
        if cfg is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Không tìm thấy service config '{config_id}'",
            )

        data = payload.model_dump(exclude_unset=True)
        if "name" in data:
            cfg.name = _require_non_empty("name", data["name"])
        if "pipeline_type" in data:
            cfg.pipeline_type = _require_non_empty("pipeline_type", data["pipeline_type"])
        if "model" in data:
            cfg.model = _require_non_empty("model", data["model"])
        if "provider_id" in data:
            if data["provider_id"] is None:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail="Trường 'provider_id' không được null",
                )
            await self._ensure_provider_exists(data["provider_id"])
            cfg.provider_id = data["provider_id"]
        if "default_thinking" in data:
            cfg.default_thinking = _normalize_optional_text(data["default_thinking"])
        if "config" in data:
            new_cfg = dict(data["config"] or {})
            await self._validate_config_refs(new_cfg)
            cfg.config = new_cfg
        if "is_active" in data:
            if data["is_active"] is None:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail="Trường 'is_active' không được null",
                )
            cfg.is_active = bool(data["is_active"])
        if "is_default" in data:
            if data["is_default"] is None:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail="Trường 'is_default' không được null",
                )
            want_default = bool(data["is_default"])
            if want_default and not cfg.is_default:
                await self.config_repo.clear_default(cfg.service_code, exclude_id=cfg.id)
            cfg.is_default = want_default

        await self.session.flush()
        await self.session.refresh(cfg)
        await self.session.commit()

        provider = await self.provider_repo.get_by_id(cfg.provider_id)
        return ServiceConfigResponse.from_model(cfg, provider)

    async def delete_config(self, config_id: UUID) -> None:
        cfg = await self.config_repo.get_by_id(config_id)
        if cfg is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Không tìm thấy service config '{config_id}'",
            )

        await self.job_repo.clear_service_config_ref(config_id)
        await self.config_repo.delete(cfg)
        await self.session.commit()

    async def list_by_service(
        self,
        service_code: str,
        *,
        active_only: bool = False,
    ) -> list[ServiceConfigResponse]:
        configs = await self.config_repo.list_by_service(
            service_code.strip(),
            active_only=active_only,
        )
        return await self._attach_providers(configs)

    async def patch_service_model(
        self,
        service_code: str,
        payload: ServiceModelPatch,
    ) -> ServiceConfigResponse:
        cleaned_service = service_code.strip()
        if payload.config_code is not None:
            code = _require_non_empty("config_code", payload.config_code)
            cfg = await self.config_repo.get_by_service_and_code(cleaned_service, code)
        else:
            cfg = await self.config_repo.get_default(cleaned_service, active_only=False)

        if cfg is None:
            target = (
                f"{cleaned_service}/{payload.config_code}"
                if payload.config_code is not None
                else f"{cleaned_service} (default)"
            )
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Không tìm thấy cấu hình '{target}'",
            )

        data = payload.model_dump(exclude_unset=True)
        if "provider_id" in data:
            if data["provider_id"] is None:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail="Trường 'provider_id' không được null",
                )
            await self._ensure_provider_exists(data["provider_id"])
            cfg.provider_id = data["provider_id"]
        if "model" in data:
            cfg.model = _require_non_empty("model", data["model"])
        if "default_thinking" in data:
            cfg.default_thinking = _normalize_optional_text(data["default_thinking"])
        if "config" in data and data["config"] is not None:
            merged = _merge_config_dict(cfg.config, data["config"])
            await self._validate_config_refs(merged)
            cfg.config = merged

        await self.session.flush()
        await self.session.refresh(cfg)
        await self.session.commit()

        provider = await self.provider_repo.get_by_id(cfg.provider_id)
        return ServiceConfigResponse.from_model(cfg, provider)
