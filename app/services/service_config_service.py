"""Tầng Service quản trị cấu hình dịch vụ (ServiceConfig) và đổi nhanh model."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.enums import ProviderType
from app.models.provider import Provider
from app.models.service_config import ServiceConfig
from app.repositories import JobRepository, ProviderRepository, ServiceConfigRepository
from app.schemas.catalog import CatalogOptionResponse, CatalogServiceResponse
from app.schemas.service_config import (
    ServiceConfigCreate,
    ServiceConfigResponse,
    ServiceConfigUpdate,
    ServiceModelPatch,
)
from app.services import SERVICE_REGISTRY, get_service_metadata
from app.services.helpers import (
    merge_config_dict as _merge_config_dict,
    normalize_optional_text as _normalize_optional_text,
    require_non_empty as _require_non_empty,
)
from app.services.interfaces import IServiceConfigService

OCR_PIPELINE_PROVIDER_TYPES: dict[str, set[str]] = {
    "llm": {ProviderType.GEMINI.value, ProviderType.OPENAI_COMPATIBLE.value},
    "llama_parse": {ProviderType.GEMINI.value, ProviderType.OPENAI_COMPATIBLE.value},
    "parse_llm": {ProviderType.GEMINI.value, ProviderType.OPENAI_COMPATIBLE.value},
    "llama_extract": {ProviderType.LLAMACLOUD.value},
}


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

    async def _validate_config_refs(self, config_dict: dict[str, Any]) -> Provider | None:
        raw_parse_pid = config_dict.get("parse_provider_id")
        if raw_parse_pid is None or str(raw_parse_pid).strip() == "":
            return None
        try:
            parse_pid = UUID(str(raw_parse_pid).strip())
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Trường 'config.parse_provider_id' phải là UUID hợp lệ",
            ) from exc
        return await self._ensure_provider_exists(parse_pid, label="config.parse_provider_id")

    async def _validate_pipeline_and_provider(
        self,
        *,
        service_code: str,
        pipeline_type: str,
        provider: Provider,
        config_dict: dict[str, Any],
    ) -> None:
        parse_provider = await self._validate_config_refs(config_dict)
        if service_code.strip().lower() != "ocr":
            return

        pipeline_key = pipeline_type.strip().lower()
        allowed_types = OCR_PIPELINE_PROVIDER_TYPES.get(pipeline_key)
        if allowed_types is None:
            supported = ", ".join(sorted(OCR_PIPELINE_PROVIDER_TYPES))
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"Pipeline '{pipeline_type}' không hợp lệ cho dịch vụ 'ocr'. Hỗ trợ: {supported}",
            )
        if provider.provider_type not in allowed_types:
            expected = ", ".join(sorted(allowed_types))
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=(
                    f"Provider '{provider.code}' (loại '{provider.provider_type}') không tương thích với "
                    f"pipeline '{pipeline_type}'. Cần loại: {expected}"
                ),
            )
        if (
            pipeline_key in {"llama_parse", "parse_llm"}
            and parse_provider is not None
            and parse_provider.provider_type != ProviderType.LLAMACLOUD.value
        ):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=(
                    f"Provider LlamaParse '{parse_provider.code}' phải thuộc loại "
                    f"'{ProviderType.LLAMACLOUD.value}'"
                ),
            )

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
                ServiceConfig.display_order.asc(),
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
        await self._validate_pipeline_and_provider(
            service_code=payload.service_code,
            pipeline_type=payload.pipeline_type,
            provider=provider,
            config_dict=config_dict,
        )

        if payload.is_default:
            await self.config_repo.clear_default(payload.service_code)

        cfg = ServiceConfig(
            service_code=payload.service_code,
            code=payload.code,
            name=payload.name,
            public_name=_normalize_optional_text(payload.public_name),
            description=_normalize_optional_text(payload.description),
            tier=_normalize_optional_text(payload.tier),
            expose_to_client=bool(payload.expose_to_client),
            display_order=int(payload.display_order),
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
        if "public_name" in data:
            cfg.public_name = _normalize_optional_text(data["public_name"])
        if "description" in data:
            cfg.description = _normalize_optional_text(data["description"])
        if "tier" in data:
            cfg.tier = _normalize_optional_text(data["tier"])
        if "expose_to_client" in data:
            if data["expose_to_client"] is None:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail="Trường 'expose_to_client' không được null",
                )
            cfg.expose_to_client = bool(data["expose_to_client"])
        if "display_order" in data:
            if data["display_order"] is None:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail="Trường 'display_order' không được null",
                )
            cfg.display_order = int(data["display_order"])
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

        effective_provider = await self._ensure_provider_exists(cfg.provider_id)
        await self._validate_pipeline_and_provider(
            service_code=cfg.service_code,
            pipeline_type=cfg.pipeline_type,
            provider=effective_provider,
            config_dict=dict(cfg.config or {}),
        )

        await self.session.flush()
        await self.session.refresh(cfg)
        await self.session.commit()

        return ServiceConfigResponse.from_model(cfg, effective_provider)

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
            cfg.config = merged

        effective_provider = await self._ensure_provider_exists(cfg.provider_id)
        await self._validate_pipeline_and_provider(
            service_code=cfg.service_code,
            pipeline_type=cfg.pipeline_type,
            provider=effective_provider,
            config_dict=dict(cfg.config or {}),
        )

        await self.session.flush()
        await self.session.refresh(cfg)
        await self.session.commit()

        return ServiceConfigResponse.from_model(cfg, effective_provider)

    @staticmethod
    def _is_provider_ready(provider: Provider | None) -> bool:
        return provider is not None and bool(provider.is_active) and bool(provider.encrypted_api_key)

    @staticmethod
    def _extract_parse_provider_id(cfg: ServiceConfig) -> UUID | None:
        raw = (cfg.config or {}).get("parse_provider_id")
        if raw is None or str(raw).strip() == "":
            return None
        try:
            return UUID(str(raw).strip())
        except ValueError:
            return None

    async def _filter_ready_configs(self, configs: list[ServiceConfig]) -> list[ServiceConfig]:
        if not configs:
            return []
        provider_ids: list[UUID] = []
        for cfg in configs:
            provider_ids.append(cfg.provider_id)
            parse_pid = self._extract_parse_provider_id(cfg)
            if parse_pid is not None:
                provider_ids.append(parse_pid)

        provider_map = await self.provider_repo.get_map_by_ids(provider_ids)
        ready: list[ServiceConfig] = []
        for cfg in configs:
            if not self._is_provider_ready(provider_map.get(cfg.provider_id)):
                continue
            raw_parse = (cfg.config or {}).get("parse_provider_id")
            if raw_parse is not None and str(raw_parse).strip():
                parse_pid = self._extract_parse_provider_id(cfg)
                if parse_pid is None or not self._is_provider_ready(provider_map.get(parse_pid)):
                    continue
            ready.append(cfg)
        return ready

    @staticmethod
    def _build_catalog_service(
        service_code: str,
        configs: list[ServiceConfig],
    ) -> CatalogServiceResponse:
        meta = get_service_metadata(service_code)
        options = [CatalogOptionResponse.from_model(cfg) for cfg in configs]
        default_opt = next((opt.code for opt in options if opt.is_default), None)
        if default_opt is None and options:
            default_opt = options[0].code
        return CatalogServiceResponse(
            service_code=meta.service_code,
            name=meta.display_name,
            description=meta.description,
            supports_sync=meta.supports_sync,
            supports_async=meta.supports_async,
            input_modes=list(meta.input_modes),
            default_option_code=default_opt,
            options=options,
        )

    async def list_catalog_services(self) -> list[CatalogServiceResponse]:
        configs = await self.config_repo.list_public_catalog()
        ready_configs = await self._filter_ready_configs(configs)

        grouped: dict[str, list[ServiceConfig]] = {}
        for cfg in ready_configs:
            if cfg.service_code not in SERVICE_REGISTRY:
                continue
            grouped.setdefault(cfg.service_code, []).append(cfg)

        return [
            self._build_catalog_service(code, grouped[code])
            for code in sorted(grouped.keys())
        ]

    async def get_catalog_service(self, service_code: str) -> CatalogServiceResponse:
        cleaned = service_code.strip()
        if cleaned not in SERVICE_REGISTRY:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Dịch vụ '{cleaned}' chưa được đăng ký",
            )
        configs = await self.config_repo.list_public_catalog(service_code=cleaned)
        ready_configs = await self._filter_ready_configs(configs)
        if not ready_configs:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Dịch vụ '{cleaned}' hiện chưa có tùy chọn công khai nào sẵn sàng",
            )
        return self._build_catalog_service(cleaned, ready_configs)
