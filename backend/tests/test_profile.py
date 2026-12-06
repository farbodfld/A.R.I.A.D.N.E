import io

import pytest

from ariadne.api.routes import profile as profile_routes
from ariadne.llm.client import LLMClient
from ariadne.onboarding import profile as svc
from tests.conftest import signup
from tests.fakes import fake_sdk
from tests.test_documents import PDF, up


def extraction(output_format, kw):
    return output_format(profile=svc.ProfileData(
        full_name="Ada Lovelace", email="ada@example.org", fee_status="unknown",
        education=[svc.Education(degree="MSc Mathematics", institution="University of Somewhere",
                                 classification="Distinction", modules=[svc.Module(name="Analysis", mark="78")])],
        do_not_mention=["should be dropped"]),
        check_these=["End date of the BSc is cut off"])


@pytest.fixture
def client(make_client, monkeypatch):
    holder = {}

    def llm_for(uid):
        sdk, msgs = fake_sdk(parsed=extraction)
        holder["msgs"] = msgs
        return LLMClient(uid, sdk)
    monkeypatch.setattr(profile_routes, "llm_for", llm_for)
    c = make_client()
    signup(c)
    c.holder = holder
    return c


def test_empty_profile(client):
    body = client.get("/api/profile").json()
    assert body["status"] == "empty" and body["data"]["fee_status"] == "unknown"
    assert "full name" in body["missing_for_confirm"]


def test_extract_needs_a_cv(client):
    r = client.post("/api/profile/extract", json={})
    assert r.status_code == 422 and "Upload your CV" in r.json()["detail"]


def test_extract_from_pdf_then_confirm(client):
    up(client, "cv", "cv.pdf", PDF)
    r = client.post("/api/profile/extract", json={})
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "draft" and body["data"]["full_name"] == "Ada Lovelace"
    assert body["data"]["do_not_mention"] == []                    # never filled by the model
    assert body["check_these"] == ["End date of the BSc is cut off"]
    kw = client.holder["msgs"].calls[0][1]
    assert kw["model"] == "claude-opus-5-5"
    assert kw["messages"][0]["content"][0]["type"] == "document"   # the PDF goes to the model as is
    assert "Never invent" in kw["system"][-1]["text"]

    assert client.post("/api/profile/confirm").status_code == 422  # fee status still unknown
    data = body["data"]
    data["fee_status"] = "international"
    data["do_not_mention"] = ["my weekend job"]
    assert client.put("/api/profile", json=data).status_code == 200
    r = client.post("/api/profile/confirm")
    assert r.status_code == 200 and r.json()["status"] == "confirmed"


def test_confirmed_profile_not_replaced_unless_asked(client):
    up(client, "cv", "cv.pdf", PDF)
    data = client.post("/api/profile/extract", json={}).json()["data"]
    data.update(fee_status="home", do_not_mention=["x"])
    client.put("/api/profile", json=data)
    client.post("/api/profile/confirm")
    assert client.post("/api/profile/extract", json={}).status_code == 409
    r = client.post("/api/profile/extract", json={"replace": True})
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "draft"
    assert body["data"]["fee_status"] == "home" and body["data"]["do_not_mention"] == ["x"]   # user's own kept


def test_extract_without_api_key(make_client):
    c = make_client()
    signup(c)
    up(c, "cv", "cv.pdf", PDF)
    r = c.post("/api/profile/extract", json={})
    assert r.status_code == 422 and "API key" in r.json()["detail"]


def test_extract_rejects_non_cv(client):
    d = up(client, "transcript", "t.pdf", PDF).json()
    assert client.post("/api/profile/extract", json={"document_id": d["id"]}).status_code == 422


def test_save_validates(client):
    assert client.put("/api/profile", json={"fee_status": "maybe"}).status_code == 422
    assert client.put("/api/profile", json={"full_name": "x" * 500}).status_code == 422


def test_docx_and_other_formats():
    import docx
    d = docx.Document()
    d.add_paragraph("Ada Lovelace")
    t = d.add_table(rows=1, cols=2)
    t.rows[0].cells[0].text, t.rows[0].cells[1].text = "MSc Mathematics", "Distinction"
    buf = io.BytesIO()
    d.save(buf)
    msg = svc.cv_message("application/vnd.openxmlformats-officedocument.wordprocessingml.document", buf.getvalue())
    text = msg[0]["content"][0]["text"]
    assert "Ada Lovelace" in text and "MSc Mathematics | Distinction" in text
    assert svc.cv_message("image/png", b"\x89PNG")[0]["content"][0]["type"] == "image"
    with pytest.raises(svc.ProfileError):
        svc.cv_message("application/msword", b"x")


def test_profiles_are_per_user(make_client, monkeypatch):
    from ariadne.core.config import get_settings
    monkeypatch.setenv("ARIADNE_PROFILE", "local_multi")
    get_settings.cache_clear()
    a, b = make_client(), make_client()
    signup(a)
    signup(b, email="b@example.org", name="Bo")
    a.put("/api/profile", json={"full_name": "Ada"})
    assert b.get("/api/profile").json()["data"]["full_name"] == ""
