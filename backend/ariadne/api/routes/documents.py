from datetime import datetime
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ariadne.api.deps import tenant_db
from ariadne.core.storage import get_store
from ariadne.onboarding import documents as docs

router = APIRouter(prefix="/api/documents", tags=["documents"])


class DocumentOut(BaseModel):
    id: int
    kind: str
    label: str
    filename: str
    content_type: str
    size_bytes: int
    is_current: bool
    created_at: datetime | None = None


def _out(d) -> DocumentOut:
    return DocumentOut.model_validate(d, from_attributes=True)


@router.get("", response_model=list[DocumentOut])
def list_documents(s: Session = Depends(tenant_db)):
    return [_out(d) for d in docs.listing(s)]


@router.post("", response_model=DocumentOut, status_code=201)
async def upload(kind: str = Form(...), label: str = Form(""), file: UploadFile = File(...),
                 s: Session = Depends(tenant_db)):
    from ariadne.core.config import get_settings
    data = await file.read(get_settings().max_upload_mb * 1024 * 1024 + 1)
    try:
        return _out(docs.add(s, get_store(), kind=kind, filename=file.filename or "", data=data, label=label))
    except docs.DocumentError as e:
        raise HTTPException(422, str(e))


@router.get("/{doc_id}/file")
def download(doc_id: int, s: Session = Depends(tenant_db)):
    try:
        doc, data = docs.read(s, get_store(), doc_id)
    except LookupError:
        raise HTTPException(404, "Document not found.")
    return Response(data, media_type=doc.content_type, headers={
        "Content-Disposition": f"attachment; filename*=UTF-8''{quote(doc.filename)}",
        "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"})


@router.post("/{doc_id}/current", response_model=DocumentOut)
def make_current(doc_id: int, s: Session = Depends(tenant_db)):
    try:
        return _out(docs.make_current_cv(s, doc_id))
    except LookupError:
        raise HTTPException(404, "Document not found.")
    except docs.DocumentError as e:
        raise HTTPException(422, str(e))


@router.delete("/{doc_id}", status_code=204)
def delete(doc_id: int, s: Session = Depends(tenant_db)):
    try:
        docs.remove(s, get_store(), doc_id)
    except LookupError:
        raise HTTPException(404, "Document not found.")
