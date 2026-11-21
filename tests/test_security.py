from cryptography.fernet import Fernet
import pytest

from app.core.config import settings
from app.core.security import (
    decrypt_secret,
    encrypt_secret,
    mask_key,
    sign_webhook_payload,
)
from app.models import Provider, Webhook


def test_encrypt_decrypt_roundtrip(monkeypatch: pytest.MonkeyPatch):
    key = Fernet.generate_key().decode("utf-8")
    monkeypatch.setattr(settings, "encryption_master_key", key)

    secret = "AIzaSyExampleKey1234567890"
    ciphertext = encrypt_secret(secret)
    assert ciphertext != secret
    assert decrypt_secret(ciphertext) == secret


def test_encrypt_requires_master_key(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(settings, "encryption_master_key", "")
    with pytest.raises(RuntimeError, match="ENCRYPTION_MASTER_KEY"):
        encrypt_secret("secret")


def test_mask_key():
    assert mask_key("AIzaSy1234569f3K") == "AIza...9f3K"
    assert mask_key("short") == "*****"
    assert mask_key("12345678") == "********"


def test_sign_webhook_payload():
    sig = sign_webhook_payload("my-secret", b'{"event":"job.completed"}')
    assert sig.startswith("sha256=")
    assert len(sig) == len("sha256=") + 64
    assert sig == sign_webhook_payload("my-secret", b'{"event":"job.completed"}')


def test_provider_and_webhook_secret_helpers(monkeypatch: pytest.MonkeyPatch):
    key = Fernet.generate_key().decode("utf-8")
    monkeypatch.setattr(settings, "encryption_master_key", key)

    provider = Provider(
        code="gemini",
        name="Gemini",
        provider_type="gemini",
        encrypted_api_key="",
        key_hint="not-set",
    )
    with pytest.raises(ValueError, match="chưa được cấu hình API key"):
        provider.get_api_key()

    provider.set_api_key("  AIzaTestSecret9999  ")
    assert provider.key_hint == "AIza...9999"
    assert provider.get_api_key() == "AIzaTestSecret9999"

    webhook = Webhook(url="https://example.com/hook")
    webhook.set_secret("whsec_test_123")
    assert webhook.encrypted_secret is not None
    assert webhook.get_secret() == "whsec_test_123"

    webhook.set_secret(None)
    assert webhook.encrypted_secret is None
    assert webhook.get_secret() is None
