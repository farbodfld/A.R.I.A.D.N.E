"""A portal pack: everything needed to apply for one position, with no model calls.

Copied from phd-assistant app/portal/pack.py; adapted:
- per user: the pack lives in data/portals/u<user id>/<position id>/ (portal_pack.json, Portal_Pack.md and
  files/ with decrypted copies of the files to upload: CV, transcripts, certificates, English test, and the
  latest statement, proposal and university template of the position). The copies are removed when the
  application is submitted or skipped (housekeeping removes stale ones);
- the applicant's own profile (referees, English evidence, fee status) instead of profile.yaml;
- the pack and its state are stored in portal_applications as well as on disk;
- no AI writing ban fields.
"""
import json
import re
import shutil
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from ariadne.core.config import get_settings
from ariadne.core.storage import BlobStore
from ariadne.db.models import Document, Draft, EmailMessage, Position
from ariadne.db.tenancy import current_tenant
from ariadne.knowledge.loader import institutions_for
from ariadne.onboarding import documents as docs
from ariadne.onboarding import profile as profile_svc
from ariadne.portal.programmes import cap_status
from ariadne.portal.queue import get_or_create

PACK_NAME = "Portal_Pack.md"
JSON_NAME = "portal_pack.json"
FILES_DIR = "files"
SUBMITTED_DIR = "submitted"
RULE_KEYS = ("application_limit", "english", "funding_note", "funding_ambiguity", "entry_requirement",
             "process_note", "portal_notes")
SESSION_STEPS = [
    "Read the advert and its How to apply section; note every required document, length and file naming rule.",
    "Look for the university's own templates (proposal, personal statement, training needs, CV) and use them.",
    "Use the statement and proposal in files/ when they fit; otherwise write the documents from the verified "
    "profile facts only, and show each one to the applicant first.",
    "Fill the portal page by page; upload files from files/. Press Save on each page, never Submit.",
    "Stop before Submit. The applicant handles login, passport, visa, immigration questions, declarations and fees.",
    "After Submit: put the final version of every file you wrote, plus submitted.json (uploaded files with kind, "
    "referees, key answers, reference), in the `submitted` folder next to this pack.",
    "Then the applicant presses \"I submitted\" in ARIADNE (or sends /done <id> <reference> in Telegram).",
]
LEFT_FOR_USER = ["Log in or create the account (password)", "Passport number and upload, visa uploads",
                 "Immigration questions and declarations", "Any fee", "Submit"]


@dataclass
class Pack:
    position_id: int
    folder: Path
    data: dict
    issues: list[str] = field(default_factory=list)


def user_dir(user_id: int) -> Path:
    return get_settings().portals_dir / f"u{user_id}"


def position_dir(user_id: int, pid: int) -> Path:
    return user_dir(user_id) / str(pid)


def _history(s: Session, p: Position) -> list[dict]:
    out = []
    for e in s.scalars(select(EmailMessage).where(EmailMessage.position_id == p.id).order_by(EmailMessage.sent_at)):
        out.append({"date": e.sent_at.date().isoformat() if e.sent_at else "", "direction": e.direction,
                    "who": e.sender if e.direction == "in" else (e.recipients or ""),
                    "category": e.category or "", "about": (e.summary or e.subject or "")[:240]})
    if not any(h["direction"] == "out" for h in out):
        for d in s.scalars(select(Draft).where(Draft.position_id == p.id, Draft.status == "sent").order_by(Draft.created_at)):
            out.append({"date": d.created_at.date().isoformat() if d.created_at else "", "direction": "out",
                        "who": d.to, "category": d.kind, "about": d.subject or ""})
        out.sort(key=lambda h: h["date"])
    return out


def _rules(p: Position) -> list[dict]:
    out = []
    for inst in institutions_for(f"{p.university} {p.title}"):
        r = {k: inst[k] for k in RULE_KEYS if inst.get(k)}
        if r:
            out.append({"institution": inst["name"], **r})
    return out


