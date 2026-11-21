from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, String, Text, func, text, true
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.core.security import decrypt_secret, encrypt_secret

DEFAULT_WEBHOOK_EVENTS: list[str] = ["job.completed", "job.failed"]


class Webhook(Base):
    """Cấu hình callback URL & secret HMAC gửi kết quả về Backend."""

    __tablename__ = "webhooks"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )
    service_code: Mapped[str | None] = mapped_column(
        String(64),
        nullable=True,
        index=True,
    )
    url: Mapped[str] = mapped_column(String(1024), nullable=False)
    encrypted_secret: Mapped[str | None] = mapped_column(Text, nullable=True)
    events: Mapped[list[str]] = mapped_column(
        JSONB,
        nullable=False,
        default=lambda: list(DEFAULT_WEBHOOK_EVENTS),
        server_default=text('\'["job.completed","job.failed"]\'::jsonb'),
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

    def set_secret(self, raw_secret: str | None) -> None:
        if raw_secret is None or not raw_secret.strip():
            self.encrypted_secret = None
            return
        self.encrypted_secret = encrypt_secret(raw_secret.strip())

    def get_secret(self) -> str | None:
        if not self.encrypted_secret:
            return None
        return decrypt_secret(self.encrypted_secret)

    def __repr__(self) -> str:
        return f"<Webhook service={self.service_code!r} url={self.url!r} active={self.is_active}>"
