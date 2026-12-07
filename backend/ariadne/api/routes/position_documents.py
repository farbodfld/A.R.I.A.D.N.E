"""Statements, proposals and university templates of one position: write (queued: the advert is read by the
worker), upload your own version or the template, revise ARIADNE's version. A new version replaces the earlier one
on emails of the position that are waiting for review."""
from datetime import datetime

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ariadne.api.deps import current_user, tenant_db
from ariadne.approvals import service
from ariadne.core.storage import get_store
from ariadne.db.models import WRITTEN_KINDS, Document, Position, User
from ariadne.discovery import runs
from ariadne.llm.client import BudgetExceeded, MissingAPIKey
from ariadne.onboarding import documents as docs
from ariadne.outreach import documents as wd

router = APIRouter(prefix="/api/positions", tags=["documents"])


class PositionDocumentOut(BaseModel):
    id: int
    kind: str
    label: str
    filename: str
    content_type: str
    size_bytes: int
    version: int | None
    revisable: bool
    created_at: datetime | None = None


class WriteIn(BaseModel):
    kind: str


class ReviseIn(BaseModel):
    instruction: str = Field(min_length=3, max_length=4000)


def _out(d: Document) -> PositionDocumentOut:
    return PositionDocumentOut(id=d.id, kind=d.kind, label=d.label, filename=d.filename, content_type=d.content_type,
                               size_bytes=d.size_bytes, version=d.version, revisable=bool(d.content),
                               created_at=d.created_at)


def _position(s: Session, pid: int) -> Position:
    p = s.get(Position, pid)
    if p is None:
        raise HTTPException(404, "Position not found.")
    return p


def _gmail(uid: int):
    from ariadne.api.routes.drafts import gmail_for
    try:
        return gmail_for(uid)
    except Exception:
        return None                    # the Gmail copy is refreshed at the next edit or sync


@router.get("/{pid}/documents", response_model=list[PositionDocumentOut])
def listing(pid: int, s: Session = Depends(tenant_db)):
    return [_out(d) for d in wd.for_position(s, _position(s, pid))]


@router.post("/{pid}/documents/write")
def write(pid: int, body: WriteIn, s: Session = Depends(tenant_db)):
    _position(s, pid)
    if body.kind not in WRITTEN_KINDS:
        raise HTTPException(422, "Choose statement or proposal.")
    r = runs.request(s, ["document"], params={"position_id": pid, "kind": body.kind})[0]
    return {"run": {"id": r.id, "kind": r.kind, "status": r.status}}


@router.post("/{pid}/documents", response_model=PositionDocumentOut, status_code=201)
async def upload(pid: int, kind: str = Form(...), file: UploadFile = File(...), user: User = Depends(current_user),
                 s: Session = Depends(tenant_db)):
    from ariadne.core.config import get_settings
    p = _position(s, pid)
    data = await file.read(get_settings().max_upload_mb * 1024 * 1024 + 1)
    try:
        row = wd.add_own(s, get_store(), p, kind, file.filename or "", data)
    except docs.DocumentError as e:
        raise HTTPException(422, str(e))
    if kind in WRITTEN_KINDS:
        service.use_on_open_drafts(s, p, row, _gmail(user.id), get_store())
    return _out(row)


@router.post("/{pid}/documents/{doc_id}/revise", response_model=PositionDocumentOut)
def revise(pid: int, doc_id: int, body: ReviseIn, user: User = Depends(current_user), s: Session = Depends(tenant_db)):
    from ariadne.api.routes.drafts import llm_for
    p = _position(s, pid)
    old = s.get(Document, doc_id)
    if old is None or old.position_id != p.id or old.kind not in WRITTEN_KINDS:
        raise HTTPException(404, "Document not found.")
    try:
        w = wd.revise_document(s, get_store(), p, old, llm_for(user.id), body.instruction)
    except wd.DocumentWriteError as e:
        raise HTTPException(422, str(e))
    except MissingAPIKey as e:
        raise HTTPException(422, str(e))
    except BudgetExceeded as e:
        raise HTTPException(429, f"{e}. Upload your own version instead, or raise the budget.")
    service.use_on_open_drafts(s, p, w.pdf, _gmail(user.id), get_store(), w.issues)
    return _out(w.pdf)
