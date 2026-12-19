from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    DateTime,
    Index,
    Integer,
    String,
    UniqueConstraint,
    false,
    func,
    text,
    true,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class ServiceConfig(Base):
    """Cấu hình model, thinking và pipeline cho từng dịch vụ AI (không FK)."""

    __tablename__ = "service_configs"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )
    service_code: Mapped[str] = mapped_column(String(64), nullable=False)
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    public_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    description: Mapped[str | None] = mapped_column(String(300), nullable=True)
    tier: Mapped[str | None] = mapped_column(String(32), nullable=True)
    expose_to_client: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
        server_default=true(),
    )
    display_order: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        server_default=text("0"),
    )
    pipeline_type: Mapped[str] = mapped_column(String(32), nullable=False)
    # Tham chiếu logic tới providers.id; kiểm tra hợp lệ ở tầng service.
    provider_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        nullable=False,
        index=True,
    )
    model: Mapped[str] = mapped_column(String(128), nullable=False)
    default_thinking: Mapped[str | None] = mapped_column(String(32), nullable=True)
    is_default: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default=false(),
    )
    config: Mapped[dict[str, Any]] = mapped_column(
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

    __table_args__ = (
        UniqueConstraint(
            "service_code",
            "code",
            name="uq_service_configs_service_code_code",
        ),
        Index(
            "uq_service_configs_default_per_service",
            "service_code",
            unique=True,
            postgresql_where=text("is_default = true"),
        ),
        Index(
            "ix_service_configs_catalog",
            "service_code",
            "is_active",
            "expose_to_client",
            "display_order",
        ),
    )

    def __repr__(self) -> str:
        return (
            f"<ServiceConfig service={self.service_code!r} code={self.code!r} "
            f"model={self.model!r} default={self.is_default}>"
        )