def _english(p: Position, prof) -> str:
    for inst in institutions_for(p.university):
        if inst.get("english"):
            e = inst["english"]
            return e if isinstance(e, str) else e.get("note", "")
    t = prof.english_test
    if t and t.name:
        return f"{t.name} {t.overall}".strip() + (f" ({t.components})" if t.components else "") + (f", {t.date}" if t.date else "")
    uk = [e for e in prof.education if re.search(r"united kingdom|\buk\b|england|scotland|wales|ireland|usa|united states|"
                                                  r"canada|australia|new zealand", (e.country or "").lower())]
    if uk:
        e = uk[0]
        return (f"No English test in the profile. A degree taught in English may count: {e.degree}, {e.institution} "
                f"({e.country}). Check the university's English requirement.")
    return "No English test in the profile. Check the university's English requirement."


def _fee_status(prof) -> str:
    return {"international": "International (overseas); applying for funded positions.",
            "home": "Home fees."}.get(prof.fee_status, "Not set in the profile: check before answering fee questions.")


def _safe(name: str) -> str:
    return re.sub(r"[^\w .()\-]", "_", name).strip(" .") or "file"


def _pack_files(s: Session, p: Position) -> list[Document]:
    """The user's general documents to upload, and the newest statement, proposal (PDF) and template of the position."""
    general = [d for d in docs.listing(s) if d.kind in ("cv", "transcript", "certificate", "english_test", "writing_sample")
               and (d.kind != "cv" or d.is_current)]
    own = []
    for kind in ("statement", "proposal", "template"):
        q = select(Document).where(Document.position_id == p.id, Document.kind == kind)
        if kind != "template":
            q = q.where(Document.content_type == "application/pdf")
        d = s.scalar(q.order_by(Document.id.desc()))
        if d is not None:
            own.append(d)
    return general + own


def _write_files(s: Session, store: BlobStore, p: Position, folder: Path) -> list[dict]:
    out_dir = folder / FILES_DIR
    if out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True)
    out, used = [], set()
    for d in _pack_files(s, p):
        _, data = docs.read(s, store, d.id)
        name = _safe(d.filename)
        if name in used:
            name = f"{d.id}_{name}"
        used.add(name)
        (out_dir / name).write_bytes(data)
        out.append({"file": f"{FILES_DIR}/{name}", "kind": d.kind, "label": d.label})
    return out


def pack_data(s: Session, p: Position, today: date, files: list[dict]) -> tuple[dict, list[str]]:
    prof = profile_svc.data_of(profile_svc.get(s))
    kinds = {f["kind"] for f in files}
    issues = []
    if "cv" not in kinds:
        issues.append("no CV uploaded (Set up ARIADNE, step 2)")
    if "transcript" not in kinds:
        issues.append("no transcripts uploaded (Set up ARIADNE, step 2)")
    days = (p.deadline_date - today).days if p.deadline_date else None
    cap = cap_status(s, p)
    if cap and cap["full"]:
        issues.insert(0, f"programme cap reached: {cap['name']} allows {cap['max']} and that many are submitted")
    data = {
        "id": p.id, "title": p.title, "university": p.university, "supervisor": p.supervisor_contact,
        "deadline": {"text": p.deadline_text, "date": p.deadline_date.isoformat() if p.deadline_date else None,
                     "days_left": days},
        "score": p.score, "fit_note": p.fit_note, "fit_reason": p.fit_reason, "funding": p.funding,
        "advert_url": p.link, "apply_method": p.apply_method, "application_route": p.application_route,
        "source": p.source,
        "programme_cap": cap,
        "institution_rules": _rules(p),
        "contact_history": _history(s, p),
        "files": files,
        "applicant": {"name": prof.full_name, "email": prof.email, "fee_status": _fee_status(prof),
                      "english": _english(p, prof)},
        "referees": [{k: getattr(r, k) for k in ("title", "name", "position", "institution", "email", "relationship")}
                     for r in prof.referees],
        "session_steps": SESSION_STEPS,
        "left_for_applicant": LEFT_FOR_USER,
        "generated_on": today.isoformat(),
    }
    return data, issues


