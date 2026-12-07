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
KINDS = runner.SOURCES + ("outreach", "inbox", "backfill", "document", "portals", "portal_fill", "housekeeping", "first_email")
DAILY_CHAIN = ("inbox", "jobsac", "findaphd", "outreach", "portals", "housekeeping")   # in this order (queue order)
# When a step of the daily chain fails, the steps after it are not carried out ("halted") until the user resumes
# (after a fix: an API key, the budget, Gmail...). Copied idea: phd-assistant run_chain / pipeline:halt.
BROWSER_KINDS = ("portal_fill",)      # claimed only by the portal browser service (option A), never by the worker
BACKFILL_DAYS = 120                                          # history imported when Gmail is first connected


def local_today(tz: str, now: datetime | None = None) -> date:
    return (now or utcnow()).astimezone(ZoneInfo(tz)).date()


def request(s, kinds: list[str], trigger: str = "user", run_on: date | None = None,
            params: dict | None = None) -> list[Run]:
    """Queue runs in the user's tenant session; an already queued or running run of a kind is reused (a document
    run only when it is for the same document)."""
    out = []
    for kind in kinds:
        if kind not in KINDS:
            raise ValueError(f"unknown run kind {kind}")
        existing = next((r for r in s.scalars(select(Run).where(Run.kind == kind, Run.status.in_(ACTIVE)))
                         if kind not in ("document", "first_email") or (r.params or {}) == (params or {})), None)
        if existing:
            out.append(existing)
            continue
        r = Run(kind=kind, status="queued", trigger=trigger, run_on=run_on, params=params)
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


def _gmail_or_fail(user_id: int):
    g = make_gmail(user_id)
    if g is None:
        from ariadne.mail.gmail_auth import GmailAuthError
        raise GmailAuthError("Gmail is not connected. Connect it in Set up ARIADNE, step 6.")
    return g


def inbox(user_id: int, run_id: int, today: date) -> dict:
    """Check the inbox, retry emails whose analysis failed, and tell the user what came in."""
    from dataclasses import asdict

    from ariadne.mail.inbox import check_inbox, retry_unprocessed
    gmail = _gmail_or_fail(user_id)
    llm = make_llm(user_id, run_id)
    with tenant_session(user_id) as s:
        rep = check_inbox(s, gmail, llm)
        retry_unprocessed(s, gmail, llm, today, rep)
        if rep.analysed or rep.errors:
            s.add(Notification(kind="report", ref_type="inbox", text=rep.summary()))
        if rep.drafts:
            s.add(Notification(kind="review", ref_type="inbox", text="review"))
    return asdict(rep)


def backfill(user_id: int, run_id: int, params: dict, today: date) -> dict:
    """Import past PhD conversations (no analysis, no drafts) so reminders and matching see the whole history."""
    from dataclasses import asdict
    from datetime import timedelta

    from ariadne.mail.inbox import backfill as do_backfill
    since = date.fromisoformat(params["since"]) if params.get("since") else today - timedelta(days=BACKFILL_DAYS)
    gmail = _gmail_or_fail(user_id)
    with tenant_session(user_id) as s:
        rep = do_backfill(s, gmail, since, llm=make_llm(user_id, run_id))
        s.add(Notification(kind="report", ref_type="inbox",
                           text=f"Email history imported since {since}: {rep.stored} PhD email(s) recorded, "
                                f"{rep.skipped} unrelated skipped. No replies were drafted for them."))
    return asdict(rep)


def document(user_id: int, run_id: int, params: dict, today: date) -> dict:
    """Write a statement or proposal for one position (the advert is read here, not in the API). The new version
    replaces the earlier one on open emails of the position."""
    from ariadne.approvals.service import use_on_open_drafts
    from ariadne.core.storage import get_store
    from ariadne.db.models import Position
    from ariadne.outreach.advert import advert_text
    from ariadne.outreach.documents import KINDS as DOC_KINDS, write_document
    from ariadne.discovery.fetch import HttpFetcher
    llm, gmail, store = make_llm(user_id, run_id), make_gmail(user_id), get_store()
    with tenant_session(user_id) as s:
        p = s.get(Position, params["position_id"])
        if p is None:
            raise LookupError("The position no longer exists.")
        fetcher = make_fetcher("jobsac") or HttpFetcher()
        try:
            advert = advert_text(p, fetcher)
        finally:
            if hasattr(fetcher, "close"):
                fetcher.close()
        w = write_document(s, store, p, params["kind"], llm, advert)
        changed = use_on_open_drafts(s, p, w.pdf, gmail, store, w.issues)
        label = DOC_KINDS[params["kind"]][2]
        s.add(Notification(kind="report", ref_type="position", ref_id=p.id,
                           text=f"📝 {label} v{w.pdf.version} written for {p.title}."
                                + (f" It replaced the earlier version on {len(changed)} email(s) waiting for review."
                                   if changed else "") + "".join(f"\n• {n}" for n in w.notes)
                                + "".join(f"\n⚠️ {i}" for i in w.issues)))
        return {"document_id": w.pdf.id, "version": w.pdf.version, "drafts": [d.id for d in changed], "errors": []}


