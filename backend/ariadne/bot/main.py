"""Telegram bot process: one bot per install (README, Telegram). Long polling: works on a laptop with no public
address. Each chat is linked to one ARIADNE account and sees only that account."""
import logging
import time

from ariadne.core.config import get_settings

log = logging.getLogger("bot")


def run() -> None:
    s = get_settings()
    if not s.telegram_bot_token:
        log.warning("ARIADNE_TELEGRAM_BOT_TOKEN is not set: the bot is idle. See README, section 'Telegram bot'.")
        while True:
            time.sleep(3600)
    if s.telegram_mode == "webhook":
        log.warning("Webhook mode is not available yet; using long polling.")
    from ariadne.telegram.api import TelegramAPI
    from ariadne.telegram.bot import Bot
    Bot(TelegramAPI(s.telegram_bot_token)).run_forever()
