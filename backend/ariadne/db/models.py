"""Database tables.

Rule: every table with user data mixes in UserOwned (see tenancy.py). The only tables without
user_id are `users` itself and `app_meta` (install-wide markers, never user data).
tests/test_tenancy.py fails if a new table breaks this rule.
"""
from datetime import date, datetime
from typing import Any

from sqlalchemy import JSON, BigInteger, Boolean, Date, DateTime, Float, ForeignKey, Index, Integer, String, Text, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from ariadne.db.base import Base, TimestampMixin
from ariadne.db.tenancy import UserOwned

NON_TENANT_TABLES = {"users", "app_meta"}

MODES = ("web", "telegram", "hybrid")
PORTAL_FILL_MODES = ("browser", "claude_session")   # option A | option B (docs/PLAN.md section 4)
PORTAL_STATUS = ("packed", "submitted", "skipped")
FILL_STATUS = ("queued", "opening", "waiting_user", "filling", "ready_for_submit", "stopped", "failed")
SECRET_KINDS = ("anthropic_api_key", "gmail_oauth_client", "gmail_token", "gmail_oauth_state")
DOCUMENT_KINDS = ("cv", "transcript", "certificate", "english_test", "writing_sample", "other",
                  "statement", "proposal", "template")   # the last three belong to one position
WRITTEN_KINDS = ("statement", "proposal")
SITES = ("findaphd", "jobsac")
PROFILE_STATUS = ("empty", "draft", "confirmed")
APPLY_METHODS = ("Email", "Portal", "Email + Portal")
FUNDING = ("full_international", "competition", "unclear", "home_only", "partial", "self_funded", "unknown")
RUN_STATUS = ("queued", "running", "done", "failed")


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
    reminder_spacing_days: Mapped[int] = mapped_column(Integer, default=14)
    max_reminders: Mapped[int] = mapped_column(Integer, default=4)
    daily_budget_usd: Mapped[float] = mapped_column(Float, default=3.0)
    portal_fill_mode: Mapped[str] = mapped_column(String(16), default="browser")   # PORTAL_FILL_MODES
    onboarded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # set when onboarding is finished
    last_inbox_check: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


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
    # Statements, proposals and university templates for one position (None: the user's general documents).
    position_id: Mapped[int | None] = mapped_column(ForeignKey("positions.id", ondelete="CASCADE"), index=True)
    version: Mapped[int | None] = mapped_column(Integer)
    content: Mapped[dict | None] = mapped_column(JSON)            # the text ARIADNE wrote (DocText), for revisions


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


# ------------------------------------------------------------------ discovery (Phase 3)
# Copied from phd-assistant app/db/models.py (Position, ExcludedPosition, Notification, Run); adapted:
# user owned, no Excel tracker fields (folder_name, sort_tiebreak), search_link_id added.

