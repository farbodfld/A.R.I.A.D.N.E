"""Database tables.

Rule: every table with user data mixes in UserOwned (see tenancy.py). The only tables without
user_id are `users` itself and `app_meta` (install-wide markers, never user data).
tests/test_tenancy.py fails if a new table breaks this rule.
"""
from datetime import datetime
from typing import Any

from sqlalchemy import JSON, Boolean, DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from ariadne.db.base import Base, TimestampMixin
from ariadne.db.tenancy import UserOwned

NON_TENANT_TABLES = {"users", "app_meta"}

MODES = ("web", "telegram", "hybrid")
PORTAL_FILL_MODES = ("browser", "claude_session")   # option A | option B (docs/PLAN.md section 4)
SECRET_KINDS = ("anthropic_api_key", "gmail_oauth_client", "gmail_token", "gmail_oauth_state")
DOCUMENT_KINDS = ("cv", "transcript", "certificate", "english_test", "writing_sample", "other")
SITES = ("findaphd", "jobsac")
PROFILE_STATUS = ("empty", "draft", "confirmed")


class AppMeta(TimestampMixin, Base):
    """Install-wide settings and markers (e.g. one-off fixes already applied). Never user data."""
    __tablename__ = "app_meta"
    key: Mapped[str] = mapped_column(String(128), primary_key=True)
    value: Mapped[Any] = mapped_column(JSON, nullable=True)


class User(TimestampMixin, Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(320), unique=True)          # stored lower case
    password_hash: Mapped[str] = mapped_column(String(255))
    display_name: Mapped[str] = mapped_column(String(120))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AuthSession(UserOwned, Base):
    """A signed in browser. The cookie holds a random token; only its SHA-256 is stored."""
    __tablename__ = "auth_sessions"
    id: Mapped[int] = mapped_column(primary_key=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    user_agent: Mapped[str | None] = mapped_column(String(255))


class UserSettings(UserOwned, TimestampMixin, Base):
    """How ARIADNE works for this user. One row per user."""
    __tablename__ = "user_settings"
    __table_args__ = (UniqueConstraint("user_id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    mode: Mapped[str] = mapped_column(String(16), default="web")              # MODES
    away: Mapped[bool] = mapped_column(Boolean, default=False)                # hybrid: Telegram while away
    timezone: Mapped[str] = mapped_column(String(64), default="Europe/London")
    morning_run_time: Mapped[str] = mapped_column(String(5), default="08:00")
    inbox_check_times: Mapped[list] = mapped_column(JSON, default=lambda: ["08:00", "14:00", "17:00", "20:00"])
    daily_email_limit: Mapped[int] = mapped_column(Integer, default=10)
    min_fit_score: Mapped[int] = mapped_column(Integer, default=50)
    reminder_spacing_days: Mapped[int] = mapped_column(Integer, default=7)
    max_reminders: Mapped[int] = mapped_column(Integer, default=4)
    daily_budget_usd: Mapped[float] = mapped_column(Float, default=3.0)
    portal_fill_mode: Mapped[str] = mapped_column(String(16), default="browser")   # PORTAL_FILL_MODES
    onboarded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # set when onboarding is finished


class UserSecret(UserOwned, TimestampMixin, Base):
    """An encrypted credential of the user (API key, OAuth client, OAuth token). Never logged."""
    __tablename__ = "user_secrets"
    __table_args__ = (UniqueConstraint("user_id", "kind"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(32))                             # SECRET_KINDS
    ciphertext: Mapped[str] = mapped_column(Text)


class LLMCall(UserOwned, Base):
    """Every model call, with tokens and cost, for the user's budget guard and cost report.
    (Copied from phd-assistant app/db/models.py LLMCall; user scoped.)"""
    __tablename__ = "llm_calls"
    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int | None] = mapped_column(Integer)
    task: Mapped[str] = mapped_column(String(48))
    model: Mapped[str] = mapped_column(String(48))
    input_tokens: Mapped[int] = mapped_column(Integer, default=0)
    cache_write_tokens: Mapped[int] = mapped_column(Integer, default=0)
    cache_read_tokens: Mapped[int] = mapped_column(Integer, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0)
    cost_usd: Mapped[float] = mapped_column(Float, default=0.0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)


class Document(UserOwned, TimestampMixin, Base):
    """A file the user uploaded (CV, transcripts, certificates...). The bytes live encrypted in the
    blob store under the user's id; this row holds what ARIADNE needs to know about it."""
    __tablename__ = "documents"
    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(24))                 # DOCUMENT_KINDS
    label: Mapped[str] = mapped_column(String(200))               # e.g. "MSc transcript"
    filename: Mapped[str] = mapped_column(String(255))
    content_type: Mapped[str] = mapped_column(String(120))
    size_bytes: Mapped[int] = mapped_column(Integer)
    sha256: Mapped[str] = mapped_column(String(64))
    blob_key: Mapped[str] = mapped_column(String(32))
    is_current: Mapped[bool] = mapped_column(Boolean, default=True)   # the CV in use (one per user)


class Profile(UserOwned, TimestampMixin, Base):
    """The user's verified facts: the only facts ARIADNE may state about them.
    Extracted from the CV as a draft, then corrected and confirmed by the user."""
    __tablename__ = "profiles"
    __table_args__ = (UniqueConstraint("user_id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    data: Mapped[dict] = mapped_column(JSON, default=dict)        # ariadne.onboarding.profile.ProfileData
    status: Mapped[str] = mapped_column(String(16), default="empty")   # PROFILE_STATUS
    source_document_id: Mapped[int | None] = mapped_column(ForeignKey("documents.id", ondelete="SET NULL"))
    extracted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class SearchPreferences(UserOwned, TimestampMixin, Base):
    """What the user is looking for, and what they will not consider."""
    __tablename__ = "search_preferences"
    __table_args__ = (UniqueConstraint("user_id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    research_interests: Mapped[str] = mapped_column(Text, default="")
    keywords: Mapped[list] = mapped_column(JSON, default=list)
    exclude_topics: Mapped[list] = mapped_column(JSON, default=list)
    exclude_cities: Mapped[list] = mapped_column(JSON, default=list)
    exclude_self_funded: Mapped[bool] = mapped_column(Boolean, default=True)
    exclude_home_fees_only: Mapped[bool] = mapped_column(Boolean, default=False)
    start_wanted: Mapped[str] = mapped_column(String(40), default="")     # e.g. "October 2027"


class SearchLink(UserOwned, TimestampMixin, Base):
    """A FindAPhD or jobs.ac.uk search page the user built (filters applied on the site).
    ARIADNE checks it every day."""
    __tablename__ = "search_links"
    id: Mapped[int] = mapped_column(primary_key=True)
    site: Mapped[str] = mapped_column(String(16))                 # SITES
    url: Mapped[str] = mapped_column(Text)                        # as the user gave it
    label: Mapped[str] = mapped_column(String(120), default="")
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
