"""Where the user hears from ARIADNE.

web       everything waits in the web app (dashboard, review page)
telegram  decisions and reports go to their Telegram chat (the web app still works)
hybrid    the web app while they are at the computer; with Away on, Telegram
"""
from sqlalchemy.orm import Session

from ariadne.accounts import settings as user_settings


def telegram_active(s: Session) -> bool:
    st = user_settings.get(s)
    return st.mode == "telegram" or (st.mode == "hybrid" and st.away)
