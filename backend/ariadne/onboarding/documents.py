"""The user's uploaded documents: stored encrypted, described in the documents table.

Accepted: PDF, Word (.docx, .doc), PNG and JPEG. The type is checked from the file's first bytes,
not from its name. One CV is "current" at a time (the one used everywhere); uploading a new CV
makes it current.
"""
import hashlib
import re

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from ariadne.core.config import get_settings
from ariadne.core.storage import BlobStore
from ariadne.db.models import DOCUMENT_KINDS, Document
from ariadne.db.tenancy import TenancyError, current_tenant

TYPES = {  # signature -> (content type, extensions)
    b"%PDF-": ("application/pdf", (".pdf",)),
    b"PK\x03\x04": ("application/vnd.openxmlformats-officedocument.wordprocessingml.document", (".docx",)),
    b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1": ("application/msword", (".doc",)),
    b"\x89PNG\r\n\x1a\n": ("image/png", (".png",)),
    b"\xff\xd8\xff": ("image/jpeg", (".jpg", ".jpeg")),
}


POSITION_KINDS = ("statement", "proposal", "template")


class DocumentError(ValueError):
    pass


def sniff(data: bytes, filename: str) -> str:
    ext = "." + filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    for sig, (ctype, exts) in TYPES.items():
        if data.startswith(sig):
            if ext not in exts:
                raise DocumentError(f"The file content does not match its name ({filename}).")
            return ctype
    raise DocumentError("Upload a PDF, Word (.docx or .doc), PNG or JPEG file.")


def clean_filename(name: str) -> str:
    name = (name or "document").replace("\\", "/").rsplit("/", 1)[-1]
    name = re.sub(r"[^\w .()\-]", "_", name).strip(" .") or "document"
    return name[:200]


def _tenant(s: Session) -> int:
    uid = current_tenant(s)
    if uid is None:
        raise TenancyError("documents are handled in a tenant session")
    return uid


def add(s: Session, store: BlobStore, *, kind: str, filename: str, data: bytes, label: str = "",
        position_id: int | None = None) -> Document:
    uid = _tenant(s)
    if kind not in DOCUMENT_KINDS:
        raise DocumentError(f"kind must be one of {', '.join(DOCUMENT_KINDS)}")
    if not data:
        raise DocumentError("The file is empty.")
    limit = get_settings().max_upload_mb * 1024 * 1024
    if len(data) > limit:
        raise DocumentError(f"The file is larger than {get_settings().max_upload_mb} MB.")
    filename = clean_filename(filename)
    ctype = sniff(data, filename)
    if position_id is None and kind in POSITION_KINDS:
        raise DocumentError("Statements, proposals and templates belong to a position: add them on the position.")
    if kind == "cv":
        s.execute(update(Document).where(Document.kind == "cv").values(is_current=False))
    key = store.put(uid, data)
    doc = Document(kind=kind, label=(label or "").strip()[:200] or filename, filename=filename, content_type=ctype,
                   size_bytes=len(data), sha256=hashlib.sha256(data).hexdigest(), blob_key=key, is_current=True,
                   position_id=position_id)
    s.add(doc)
    s.flush()
    return doc


def get(s: Session, doc_id: int) -> Document:
    _tenant(s)
    doc = s.get(Document, doc_id)
    if doc is None:
        raise LookupError("document not found")
    return doc


def read(s: Session, store: BlobStore, doc_id: int) -> tuple[Document, bytes]:
    doc = get(s, doc_id)
    return doc, store.get(_tenant(s), doc.blob_key)


def current_cv(s: Session) -> Document | None:
    _tenant(s)
    return s.scalar(select(Document).where(Document.kind == "cv", Document.is_current.is_(True))
                    .order_by(Document.id.desc()))


def make_current_cv(s: Session, doc_id: int) -> Document:
    doc = get(s, doc_id)
    if doc.kind != "cv":
        raise DocumentError("Only a CV can be made the current CV.")
    s.execute(update(Document).where(Document.kind == "cv").values(is_current=False))
    doc.is_current = True
    s.flush()
    return doc


def remove(s: Session, store: BlobStore, doc_id: int) -> None:
    doc = get(s, doc_id)
    store.delete(_tenant(s), doc.blob_key)
    s.delete(doc)
    s.flush()


def listing(s: Session) -> list[Document]:
    """The user's general documents (statements, proposals and templates of a position are listed there)."""
    _tenant(s)
    return list(s.scalars(select(Document).where(Document.position_id.is_(None))
                          .order_by(Document.kind, Document.id.desc())))
