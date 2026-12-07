"""Export: everything ARIADNE holds about the user, as one zip they can keep (data.json and their files,
decrypted). Secrets (API key, Google and Telegram tokens) and login sessions are left out."""
import io
import json
import zipfile
from datetime import date, datetime

from sqlalchemy import inspect, select
from sqlalchemy.orm import Session

from ariadne.core.storage import BlobStore
from ariadne.db import models as m
from ariadne.db.tenancy import current_tenant
from ariadne.onboarding import documents as docs

TABLES = [m.UserSettings, m.Profile, m.SearchPreferences, m.SearchLink, m.Position, m.Contact, m.ExcludedPosition,
          m.EmailMessage, m.Draft, m.Insight, m.UserTask, m.PortalApplication, m.Notification, m.Run, m.LLMCall,
          m.ChatHistory, m.Document]
SKIP = {"blob_key", "user_id", "password_hash"}
README = """ARIADNE export

data.json   every record ARIADNE keeps for your account, by table (positions, emails, drafts, documents...).
files/      your documents, decrypted: your uploads, and the statements, proposals, templates and submitted files
            of each position (files/<position id>/...).
Not included: your Anthropic API key, Google and Telegram tokens, and login sessions.
"""


def _plain(v):
    if isinstance(v, (datetime, date)):
        return v.isoformat()
    return v


def rows(s: Session, model) -> list[dict]:
    cols = [c.key for c in inspect(model).mapper.column_attrs if c.key not in SKIP]
    return [{c: _plain(getattr(r, c)) for c in cols} for r in s.scalars(select(model).order_by(model.id))]


def build_export(s: Session, store: BlobStore) -> bytes:
    uid = current_tenant(s)
    user = s.get(m.User, uid)
    data = {"exported_at": datetime.utcnow().isoformat() + "Z",
            "account": {"email": user.email, "display_name": user.display_name, "created_at": _plain(user.created_at)},
            "tables": {model.__tablename__: rows(s, model) for model in TABLES}}
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("README.txt", README)
        z.writestr("data.json", json.dumps(data, ensure_ascii=False, indent=1, default=str))
        for d in s.scalars(select(m.Document).order_by(m.Document.id)):
            try:
                _, blob = docs.read(s, store, d.id)
            except Exception:
                continue
            folder = f"files/{d.position_id}/" if d.position_id else "files/"
            z.writestr(f"{folder}{d.id}_{d.filename}", blob)
    return buf.getvalue()
