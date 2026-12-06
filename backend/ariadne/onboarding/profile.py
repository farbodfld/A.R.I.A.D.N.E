"""The user's profile: the only facts ARIADNE may state about them.

Shape generalised from phd-assistant knowledge/profile.yaml (education with modules and thesis,
experience with points, projects, languages, English test, publications, referees, and a list of
things never to mention). Flow: the CV is read by the strong model into a *draft*; the user
corrects it and *confirms* it. Nothing is ever guessed: anything not written in the CV stays empty.
"""
import base64
import io
from typing import Literal

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ariadne.core.storage import BlobStore
from ariadne.core.timeutil import utcnow
from ariadne.db.models import Profile
from ariadne.db.tenancy import TenancyError, current_tenant, tenant_session
from ariadne.onboarding import documents as docs

S = Field(default="", max_length=2000)


class Module(BaseModel):
    name: str = S
    mark: str = Field(default="", max_length=40, description="as written, e.g. 72, A, Distinction")


class Thesis(BaseModel):
    title: str = S
    mark: str = Field(default="", max_length=40)
    supervisor: str = S
    summary: str = Field(default="", max_length=4000)


class Education(BaseModel):
    degree: str = Field(default="", max_length=200, description="e.g. MSc Data Science, BSc Biology")
    institution: str = S
    department: str = S
    country: str = S
    start: str = Field(default="", max_length=40, description="as written, e.g. Oct 2024")
    end: str = Field(default="", max_length=40)
    classification: str = Field(default="", max_length=120, description="e.g. Distinction, 2:1, First")
    overall_mark: str = Field(default="", max_length=40)
    modules: list[Module] = Field(default_factory=list, max_length=60)
    thesis: Thesis | None = None


class Experience(BaseModel):
    role: str = S
    employer: str = S
    location: str = S
    start: str = Field(default="", max_length=40)
    end: str = Field(default="", max_length=40)
    points: list[str] = Field(default_factory=list, max_length=20)


class Project(BaseModel):
    title: str = S
    summary: str = Field(default="", max_length=4000)
    link: str = Field(default="", max_length=500)


class Language(BaseModel):
    language: str = Field(default="", max_length=60)
    level: str = Field(default="", max_length=60, description="e.g. native, fluent, B2")


class EnglishTest(BaseModel):
    name: str = Field(default="", max_length=60, description="e.g. IELTS Academic")
    overall: str = Field(default="", max_length=20)
    components: str = Field(default="", max_length=200, description="e.g. L 8, R 7.5, W 7, S 7")
    date: str = Field(default="", max_length=40)


class Publication(BaseModel):
    citation: str = Field(default="", max_length=2000)
    status: str = Field(default="", max_length=40, description="published, accepted, under review, preprint")
    link: str = Field(default="", max_length=500)


class Referee(BaseModel):
    title: str = Field(default="", max_length=40)
    name: str = Field(default="", max_length=200)
    position: str = S
    institution: str = S
    email: str = Field(default="", max_length=320)
    relationship: str = Field(default="", max_length=200, description="e.g. MSc dissertation supervisor")


class ProfileData(BaseModel):
    full_name: str = Field(default="", max_length=200)
    title: str = Field(default="", max_length=40)
    email: str = Field(default="", max_length=320)
    nationality: str = Field(default="", max_length=120)
    fee_status: Literal["home", "international", "unknown"] = "unknown"
    education: list[Education] = Field(default_factory=list, max_length=10)
    experience: list[Experience] = Field(default_factory=list, max_length=30)
    projects: list[Project] = Field(default_factory=list, max_length=30)
    skills: list[str] = Field(default_factory=list, max_length=80)
    languages: list[Language] = Field(default_factory=list, max_length=10)
    english_test: EnglishTest | None = None
    publications: list[Publication] = Field(default_factory=list, max_length=60)
    awards: list[str] = Field(default_factory=list, max_length=30)
    referees: list[Referee] = Field(default_factory=list, max_length=10)
    do_not_mention: list[str] = Field(default_factory=list, max_length=30,
                                      description="things the user never wants in applications; filled by the user")


class Extraction(BaseModel):
    profile: ProfileData
    check_these: list[str] = Field(default_factory=list, description="anything unclear the user should check")


INSTRUCTIONS = """Read the CV and fill the profile with facts written in it, nothing else.

Rules:
- Copy facts as written: names, dates, grades and marks exactly as they appear. Never convert, round or guess.
- If something is not in the CV, leave it empty. Never invent grades, modules, publications, test scores,
  referees or experience. Do not infer nationality or fee status: leave nationality empty unless stated and
  fee_status "unknown".
- Education: one entry per degree, most recent first. Modules and their marks only when listed.
- Experience: one entry per role, most recent first; points are short factual lines from the CV.
- Publications only when the CV lists them, with their status as stated.
- Referees only when the CV names them.
- Leave do_not_mention empty (the user fills it).
- In check_these, list anything unclear, cut off or ambiguous (e.g. a date range that does not parse, a mark
  without a scale)."""


