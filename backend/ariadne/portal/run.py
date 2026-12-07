"""The daily portal step: packs (facts and files, no model calls) for invited and urgent positions, and deadline
nudges for packs not yet submitted.

Copied from phd-assistant app/portal/run.py; adapted: per user (nudges stored on the portal application, not
Meta keys), English, and the message says how to start in the user's portal mode (option A or B). Google Drive
upload is not copied: packs are in the local data folder the user's Claude session connects to."""
import logging
from dataclasses import dataclass, field
from datetime import date

from sqlalchemy.orm import Session

from ariadne.accounts import settings as user_settings
from ariadne.core.storage import BlobStore
from ariadne.db.models import Notification, Position
from ariadne.portal.queue import AUTO_DAYS, AUTO_MIN_SCORE, DAILY_PACKS, candidates, invited, packed, state

log = logging.getLogger("portal")
NUDGE_DAYS = (7, 3, 1, 0)


@dataclass
class PortalReport:
    packed: list[int] = field(default_factory=list)
    nudged: list[int] = field(default_factory=list)
    waiting: int = 0                     # candidates left for the user to pick
    errors: list[str] = field(default_factory=list)

    def summary(self) -> str:
        return (f"Portals: {len(self.packed)} pack(s) prepared, {self.waiting} more to choose from, "
                f"{len(self.nudged)} deadline reminder(s)")


def how_to_start(s: Session, pid: int) -> str:
    """What the user does next, in their portal mode."""
    st = user_settings.get(s)
    if st.portal_fill_mode == "claude_session":
        return f"In your Claude portal session, type: portal {pid}"
    return f"Open Portals in ARIADNE and press \"Fill with ARIADNE\" for #{pid} (at the laptop)."


def prepare(s: Session, store: BlobStore, p: Position, today: date):
    from ariadne.portal.pack import build_pack
    return build_pack(s, store, p, today)


def run_portals(s: Session, store: BlobStore, today: date, limit: int = DAILY_PACKS) -> PortalReport:
    r = PortalReport()
    auto = []
    for p in candidates(s, today):
        days = (p.deadline_date - today).days if p.deadline_date else None
        if invited(s, p) or (days is not None and days <= AUTO_DAYS and (p.score or 0) >= AUTO_MIN_SCORE):
            auto.append(p)
    for p in auto[:limit]:
        try:
            pack = prepare(s, store, p, today)
            s.add(Notification(kind="task", ref_type="position", ref_id=p.id,
                               text=f"🗂 Portal #{p.id} is ready: {p.title} ({p.university})"
                                    + (f", deadline {p.deadline_date}" if p.deadline_date else "") + ". "
                                    + how_to_start(s, p.id) + "".join(f"\n⚠️ {i}" for i in pack.issues)))
            s.commit()
            r.packed.append(p.id)
        except Exception as exc:
            s.rollback()
            log.exception("pack for #%s failed", p.id)
            r.errors.append(f"#{p.id}: {type(exc).__name__}: {str(exc)[:120]}")
    r.waiting = len(candidates(s, today))
    for p in packed(s, today):
        if not p.deadline_date:
            continue
        days = (p.deadline_date - today).days
        pa = state(s, p.id)
        if days in NUDGE_DAYS and days not in (pa.nudged or []):
            pa.nudged = list(pa.nudged or []) + [days]
            when = "today" if days == 0 else f"in {days} day{'s' if days > 1 else ''}"
            s.add(Notification(kind="task", ref_type="position", ref_id=p.id,
                               text=f"⏰ Portal #{p.id} deadline {when}: {p.title} ({p.university}). "
                                    + how_to_start(s, p.id)))
            r.nudged.append(p.id)
    s.commit()
    return r
