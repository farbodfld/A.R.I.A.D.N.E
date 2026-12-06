"""Linking a Telegram chat to an ARIADNE account with a one time code from the web app."""
import secrets as pysecrets
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from ariadne.core.timeutil import as_utc, utcnow
from ariadne.db.models import Notification, TelegramLink
from ariadne.db.tenancy import TenancyError, current_tenant

CODE_TTL = timedelta(minutes=15)
_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


class LinkError(ValueError):
    pass


def get(s: Session) -> TelegramLink | None:
    if current_tenant(s) is None:
        raise TenancyError("telegram links are read in a tenant session")
    return s.scalar(select(TelegramLink))


def new_code(s: Session) -> str:
    """Tenant session. A fresh code, valid 15 minutes; any older code stops working."""
    row = get(s) or TelegramLink()
    if row.id is None:
        s.add(row)
    row.link_code = "".join(pysecrets.choice(_ALPHABET) for _ in range(8))
    row.code_expires_at = utcnow() + CODE_TTL
    s.flush()
    return row.link_code


def unlink(s: Session) -> None:
    row = get(s)
    if row:
        row.chat_id, row.linked_at, row.editing_draft_id, row.stage = None, None, None, None
        s.flush()


def link_chat(s: Session, code: str, chat_id: int) -> int:
    """System session (the chat is not linked to anyone yet). -> the user id now linked."""
    code = (code or "").strip().upper()
    row = s.scalar(select(TelegramLink).where(TelegramLink.link_code == code)) if code else None
    if row is None or row.code_expires_at is None or as_utc(row.code_expires_at) < utcnow():
        raise LinkError("This link code is not valid or has expired. Make a new one in ARIADNE: Settings, Telegram.")
    other = s.scalar(select(TelegramLink).where(TelegramLink.chat_id == chat_id))
    if other is not None and other.user_id != row.user_id:
        raise LinkError("This Telegram chat is already linked to another ARIADNE account. Send /unlink there first.")
    row.chat_id, row.linked_at, row.link_code, row.code_expires_at = chat_id, utcnow(), None, None
    # Start from now: older notifications are in the web app; Telegram only gets what happens from here on.
    for n in s.scalars(select(Notification).where(Notification.user_id == row.user_id, Notification.sent_at.is_(None))):
        n.sent_at = utcnow()
    s.flush()
    return row.user_id


def user_for_chat(s: Session, chat_id: int) -> int | None:
    """System session."""
    return s.scalar(select(TelegramLink.user_id).where(TelegramLink.chat_id == chat_id))


def linked_users(s: Session) -> list[tuple[int, int]]:
    """System session. (user id, chat id) of every linked chat."""
    return list(s.execute(select(TelegramLink.user_id, TelegramLink.chat_id).where(TelegramLink.chat_id.is_not(None))).all())
