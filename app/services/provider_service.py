"""Tầng Service quản trị nhà cung cấp AI (Providers)."""

from __future__ import annotations

from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.provider import Provider
from app.repositories import ProviderRepository, ServiceConfigRepository
from app.schemas.provider import ProviderCreate, ProviderResponse, ProviderUpdate
from app.services.interfaces import IProviderService

KEY_HINT_NOT_SET = "not-set"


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


def _apply_api_key(provider: Provider, raw_key: str | None) -> None:
    if raw_key is None or not raw_key.strip():
        provider.encrypted_api_key = ""
        provider.key_hint = KEY_HINT_NOT_SET
        return
    try:
        provider.set_api_key(raw_key)
    except (RuntimeError, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Không thể mã hóa API key: {exc}",
        ) from exc


class ProviderService(IProviderService):
    """Cài đặt nghiệp vụ quản trị bảng providers (kèm kiểm tra No-FK)."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.provider_repo = ProviderRepository(session)
        self.config_repo = ServiceConfigRepository(session)

    async def list_providers(
        self,
        *,
        is_active: bool | None = None,
        provider_type: str | None = None,
    ) -> list[ProviderResponse]:
        conditions = []
        if is_active is not None:
            conditions.append(Provider.is_active.is_(is_active))
        if provider_type is not None and provider_type.strip():
            conditions.append(Provider.provider_type == provider_type.strip())

        providers = await self.provider_repo.list(
            *conditions,
            order_by=[Provider.code.asc()],
        )
        return [ProviderResponse.from_model(item) for item in providers]

    async def get_provider(self, provider_id: UUID) -> ProviderResponse:
        provider = await self.provider_repo.get_by_id(provider_id)
        if provider is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Không tìm thấy provider '{provider_id}'",
            )
        return ProviderResponse.from_model(provider)

    async def create_provider(self, payload: ProviderCreate) -> ProviderResponse:
        existing = await self.provider_repo.get_by_code(payload.code)
        if existing is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Provider code '{payload.code}' đã tồn tại",
            )

        provider = Provider(
            code=payload.code,
            name=payload.name,
            provider_type=payload.provider_type,
            base_url=_normalize_optional_text(payload.base_url),
            encrypted_api_key="",
            key_hint=KEY_HINT_NOT_SET,
            extra_config=dict(payload.extra_config or {}),
            is_active=payload.is_active,
        )
        _apply_api_key(provider, payload.api_key)

        try:
            await self.provider_repo.create(provider)
            await self.session.commit()
        except IntegrityError as exc:
            await self.session.rollback()
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Provider code '{payload.code}' đã tồn tại",
            ) from exc

        return ProviderResponse.from_model(provider)

    async def update_provider(
        self,
        provider_id: UUID,
        payload: ProviderUpdate,
    ) -> ProviderResponse:
        provider = await self.provider_repo.get_by_id(provider_id)
        if provider is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Không tìm thấy provider '{provider_id}'",
            )

        data = payload.model_dump(exclude_unset=True)
        if "name" in data:
            provider.name = _require_non_empty("name", data["name"])
        if "provider_type" in data:
            provider.provider_type = _require_non_empty("provider_type", data["provider_type"])
        if "base_url" in data:
            provider.base_url = _normalize_optional_text(data["base_url"])
        if "extra_config" in data:
            provider.extra_config = dict(data["extra_config"] or {})
        if "is_active" in data:
            if data["is_active"] is None:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail="Trường 'is_active' không được null",
                )
            provider.is_active = bool(data["is_active"])
        if "api_key" in data:
            _apply_api_key(provider, data["api_key"])

        await self.session.flush()
        await self.session.refresh(provider)
        await self.session.commit()
        return ProviderResponse.from_model(provider)

    async def delete_provider(self, provider_id: UUID) -> None:
        provider = await self.provider_repo.get_by_id(provider_id)
        if provider is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Không tìm thấy provider '{provider_id}'",
            )

        if await self.config_repo.exists_for_provider(provider_id):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    f"Không thể xóa provider '{provider.code}' "
                    "vì vẫn còn service_configs đang tham chiếu"
                ),
            )

        await self.provider_repo.delete(provider)
        await self.session.commit()