class Position(UserOwned, Base):
    """One tracked PhD position of the user."""
    __tablename__ = "positions"
    __table_args__ = (Index("ix_positions_user_closed", "user_id", "closed"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    source: Mapped[str] = mapped_column(String(16))           # findaphd | jobsac
    search_link_id: Mapped[int | None] = mapped_column(ForeignKey("search_links.id", ondelete="SET NULL"))
    title: Mapped[str] = mapped_column(Text)
    university: Mapped[str | None] = mapped_column(Text)
    supervisor_contact: Mapped[str | None] = mapped_column(Text)
    score: Mapped[int | None] = mapped_column(Integer)

    deadline_text: Mapped[str | None] = mapped_column(String(64))   # as shown: "1 Dec 2026", "Rolling"
    deadline_date: Mapped[date | None] = mapped_column(Date)        # parsed, for logic

    apply_method: Mapped[str | None] = mapped_column(String(16))    # APPLY_METHODS
    email_done: Mapped[bool] = mapped_column(Boolean, default=False)
    portal_done: Mapped[bool] = mapped_column(Boolean, default=False)
    email_sent: Mapped[str | None] = mapped_column(String(32))
    reminder_1: Mapped[str | None] = mapped_column(String(32))
    reminder_2: Mapped[str | None] = mapped_column(String(32))
    reminder_3: Mapped[str | None] = mapped_column(String(32))
    reminder_4: Mapped[str | None] = mapped_column(String(32))
    portal_submitted: Mapped[str | None] = mapped_column(String(32))

    status: Mapped[str | None] = mapped_column(Text)      # newest first, " | " separated, dated
    fit_note: Mapped[str | None] = mapped_column(Text)    # one line: funding (what is funded, for whom)
    fit_reason: Mapped[str | None] = mapped_column(Text)  # one sentence: why it fits the user
    application_route: Mapped[str | None] = mapped_column(Text)
    type: Mapped[str | None] = mapped_column(Text)        # research area label
    link: Mapped[str | None] = mapped_column(Text)

    closed: Mapped[bool] = mapped_column(Boolean, default=False)
    funding: Mapped[str] = mapped_column(String(24), default="unknown")   # FUNDING

    # Outreach state (phd-assistant kept these in Meta keys contact:<id>, outreach:<id>, group:<id>)
    contact_policy: Mapped[str | None] = mapped_column(String(12))    # required | optional | none
    outreach_note: Mapped[str | None] = mapped_column(Text)           # why no first email: "skip: ...", "no supervisor email"...
    grouped_into: Mapped[int | None] = mapped_column(Integer)         # in the first email of this other position
    portal_invited_on: Mapped[date | None] = mapped_column(Date)     # a supervisor said to apply through the portal

    contacts: Mapped[list["Contact"]] = relationship(back_populates="position", cascade="all, delete-orphan")

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    def add_status(self, text: str, on: date | None = None):
        """Prepend a dated status update, keeping history after ' | '."""
        stamp = (on or date.today()).isoformat()
        new = f"{stamp}: {text}"
        self.status = f"{new} | {self.status}" if self.status else new


class ExcludedPosition(UserOwned, Base):
    """'Checked and excluded': seen, not suitable for this user, with the reason."""
    __tablename__ = "excluded_positions"
    id: Mapped[int] = mapped_column(primary_key=True)
    source: Mapped[str] = mapped_column(String(16))
    title: Mapped[str] = mapped_column(Text)
    reason: Mapped[str | None] = mapped_column(Text)
    link: Mapped[str | None] = mapped_column(Text)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class SeenAdvert(UserOwned, Base):
    """An advert this user's discovery has already decided on, so it is not downloaded or screened again.
    (Replaces phd-assistant's Meta keys "seen:jobsac" and "findaphd:<id>".)"""
    __tablename__ = "seen_adverts"
    __table_args__ = (UniqueConstraint("user_id", "source", "code"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    source: Mapped[str] = mapped_column(String(16))
    code: Mapped[str] = mapped_column(String(32))              # jobs.ac.uk job code, FindAPhD id or "prog<id>"
    verdict: Mapped[str] = mapped_column(Text)
    title: Mapped[str] = mapped_column(String(200), default="")
    seen_on: Mapped[date | None] = mapped_column(Date)


class Notification(UserOwned, Base):
    """Outbox for the user (web inbox, and Telegram from Phase 4). Written by every workflow."""
    __tablename__ = "notifications"
    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(24))      # email | decision | task | report | error
    text: Mapped[str] = mapped_column(Text)
    ref_type: Mapped[str | None] = mapped_column(String(24))
    ref_id: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Run(UserOwned, Base):
    """One execution of a workflow for a user (discovery per site, later inbox, outreach...).
    A run requested from the web app waits as 'queued' until the worker picks it up."""
    __tablename__ = "runs"
    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(24))               # jobsac | findaphd | ...
    status: Mapped[str] = mapped_column(String(12), default="queued")   # RUN_STATUS
    trigger: Mapped[str] = mapped_column(String(12), default="user")    # user | schedule
    run_on: Mapped[date | None] = mapped_column(Date)           # the user's local day it ran for
    params: Mapped[dict | None] = mapped_column(JSON)           # e.g. {"slot": "14:00"}, {"since": "2026-08-01"}
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ok: Mapped[bool | None] = mapped_column(Boolean)
    report: Mapped[dict | None] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


# ------------------------------------------------------------------ outreach and approvals (Phase 4)
# Copied from phd-assistant app/db/models.py (Contact, EmailMessage, Draft, Insight, UserTask); adapted: user owned,
# attachments are the user's documents (ids), the Gmail draft reference and a group's position ids are columns.

class Contact(UserOwned, Base):
    """A supervisor or contact person of a position."""
    __tablename__ = "contacts"
    id: Mapped[int] = mapped_column(primary_key=True)
    position_id: Mapped[int] = mapped_column(ForeignKey("positions.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(Text)
    email: Mapped[str | None] = mapped_column(String(320))
    position: Mapped[Position] = relationship(back_populates="contacts")


class EmailMessage(UserOwned, Base):
    """One email of the user's PhD correspondence (filled by the inbox in Phase 5, and by sent drafts)."""
    __tablename__ = "emails"
    __table_args__ = (UniqueConstraint("user_id", "gmail_id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    gmail_id: Mapped[str] = mapped_column(String(80))
    thread_id: Mapped[str] = mapped_column(String(64), index=True)
    position_id: Mapped[int | None] = mapped_column(ForeignKey("positions.id", ondelete="SET NULL"))
    direction: Mapped[str] = mapped_column(String(8))   # in | out
    sender: Mapped[str] = mapped_column(Text)
    recipients: Mapped[str | None] = mapped_column(Text)
    subject: Mapped[str | None] = mapped_column(Text)
    sent_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    category: Mapped[str | None] = mapped_column(String(24))
    summary: Mapped[str | None] = mapped_column(Text)
    body: Mapped[str | None] = mapped_column(Text)
    message_id_header: Mapped[str | None] = mapped_column(Text)
    processed: Mapped[bool] = mapped_column(Boolean, default=False)


class Draft(UserOwned, Base):
    """An email waiting for the user's decision (Approve / Edit / Deny, in the web app or Telegram)."""
    __tablename__ = "drafts"
    __table_args__ = (Index("ix_drafts_user_status", "user_id", "status"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    position_id: Mapped[int | None] = mapped_column(ForeignKey("positions.id", ondelete="SET NULL"))
    position_ids: Mapped[list | None] = mapped_column(JSON)     # every position one email is about (group email)
    reply_to_email_id: Mapped[int | None] = mapped_column(ForeignKey("emails.id", ondelete="SET NULL"))
    kind: Mapped[str] = mapped_column(String(16))          # reply | initial | reminder
    to: Mapped[str] = mapped_column(Text)
    subject: Mapped[str] = mapped_column(Text)
    body: Mapped[str] = mapped_column(Text)
    thread_id: Mapped[str | None] = mapped_column(String(64))
    in_reply_to: Mapped[str | None] = mapped_column(Text)
    attachments: Mapped[list | None] = mapped_column(JSON)  # [{"document_id": 3, "name": "CV.pdf", "kind": "cv"}]
    notes: Mapped[list | None] = mapped_column(JSON)        # what the user should know
    issues: Mapped[list | None] = mapped_column(JSON)       # text check findings; "missing..." blocks Approve
    status: Mapped[str] = mapped_column(String(16), default="pending")  # pending | approved | denied | sent | superseded
    version: Mapped[int] = mapped_column(Integer, default=1)
    gmail_draft_id: Mapped[str | None] = mapped_column(String(64))       # the copy in Gmail Drafts
    sent_gmail_id: Mapped[str | None] = mapped_column(String(64))
    decided_via: Mapped[str | None] = mapped_column(String(12))          # web | telegram | gmail
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    @property
    def all_position_ids(self) -> list[int]:
        return list(self.position_ids or []) or ([self.position_id] if self.position_id else [])


class Insight(UserOwned, Base):
    """Something learned (from an advert, a reply, a portal) that applies to a scope, e.g. a supervisor said
    a university's funding is home students only -> scope university=<name>."""
    __tablename__ = "insights"
    id: Mapped[int] = mapped_column(primary_key=True)
    scope_type: Mapped[str] = mapped_column(String(16))   # position | department | university | global
    scope_value: Mapped[str] = mapped_column(Text)
    text: Mapped[str] = mapped_column(Text)
    source: Mapped[str] = mapped_column(String(24))       # advert | email | portal | manual
    source_ref: Mapped[str | None] = mapped_column(Text)
    learned_on: Mapped[date | None] = mapped_column(Date)
    active: Mapped[bool] = mapped_column(Boolean, default=True)


class UserTask(UserOwned, Base):
    """Something only the user can do (find an address, log in, pay, choose under a cap...)."""
    __tablename__ = "user_tasks"
    id: Mapped[int] = mapped_column(primary_key=True)
    position_id: Mapped[int | None] = mapped_column(ForeignKey("positions.id", ondelete="SET NULL"))
    text: Mapped[str] = mapped_column(Text)
    due_on: Mapped[date | None] = mapped_column(Date)
    done: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class TelegramLink(UserOwned, Base):
    """The user's Telegram chat with this install's bot. Linked with a one time code from the web app."""
    __tablename__ = "telegram_links"
    __table_args__ = (UniqueConstraint("user_id"), UniqueConstraint("chat_id"), UniqueConstraint("link_code"))
    id: Mapped[int] = mapped_column(primary_key=True)
    chat_id: Mapped[int | None] = mapped_column(BigInteger)
    link_code: Mapped[str | None] = mapped_column(String(32))
    code_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    linked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    editing_draft_id: Mapped[int | None] = mapped_column(Integer)     # the draft the user pressed Edit on
    stage: Mapped[str | None] = mapped_column(String(16))             # the review stage being shown


class TelegramMessage(UserOwned, Base):
    """Which draft a bot message shows, so a Reply to it is about that draft and its buttons can be closed."""
    __tablename__ = "telegram_messages"
    __table_args__ = (Index("ix_telegram_messages_chat_msg", "chat_id", "message_id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    chat_id: Mapped[int] = mapped_column(BigInteger)
    message_id: Mapped[int] = mapped_column(BigInteger)
    draft_id: Mapped[int | None] = mapped_column(Integer)
    has_buttons: Mapped[bool] = mapped_column(Boolean, default=False)


class PortalApplication(UserOwned, TimestampMixin, Base):
    """A portal application for one position: the pack, the browser filling (option A) and what was submitted.
    (phd-assistant kept this in Meta keys portal:<id>, portal-nudge:<id>:<days> and the applications table.)"""
    __tablename__ = "portal_applications"
    __table_args__ = (UniqueConstraint("user_id", "position_id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    position_id: Mapped[int] = mapped_column(ForeignKey("positions.id", ondelete="CASCADE"), index=True)
    status: Mapped[str] = mapped_column(String(12), default="packed")      # PORTAL_STATUS
    packed_on: Mapped[date | None] = mapped_column(Date)
    pack: Mapped[dict | None] = mapped_column(JSON)                         # portal_pack.json
    issues: Mapped[list] = mapped_column(JSON, default=list)
    folder: Mapped[str | None] = mapped_column(Text)                        # data/portals/u<user>/<position>
    nudged: Mapped[list] = mapped_column(JSON, default=list)                # deadline nudges sent (days left)
    # option A: the browser filler
    fill_status: Mapped[str | None] = mapped_column(String(20))             # FILL_STATUS
    fill_message: Mapped[str | None] = mapped_column(Text)                  # what the user should do now
    fill_command: Mapped[str | None] = mapped_column(String(12))            # continue | stop (from the user)
    fill_log: Mapped[list] = mapped_column(JSON, default=list)
    # after Submit (pressed by the user)
    submitted_on: Mapped[date | None] = mapped_column(Date)
    reference: Mapped[str | None] = mapped_column(Text)
    manifest: Mapped[dict | None] = mapped_column(JSON)                     # submitted.json from the session
    submitted_files: Mapped[list] = mapped_column(JSON, default=list)
    outcome: Mapped[str] = mapped_column(String(16), default="pending")     # pending | rejected | offer | withdrawn


class ChatHistory(UserOwned, TimestampMixin, Base):
    """The last turns of the user's conversation with the assistant (phd-assistant kept it in Meta chat:history)."""
    __tablename__ = "chat_history"
    __table_args__ = (UniqueConstraint("user_id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    turns: Mapped[list] = mapped_column(JSON, default=list)
