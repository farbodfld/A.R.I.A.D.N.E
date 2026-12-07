"""Which positions need a portal application, and the state of each one.

Copied from phd-assistant app/portal/queue.py; adapted: state in the portal_applications table instead of Meta
keys; invited from Position.portal_invited_on and positive replies; contact policy from Position.contact_policy;
the thresholds are constants here (phd-assistant had them in its settings)."""
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from ariadne.accounts import settings as user_settings
from ariadne.db.models import EmailMessage, PortalApplication, Position

PORTAL_METHODS = ("Portal", "Email + Portal")
HORIZON_DAYS = 30          # deadlines further away are offered only when invited
AUTO_DAYS = 10             # the morning step packs positions this close to the deadline on its own
AUTO_MIN_SCORE = 65
DAILY_PACKS = 5


def state(s: Session, pid: int) -> PortalApplication | None:
    return s.scalar(select(PortalApplication).where(PortalApplication.position_id == pid))


def get_or_create(s: Session, p: Position) -> PortalApplication:
    pa = state(s, p.id)
    if pa is None:
        pa = PortalApplication(position_id=p.id, status="packed", issues=[], nudged=[], fill_log=[], submitted_files=[])
        s.add(pa)
        s.flush()
    return pa


def invited(s: Session, p: Position) -> bool:
    """The supervisor encouraged the applicant or told them to apply via the portal."""
    if p.portal_invited_on:
        return True
    return bool(s.scalar(select(EmailMessage.id).where(
        EmailMessage.position_id == p.id, EmailMessage.direction == "in",
        EmailMessage.category.in_(("positive", "request_docs"))).limit(1)))


def waiting_for_supervisor(s: Session, p: Position) -> bool:
    """The advert says to contact the supervisor before applying, and they have not answered yet."""
    if p.contact_policy != "required" or not p.email_done or invited(s, p):
        return False                    # no first email went out (e.g. no address): the portal does not wait
    return not s.scalar(select(EmailMessage.id).where(EmailMessage.position_id == p.id,
                                                      EmailMessage.direction == "in").limit(1))


def _open(p: Position, today: date) -> bool:
    if p.closed or p.portal_done or p.portal_submitted or p.apply_method not in PORTAL_METHODS:
        return False
    return not (p.deadline_date and p.deadline_date < today)


def candidates(s: Session, today: date, horizon_days: int = HORIZON_DAYS, min_score: int | None = None) -> list[Position]:
    """Portal positions with no pack yet: invited ones first, then by deadline. Rolling ones need a high score."""
    floor = min_score if min_score is not None else user_settings.get(s).min_fit_score
    have = set(s.scalars(select(PortalApplication.position_id)))
    out = []
    for p in s.scalars(select(Position).where(Position.closed.is_(False))):
        if not _open(p, today) or p.id in have or waiting_for_supervisor(s, p):
            continue
        inv = invited(s, p)
        if not inv and (p.score or 0) < floor:
            continue
        if p.deadline_date:
            if (p.deadline_date - today).days > horizon_days and not inv:
                continue
        elif not inv and (p.score or 0) < max(floor, 70):
            continue
        out.append((not inv, p.deadline_date or date.max, -(p.score or 0), p.id, p))
    return [x[-1] for x in sorted(out, key=lambda x: x[:4])]


def packed(s: Session, today: date) -> list[Position]:
    """Packs ready and not yet submitted, by deadline."""
    out = []
    for pa in s.scalars(select(PortalApplication).where(PortalApplication.status == "packed")):
        p = s.get(Position, pa.position_id)
        if p and _open(p, today):
            out.append(p)
    return sorted(out, key=lambda p: (p.deadline_date or date.max, p.id))


def mark_submitted(s: Session, p: Position, today: date, reference: str | None = None) -> list[int]:
    """Record the submission. When this fills a programme's cap, its other positions are closed (ids returned)."""
    from ariadne.portal.programmes import close_capped
    p.portal_done, p.portal_submitted = True, p.portal_submitted or today.isoformat()
    pa = get_or_create(s, p)
    pa.status, pa.submitted_on = "submitted", today
    if reference:
        pa.reference = reference
    if pa.fill_status not in (None, "stopped", "failed"):
        pa.fill_command = "stop"                    # the browser window can close now
    p.add_status("Portal application submitted" + (f" (ref {reference})." if reference else "."), on=today)
    s.flush()
    return close_capped(s, p, today)


def skip(s: Session, p: Position, today: date):
    pa = get_or_create(s, p)
    pa.status = "skipped"
    if pa.fill_status not in (None, "stopped", "failed"):
        pa.fill_command = "stop"
    p.add_status("Portal application skipped.", on=today)
