import io

import pytest

from ariadne.core.config import get_settings
from tests.conftest import signup

PDF = b"%PDF-1.7\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF"
PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 20


def up(c, kind, name, data, label=""):
    return c.post("/api/documents", data={"kind": kind, "label": label},
                  files={"file": (name, io.BytesIO(data), "application/octet-stream")})


@pytest.fixture
def client(make_client):
    c = make_client()
    signup(c)
    return c


def test_upload_list_download_delete(client):
    r = up(client, "transcript", "MSc transcript.pdf", PDF, "MSc transcript")
    assert r.status_code == 201
    d = r.json()
    assert d["content_type"] == "application/pdf" and d["label"] == "MSc transcript" and d["size_bytes"] == len(PDF)
    assert [x["id"] for x in client.get("/api/documents").json()] == [d["id"]]
    f = client.get(f"/api/documents/{d['id']}/file")
    assert f.status_code == 200 and f.content == PDF
    assert "attachment" in f.headers["content-disposition"]
    blobs = list((get_settings().blobs_dir).rglob("*.bin"))
    assert len(blobs) == 1 and b"%PDF" not in blobs[0].read_bytes()       # encrypted on disk
    assert client.delete(f"/api/documents/{d['id']}").status_code == 204
    assert client.get("/api/documents").json() == []
    assert list(get_settings().blobs_dir.rglob("*.bin")) == []


def test_type_checked_from_content(client):
    assert up(client, "cv", "cv.pdf", b"MZ\x90\x00 not a pdf").status_code == 422
    assert up(client, "cv", "cv.docx", PDF).status_code == 422              # PDF bytes named .docx
    assert up(client, "certificate", "degree.png", PNG).status_code == 201
    assert up(client, "cv", "empty.pdf", b"").status_code == 422
    assert up(client, "passport", "p.pdf", PDF).status_code == 422          # unknown kind


def test_size_limit(client, monkeypatch):
    monkeypatch.setenv("ARIADNE_MAX_UPLOAD_MB", "1")
    get_settings.cache_clear()
    assert up(client, "other", "big.pdf", PDF + b"0" * (1024 * 1024)).status_code == 422


def test_filename_is_cleaned(client):
    d = up(client, "other", "../../etc/pa<ss>wd.pdf", PDF).json()
    assert d["filename"] == "pa_ss_wd.pdf"


def test_one_current_cv(client):
    a = up(client, "cv", "cv1.pdf", PDF).json()
    b = up(client, "cv", "cv2.pdf", PDF).json()
    cur = {d["id"]: d["is_current"] for d in client.get("/api/documents").json()}
    assert cur == {a["id"]: False, b["id"]: True}
    client.post(f"/api/documents/{a['id']}/current")
    cur = {d["id"]: d["is_current"] for d in client.get("/api/documents").json()}
    assert cur == {a["id"]: True, b["id"]: False}
    t = up(client, "transcript", "t.pdf", PDF).json()
    assert client.post(f"/api/documents/{t['id']}/current").status_code == 422


def test_other_users_documents_are_invisible(make_client, monkeypatch):
    monkeypatch.setenv("ARIADNE_PROFILE", "local_multi")
    get_settings.cache_clear()
    a, b = make_client(), make_client()
    signup(a)
    signup(b, email="b@example.org", name="Bo")
    d = up(a, "cv", "cv.pdf", PDF).json()
    assert b.get("/api/documents").json() == []
    assert b.get(f"/api/documents/{d['id']}/file").status_code == 404
    assert b.delete(f"/api/documents/{d['id']}").status_code == 404
    assert b.post(f"/api/documents/{d['id']}/current").status_code == 404
    assert a.get(f"/api/documents/{d['id']}/file").content == PDF
