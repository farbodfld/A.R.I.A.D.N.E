"""Portal packs, queue, programme caps and submissions. Copied from phd-assistant tests/test_portal.py; adapted:
per user (packs in data/portals/u<user>/<position>/ with decrypted copies of the user's files, removed after
Submit or Skip), state on portal_applications, English, no AI writing ban, no Google Drive."""
import json
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from ariadne.accounts import settings as st
from ariadne.core.storage import get_store
from ariadne.db.models import Document, EmailMessage, Notification, PortalApplication, Position
from ariadne.db.tenancy import current_tenant, tenant_session
from ariadne.onboarding import documents as docs
from ariadne.onboarding import profile as profile_svc
from ariadne.outreach import documents as wd
from ariadne.portal.pack import FILES_DIR, SUBMITTED_DIR, position_dir
from ariadne.portal.queue import candidates, invited, mark_submitted, packed, skip, state
from ariadne.portal.run import prepare, run_portals
from ariadne.portal.submitted import ingest, record_submission, submission_info

from datetime import date
TODAY = date(2026, 11, 18)


@pytest.fixture
def s(make_user):
    uid = make_user()
    with tenant_session(uid) as s:
        profile_svc.save(s, profile_svc.ProfileData(
            full_name="Ada Lovelace", fee_status="international", email="ada@example.com",
            education=[profile_svc.Education(degree="MSc Robotics", institution="University of Essex", country="UK")],
            referees=[profile_svc.Referee(title="Dr", name="Jane Ref", institution="Essex", email="jr@essex.ac.uk")]))
        profile_svc.confirm(s)
        docs.add(s, get_store(), kind="cv", filename="Ada_CV.pdf", data=b"%PDF-1.4 cv")
        s.commit()
        yield s


def _pos(s, **kw):
    base = dict(source="findaphd", title="Learning robots", university="University of Leeds", score=80,
                apply_method="Portal", supervisor_contact="Dr Jane Smith",
                link="https://www.findaphd.com/phds/project/robots/?p1")
    base.update(kw)
    p = Position(**base)
    s.add(p)
    s.flush()
    return p


def _portal(s, **kw):
    return _pos(s, deadline_date=TODAY + timedelta(days=kw.pop("days", 8)), **kw)


def test_candidates_order_and_filters(s):
    _portal(s, title="far", days=60)
    _portal(s, title="low score", score=40)
    soon = _portal(s, title="soon", days=5)
    _portal(s, title="later", days=15)
    _pos(s, title="rolling 65", deadline_date=None, score=65)
    emailed = _pos(s, title="invited", apply_method="Email + Portal", score=50, deadline_date=TODAY + timedelta(days=40))
    s.add(EmailMessage(gmail_id="g1", thread_id="t", position_id=emailed.id, direction="in", sender="x",
                       recipients="me", category="positive", sent_at=datetime(2026, 11, 17, tzinfo=timezone.utc)))
    _portal(s, title="done", portal_done=True)
    waiting = _portal(s, title="waiting for the supervisor", contact_policy="required", email_done=True)
    s.flush()
    assert [p.title for p in candidates(s, TODAY)] == ["invited", "soon", "later"]   # invited first, then by deadline
    assert invited(s, emailed) and not invited(s, soon) and waiting.title not in [p.title for p in candidates(s, TODAY)]
    _pos(s, title="said portal", portal_invited_on=TODAY, score=30, deadline_date=None)
    assert candidates(s, TODAY)[0].title in ("invited", "said portal")


def test_pack_holds_facts_and_files_and_never_private(s):
    p = _portal(s)
    wd.add_own(s, get_store(), p, "statement", "My statement.pdf", b"%PDF-1.4 st")
    s.add(EmailMessage(gmail_id="g2", thread_id="t", position_id=p.id, direction="in", sender="Dr Jane Smith",
                       recipients="me", category="positive", summary="Please apply via the portal",
                       sent_at=datetime(2026, 11, 17, tzinfo=timezone.utc)))
    rep = run_portals(s, get_store(), TODAY, limit=3)
    assert rep.packed == [p.id]
    pa = state(s, p.id)
    folder = position_dir(current_tenant(s), p.id)
    text = (folder / "Portal_Pack.md").read_text(encoding="utf-8")
    data = json.loads((folder / "portal_pack.json").read_text(encoding="utf-8"))
    assert data["id"] == p.id and data["deadline"]["days_left"] == 8 and pa.pack["id"] == p.id
    assert sorted(f["file"] for f in data["files"]) == ["files/Ada_CV.pdf", "files/My statement.pdf"]
    assert (folder / FILES_DIR / "Ada_CV.pdf").read_bytes() == b"%PDF-1.4 cv"         # decrypted copy to upload
    assert "Please apply via the portal" in text and "Stop before Submit" in text and "Jane Ref" in text
    assert "no transcripts uploaded (Set up ARIADNE, step 2)" in pa.issues
    assert data["applicant"]["fee_status"].startswith("International")
    assert "UK" in data["applicant"]["english"]
    assert "passport" not in json.dumps(data["applicant"]).lower()
    assert packed(s, TODAY) == [p] and candidates(s, TODAY) == []
    note = s.scalars(select(Notification)).all()[-1].text
    assert f"Portal #{p.id} is ready" in note and "Fill with ARIADNE" in note


