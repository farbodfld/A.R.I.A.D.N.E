import os

import pytest
from fastapi.testclient import TestClient

from ariadne.core import config as config_mod
from ariadne.core import crypto as crypto_mod
from ariadne.db import base as base_mod


# Set TEST_POSTGRES_URL (an admin URL, e.g. postgresql+psycopg://postgres:pw@localhost:5432/postgres)
# to run every test against PostgreSQL instead of SQLite: each test gets its own database.
PG_ADMIN = os.environ.get("TEST_POSTGRES_URL")


def _pg_database():
    import uuid

    from sqlalchemy import create_engine, text
    from sqlalchemy.engine import make_url
    name = f"ariadne_test_{uuid.uuid4().hex[:12]}"
    admin = create_engine(PG_ADMIN, isolation_level="AUTOCOMMIT")
    with admin.connect() as c:
        c.execute(text(f'CREATE DATABASE "{name}"'))

    def drop():
        with admin.connect() as c:
            c.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
        admin.dispose()
    return make_url(PG_ADMIN).set(database=name).render_as_string(hide_password=False), drop


@pytest.fixture(autouse=True)
def isolated_settings(tmp_path, monkeypatch):
    """Every test gets its own data folder and database, and no real .env values."""
    for var in list(os.environ):
        if var.startswith("ARIADNE_"):
            monkeypatch.delenv(var)
    monkeypatch.setenv("ARIADNE_DATA_DIR", str(tmp_path / "data"))
    drop = None
    if PG_ADMIN:
        url, drop = _pg_database()
        monkeypatch.setenv("ARIADNE_DATABASE_URL", url)
    else:
        monkeypatch.setenv("ARIADNE_DATABASE_URL", f"sqlite:///{tmp_path / 'test.db'}")
    monkeypatch.setattr(config_mod.Settings, "model_config",
                        {**config_mod.Settings.model_config, "env_file": None})
    _reset()
    from ariadne.auth.throttle import login_throttle
    login_throttle._fails.clear()
    yield
    _reset()
    if drop:
        drop()


def _reset():
    config_mod.get_settings.cache_clear()
    crypto_mod.get_cipher.cache_clear()
    if base_mod._engine is not None:
        base_mod._engine.dispose()
    base_mod._engine = base_mod._Session = None


@pytest.fixture
def db():
    from ariadne.db.migrate import migrate
    migrate()
    return base_mod.get_engine()


HDR = {"X-Ariadne-Client": "test"}


@pytest.fixture
def make_client(db):
    """A fresh browser (own cookie jar) per call."""
    from ariadne.api.main import create_app
    app = create_app()
    clients = []

    def _make():
        c = TestClient(app, headers=HDR)
        clients.append(c)
        return c
    yield _make
    for c in clients:
        c.close()


@pytest.fixture
def make_user(db):
    """Create a user directly (bypasses the sign up policy). Returns the user id."""
    from ariadne.auth.passwords import hash_password
    from ariadne.db.models import User, UserSettings
    from ariadne.db.tenancy import system_session
    n = {"i": 0}

    def _make(email=None, password="correct horse battery"):
        n["i"] += 1
        with system_session() as s:
            u = User(email=email or f"user{n['i']}@example.org", password_hash=hash_password(password),
                     display_name=f"User {n['i']}", is_active=True)
            s.add(u)
            s.flush()
            s.add(UserSettings(user_id=u.id))
            return u.id
    return _make


def signup(client, email="a@example.org", password="correct horse battery", name="Ada"):
    return client.post("/api/auth/signup", json={"email": email, "password": password, "display_name": name})
