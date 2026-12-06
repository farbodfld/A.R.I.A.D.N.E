"""Telegram bot: one bot per install. Each Telegram chat id is linked to one ARIADNE user;
unknown chat ids get only a short "link your account" answer.

Phase 0: checks configuration only. The bot itself arrives in Phase 4.
"""
import logging
import time

from ariadne.core.config import get_settings

log = logging.getLogger("bot")


def run() -> None:
    s = get_settings()
    if not s.telegram_bot_token:
        log.warning("ARIADNE_TELEGRAM_BOT_TOKEN is not set: the bot is idle. See README, section 'Telegram bot'.")
    else:
        log.info("Telegram bot configured (%s mode); handlers arrive in Phase 4", s.telegram_mode)
    while True:
        time.sleep(3600)
