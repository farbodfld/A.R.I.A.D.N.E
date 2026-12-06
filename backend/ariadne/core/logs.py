"""Logging. Logs never contain email bodies, document text, tokens or keys: log ids and counts."""
import logging
import re

_SECRETS = re.compile(r"(sk-ant-[A-Za-z0-9_\-]{8,}|\b\d{8,10}:[A-Za-z0-9_\-]{30,}\b|ya29\.[A-Za-z0-9_\-]+)")


class RedactSecrets(logging.Filter):
    """Last line of defence: masks API keys, Telegram bot tokens and Google access tokens."""

    def filter(self, record: logging.LogRecord) -> bool:
        msg = record.getMessage()
        clean = _SECRETS.sub("[redacted]", msg)
        if clean != msg:
            record.msg, record.args = clean, None
        return True


def setup_logging(level: str = "INFO") -> None:
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
    handler.addFilter(RedactSecrets())
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(level)
