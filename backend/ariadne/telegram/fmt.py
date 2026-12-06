"""Telegram HTML helpers. (phd-assistant's fmt.py also shaped Persian right to left; ARIADNE is English only.)"""
import html


def esc(text: str) -> str:
    return html.escape(text or "", quote=False)


def bold(text: str) -> str:
    return f"<b>{esc(text)}</b>"


def quote(text: str) -> str:
    """The email itself, set apart in a quote block."""
    return f"<blockquote>{esc(text)}</blockquote>"


def lines(text: str) -> str:
    return "\n".join(esc(x) for x in (text or "").split("\n"))
