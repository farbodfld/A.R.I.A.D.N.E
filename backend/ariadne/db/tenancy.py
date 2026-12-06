"""Tenant isolation: one user never sees or changes another user's rows.

Every table that holds user data mixes in `UserOwned` (a NOT NULL `user_id` with ON DELETE
CASCADE). Code that works for a user opens a *tenant session* with `tenant_session(user_id)`:

* reads: every ORM SELECT, UPDATE and DELETE in that session gets `user_id = :uid` added for
  every UserOwned entity (and `id = :uid` for users), including joins and relationship loads
  (with_loader_criteria). Raw SQL text and Core table selects are not filtered: never use them
  for user data;
* writes: new rows get the session's user id automatically, and flushing a row that belongs to
  another user raises TenancyError.

Install-wide work (sign up, login lookup, the scheduler deciding whose chain to run) uses a
*system session* (`system_session()`), which has no filter. Repositories and services take a
tenant session wherever user data is involved; tests/test_tenancy.py checks every table.
"""
from contextlib import contextmanager

from sqlalchemy import ForeignKey, event
from sqlalchemy.orm import ORMExecuteState, Session, declared_attr, mapped_column, with_loader_criteria

from ariadne.db.base import get_engine, new_session

TENANT_KEY = "ariadne_user_id"


class TenancyError(RuntimeError):
    pass


class UserOwned:
    """Mixin for every table with user data."""

    @declared_attr
    def user_id(cls):
        return mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False)


def current_tenant(session: Session) -> int | None:
    return session.info.get(TENANT_KEY)


@event.listens_for(Session, "do_orm_execute")
def _filter_by_tenant(state: ORMExecuteState):
    uid = state.session.info.get(TENANT_KEY)
    if uid is None or state.is_column_load:
        return
    if state.is_select or state.is_update or state.is_delete:
        from ariadne.db.models import User
        state.statement = state.statement.options(
            with_loader_criteria(UserOwned, lambda cls: cls.user_id == uid, include_aliases=True),
            with_loader_criteria(User, lambda cls: cls.id == uid, include_aliases=True))


@event.listens_for(Session, "before_flush")
def _guard_writes(session: Session, _ctx, _instances):
    uid = session.info.get(TENANT_KEY)
    if uid is None:
        return
    for obj in session.new:
        if isinstance(obj, UserOwned):
            if obj.user_id is None:
                obj.user_id = uid
            elif obj.user_id != uid:
                raise TenancyError(f"{type(obj).__name__} for user {obj.user_id} in a session of user {uid}")
    for obj in list(session.dirty) + list(session.deleted):
        if isinstance(obj, UserOwned) and obj.user_id != uid:
            raise TenancyError(f"{type(obj).__name__} of user {obj.user_id} changed in a session of user {uid}")
    from ariadne.db.models import User
    for obj in list(session.new) + list(session.dirty) + list(session.deleted):
        if isinstance(obj, User) and obj.id != uid:
            raise TenancyError("a tenant session may only change its own user row")


def open_tenant_session(user_id: int) -> Session:
    if not isinstance(user_id, int) or user_id <= 0:
        raise TenancyError("invalid user id")
    s = new_session()
    s.info[TENANT_KEY] = user_id
    return s


@contextmanager
def tenant_session(user_id: int):
    s = open_tenant_session(user_id)
    try:
        yield s
        s.commit()
    except Exception:
        s.rollback()
        raise
    finally:
        s.close()


@contextmanager
def system_session():
    get_engine()
    s = new_session()
    try:
        yield s
        s.commit()
    except Exception:
        s.rollback()
        raise
    finally:
        s.close()
