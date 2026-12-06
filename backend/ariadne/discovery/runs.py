"""Runs: work for a user that the worker carries out (requested from the web app, or by the daily schedule).

The API never scrapes: it queues a Run; the worker (which has the browser FindAPhD needs) claims queued runs
one at a time. A run is claimed with a conditional update, so two workers never take the same run.
"""
import logging
from datetime import date, datetime, time
from zoneinfo import ZoneInfo

from sqlalchemy import select, update

from ariadne.accounts import settings as user_settings
from ariadne.core.timeutil import utcnow
from ariadne.db.models import Notification, Run, SearchLink, UserSettings
from ariadne.db.tenancy import system_session, tenant_session
from ariadne.discovery import runner

log = logging.getLogger(__name__)
ACTIVE = ("queued", "running")
KINDS = runner.SOURCES + ("outreach",)
DAILY_CHAIN = ("jobsac", "findaphd", "outreach")     # carried out in this order (queue order)


def local_today(tz: str, now: datetime | None = None) -> date:
    return (now or utcnow()).astimezone(ZoneInfo(tz)).date()


def request(s, kinds: list[str], trigger: str = "user", run_on: date | None = None) -> list[Run]:
    """Queue runs in the user's tenant session; an already queued or running run of a kind is reused."""
    out = []
    for kind in kinds:
        if kind not in KINDS:
            raise ValueError(f"unknown run kind {kind}")
        existing = s.scalar(select(Run).where(Run.kind == kind, Run.status.in_(ACTIVE)))
        if existing:
            out.append(existing)
            continue
        r = Run(kind=kind, status="queued", trigger=trigger, run_on=run_on)
        s.add(r)
        s.flush()
        out.append(r)
    return out


def make_llm(user_id: int, run_id: int):
    """Replaced in tests."""
    from ariadne.llm.client import LLMClient
    return LLMClient(user_id, run_id=run_id)


def make_fetcher(source: str):
    """Replaced in tests (None = the runner's own fetcher)."""
    return None


def make_gmail(user_id: int):
    """Replaced in tests. None when Gmail is not connected: drafts are still made, without Gmail copies."""
    from ariadne.mail.gmail import GmailClient
    from ariadne.mail.gmail_auth import GmailAuthError
    try:
        return GmailClient(user_id)
    except GmailAuthError:
        return None


def outreach(user_id: int, run_id: int, today: date) -> dict:
    from dataclasses import asdict

    from ariadne.core.storage import get_store
    from ariadne.discovery.fetch import HttpFetcher
    from ariadne.outreach.run import run_outreach
    gmail = make_gmail(user_id)
    fetcher = make_fetcher("jobsac") or HttpFetcher()
    llm = make_llm(user_id, run_id)
    try:
        with tenant_session(user_id) as s:
            rep = run_outreach(s, llm, today, gmail=gmail, store=get_store(), fetcher=fetcher)
    finally:
        if hasattr(fetcher, "close"):
            fetcher.close()
    out = asdict(rep)
    if gmail is None:
        out["errors"] = ["Gmail is not connected: drafts were made in ARIADNE only."] + out["errors"]
    return out


def claim_next() -> tuple[int, int, str] | None:
    """(run id, user id, kind) of the oldest queued run, now marked running; None when nothing waits."""
    with system_session() as s:
        for run in s.scalars(select(Run).where(Run.status == "queued").order_by(Run.id).limit(5)):
            n = s.execute(update(Run).where(Run.id == run.id, Run.status == "queued")
                          .values(status="running", started_at=utcnow())).rowcount
            if n:
                return run.id, run.user_id, run.kind
    return None


def execute(run_id: int, user_id: int, kind: str) -> None:
    with tenant_session(user_id) as s:
        tz = user_settings.get(s).timezone
        run = s.get(Run, run_id)
        run.run_on = run.run_on or local_today(tz)
        today = run.run_on
    ok, report = False, None
    try:
        if kind == "outreach":
            report = outreach(user_id, run_id, today)
            ok = not report["errors"]
        else:
            rep = runner.discover(user_id, kind, make_llm(user_id, run_id), today, fetcher=make_fetcher(kind))
            ok, report = not rep.errors, runner.report_json(rep)
    except Exception as exc:              # the run fails, the worker carries on
        log.exception("run %s (%s) failed", run_id, kind)
        msg = str(exc) if isinstance(exc, runner.NotReady) or type(exc).__name__ == "MissingAPIKey" \
            else f"{type(exc).__name__}"
        report = {"error": msg}
        with tenant_session(user_id) as s:
            what = "Email drafting" if kind == "outreach" else f"{runner.SITE_NAME.get(kind, kind)} search"
            s.add(Notification(kind="error", ref_type="run", ref_id=run_id, text=f"{what} failed: {msg}"))
    with tenant_session(user_id) as s:
        run = s.get(Run, run_id)
        run.status = "done" if report and "error" not in report else "failed"
        run.ok, run.report, run.finished_at = ok, report, utcnow()


def work_queue(limit: int = 20) -> int:
    """Carry out queued runs, oldest first. -> how many ran."""
    n = 0
    while n < limit and (job := claim_next()):
        execute(*job)
        n += 1
    return n


def recover_interrupted() -> int:
    """A run left 'running' when the worker stopped will never finish: mark it failed."""
    with system_session() as s:
        return s.execute(update(Run).where(Run.status == "running")
                         .values(status="failed", ok=False, finished_at=utcnow(),
                                 report={"error": "the worker stopped during this run"})).rowcount


def schedule_due(now: datetime | None = None) -> int:
    """Queue today's discovery for every onboarded user whose morning time has passed in their timezone,
    once per day per site. -> how many runs were queued."""
    now = now or utcnow()
    with system_session() as s:
        users = [(st.user_id, st.timezone, st.morning_run_time) for st in
                 s.scalars(select(UserSettings).where(UserSettings.onboarded_at.is_not(None)))]
    queued = 0
    for uid, tz, at in users:
        local = now.astimezone(ZoneInfo(tz))
        h, m = (int(x) for x in at.split(":"))
        if local.time() < time(h, m):
            continue
        with tenant_session(uid) as s:
            sites = set(s.scalars(select(SearchLink.site).where(SearchLink.active.is_(True))))
            for kind in DAILY_CHAIN:
                if kind in runner.SOURCES and kind not in sites:
                    continue
                done = s.scalar(select(Run.id).where(Run.kind == kind, Run.trigger == "schedule",
                                                     Run.run_on == local.date()))
                if done is None:
                    request(s, [kind], trigger="schedule", run_on=local.date())
                    queued += 1
    return queued
