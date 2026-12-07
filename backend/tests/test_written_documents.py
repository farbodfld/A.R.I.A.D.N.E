"""Statements and proposals (Phase 6). Copied from phd-assistant tests/test_outreach.py (statement and proposal
attached to the first email, cost log not locked) and test_telegram.py (an instruction about the attached statement
makes a new version that replaces the old one); adapted: encrypted documents of the user, the user's name, no AI ban."""
import io
from datetime import date, datetime, timezone

import pytest
from sqlalchemy import select

from ariadne.approvals import service
from ariadne.core.storage import get_store
from ariadne.db.models import Document, Draft, EmailMessage, LLMCall, Position
from ariadne.db.tenancy import current_tenant, tenant_session
from ariadne.mail.analysis import EmailAnalysis
from ariadne.mail.inbox import apply_analysis
from ariadne.mail.parse import ParsedEmail
from ariadne.onboarding import documents as docs
from ariadne.onboarding import profile as profile_svc
from ariadne.outreach import documents as wd
from ariadne.outreach.initial import InitialEmail, draft_initial
from tests.fakes import FakeLLM

TODAY = date(2026, 11, 18)
BODY = "Dear Dr Smith,\n\nI am writing about your project on robots.\n\nBest regards,\nAda Lovelace"


@pytest.fixture
def s(make_user):
    uid = make_user()
    with tenant_session(uid) as s:
        profile_svc.save(s, profile_svc.ProfileData(full_name="Ada Lovelace", fee_status="international",
                         education=[profile_svc.Education(degree="MSc Robotics", institution="U", classification="Merit")]))
        profile_svc.confirm(s)
        docs.add(s, get_store(), kind="cv", filename="Ada_Lovelace_CV.pdf", data=b"%PDF-1.4 cv")
        s.commit()
        yield s


def _pos(s, **kw):
    base = dict(source="findaphd", title="Learning robots", university="University of Leeds", score=80,
                apply_method="Email", supervisor_contact="Dr Jane Smith (j.smith@leeds.ac.uk)")
    base.update(kw)
    p = Position(**base)
    s.add(p)
    s.flush()
    return p


def _doc(text="I want to build learning robots.", title="Personal statement", notes=()):
    return wd.DocText(title=title, sections=[wd.Section(heading="Motivation", paragraphs=[text])], notes=list(notes))


def _email(**kw):
    return InitialEmail(**{"skip": False, "subject": "PhD enquiry: Learning robots", "body": BODY, **kw})


def test_write_document_makes_word_and_pdf_versions(s):
    p = _pos(s)
    w = wd.write_document(s, get_store(), p, "statement", FakeLLM({"personal_statement": [_doc(
        "My MSc - with Merit - shaped this.", notes=["Check the word limit"])]}), "advert")
    assert (w.pdf.filename, w.docx.filename) == ("Ada_Lovelace_Personal_Statement_v1.pdf",
                                                 "Ada_Lovelace_Personal_Statement_v1.docx")
    assert w.pdf.position_id == p.id and w.pdf.version == 1 and w.notes == ["Check the word limit"]
    _, pdf = docs.read(s, get_store(), w.pdf.id)
    _, word = docs.read(s, get_store(), w.docx.id)
    assert pdf.startswith(b"%PDF-") and word.startswith(b"PK")
    from docx import Document as Docx
    text = "\n".join(x.text for x in Docx(io.BytesIO(word)).paragraphs)
    assert "Personal statement" in text and "Ada Lovelace" in text and "My MSc, with Merit, shaped this." in text
    assert wd.load_doc(w.pdf).sections[0].paragraphs == ["My MSc, with Merit, shaped this."]
    w2 = wd.write_document(s, get_store(), p, "statement", FakeLLM({"personal_statement": [_doc()]}), "advert")
    assert w2.pdf.filename.endswith("_v2.pdf")
    assert [d.kind for d in docs.listing(s)] == ["cv"]                 # not among the general documents
    assert "Personal statement v2 written" in p.status


