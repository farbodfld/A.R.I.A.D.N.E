"""What was actually submitted through a portal: files written during the application, and its manifest.

Copied from phd-assistant app/portal/submitted.py; adapted: the files are stored as the user's encrypted
documents linked to the position (then the decrypted pack folder is removed); state on portal_applications;
no Google Drive.

The Claude session (option B) or the user puts the final files and submitted.json in a `submitted` folder next to
the pack: data/portals/u<user>/<position>/submitted/. submitted.json (all optional):
{"submitted_on": "2026-11-27", "reference": "ABC123", "portal_url": "...",
 "uploaded": [{"file": "Research_Proposal.pdf", "kind": "proposal", "note": "on the university template"},
              {"file": "CV.pdf", "kind": "cv"}],
 "referees": ["Dr A", "Dr B"], "answers": {"funding": "..."}, "notes": "..."}
"""
import json
import logging
from dataclasses import dataclass, field
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from ariadne.core.storage import BlobStore
from ariadne.db.models import Document, Position
from ariadne.db.tenancy import current_tenant
from ariadne.onboarding import documents as docs
from ariadne.portal.pack import SUBMITTED_DIR, position_dir, remove_copies
from ariadne.portal.queue import get_or_create, mark_submitted

log = logging.getLogger("portal")
MANIFEST = "submitted.json"
KINDS = {"proposal": "proposal", "statement": "statement", "personal_statement": "statement"}
PREFIX = "submitted_"


@dataclass
class Submission:
    position_id: int
    files: list[str] = field(default_factory=list)          # newly recorded files (names)
    manifest: dict = field(default_factory=dict)
    closed: list[int] = field(default_factory=list)          # closed by a programme cap
    issues: list[str] = field(default_factory=list)


def _guess_kind(name: str) -> str:
    n = name.lower()
    for key in ("proposal", "statement"):
        if key in n:
            return key
    return "other"


def ingest(s: Session, store: BlobStore, p: Position, today: date) -> Submission:
    """Record new files from the submitted folder (encrypted, linked to the position) and keep the manifest."""
    sub = Submission(p.id)
    local = position_dir(current_tenant(s), p.id) / SUBMITTED_DIR
    if not local.exists():
        return sub
    mf = local / MANIFEST
    if mf.exists():
        try:
            sub.manifest = json.loads(mf.read_text(encoding="utf-8"))
        except ValueError as exc:
            sub.issues.append(f"submitted.json unreadable: {exc}")
    kinds = {u.get("file"): KINDS.get(u.get("kind", ""), "other") for u in sub.manifest.get("uploaded", [])
             if isinstance(u, dict) and u.get("file")}
    known = set(s.scalars(select(Document.filename).where(Document.position_id == p.id)))
    for f in sorted(local.iterdir()):
        if not f.is_file() or f.name == MANIFEST:
            continue
        name = docs.clean_filename(PREFIX + f.name)
        if name in known:
            continue
        kind = kinds.get(f.name) or _guess_kind(f.name)
        try:
            docs.add(s, store, kind=kind if kind in ("statement", "proposal") else "other", filename=name,
                           data=f.read_bytes(), label=f"Submitted: {f.name}", position_id=p.id)
        except docs.DocumentError as exc:
            sub.issues.append(f"{f.name} not stored: {exc}")
            continue
        sub.files.append(f.name)
    pa = get_or_create(s, p)
    pa.submitted_files = sorted(set(pa.submitted_files or []) | set(sub.files))
    if sub.manifest:
        pa.manifest = sub.manifest
    return sub


def summary(sub: Submission) -> str:
    m = sub.manifest
    parts = []
    uploaded = [u.get("file") for u in m.get("uploaded", []) if isinstance(u, dict)]
    if uploaded or sub.files:
        parts.append("with " + ", ".join(dict.fromkeys(uploaded or sub.files)))
    if m.get("referees"):
        parts.append("referees " + ", ".join(m["referees"]))
    return "; ".join(parts)


def record_submission(s: Session, store: BlobStore, p: Position, today: date, reference: str | None = None) -> Submission:
    """Mark the portal submitted, then bring in what was submitted, then remove the decrypted pack copies."""
    sub = ingest(s, store, p, today)
    ref = reference or sub.manifest.get("reference")
    sub.closed = mark_submitted(s, p, today, ref)
    line = summary(sub)
    if line:
        p.add_status(f"Submitted {line}.", on=today)
    s.flush()
    if not sub.issues:
        remove_copies(current_tenant(s), p.id)
    else:
        remove_copies(current_tenant(s), p.id, keep_submitted=True)
    return sub


def submission_info(s: Session, p: Position) -> dict:
    pa = get_or_create(s, p)
    rows = s.scalars(select(Document).where(Document.position_id == p.id, Document.filename.like(f"{PREFIX}%"))).all()
    return {"submitted_on": pa.submitted_on.isoformat() if pa.submitted_on else None, "reference": pa.reference,
            "manifest": pa.manifest or {}, "files": [{"id": d.id, "file": d.filename, "kind": d.kind} for d in rows]}
