from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import Boolean, DateTime, String, Text, func, text, true
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.core.security import decrypt_secret, encrypt_secret, mask_key


class Provider(Base):
    """Nhà cung cấp AI và API Key đã mã hóa (dùng chung mọi AI service)."""

    __tablename__ = "providers"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )
    code: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    provider_type: Mapped[str] = mapped_column(String(32), nullable=False)
    base_url: Mapped[str | None] = mapped_column(String(512), nullable=True)
    encrypted_api_key: Mapped[str] = mapped_column(Text, nullable=False)
    key_hint: Mapped[str] = mapped_column(String(24), nullable=False)
    extra_config: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        nullable=False,
        default=dict,
        server_default=text("'{}'::jsonb"),
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
        server_default=true(),
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )

    def set_api_key(self, raw_key: str) -> None:
        cleaned = raw_key.strip()
        if not cleaned:
            raise ValueError("API key không được để trống")
        self.encrypted_api_key = encrypt_secret(cleaned)
        self.key_hint = mask_key(cleaned)

    def get_api_key(self) -> str:
        if not self.encrypted_api_key:
            raise ValueError(f"Provider '{self.code}' chưa được cấu hình API key")
        return decrypt_secret(self.encrypted_api_key)

    def __repr__(self) -> str:
        return f"<Provider code={self.code!r} type={self.provider_type!r} active={self.is_active}>"
