from datetime import date

import pytest
from sqlalchemy import select

from ariadne.api.routes import drafts as drafts_routes
from ariadne.core.storage import get_store
from ariadne.db.models import Document, Draft, Notification, Position, Run
from ariadne.db.tenancy import tenant_session
from ariadne.discovery import runs
from ariadne.onboarding import profile as profile_svc
from ariadne.outreach import documents as wd
from tests.conftest import signup
from tests.fakes import FakeLLM


def _doc(text):
    return wd.DocText(title="Personal statement", sections=[wd.Section(heading="", paragraphs=[text])])


@pytest.fixture
def client(make_client, monkeypatch):
    c = make_client()
    c.uid = signup(c).json()["id"]
    c.llm = {"v": FakeLLM({})}
    monkeypatch.setattr(drafts_routes, "gmail_for", lambda uid: (_ for _ in ()).throw(RuntimeError("no gmail")))
    monkeypatch.setattr(drafts_routes, "llm_for", lambda uid: c.llm["v"])
    with tenant_session(c.uid) as s:
        profile_svc.save(s, profile_svc.ProfileData(full_name="Ada Lovelace", fee_status="international",
                         education=[profile_svc.Education(degree="MSc", institution="U")]))
        profile_svc.confirm(s)
        p = Position(source="findaphd", title="Robots", university="Leeds", score=80)
        s.add(p)
        s.flush()
        c.pid = p.id
    return c


def test_write_is_queued_per_document(client):
    assert client.post(f"/api/positions/{client.pid}/documents/write", json={"kind": "cv"}).status_code == 422
    a = client.post(f"/api/positions/{client.pid}/documents/write", json={"kind": "statement"}).json()["run"]
    b = client.post(f"/api/positions/{client.pid}/documents/write", json={"kind": "proposal"}).json()["run"]
    again = client.post(f"/api/positions/{client.pid}/documents/write", json={"kind": "statement"}).json()["run"]
    assert a["kind"] == "document" and a["id"] != b["id"] and again["id"] == a["id"]
    assert client.post("/api/positions/999/documents/write", json={"kind": "statement"}).status_code == 404


def test_upload_own_version_and_template_and_list(client):
    r = client.post(f"/api/positions/{client.pid}/documents", data={"kind": "statement"},
                    files={"file": ("mine.pdf", b"%PDF-1.4 mine", "application/pdf")})
    assert r.status_code == 201 and r.json()["version"] == 1 and not r.json()["revisable"]
    client.post(f"/api/positions/{client.pid}/documents", data={"kind": "template"},
                files={"file": ("form.pdf", b"%PDF-1.4 form", "application/pdf")})
    listed = client.get(f"/api/positions/{client.pid}/documents").json()
    assert [d["kind"] for d in listed] == ["template", "statement"]
    assert client.get("/api/documents").json() == []                       # not among general documents
    bad = client.post(f"/api/positions/{client.pid}/documents", data={"kind": "cv"},
                      files={"file": ("x.pdf", b"%PDF-1.4 x", "application/pdf")})
    assert bad.status_code == 422
    assert client.post("/api/documents", data={"kind": "statement"},
                       files={"file": ("x.pdf", b"%PDF-1.4 x", "application/pdf")}).status_code == 422


def test_revise_makes_a_new_version_and_replaces_it_on_the_email(client):
    with tenant_session(client.uid) as s:
        p = s.get(Position, client.pid)
        w = wd.write_document(s, get_store(), p, "statement", FakeLLM({"personal_statement": [_doc("First.")]}), "ad")
        s.add(Draft(position_id=p.id, kind="reply", to="x@leeds.ac.uk", subject="Re: PhD", body="Dear Dr X,\n\nAttached.",
                    attachments=[wd.files.ref(w.pdf)], notes=[], issues=[]))
        old_id, docx_id = w.pdf.id, w.docx.id
    client.llm["v"] = FakeLLM({"edit_document": [_doc("Second.")]})
    assert client.post(f"/api/positions/{client.pid}/documents/{docx_id}/revise",
                       json={"instruction": "shorter"}).status_code == 422          # the Word copy has no text
    r = client.post(f"/api/positions/{client.pid}/documents/{old_id}/revise", json={"instruction": "shorter"})
    assert r.status_code == 200 and r.json()["version"] == 2
    with tenant_session(client.uid) as s:
        d = s.scalars(select(Draft)).one()
        assert d.attachments[0]["document_id"] == r.json()["id"] and d.version == 2


def test_document_run_writes_and_notifies(client, monkeypatch):
    with tenant_session(client.uid) as s:
        r = runs.request(s, ["document"], params={"position_id": client.pid, "kind": "statement"})[0]
        rid = r.id
    monkeypatch.setattr(runs, "make_llm", lambda uid, rid: FakeLLM({"personal_statement": [_doc("Hello.")]}))
    monkeypatch.setattr(runs, "make_gmail", lambda uid: None)
    monkeypatch.setattr(runs, "make_fetcher", lambda src: object())
    runs.execute(rid, client.uid, "document")
    with tenant_session(client.uid) as s:
        run = s.get(Run, rid)
        assert run.status == "done" and run.report["version"] == 1
        assert "Personal statement v1 written for Robots" in s.scalars(select(Notification)).one().text
        assert {d.kind for d in s.scalars(select(Document))} == {"statement"}
