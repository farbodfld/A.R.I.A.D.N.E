"""The user's tracked positions. Counts are computed by SQL over the whole table, never by a model."""
from datetime import date, datetime

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import case, func, or_, select
from sqlalchemy.orm import Session

from ariadne.accounts import settings as user_settings
from ariadne.api.deps import tenant_db
from ariadne.db.models import ExcludedPosition, Notification, Position, Run
from ariadne.discovery import runner, runs
from ariadne.discovery.pipeline import forget_skipped

router = APIRouter(prefix="/api", tags=["positions"])


class PositionOut(BaseModel):
    model_config = {"from_attributes": True}
    id: int
    source: str
    title: str
    university: str | None
    score: int | None
    funding: str
    deadline_text: str | None
    deadline_date: date | None
    apply_method: str | None
    type: str | None
    closed: bool
    link: str | None
    created_at: datetime | None = None


class PositionDetail(PositionOut):
    contact_policy: str | None = None
    outreach_note: str | None = None
    supervisor_contact: str | None
    fit_note: str | None
    fit_reason: str | None
    application_route: str | None
    status: str | None
    email_done: bool
    portal_done: bool


class CloseIn(BaseModel):
    reason: str = Field(default="", max_length=300)


class RunIn(BaseModel):
    source: str = "all"


def summary(s: Session, today: date) -> dict:
    """Every number here is counted over the whole table."""
    open_ = Position.closed.is_(False)
    row = s.execute(select(
        func.count().filter(open_),
        func.count().filter(Position.closed.is_(True)),
        func.count().filter(open_, Position.score >= 70),
        func.count().filter(open_, Position.score >= 50, Position.score < 70),
        func.count().filter(open_, Position.score < 50),
        func.count().filter(open_, Position.deadline_date.is_not(None), Position.deadline_date >= today,
                            Position.deadline_date <= date.fromordinal(today.toordinal() + 14)),
    ).select_from(Position)).one()
    excluded = s.scalar(select(func.count()).select_from(ExcludedPosition))
    return {"open": row[0], "closed": row[1], "green": row[2], "yellow": row[3], "orange": row[4],
            "deadline_within_14_days": row[5], "excluded": excluded}


@router.get("/positions/summary")
def get_summary(s: Session = Depends(tenant_db)):
    tz = user_settings.get(s).timezone
    return summary(s, runs.local_today(tz))


@router.get("/positions", response_model=list[PositionOut])
def list_positions(state: str = Query("open", pattern="^(open|closed|all)$"), q: str = "",
                   sort: str = Query("score", pattern="^(score|deadline|newest)$"), s: Session = Depends(tenant_db)):
    stmt = select(Position)
    if state != "all":
        stmt = stmt.where(Position.closed.is_(state == "closed"))
    if q.strip():
        like = f"%{q.strip()[:100]}%"
        stmt = stmt.where(or_(Position.title.ilike(like), Position.university.ilike(like), Position.type.ilike(like)))
    if sort == "score":
        stmt = stmt.order_by(Position.score.desc().nulls_last(), Position.id)
    elif sort == "deadline":
        stmt = stmt.order_by(case((Position.deadline_date.is_(None), 1), else_=0), Position.deadline_date, Position.id)
    else:
        stmt = stmt.order_by(Position.id.desc())
    return [PositionOut.model_validate(p) for p in s.scalars(stmt.limit(1000))]


@router.get("/positions/excluded")
def excluded(s: Session = Depends(tenant_db)):
    return [{"id": e.id, "source": e.source, "title": e.title, "reason": e.reason, "link": e.link}
            for e in s.scalars(select(ExcludedPosition).order_by(ExcludedPosition.sort_order.desc()).limit(500))]


def _get(s: Session, pid: int) -> Position:
    p = s.get(Position, pid)
    if p is None:
        raise HTTPException(404, "Position not found.")
    return p


@router.get("/positions/{pid}", response_model=PositionDetail)
def detail(pid: int, s: Session = Depends(tenant_db)):
    return PositionDetail.model_validate(_get(s, pid))


@router.post("/positions/{pid}/close", response_model=PositionDetail)
def close(pid: int, body: CloseIn, s: Session = Depends(tenant_db)):
    p = _get(s, pid)
    if not p.closed:
        p.closed = True
        p.add_status(f"CLOSED by you{': ' + body.reason.strip() if body.reason.strip() else ''}.",
                     on=runs.local_today(user_settings.get(s).timezone))
    return PositionDetail.model_validate(p)


@router.post("/positions/{pid}/reopen", response_model=PositionDetail)
def reopen(pid: int, s: Session = Depends(tenant_db)):
    p = _get(s, pid)
    if p.closed:
        p.closed = False
        p.add_status("Reopened by you.", on=runs.local_today(user_settings.get(s).timezone))
    return PositionDetail.model_validate(p)


@router.post("/discovery/run")
def run_now(body: RunIn, s: Session = Depends(tenant_db)):
    kinds = ["jobsac", "findaphd"] if body.source == "all" else [body.source]
    try:
        rs = runs.request(s, kinds)
    except ValueError as e:
        raise HTTPException(422, str(e))
    return {"runs": [{"id": r.id, "kind": r.kind, "status": r.status} for r in rs]}


@router.get("/discovery/runs")
def run_history(s: Session = Depends(tenant_db)):
    return [{"id": r.id, "kind": r.kind, "status": r.status, "trigger": r.trigger, "ok": r.ok,
             "created_at": r.created_at, "started_at": r.started_at, "finished_at": r.finished_at,
             "added": (r.report or {}).get("added"), "errors": ((r.report or {}).get("errors") or [])[:5],
             "error": (r.report or {}).get("error")}
            for r in s.scalars(select(Run).where(Run.kind.in_(runner.SOURCES)).order_by(Run.id.desc()).limit(20))]


@router.post("/discovery/rescreen-skipped")
def rescreen_skipped(s: Session = Depends(tenant_db)):
    """After changing research interests: adverts skipped as off topic or low fit are screened again."""
    return {"forgotten": forget_skipped(s)}


@router.get("/notifications")
def notifications(s: Session = Depends(tenant_db)):
    return [{"id": n.id, "kind": n.kind, "text": n.text, "created_at": n.created_at, "read": n.read_at is not None}
            for n in s.scalars(select(Notification).order_by(Notification.id.desc()).limit(30))]


@router.post("/notifications/read", status_code=204)
def mark_read(s: Session = Depends(tenant_db)):
    from ariadne.core.timeutil import utcnow
    for n in s.scalars(select(Notification).where(Notification.read_at.is_(None))):
        n.read_at = utcnow()
