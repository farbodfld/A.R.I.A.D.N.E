"""Browser sessions: a random token in an HttpOnly cookie; the database keeps only its SHA-256."""
import hashlib
import secrets
from datetime import timedelta

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from ariadne.core.config import get_settings
from ariadne.core.timeutil import as_utc, utcnow
from ariadne.db.models import AuthSession, User

COOKIE_NAME = "ariadne_session"
RENEW_AFTER = timedelta(days=1)


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode("ascii")).hexdigest()


def create(s: Session, user: User, user_agent: str | None = None) -> str:
    """Runs in a system session (the user is not signed in yet)."""
    token = secrets.token_urlsafe(32)
    now = utcnow()
    s.add(AuthSession(user_id=user.id, token_hash=_hash(token), created_at=now, last_seen_at=now,
                      expires_at=now + timedelta(days=get_settings().session_days),
                      user_agent=(user_agent or "")[:255] or None))
    s.flush()
    return token


def resolve(s: Session, token: str | None) -> User | None:
    """The signed in user for a cookie token, or None. Expired sessions are removed."""
    if not token or len(token) > 128:
        return None
    row = s.scalar(select(AuthSession).where(AuthSession.token_hash == _hash(token)))
    if row is None:
        return None
    now = utcnow()
    if as_utc(row.expires_at) <= now:
        s.delete(row)
        return None
    user = s.get(User, row.user_id)
    if user is None or not user.is_active:
        return None
    if now - as_utc(row.last_seen_at) > RENEW_AFTER:
        row.last_seen_at = now
        row.expires_at = now + timedelta(days=get_settings().session_days)
    return user


def revoke(s: Session, token: str | None) -> None:
    if token:
        s.execute(delete(AuthSession).where(AuthSession.token_hash == _hash(token)))


def revoke_all(s: Session, user_id: int) -> None:
    s.execute(delete(AuthSession).where(AuthSession.user_id == user_id))
