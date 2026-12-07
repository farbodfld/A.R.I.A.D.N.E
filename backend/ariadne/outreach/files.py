"""The user's uploaded files as email attachments. Replaces phd-assistant's master CV and transcript paths:
attachments are references to the user's own documents ({"document_id", "name", "kind"}); the bytes are
decrypted only at the moment an email or a Gmail draft is made."""
import mimetypes

from sqlalchemy import select
from sqlalchemy.orm import Session

from ariadne.core.storage import BlobStore
from ariadne.db.models import Document
from ariadne.onboarding import documents as docs


def ref(d: Document) -> dict:
    return {"document_id": d.id, "name": d.filename, "kind": d.kind}


def cv(s: Session) -> dict | None:
    d = docs.current_cv(s)
    return ref(d) if d else None


def transcripts(s: Session) -> list[dict]:
    return [ref(d) for d in s.scalars(select(Document).where(Document.kind == "transcript").order_by(Document.id))]


def missing(s: Session, attachments: list[dict] | None) -> list[str]:
    """Names of attachments whose document no longer exists (deleted since the draft was made)."""
    out = []
    for a in attachments or []:
        if s.get(Document, a.get("document_id") or 0) is None:
            out.append(a.get("name", "?"))
    return out


def materialise(s: Session, store: BlobStore, attachments: list[dict] | None) -> list[tuple[str, bytes, str]]:
    """(filename, bytes, mime type) for each attachment, decrypted for sending."""
    out = []
    for a in attachments or []:
        d, data = docs.read(s, store, a["document_id"])
        out.append((d.filename, data, d.content_type or mimetypes.guess_type(d.filename)[0] or "application/octet-stream"))
    return out


def certificates(s: Session) -> list[dict]:
    return [ref(d) for d in s.scalars(select(Document).where(Document.kind == "certificate").order_by(Document.id))]