def test_statement_and_proposal_are_attached_to_the_first_email(s):
    p = _pos(s)
    llm = FakeLLM({"initial_email": [_email(needs_statement=True, needs_proposal=True)],
                   "personal_statement": [_doc()], "research_proposal": [_doc(title="Research proposal")]})
    d = draft_initial(s, p, llm, TODAY)
    assert [a["name"] for a in d.attachments] == ["Ada_Lovelace_CV.pdf", "Ada_Lovelace_Personal_Statement_v1.pdf",
                                                 "Ada_Lovelace_Research_Proposal_v1.pdf"]
    assert [c[0] for c in llm.calls] == ["initial_email", "personal_statement", "research_proposal"]
    assert "a statement or proposal written for this project" in llm.calls[0][1]
    assert service.blocking_reason(s, d) is None
    assert {x.kind for x in s.scalars(select(Document))} == {"cv", "statement", "proposal"}


def test_statement_and_proposal_in_one_draft_do_not_lock_the_cost_log(s):
    class Logging(FakeLLM):
        def complete(self, task, prompt, **kw):
            with tenant_session(current_tenant(s)) as other:      # like LLMClient._record
                other.add(LLMCall(task=task, model="m", created_at=datetime.now(timezone.utc)))
            return super().complete(task, prompt, **kw)

    p = _pos(s)
    llm = Logging({"initial_email": [_email(needs_statement=True, needs_proposal=True)],
                   "personal_statement": [_doc()], "research_proposal": [_doc()]})
    d = draft_initial(s, p, llm, TODAY)
    assert len(d.attachments) == 3 and len(s.scalars(select(LLMCall)).all()) == 3


def test_fabrication_in_the_document_is_shown_on_the_email(s):
    p = _pos(s)
    llm = FakeLLM({"initial_email": [_email(needs_statement=True)],
                   "personal_statement": [_doc("I graduated with Distinction and a GPA of 3.9.")]})
    d = draft_initial(s, p, llm, TODAY)
    assert any(i.startswith("statement v1: fabrication") for i in d.issues)


def test_a_university_template_is_followed(s):
    p = _pos(s)
    from docx import Document as Docx
    t = Docx()
    t.add_paragraph("Section A: Why this project? (max 300 words)")
    t.add_paragraph("Section B: Relevant experience (max 300 words)")
    buf = io.BytesIO()
    t.save(buf)
    wd.add_own(s, get_store(), p, "template", "Leeds_statement_form.docx", buf.getvalue())

    class Spy(FakeLLM):
        def complete(self, task, prompt, *, context=(), instructions=None, output=None):
            self.instructions = instructions
            return super().complete(task, prompt)
    llm = Spy({"personal_statement": [_doc()]})
    wd.write_document(s, get_store(), p, "statement", llm, "advert")
    assert "Section A: Why this project? (max 300 words)" in llm.calls[0][1]
    assert "Follow its sections, order, questions and word limits exactly" in llm.instructions


def test_a_pdf_template_goes_to_the_model_as_a_document(s):
    p = _pos(s)
    wd.add_own(s, get_store(), p, "template", "form.pdf", b"%PDF-1.4 form")
    llm = FakeLLM({"research_proposal": [_doc()]})
    wd.write_document(s, get_store(), p, "proposal", llm, "advert")
    prompt = llm.calls[0][1]
    assert prompt[0]["content"][0]["type"] == "document" and "advert" in prompt[0]["content"][1]["text"]


def test_instruction_about_the_attached_statement_makes_a_new_version(s):
    """phd-assistant (4 Dec 2026): the user reads the statement, asks for changes, and the new version replaces
    the old one on the email; the email text is unchanged."""
    p = _pos(s)
    llm = FakeLLM({"initial_email": [_email(needs_statement=True)], "personal_statement": [_doc("First.")],
                   "edit_document": [_doc("Shorter.")]})
    d = draft_initial(s, p, llm, TODAY)
    s.commit()
    service.edit(s, d, "make the statement shorter", llm)
    names = [a["name"] for a in d.attachments]
    assert names == ["Ada_Lovelace_CV.pdf", "Ada_Lovelace_Personal_Statement_v2.pdf"]
    assert d.body == BODY and d.version == 2 and llm.calls[-1][0] == "edit_document"
    assert "make the statement shorter" in llm.calls[-1][1] and '"First."' in llm.calls[-1][1]
    new = s.get(Document, d.attachments[-1]["document_id"])
    assert wd.load_doc(new).sections[0].paragraphs == ["Shorter."]