def test_option_b_message_and_morning_auto_packs_only_urgent_or_invited_and_nudges(s):
    st.get(s).portal_fill_mode = "claude_session"
    urgent = _portal(s, title="urgent", days=7, score=80)
    _portal(s, title="not urgent", days=15, score=80)
    _portal(s, title="weak", days=3, score=62)
    rep = run_portals(s, get_store(), TODAY)
    assert rep.packed == [urgent.id] and rep.waiting == 2
    assert urgent.id in rep.nudged                                    # 7 days left
    texts = [n.text for n in s.scalars(select(Notification))]
    assert any(f"type: portal {urgent.id}" in t for t in texts) and any("deadline in 7 days" in t for t in texts)
    again = run_portals(s, get_store(), TODAY)
    assert again.nudged == []                                         # once per threshold


def test_programme_cap_closes_the_rest_and_shows_in_the_pack(s):
    a = _portal(s, title="NW-DMS project A", university="University of Liverpool")
    b = _portal(s, title="NW-DMS project B", university="University of Manchester")
    c = _portal(s, title="NW-DMS project C", university="University of Liverpool")
    other = _portal(s, title="Other project")
    pack = prepare(s, get_store(), c, TODAY)
    assert pack.data["programme_cap"]["max"] == 2 and set(pack.data["programme_cap"]["open_in_programme"]) == {a.id, b.id}
    assert mark_submitted(s, a, TODAY) == []
    closed = mark_submitted(s, b, TODAY, "R2")
    assert closed == [c.id] and c.closed and not other.closed


def test_submitted_and_skipped(s):
    p, q = _portal(s), _portal(s, title="q")
    prepare(s, get_store(), q, TODAY)
    mark_submitted(s, p, TODAY, "REF1")
    skip(s, q, TODAY)
    s.flush()
    assert p.portal_done and p.portal_submitted == TODAY.isoformat()
    assert state(s, p.id).reference == "REF1" and state(s, q.id).status == "skipped"
    assert candidates(s, TODAY) == [] and packed(s, TODAY) == []


def test_submission_files_are_stored_encrypted_and_the_copies_removed(s):
    p = _portal(s, title="NW-DMS project A", university="University of Liverpool")
    prepare(s, get_store(), p, TODAY)
    folder = position_dir(current_tenant(s), p.id)
    d = folder / SUBMITTED_DIR
    d.mkdir(parents=True)
    (d / "Research_Proposal.pdf").write_bytes(b"%PDF-1.4 proposal")
    (d / "Personal_Statement.docx").write_bytes(b"PK\x03\x04docx")
    (d / "notes.txt").write_bytes(b"not a document")
    (d / "submitted.json").write_text(json.dumps({
        "reference": "REF9", "referees": ["Jane Ref", "Dr X"],
        "uploaded": [{"file": "Research_Proposal.pdf", "kind": "proposal"},
                     {"file": "Personal_Statement.docx", "kind": "statement"}, {"file": "Ada_CV.pdf", "kind": "cv"}]}),
        encoding="utf-8")
    sub = record_submission(s, get_store(), p, TODAY)
    assert sorted(sub.files) == ["Personal_Statement.docx", "Research_Proposal.pdf"]
    assert state(s, p.id).reference == "REF9" and any("notes.txt" in i for i in sub.issues)
    kinds = {x.filename: x.kind for x in s.scalars(select(Document).where(Document.position_id == p.id))}
    assert kinds["submitted_Research_Proposal.pdf"] == "proposal" and kinds["submitted_Personal_Statement.docx"] == "statement"
    assert "Research_Proposal.pdf, Personal_Statement.docx, Ada_CV.pdf" in p.status and "Jane Ref" in p.status
    assert not (folder / FILES_DIR).exists()                         # decrypted copies gone
    assert (folder / SUBMITTED_DIR).exists()                          # kept because one file could not be stored
    info = submission_info(s, p)
    assert info["reference"] == "REF9" and len(info["files"]) == 2
    assert ingest(s, get_store(), p, TODAY).files == []              # not recorded twice


def test_clean_submission_removes_the_whole_folder(s):
    p = _portal(s)
    prepare(s, get_store(), p, TODAY)
    record_submission(s, get_store(), p, TODAY, "R1")
    assert not position_dir(current_tenant(s), p.id).exists() and p.portal_done


def test_supervisor_saying_portal_marks_invited(s):
    from ariadne.mail.analysis import EmailAnalysis
    from ariadne.mail.inbox import apply_analysis
    from ariadne.mail.parse import ParsedEmail
    p = _pos(s, apply_method="Email", deadline_date=TODAY + timedelta(days=40), score=40)
    when = datetime(2026, 11, 18, 9, tzinfo=timezone.utc)
    row = EmailMessage(gmail_id="m9", thread_id="t9", position_id=p.id, direction="in", sender="x", recipients="me",
                       sent_at=when)
    s.add(row)
    e = ParsedEmail(gmail_id="m9", thread_id="t9", direction="in", sender="j@leeds.ac.uk", sender_name="Jane",
                    to=["me"], cc=[], subject="Re: PhD", body="Please apply via the portal.", sent_at=when, message_id="<m9>")
    a = EmailAnalysis(category="positive", summary="Apply via the portal.", status_note="apply via portal",
                      new_apply_method="Email + Portal")
    apply_analysis(s, row, e, p, a, TODAY)
    assert p.portal_invited_on == TODAY and [x.id for x in candidates(s, TODAY)] == [p.id]


def test_portals_are_per_user(make_user):
    a, b = make_user(), make_user()
    with tenant_session(a) as s:
        p = _portal(s)
        prepare(s, get_store(), p, TODAY)
    with tenant_session(b) as s:
        assert s.scalars(select(PortalApplication)).all() == [] and packed(s, TODAY) == []
    assert position_dir(a, p.id).exists() and not position_dir(b, p.id).exists()
