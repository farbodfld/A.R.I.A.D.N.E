"""The review in the web app: drafts by category, Approve / Edit / Deny (same rules as Telegram)."""
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ariadne.accounts import settings as user_settings
from ariadne.api.deps import current_user, tenant_db
from ariadne.approvals import service
from ariadne.core.storage import get_store
from ariadne.db.models import Draft, User, UserTask
from ariadne.discovery import runs
from ariadne.llm.client import BudgetExceeded, LLMClient, MissingAPIKey
from ariadne.mail.gmail_auth import GmailAuthError

router = APIRouter(prefix="/api", tags=["drafts"])


class DraftOut(BaseModel):
    id: int
    kind: str
    status: str
    to: str
    subject: str
    body: str
    attachments: list[dict]
    notes: list[str]
    issues: list[str]
    blocked: str | None
    version: int
    position_id: int | None
    position_ids: list[int]
    position_title: str | None
    university: str | None
    score: int | None
    deadline: str | None
    created_at: datetime | None


class EditIn(BaseModel):
    text: str = Field(max_length=20000)


class ApproveAllIn(BaseModel):
    kind: str
    confirm: bool = False


def gmail_for(user_id: int):
    """Replaced in tests."""
    from ariadne.mail.gmail import GmailClient
    return GmailClient(user_id)


def llm_for(user_id: int):
    """Replaced in tests."""
    return LLMClient(user_id)


def _out(s, d: Draft) -> DraftOut:
    p = service.position_of(s, d)
    return DraftOut(id=d.id, kind=d.kind, status=d.status, to=d.to, subject=d.subject, body=d.body,
                    attachments=d.attachments or [], notes=[str(n) for n in d.notes or []],
                    issues=[str(i) for i in d.issues or []], blocked=service.blocking_reason(s, d) if d.status in service.OPEN else None,
                    version=d.version, position_id=d.position_id, position_ids=d.all_position_ids,
                    position_title=p.title if p else None, university=p.university if p else None,
                    score=p.score if p else None, deadline=p.deadline_date.isoformat() if p and p.deadline_date else None,
                    created_at=d.created_at)


def _get(s, draft_id: int) -> Draft:
    d = s.get(Draft, draft_id)
    if d is None:
        raise HTTPException(404, "Draft not found.")
    return d


def _today(s):
    return runs.local_today(user_settings.get(s).timezone)


def _gmail(uid: int):
    try:
        return gmail_for(uid)
    except GmailAuthError as e:
        raise HTTPException(422, f"{e} (Set up ARIADNE, step 6)")


@router.get("/drafts/overview")
def overview(s: Session = Depends(tenant_db)):
    return {"categories": service.overview(s)}


@router.get("/drafts", response_model=list[DraftOut])
def list_drafts(kind: str | None = None, s: Session = Depends(tenant_db)):
    if kind is not None and kind not in service.STAGE:
        raise HTTPException(422, "Unknown category.")
    return [_out(s, d) for d in service.pending(s, kind)]


@router.get("/drafts/history", response_model=list[DraftOut])
def history(s: Session = Depends(tenant_db)):
    rows = s.scalars(select(Draft).where(Draft.status.not_in(service.OPEN)).order_by(Draft.id.desc()).limit(50))
    return [_out(s, d) for d in rows]


@router.get("/drafts/{draft_id}", response_model=DraftOut)
def get_draft(draft_id: int, s: Session = Depends(tenant_db)):
    return _out(s, _get(s, draft_id))


@router.post("/drafts/{draft_id}/approve", response_model=DraftOut)
def approve(draft_id: int, user: User = Depends(current_user), s: Session = Depends(tenant_db)):
    d = _get(s, draft_id)
    problem = service.blocking_reason(s, d)
    if problem:
        raise HTTPException(422, problem)
    try:
        service.approve(s, d, _gmail(user.id), get_store(), _today(s), via="web")
    except service.ApprovalError as e:
        raise HTTPException(422, str(e))
    return _out(s, d)


@router.post("/drafts/{draft_id}/deny", response_model=DraftOut)
def deny(draft_id: int, user: User = Depends(current_user), s: Session = Depends(tenant_db)):
    d = _get(s, draft_id)
    gmail = None
    try:
        gmail = gmail_for(user.id)
    except Exception:
        pass                                   # deny works without Gmail; the Gmail copy stays until next sync
    try:
        service.deny(s, d, gmail, _today(s), via="web")
    except service.ApprovalError as e:
        raise HTTPException(422, str(e))
    return _out(s, d)


@router.post("/drafts/{draft_id}/edit", response_model=DraftOut)
def edit(draft_id: int, body: EditIn, user: User = Depends(current_user), s: Session = Depends(tenant_db)):
    d = _get(s, draft_id)
    gmail = None
    try:
        gmail = gmail_for(user.id)
    except Exception:
        pass
    try:
        service.edit(s, d, body.text, llm_for(user.id), gmail, get_store() if gmail else None)
    except service.ApprovalError as e:
        raise HTTPException(422, str(e))
    except MissingAPIKey as e:
        raise HTTPException(422, str(e))
    except BudgetExceeded as e:
        raise HTTPException(429, f"{e}. Write the full new email instead, or raise the budget.")
    return _out(s, d)


@router.post("/drafts/approve-all")
def approve_all(body: ApproveAllIn, user: User = Depends(current_user), s: Session = Depends(tenant_db)):
    if body.kind not in service.STAGE:
        raise HTTPException(422, "Unknown category.")
    if not body.confirm:
        raise HTTPException(422, "Confirm first: every email in this category will be sent and cannot be undone.")
    gmail, results = _gmail(user.id), []
    for d in service.pending(s, body.kind):
        try:
            results.append({"id": d.id, "ok": True, "message": service.approve(s, d, gmail, get_store(), _today(s), via="web")})
        except service.ApprovalError as e:
            results.append({"id": d.id, "ok": False, "message": str(e)})
        except Exception as exc:
            s.rollback()
            results.append({"id": d.id, "ok": False, "message": f"{type(exc).__name__}"})
    return {"results": results}


@router.post("/outreach/run")
def run_outreach_now(s: Session = Depends(tenant_db)):
    r = runs.request(s, ["outreach"])[0]
    return {"run": {"id": r.id, "kind": r.kind, "status": r.status}}


@router.get("/tasks")
def tasks(s: Session = Depends(tenant_db)):
    return [{"id": t.id, "text": t.text, "due_on": t.due_on, "position_id": t.position_id}
            for t in s.scalars(select(UserTask).where(UserTask.done.is_(False)).order_by(UserTask.due_on, UserTask.id))]


@router.post("/tasks/{task_id}/done", status_code=204)
def task_done(task_id: int, s: Session = Depends(tenant_db)):
    t = s.get(UserTask, task_id)
    if t is None:
        raise HTTPException(404, "Task not found.")
    t.done = True