class ProfileError(ValueError):
    pass


def _tenant(s: Session) -> int:
    uid = current_tenant(s)
    if uid is None:
        raise TenancyError("profiles are handled in a tenant session")
    return uid


def get(s: Session) -> Profile:
    _tenant(s)
    row = s.scalar(select(Profile))
    if row is None:
        row = Profile(data=ProfileData().model_dump(), status="empty")
        s.add(row)
        s.flush()
    return row


def data_of(row: Profile) -> ProfileData:
    return ProfileData.model_validate(row.data or {})


def save(s: Session, data: ProfileData) -> Profile:
    """The user's own edit. Keeps a confirmed profile confirmed (the user wrote it)."""
    row = get(s)
    row.data = data.model_dump()
    if row.status == "empty":
        row.status = "draft"
    s.flush()
    return row


def missing_for_confirm(data: ProfileData) -> list[str]:
    out = []
    if not data.full_name.strip():
        out.append("full name")
    if data.fee_status == "unknown":
        out.append("fee status (home or international)")
    if not data.education:
        out.append("at least one degree")
    for i, e in enumerate(data.education, 1):
        if not e.degree.strip() or not e.institution.strip():
            out.append(f"degree and institution of education entry {i}")
    return out


def confirm(s: Session) -> Profile:
    row = get(s)
    missing = missing_for_confirm(data_of(row))
    if missing:
        raise ProfileError("Fill in before confirming: " + ", ".join(missing) + ".")
    row.status = "confirmed"
    row.confirmed_at = utcnow()
    s.flush()
    return row


def docx_text(data: bytes) -> str:
    import docx
    d = docx.Document(io.BytesIO(data))
    parts = [p.text for p in d.paragraphs if p.text.strip()]
    for table in d.tables:
        for r in table.rows:
            cells = [c.text.strip() for c in r.cells if c.text.strip()]
            if cells:
                parts.append(" | ".join(dict.fromkeys(cells)))
    return "\n".join(parts)


def cv_message(content_type: str, data: bytes) -> list[dict]:
    """The CV as message content: PDFs and images go to the model as they are (layout kept)."""
    if content_type == "application/pdf":
        block = {"type": "document", "source": {"type": "base64", "media_type": "application/pdf",
                                                "data": base64.b64encode(data).decode()}}
    elif content_type in ("image/png", "image/jpeg"):
        block = {"type": "image", "source": {"type": "base64", "media_type": content_type,
                                             "data": base64.b64encode(data).decode()}}
    elif content_type.endswith("wordprocessingml.document"):
        text = docx_text(data)
        if not text.strip():
            raise ProfileError("This Word file has no readable text. Upload the CV as a PDF.")
        block = {"type": "text", "text": "CV text:\n\n" + text}
    else:
        raise ProfileError("Old .doc files cannot be read. Save the CV as PDF or .docx and upload it again.")
    return [{"role": "user", "content": [block, {"type": "text", "text": "Extract the profile from this CV."}]}]


def extract(user_id: int, store: BlobStore, llm, document_id: int | None = None, replace: bool = False) -> tuple[Profile, list[str]]:
    """Reads the CV with the strong model into a draft profile. A confirmed profile is only replaced
    when the user asks (replace=True). The user's do_not_mention and fee status are kept."""
    with tenant_session(user_id) as s:
        doc = docs.get(s, document_id) if document_id else docs.current_cv(s)
        if doc is None:
            raise ProfileError("Upload your CV first.")
        if doc.kind != "cv":
            raise ProfileError("Choose a CV to read the profile from.")
        row = get(s)
        if row.status == "confirmed" and not replace:
            raise ProfileError("Your profile is already confirmed. Ask to replace it to read the CV again.")
        _, data = docs.read(s, store, doc.id)
        content_type, doc_id = doc.content_type, doc.id
        keep = data_of(row)
    result = llm.complete("extract_profile", cv_message(content_type, data), instructions=INSTRUCTIONS,
                          output=Extraction)
    new = result.profile
    new.do_not_mention = keep.do_not_mention
    if keep.fee_status != "unknown":
        new.fee_status = keep.fee_status
    with tenant_session(user_id) as s:
        row = get(s)
        row.data = new.model_dump()
        row.status = "draft"
        row.source_document_id = doc_id
        row.extracted_at = utcnow()
        row.confirmed_at = None
        s.flush()
        s.expunge(row)
    return row, result.check_these
