import pytest
from sqlalchemy import select

from ariadne.accounts import secrets
from ariadne.db.models import UserSecret
from ariadne.db.tenancy import TenancyError, system_session, tenant_session


def test_round_trip_and_encrypted_at_rest(make_user):
    uid = make_user()
    with tenant_session(uid) as s:
        assert not secrets.has_secret(s, "anthropic_api_key")
        secrets.set_secret(s, "anthropic_api_key", "sk-ant-secret-value")
        secrets.set_secret(s, "anthropic_api_key", "sk-ant-new-value")      # replaces
        assert secrets.get_secret(s, "anthropic_api_key") == "sk-ant-new-value"
    with system_session() as s:
        rows = s.scalars(select(UserSecret)).all()
        assert len(rows) == 1 and "sk-ant" not in rows[0].ciphertext
    with tenant_session(uid) as s:
        secrets.delete_secret(s, "anthropic_api_key")
        assert secrets.get_secret(s, "anthropic_api_key") is None


def test_only_in_tenant_session(make_user):
    make_user()
    with system_session() as s:
        with pytest.raises(TenancyError):
            secrets.get_secret(s, "anthropic_api_key")


def test_unknown_kind(make_user):
    uid = make_user()
    with tenant_session(uid) as s:
        with pytest.raises(ValueError):
            secrets.set_secret(s, "password", "x")
