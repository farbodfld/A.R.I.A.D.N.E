from datetime import date, timedelta

import pytest
from sqlalchemy import select

from ariadne.accounts import settings as st
from ariadne.core.storage import get_store
from ariadne.db.models import Position, Run
from ariadne.db.tenancy import tenant_session
from ariadne.onboarding import documents as docs
from ariadne.onboarding import profile as profile_svc
from ariadne.portal.pack import SUBMITTED_DIR, position_dir
from ariadne.portal.queue import state
from tests.conftest import signup


@pytest.fixture
def client(make_client):
    c = make_client()
    c.uid = signup(c).json()["id"]
    with tenant_session(c.uid) as s:
        profile_svc.save(s, profile_svc.ProfileData(full_name="Ada Lovelace", fee_status="international",
                         education=[profile_svc.Education(degree="MSc", institution="U")]))
        profile_svc.confirm(s)
        docs.add(s, get_store(), kind="cv", filename="CV.pdf", data=b"%PDF-1.4 cv")
        far = date.today() + timedelta(days=8)
        a = Position(source="findaphd", title="Robots", university="Leeds", score=80, apply_method="Portal", deadline_date=far)
        b = Position(source="findaphd", title="Kelp", university="Bangor", score=70, apply_method="Portal", deadline_date=far)
        s.add_all([a, b])
        s.flush()
        c.a, c.b = a.id, b.id
    return c


def test_overview_pack_fill_continue_stop(client):
    o = client.get("/api/portals").json()
    assert o["mode"] == "browser" and [x["id"] for x in o["choose"]] == [client.a, client.b] and o["ready"] == []
    assert o["portals_folder"] == f"data/portals/u{client.uid}"
    assert client.post(f"/api/portals/{client.a}/fill").status_code == 422           # pack first
    r = client.post(f"/api/portals/{client.a}/pack").json()
    assert r["status"] == "packed" and "no transcripts uploaded (Set up ARIADNE, step 2)" in r["issues"]
    assert client.post(f"/api/portals/{client.a}/continue").status_code == 422       # no window yet
    assert client.post(f"/api/portals/{client.a}/fill").json()["fill_status"] == "queued"
    client.post(f"/api/portals/{client.b}/pack")
    assert client.post(f"/api/portals/{client.b}/fill").status_code == 409           # one window at a time
    with tenant_session(client.uid) as s:
        assert [(r.kind, r.params) for r in s.scalars(select(Run))] == [("portal_fill", {"position_id": client.a})]
        state(s, client.a).fill_status = "waiting_user"
    assert client.post(f"/api/portals/{client.a}/continue").json()["fill_status"] == "filling"
    client.post(f"/api/portals/{client.a}/stop")
    with tenant_session(client.uid) as s:
        assert state(s, client.a).fill_command == "stop"
    d = client.get(f"/api/portals/{client.a}").json()
    assert d["pack"]["id"] == client.a and d["folder"] == f"data/portals/u{client.uid}/{client.a}"


def test_fill_refused_in_option_b_and_while_away(client):
    client.post(f"/api/portals/{client.a}/pack")
    with tenant_session(client.uid) as s:
        st.get(s).portal_fill_mode = "claude_session"
    assert "option B" in client.post(f"/api/portals/{client.a}/fill").json()["detail"]
    assert "portal " in client.get("/api/portals").json()["ready"][0]["how_to_start"]
    with tenant_session(client.uid) as s:
        st.get(s).portal_fill_mode = "browser"
        st.get(s).mode = "telegram"
    assert "away" in client.post(f"/api/portals/{client.a}/fill").json()["detail"]


def test_submitted_records_files_and_again_only_new_ones(client):
    client.post(f"/api/portals/{client.a}/pack")
    sub = position_dir(client.uid, client.a) / SUBMITTED_DIR
    sub.mkdir(parents=True)
    (sub / "Proposal.pdf").write_bytes(b"%PDF-1.4 p")
    r = client.post(f"/api/portals/{client.a}/submitted", json={"reference": "REF1"}).json()
    assert r["files"] == ["Proposal.pdf"] and r["reference"] == "REF1" and not r["already"]
    again = client.post(f"/api/portals/{client.a}/submitted", json={}).json()
    assert again["already"] and again["files"] == []
    o = client.get("/api/portals").json()
    assert [x["id"] for x in o["submitted"]] == [client.a] and o["ready"] == []


def test_skip_and_kit(client):
    client.post(f"/api/portals/{client.b}/pack")
    assert client.post(f"/api/portals/{client.b}/skip").json()["status"] == "skipped"
    assert not position_dir(client.uid, client.b).exists()
    k = client.get("/api/portals/kit").json()
    assert "Ada Lovelace" in k["instructions"] and k["folder"] == f"data/portals/u{client.uid}/claude-portal-kit"
    z = client.get("/api/portals/kit/portal-apply.zip")
    assert z.status_code == 200 and z.content[:2] == b"PK"
    assert client.get("/api/portals/999").status_code == 404
