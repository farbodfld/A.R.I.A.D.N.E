"""Linking the user's Telegram chat to their account."""
from functools import lru_cache

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from ariadne.api.deps import tenant_db
from ariadne.core.config import get_settings
from ariadne.telegram import linking

router = APIRouter(prefix="/api/telegram", tags=["telegram"])


@lru_cache
def bot_username(token: str) -> str | None:
    """Replaced in tests. Asks Telegram once per token."""
    from ariadne.telegram.api import TelegramAPI, TelegramError
    try:
        return TelegramAPI(token).get_me().get("username")
    except (TelegramError, Exception):
        return None


@router.get("")
def status(s: Session = Depends(tenant_db)):
    token = get_settings().telegram_bot_token
    row = linking.get(s)
    return {"configured": bool(token), "bot_username": bot_username(token) if token else None,
            "linked": bool(row and row.chat_id), "linked_at": row.linked_at if row else None}


@router.post("/link")
def link(s: Session = Depends(tenant_db)):
    token = get_settings().telegram_bot_token
    if not token:
        raise HTTPException(422, "No Telegram bot is set up on this install (ARIADNE_TELEGRAM_BOT_TOKEN, README: Telegram).")
    code = linking.new_code(s)
    name = bot_username(token)
    return {"code": code, "expires_in_minutes": 15, "bot_username": name,
            "url": f"https://t.me/{name}?start={code}" if name else None}


@router.delete("/link", status_code=204)
def unlink(s: Session = Depends(tenant_db)):
    linking.unlink(s)
