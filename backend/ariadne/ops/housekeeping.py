"""ARIADNE keeps the user's tracker tidy and tells them, instead of waiting to be asked.

Copied from phd-assistant app/ops/housekeeping.py; adapted: per user, English labels, applied = portal submitted
(phd-assistant also had an applications table), outreach state from Position.outreach_note, and stale portal
copies are removed.

close_expired: open rows whose deadline has passed and that were never applied to are closed, with a list.
pipeline_summary: where every open position stands, computed in code over the whole table (no truncation)."""
from collections import Counter
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from ariadne.accounts import settings as user_settings
from ariadne.db.models import Draft, EmailMessage, PortalApplication, Position
from ariadne.db.tenancy import current_tenant


def applied(s: Session, p: Position) -> bool:
    return bool(p.portal_submitted or p.portal_done)


def close_expired(s: Session, today: date) -> list[Position]:
    """Deadline passed and no application: close. Rows already applied to stay open (awaiting a decision)."""
    out = []
    for p in s.scalars(select(Position).where(Position.closed.is_(False), Position.deadline_date < today)):
        if applied(s, p):
            continue
        p.closed = True
        p.add_status(f"CLOSED: deadline {p.deadline_date} passed without an application.", on=today)
        for d in s.scalars(select(Draft).where(Draft.position_id == p.id, Draft.status == "pending")):
            d.status = "denied"
            d.notes = (d.notes or []) + ["The deadline passed; denied automatically."]
        out.append(p)
    return out


def remove_stale_copies(s: Session, today: date) -> int:
    """Decrypted portal copies of positions that are closed or past their deadline."""
    from ariadne.portal.pack import position_dir, remove_copies
    uid, n = current_tenant(s), 0
    for pa in s.scalars(select(PortalApplication).where(PortalApplication.status == "packed")):
        p = s.get(Position, pa.position_id)
        if p is None or p.closed or (p.deadline_date and p.deadline_date < today):
            if position_dir(uid, pa.position_id).exists():
                remove_copies(uid, pa.position_id)
                n += 1
    return n


def stage(s: Session, p: Position, today: date, pending: set[int], minimum: int) -> str:
    """One label per open position."""
    from ariadne.portal.queue import state, waiting_for_supervisor
    if applied(s, p):
        return "applied"
    if p.id in pending:
        return "draft_waiting_for_you"
    pa = state(s, p.id)
    if pa and pa.status == "packed":
        return "portal_pack_ready"
    if p.email_done:
        if s.scalar(select(EmailMessage.id).where(EmailMessage.position_id == p.id,
                                                  EmailMessage.direction == "in").limit(1)):
            return "supervisor_replied"
        return "waiting_for_supervisor" if waiting_for_supervisor(s, p) or "Portal" not in (p.apply_method or "") \
            else "emailed_portal_next"
    if (p.score or 0) < minimum:
        return "low_fit"
    if p.apply_method in ("Email", "Email + Portal") and not p.outreach_note:
        return "email_next_run"
    if "Portal" in (p.apply_method or ""):
        days = (p.deadline_date - today).days if p.deadline_date else None
        return "portal_soon" if days is not None and days <= 21 else "portal_later"
    return "no_route"


LABELS = {
    "draft_waiting_for_you": "Email waiting for your review", "portal_pack_ready": "Portal pack ready (waiting for you)",
    "supervisor_replied": "Supervisor replied", "waiting_for_supervisor": "Emailed, waiting for the supervisor",
    "emailed_portal_next": "Emailed, portal next", "applied": "Applied, waiting for the result",
    "email_next_run": "First email in the next run", "portal_soon": "Portal with a deadline within 3 weeks",
    "portal_later": "Portal with a later deadline", "low_fit": "Below your minimum score (no action)",
    "no_route": "No route (no supervisor address and no portal)",
}


def pipeline_summary(s: Session, today: date) -> dict:
    minimum = user_settings.get(s).min_fit_score
    pending = {d.position_id for d in s.scalars(select(Draft).where(Draft.status == "pending")) if d.position_id}
    rows = list(s.scalars(select(Position).where(Position.closed.is_(False))))
    counts, urgent = Counter(), []
    for p in rows:
        k = stage(s, p, today, pending, minimum)
        counts[k] += 1
        if p.deadline_date and (p.deadline_date - today).days <= 7 and k not in ("applied", "low_fit"):
            urgent.append({"id": p.id, "title": p.title[:70], "university": p.university, "score": p.score,
                           "deadline": p.deadline_date.isoformat(), "stage": LABELS[k]})
    urgent.sort(key=lambda x: (x["deadline"], -(x["score"] or 0)))
    return {"open": len(rows), "by_stage": {LABELS[k]: v for k, v in counts.most_common()},
            "deadline_within_7_days": urgent}


def summary_text(s: Session, today: date, closed: list[Position]) -> str:
    sm = pipeline_summary(s, today)
    lines = [f"📊 Where things stand | {sm['open']} open positions"]
    lines += [f"• {k}: {v}" for k, v in sm["by_stage"].items()]
    if sm["deadline_within_7_days"]:
        lines.append("⏰ Deadline within 7 days:")
        lines += [f"• #{x['id']} {x['title']} ({x['university']}, score {x['score']}) by {x['deadline']}: {x['stage']}"
                  for x in sm["deadline_within_7_days"][:15]]
    if closed:
        lines.append(f"🗑 {len(closed)} position(s) past their deadline without an application were closed:")
        lines += [f"• #{p.id} {p.title[:60]} ({p.university}, {p.deadline_date})" for p in closed[:30]]
        lines.append("If you did apply to one, record it on Portals (I submitted) or send /done <number>.")
    return "\n".join(lines)


def run_housekeeping(s: Session, today: date) -> dict:
    from ariadne.db.models import Notification
    closed = close_expired(s, today)
    removed = remove_stale_copies(s, today)
    s.add(Notification(kind="report", ref_type="pipeline", text=summary_text(s, today, closed)))
    return {"closed": [p.id for p in closed], "copies_removed": removed, "errors": []}
