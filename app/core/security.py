"""Khung bảo mật: mã hóa API Key lưu DB (Fernet), mask key_hint và ký HMAC webhook."""

import hashlib
import hmac

from cryptography.fernet import Fernet

from app.core.config import settings


def _fernet() -> Fernet:
    key = settings.encryption_master_key.strip()
    if not key:
        raise RuntimeError("ENCRYPTION_MASTER_KEY chưa được cấu hình trong .env")
    return Fernet(key.encode("utf-8"))


def encrypt_secret(plaintext: str) -> str:
    return _fernet().encrypt(plaintext.encode("utf-8")).decode("utf-8")


def decrypt_secret(ciphertext: str) -> str:
    return _fernet().decrypt(ciphertext.encode("utf-8")).decode("utf-8")


def mask_key(raw_key: str) -> str:
    s = raw_key.strip()
    if len(s) <= 8:
        return "*" * len(s)
    return f"{s[:4]}...{s[-4:]}"


def sign_webhook_payload(secret: str, body: bytes) -> str:
    digest = hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
    return f"sha256={digest}"
