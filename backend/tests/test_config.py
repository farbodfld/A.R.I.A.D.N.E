import pytest
from pydantic import ValidationError

from ariadne.core.config import Profile, Settings


def test_default_profile_is_local_single():
    s = Settings()
    assert s.profile is Profile.LOCAL_SINGLE
    assert not s.multi_user and not s.secure_cookies


def test_local_multi_is_multi_user(monkeypatch):
    monkeypatch.setenv("ARIADNE_PROFILE", "local_multi")
    assert Settings().multi_user


def test_server_requires_keys_and_https(monkeypatch):
    monkeypatch.setenv("ARIADNE_PROFILE", "server")
    with pytest.raises(ValidationError, match="SECRET_KEYS"):
        Settings()
    monkeypatch.setenv("ARIADNE_SECRET_KEYS", "k")
    with pytest.raises(ValidationError, match="https"):
        Settings()
    monkeypatch.setenv("ARIADNE_WEB_ORIGIN", "https://ariadne.example.org")
    s = Settings()
    assert s.secure_cookies and s.multi_user


def test_webhook_needs_url(monkeypatch):
    monkeypatch.setenv("ARIADNE_TELEGRAM_MODE", "webhook")
    with pytest.raises(ValidationError, match="WEBHOOK_URL"):
        Settings()