def test_an_email_instruction_still_edits_the_email(s):
    from ariadne.approvals.service import EditedEmail
    p = _pos(s)
    llm = FakeLLM({"initial_email": [_email(needs_statement=True)], "personal_statement": [_doc()],
                   "edit_email": [EditedEmail(subject="PhD enquiry", body="Dear Dr Smith,\n\nShort.\n\nBest regards,\nAda Lovelace")]})
    d = draft_initial(s, p, llm, TODAY)
    service.edit(s, d, "make it shorter", llm)
    assert "Short." in d.body and d.attachments[-1]["name"].endswith("_v1.pdf")


def test_own_upload_replaces_ours_and_unblocks_a_reply(s):
    p = _pos(s)
    row = EmailMessage(gmail_id="m1", thread_id="t1", position_id=p.id, direction="in", sender="x", recipients="me",
                       sent_at=datetime(2026, 12, 4, 13, tzinfo=timezone.utc))
    s.add(row)
    e = ParsedEmail(gmail_id="m1", thread_id="t1", direction="in", sender="j.smith@leeds.ac.uk",
                    sender_name="Jane Smith", to=["me"], cc=[], subject="Re: PhD", body="Please send a statement.",
                    sent_at=datetime(2026, 12, 4, 13, tzinfo=timezone.utc), message_id="<x@y>")
    a = EmailAnalysis(category="request_docs", summary="Asks for a statement", status_note="asked",
                      needs_reply=True, reply_body="Dear Dr Smith,\n\nMy statement is attached.\n\nBest regards,\nAda Lovelace",
                      attach=["statement"])
    d = apply_analysis(s, row, e, p, a, TODAY)                   # no model: blocked
    assert service.blocking_reason(s, d) and "missing statement" in service.blocking_reason(s, d)
    own = wd.add_own(s, get_store(), p, "statement", "My statement.pdf", b"%PDF-1.4 mine")
    assert own.version == 1 and own.label == "Personal statement v1 (yours)"
    assert service.use_on_open_drafts(s, p, own) == [d]
    assert d.attachments[-1]["document_id"] == own.id and service.blocking_reason(s, d) is None
    with pytest.raises(service.ApprovalError):                   # ours to revise only
        service.revise_attached(s, d, "shorter statement", FakeLLM({}), get_store())


def test_reply_asking_for_a_proposal_gets_one_written(s):
    p = _pos(s)
    row = EmailMessage(gmail_id="m2", thread_id="t2", position_id=p.id, direction="in", sender="x", recipients="me",
                       sent_at=datetime(2026, 12, 4, 13, tzinfo=timezone.utc))
    s.add(row)
    e = ParsedEmail(gmail_id="m2", thread_id="t2", direction="in", sender="j.smith@leeds.ac.uk",
                    sender_name="Jane Smith", to=["me"], cc=[], subject="Re: PhD", body="Send a short proposal.",
                    sent_at=datetime(2026, 12, 4, 13, tzinfo=timezone.utc), message_id="<x@y>")
    a = EmailAnalysis(category="request_docs", summary="Asks for a proposal", status_note="asked", needs_reply=True,
                      reply_body="Dear Dr Smith,\n\nI have attached a short proposal.\n\nBest regards,\nAda Lovelace",
                      attach=["proposal"])
    d = apply_analysis(s, row, e, p, a, TODAY, llm=FakeLLM({"research_proposal": [_doc(title="Proposal")]}))
    assert [x["name"] for x in d.attachments] == ["Ada_Lovelace_Research_Proposal_v1.pdf"]
    assert service.blocking_reason(s, d) is None


def test_documents_of_a_position_are_per_user(make_user):
    a, b = make_user(), make_user()
    with tenant_session(a) as s:
        p = _pos(s)
        wd.add_own(s, get_store(), p, "statement", "mine.pdf", b"%PDF-1.4 a")
    with tenant_session(b) as s:
        assert s.scalars(select(Document)).all() == []


def test_statement_kinds_need_a_position(s):
    with pytest.raises(docs.DocumentError):
        docs.add(s, get_store(), kind="statement", filename="x.pdf", data=b"%PDF-1.4 x")