def render_md(d: dict, issues: list[str]) -> str:
    dl = d["deadline"]
    when = dl["date"] or "rolling"
    if dl["days_left"] is not None:
        when += f" ({dl['days_left']} days left)"
    a = d["applicant"]
    lines = [f"# Portal pack #{d['id']}: {d['title']}", "",
             f"- University: {d['university']}", f"- Supervisor: {d['supervisor'] or 'see the advert'}",
             f"- Deadline: {when}" + (f". Advert says: {dl['text']}" if dl["text"] else ""),
             f"- Score: {d['score']}" + (f". Fit: {d['fit_note']}" if d["fit_note"] else ""),
             f"- Funding: {d['funding'] or 'see the advert'}", f"- Advert: {d['advert_url'] or ''}",
             f"- Apply method: {d['apply_method'] or ''}" + (f" ({d['application_route']})" if d["application_route"] else ""),
             f"- Applicant: {a['name']}", f"- Fee status: {a['fee_status']}", ""]
    cap = d["programme_cap"]
    if cap:
        lines += ["## Programme cap", f"- {cap['name']}: max {cap['max']}. {cap['note']}",
                  f"- Already submitted in this programme: {', '.join('#' + str(i) for i in cap['submitted']) or 'none'}"
                  + (" (CAP REACHED: do not apply)" if cap["full"] else ""),
                  f"- Other open positions in this programme: {', '.join('#' + str(i) for i in cap['open_in_programme']) or 'none'}",
                  ""]
    if d["institution_rules"]:
        lines.append("## Institution rules")
        for r in d["institution_rules"]:
            for k, v in r.items():
                if k == "institution":
                    continue
                vals = v if isinstance(v, list) else [v]
                lines += [f"- {r['institution']}, {k.replace('_', ' ')}: {x if not isinstance(x, dict) else x.get('note', x)}" for x in vals]
        lines.append("")
    lines.append("## Contact history")
    lines += [f"- {h['date']} {'<-' if h['direction'] == 'in' else '->'} {h['who']} [{h['category']}] {h['about']}"
              for h in d["contact_history"]] or ["- none"]
    lines += ["", "## Files to upload (in files/)"]
    lines += [f"- {f['file']} ({f['kind']})" for f in d["files"]] or ["- none"]
    lines += ["", "## Referees (ask the applicant which ones, before any reference request is sent)"]
    lines += [f"- {r['title']} {r['name']}, {r['position']}, {r['institution']}, {r['email']}".replace("  ", " ")
              for r in d["referees"]] or ["- none in the profile"]
    lines += ["", "## English", f"- {a['english']}", "", "## Portal steps"]
    lines += [f"{i}. {x}" for i, x in enumerate(d["session_steps"], 1)]
    lines += ["", "## Left for the applicant"] + [f"- {x}" for x in d["left_for_applicant"]]
    if issues:
        lines += ["", "## Issues"] + [f"- {x}" for x in issues]
    return "\n".join(lines) + "\n"


def build_pack(s: Session, store: BlobStore, p: Position, today: date) -> Pack:
    uid = current_tenant(s)
    folder = position_dir(uid, p.id)
    folder.mkdir(parents=True, exist_ok=True)
    files = _write_files(s, store, p, folder)
    data, issues = pack_data(s, p, today, files)
    (folder / PACK_NAME).write_text(render_md(data, issues), encoding="utf-8")
    (folder / JSON_NAME).write_text(json.dumps({**data, "issues": issues}, ensure_ascii=False, indent=2), encoding="utf-8")
    pa = get_or_create(s, p)
    if pa.status == "skipped":
        pa.status = "packed"
    pa.packed_on, pa.pack, pa.issues, pa.folder = today, data, issues, str(folder)
    p.add_status("Portal pack prepared.", on=today)
    return Pack(p.id, folder, data, issues)


def remove_copies(user_id: int, pid: int, keep_submitted: bool = False) -> None:
    """Delete the decrypted copies of this position's pack (after Submit or Skip)."""
    folder = position_dir(user_id, pid)
    if not folder.exists():
        return
    if keep_submitted:
        shutil.rmtree(folder / FILES_DIR, ignore_errors=True)
    else:
        shutil.rmtree(folder, ignore_errors=True)