def portals(user_id: int, run_id: int, today: date) -> dict:
    """Portal packs for invited and urgent positions, and deadline reminders (no model calls)."""
    from dataclasses import asdict

    from ariadne.core.storage import get_store
    from ariadne.portal.run import run_portals
    with tenant_session(user_id) as s:
        rep = run_portals(s, get_store(), today)
        if rep.packed or rep.errors:
            s.add(Notification(kind="report", ref_type="portal", text=rep.summary()))
    return asdict(rep)


def first_email(user_id: int, run_id: int, params: dict, today: date) -> dict:
    """A first email for one position, asked for in the chat (the advert is read here, not in the API or bot)."""
    from ariadne.core.storage import get_store
    from ariadne.db.models import Position
    from ariadne.discovery.fetch import HttpFetcher
    from ariadne.outreach.gmail_sync import push_drafts
    from ariadne.outreach.initial import draft_initial
    llm, gmail = make_llm(user_id, run_id), make_gmail(user_id)
    fetcher = make_fetcher("jobsac") or HttpFetcher()
    try:
        with tenant_session(user_id) as s:
            p = s.get(Position, params["position_id"])
            if p is None:
                raise LookupError("The position no longer exists.")
            p.outreach_note = None
            d = draft_initial(s, p, llm, today, fetcher)
            s.commit()
            if d is None:
                s.add(Notification(kind="report", ref_type="position", ref_id=p.id,
                                   text=f"No first email for {p.title}: {p.outreach_note or 'see Your tasks'}"))
                return {"draft": None, "errors": []}
            if gmail is not None:
                push_drafts(s, gmail, get_store())
            return {"draft": d.id, "errors": []}
    finally:
        if hasattr(fetcher, "close"):
            fetcher.close()


def housekeeping(user_id: int, run_id: int, today: date) -> dict:
    from ariadne.ops.housekeeping import run_housekeeping
    with tenant_session(user_id) as s:
        return run_housekeeping(s, today)


WHAT = {"outreach": "Email drafting", "inbox": "Inbox check", "backfill": "Email history import",
        "document": "Writing the document", "portals": "Portal packs", "housekeeping": "Tidying up and the daily summary",
        "first_email": "Drafting the first email"}


def what(kind: str) -> str:
    return WHAT.get(kind) or f"{runner.SITE_NAME.get(kind, kind)} search"


def halt_after(s, run: Run) -> list[Run]:
    """A scheduled step failed: the later steps of the same day's chain wait (status halted)."""
    if run.trigger not in ("schedule", "resume") or run.kind not in DAILY_CHAIN:
        return []
    later = DAILY_CHAIN[DAILY_CHAIN.index(run.kind) + 1:]
    out = []
    for r in s.scalars(select(Run).where(Run.status == "queued", Run.run_on == run.run_on, Run.kind.in_(later),
                                         Run.trigger.in_(("schedule", "resume")))):
        r.status, r.finished_at, r.report = "halted", utcnow(), {"halted_by": run.id}
        out.append(r)
    return out


def halted(s, today: date) -> dict | None:
    """Today's stopped chain: the step that failed and the steps waiting after it."""
    waiting = list(s.scalars(select(Run).where(Run.status == "halted", Run.run_on == today).order_by(Run.id)))
    if not waiting:
        return None
    failed = s.get(Run, (waiting[0].report or {}).get("halted_by") or 0)
    return {"failed": failed.kind if failed else None, "error": (failed.report or {}).get("error") if failed else None,
            "waiting": [r.kind for r in waiting]}


def resume(s, today: date) -> list[Run]:
    """Carry out today's stopped chain again from the step that failed."""
    h = halted(s, today)
    if h is None:
        return []
    kinds = ([h["failed"]] if h["failed"] else []) + h["waiting"]
    for r in s.scalars(select(Run).where(Run.status == "halted", Run.run_on == today)):
        r.status = "resumed"
    out = []
    for kind in [k for k in DAILY_CHAIN if k in kinds]:
        params = {"slot": "morning"} if kind == "inbox" else None
        out += request(s, [kind], trigger="resume", run_on=today, params=params)
    return out


