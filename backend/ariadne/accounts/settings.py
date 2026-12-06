"""Per user settings: validation lives here so the web app and the Telegram bot share it."""
import re
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from ariadne.db.models import MODES, PORTAL_FILL_MODES, UserSettings
from ariadne.db.tenancy import TenancyError, current_tenant

_HHMM = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


def _hhmm(v: str) -> str:
    if not _HHMM.match(v):
        raise ValueError("use HH:MM, 24 hour clock")
    return v


class SettingsOut(BaseModel):
    mode: str
    away: bool
    timezone: str
    morning_run_time: str
    inbox_check_times: list[str]
    daily_email_limit: int
    min_fit_score: int
    reminder_spacing_days: int
    max_reminders: int
    daily_budget_usd: float
    portal_fill_mode: str


class SettingsPatch(BaseModel):
    model_config = {"extra": "forbid"}
    mode: str | None = None
    away: bool | None = None
    timezone: str | None = None
    morning_run_time: str | None = None
    inbox_check_times: list[str] | None = Field(default=None, max_length=12)
    daily_email_limit: int | None = Field(default=None, ge=0, le=100)
    min_fit_score: int | None = Field(default=None, ge=0, le=100)
    reminder_spacing_days: int | None = Field(default=None, ge=3, le=60)
    max_reminders: int | None = Field(default=None, ge=0, le=4)        # never more than 4 per position
    daily_budget_usd: float | None = Field(default=None, ge=0, le=100)
    portal_fill_mode: str | None = None

    @field_validator("mode")
    @classmethod
    def _mode(cls, v):
        if v is not None and v not in MODES:
            raise ValueError(f"mode must be one of {', '.join(MODES)}")
        return v

    @field_validator("portal_fill_mode")
    @classmethod
    def _portal(cls, v):
        if v is not None and v not in PORTAL_FILL_MODES:
            raise ValueError(f"portal_fill_mode must be one of {', '.join(PORTAL_FILL_MODES)}")
        return v

    @field_validator("timezone")
    @classmethod
    def _tz(cls, v):
        if v is not None:
            try:
                ZoneInfo(v)
            except (ZoneInfoNotFoundError, ValueError):
                raise ValueError("unknown timezone (use a name like Europe/London)")
        return v

    @field_validator("morning_run_time")
    @classmethod
    def _morning(cls, v):
        return v if v is None else _hhmm(v)

    @field_validator("inbox_check_times")
    @classmethod
    def _times(cls, v):
        return v if v is None else sorted({_hhmm(x) for x in v})


def get(s: Session) -> UserSettings:
    if current_tenant(s) is None:
        raise TenancyError("settings are read in a tenant session")
    row = s.scalar(select(UserSettings))
    if row is None:                              # created at sign up; recreate if ever missing
        row = UserSettings()
        s.add(row)
        s.flush()
    return row


def _telegram_on(row: UserSettings) -> bool:
    return row.mode == "telegram" or (row.mode == "hybrid" and row.away)


def update(s: Session, patch: SettingsPatch) -> UserSettings:
    row = get(s)
    before = _telegram_on(row)
    for k, v in patch.model_dump(exclude_none=True).items():
        setattr(row, k, v)
    if row.mode != "hybrid":
        row.away = False                         # Away only means something in hybrid mode
    if _telegram_on(row) and not before:
        # Telegram takes over from now: what is already in the web app is not repeated there, but the review
        # of waiting drafts is offered.
        from ariadne.core.timeutil import utcnow
        from ariadne.db.models import Notification
        for n in s.scalars(select(Notification).where(Notification.sent_at.is_(None))):
            n.sent_at = utcnow()
        s.add(Notification(kind="review", ref_type="settings", text="review"))
    s.flush()
    return row


def to_out(row: UserSettings) -> SettingsOut:
    return SettingsOut.model_validate(row, from_attributes=True)
