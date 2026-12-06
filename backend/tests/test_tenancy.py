"""Isolation between users. These tests guard every table, including ones added in later phases."""
import pytest
from sqlalchemy import ForeignKey, delete, func, select, update

from ariadne.accounts import secrets
from ariadne.db.base import Base
from ariadne.db.models import NON_TENANT_TABLES, User, UserSecret, UserSettings
from ariadne.db.tenancy import TenancyError, UserOwned, system_session, tenant_session


def test_every_table_is_user_scoped():
    """Every table except users and app_meta has user_id NOT NULL -> users.id ON DELETE CASCADE,
    and its class mixes in UserOwned (so the tenant filter applies to it)."""
    classes = {m.class_.__table__.name: m.class_ for m in Base.registry.mappers}
    for table in Base.metadata.sorted_tables:
        if table.name in NON_TENANT_TABLES:
            continue
        col = table.c.get("user_id")
        assert col is not None, f"{table.name} has no user_id"
        assert not col.nullable, f"{table.name}.user_id is nullable"
        fks = list(col.foreign_keys)
        assert fks and fks[0].target_fullname == "users.id", f"{table.name}.user_id is not a FK to users"
        assert fks[0].ondelete == "CASCADE", f"{table.name}.user_id has no ON DELETE CASCADE"
        assert issubclass(classes[table.name], UserOwned), f"{table.name} does not mix in UserOwned"


@pytest.fixture
def two(make_user):
    a, b = make_user(), make_user()
    for uid, key in ((a, "key-of-a"), (b, "key-of-b")):
        with tenant_session(uid) as s:
            secrets.set_secret(s, "anthropic_api_key", key)
    return a, b


def test_select_sees_only_own_rows(two):
    a, b = two
    with tenant_session(a) as s:
        rows = s.scalars(select(UserSecret)).all()
        assert [r.user_id for r in rows] == [a]
        assert s.scalar(select(func.count()).select_from(UserSecret)) == 1
        assert s.scalars(select(UserSettings)).one().user_id == a
        assert secrets.get_secret(s, "anthropic_api_key") == "key-of-a"


def test_get_by_id_of_other_user_returns_none(two):
    a, b = two
    with system_session() as s:
        b_secret = s.scalar(select(UserSecret.id).where(UserSecret.user_id == b))
    with tenant_session(a) as s:
        assert s.get(UserSecret, b_secret) is None
        assert s.get(User, b) is None                      # not even the other user's email
        assert [u.id for u in s.scalars(select(User))] == [a]


def test_joins_are_filtered(two):
    a, b = two
    with tenant_session(a) as s:
        rows = s.execute(select(User.id, UserSecret.user_id).join(UserSecret, UserSecret.user_id == User.id)).all()
        assert rows == [(a, a)]


def test_bulk_update_and_delete_touch_only_own_rows(two):
    a, b = two
    with tenant_session(a) as s:
        s.execute(update(UserSecret).values(ciphertext="x"))
        s.execute(delete(UserSettings))
    with tenant_session(b) as s:
        assert secrets.get_secret(s, "anthropic_api_key") == "key-of-b"
        assert s.scalars(select(UserSettings)).one()


def test_writing_another_users_row_is_refused(two):
    a, b = two
    with pytest.raises(TenancyError):
        with tenant_session(a) as s:
            s.add(UserSecret(user_id=b, kind="gmail_token", ciphertext="x"))
    with system_session() as s:
        b_settings = s.scalar(select(UserSettings).where(UserSettings.user_id == b))
    with pytest.raises(TenancyError):
        with tenant_session(a) as s:
            obj = s.merge(b_settings, load=False)
            obj.min_fit_score = 1
            s.flush()


def test_new_rows_get_the_session_user(make_user):
    a = make_user()
    with tenant_session(a) as s:
        s.add(UserSecret(kind="gmail_token", ciphertext="t"))
    with system_session() as s:
        assert s.scalar(select(UserSecret.user_id)) == a


def test_deleting_a_user_cascades(two):
    a, b = two
    with system_session() as s:
        s.delete(s.get(User, a))
    with system_session() as s:
        assert s.scalars(select(UserSecret.user_id)).all() == [b]
        assert s.scalars(select(UserSettings.user_id)).all() == [b]


def test_invalid_tenant_id():
    with pytest.raises(TenancyError):
        with tenant_session(0):
            pass