def claim_next(browser: bool = False) -> tuple[int, int, str] | None:
    """(run id, user id, kind) of the oldest queued run, now marked running; None when nothing waits.
    browser=True: only portal browser runs (the portal service); otherwise everything else (the worker)."""
    kinds = Run.kind.in_(BROWSER_KINDS) if browser else Run.kind.not_in(BROWSER_KINDS)
    with system_session() as s:
        for run in s.scalars(select(Run).where(Run.status == "queued", kinds).order_by(Run.id).limit(5)):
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
        elif kind == "first_email":
            with tenant_session(user_id) as s:
                params = dict(s.get(Run, run_id).params or {})
            report = first_email(user_id, run_id, params, today)
            ok = True
        elif kind == "housekeeping":
            report = housekeeping(user_id, run_id, today)
            ok = True
        elif kind == "portals":
            report = portals(user_id, run_id, today)
            ok = not report["errors"]
        elif kind == "document":
            with tenant_session(user_id) as s:
                params = dict(s.get(Run, run_id).params or {})
            report = document(user_id, run_id, params, today)
            ok = True
        elif kind in ("inbox", "backfill"):
            with tenant_session(user_id) as s:
                params = dict(s.get(Run, run_id).params or {})
            report = inbox(user_id, run_id, today) if kind == "inbox" else backfill(user_id, run_id, params, today)
            ok = not report["errors"]
        else:
            rep = runner.discover(user_id, kind, make_llm(user_id, run_id), today, fetcher=make_fetcher(kind))
            ok, report = not rep.errors, runner.report_json(rep)
    except Exception as exc:              # the run fails, the worker carries on
        log.exception("run %s (%s) failed", run_id, kind)
        msg = str(exc) if isinstance(exc, runner.NotReady) or type(exc).__name__ in (
            "MissingAPIKey", "BudgetExceeded", "GmailAuthError") else f"{type(exc).__name__}"
        if type(exc).__name__ == "BudgetExceeded":
            msg += " (raise it in Set up ARIADNE, step 7, or wait until tomorrow)"
        report = {"error": msg}
        with tenant_session(user_id) as s:
            run = s.get(Run, run_id)
            stopped = [r.kind for r in halt_after(s, run)]
            text = f"{what(kind)} failed: {msg}"
            if stopped:
                text += (f"\n⛔ The rest of today's work is paused ({', '.join(what(k) for k in stopped)}). "
                         f"After fixing it, press Resume on the dashboard or send /resume.")
            s.add(Notification(kind="error", ref_type="run", ref_id=run_id, text=text))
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


def recover_interrupted(browser: bool = False) -> int:
    """A run left 'running' when the worker (or the portal service) stopped will never finish: mark it failed."""
    kinds = Run.kind.in_(BROWSER_KINDS) if browser else Run.kind.not_in(BROWSER_KINDS)
    with system_session() as s:
        return s.execute(update(Run).where(Run.status == "running", kinds)
                         .values(status="failed", ok=False, finished_at=utcnow(),
                                 report={"error": "the worker stopped during this run"})).rowcount


def _parse(hhmm: str) -> time:
    h, m = (int(x) for x in hhmm.split(":"))
    return time(h, m)


def schedule_due(now: datetime | None = None) -> int:
    """Queue what is due for every onboarded user, in their own timezone:
    - the morning chain (inbox, then each site with an active link, then email drafting), once a day after their
      morning time;
    - an inbox check at each of their inbox times (only the latest time already passed: no backlog after a stop).
    -> how many runs were queued."""
    from ariadne.accounts import secrets
    now = now or utcnow()
    with system_session() as s:
        users = [(st.user_id, st.timezone, st.morning_run_time, list(st.inbox_check_times or [])) for st in
                 s.scalars(select(UserSettings).where(UserSettings.onboarded_at.is_not(None)))]
    queued = 0
    for uid, tz, at, slots in users:
        local = now.astimezone(ZoneInfo(tz))
        today = local.date()
        with tenant_session(uid) as s:
            has_gmail = secrets.has_secret(s, "gmail_token")
            todays = list(s.scalars(select(Run).where(Run.trigger == "schedule", Run.run_on == today)))
            if local.time() >= _parse(at):
                sites = set(s.scalars(select(SearchLink.site).where(SearchLink.active.is_(True))))
                for kind in DAILY_CHAIN:
                    if kind in runner.SOURCES and kind not in sites:
                        continue
                    if kind == "inbox" and not has_gmail:
                        continue
                    if any(r.kind == kind and (r.params or {}).get("slot") in (None, "morning") for r in todays):
                        continue
                    request(s, [kind], trigger="schedule", run_on=today,
                            params={"slot": "morning"} if kind == "inbox" else None)
                    queued += 1
            passed = [x for x in sorted(slots) if local.time() >= _parse(x) and x != at]
            if has_gmail and passed:
                slot = passed[-1]
                if not any(r.kind == "inbox" and (r.params or {}).get("slot") == slot for r in todays):
                    if s.scalar(select(Run.id).where(Run.kind == "inbox", Run.status.in_(ACTIVE))) is None:
                        request(s, ["inbox"], trigger="schedule", run_on=today, params={"slot": slot})
                        queued += 1
    return queued
