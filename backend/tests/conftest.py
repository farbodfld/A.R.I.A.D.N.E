import pytest

from ariadne.core import config as config_mod
from ariadne.core import crypto as crypto_mod
from ariadne.db import base as base_mod


@pytest.fixture(autouse=True)
def isolated_settings(tmp_path, monkeypatch):
    """Every test gets its own data folder and SQLite database, and no real .env values."""
    for var in list(__import__("os").environ):
        if var.startswith("ARIADNE_"):
            monkeypatch.delenv(var)
    monkeypatch.setenv("ARIADNE_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("ARIADNE_DATABASE_URL", f"sqlite:///{tmp_path / 'test.db'}")
    monkeypatch.setattr(config_mod.Settings, "model_config",
                        {**config_mod.Settings.model_config, "env_file": None})
    config_mod.get_settings.cache_clear()
    crypto_mod.get_cipher.cache_clear()
    base_mod._engine = base_mod._Session = None
    yield
    config_mod.get_settings.cache_clear()
    crypto_mod.get_cipher.cache_clear()
    base_mod._engine = base_mod._Session = None
