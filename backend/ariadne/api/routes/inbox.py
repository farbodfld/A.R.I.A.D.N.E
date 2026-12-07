"""The user's PhD correspondence: check now, import history, and read what was analysed."""
from datetime import date, timedelta

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from ariadne.accounts import secrets
from ariadne.api.deps import tenant_db
from ariadne.db.models import EmailMessage, Position
from ariadne.discovery import runs

router = APIRouter(prefix="/api", tags=["inbox"])


class BackfillIn(BaseModel):
    since: date


def _need_gmail(s: Session):
    if not secrets.has_secret(s, "gmail_token"):
        raise HTTPException(422, "Connect Gmail first (Set up ARIADNE, step 6).")


@router.post("/inbox/check")
def check_now(s: Session = Depends(tenant_db)):
    _need_gmail(s)
    r = runs.request(s, ["inbox"], params={"slot": "manual"})[0]
    return {"run": {"id": r.id, "kind": r.kind, "status": r.status}}


@router.post("/inbox/backfill")
def backfill(body: BackfillIn, s: Session = Depends(tenant_db)):
    _need_gmail(s)
    if body.since > date.today() or body.since < date.today() - timedelta(days=730):
        raise HTTPException(422, "Choose a date within the last two years.")
    r = runs.request(s, ["backfill"], params={"since": body.since.isoformat()})[0]
    return {"run": {"id": r.id, "kind": r.kind, "status": r.status}}


def email_out(e: EmailMessage, titles: dict[int, str]) -> dict:
    return {"id": e.id, "direction": e.direction, "sender": e.sender, "recipients": e.recipients,
            "subject": e.subject, "sent_at": e.sent_at, "category": e.category, "summary": e.summary,
            "position_id": e.position_id, "position_title": titles.get(e.position_id) if e.position_id else None,
            "thread_id": e.thread_id, "body": (e.body or "")[:4000]}


@router.get("/emails")
def emails(position_id: int | None = None, direction: str | None = None, s: Session = Depends(tenant_db)):
    q = select(EmailMessage).order_by(EmailMessage.sent_at.desc()).limit(200)
    if position_id is not None:
        q = q.where(EmailMessage.position_id == position_id)
    if direction in ("in", "out"):
        q = q.where(EmailMessage.direction == direction)
    rows = list(s.scalars(q))
    ids = {e.position_id for e in rows if e.position_id}
    titles = dict(s.execute(select(Position.id, Position.title).where(Position.id.in_(ids))).all()) if ids else {}
    return [email_out(e, titles) for e in rows]
