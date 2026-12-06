"""The web review: same rules as Telegram, through the API."""
import pytest
from sqlalchemy import select

from ariadne.api.routes import drafts as drafts_routes
from ariadne.api.routes import telegram as telegram_routes
from ariadne.approvals.service import EditedEmail
from ariadne.core.storage import get_store
from ariadne.db.models import Draft, Notification, Run, UserTask
from ariadne.db.tenancy import tenant_session
from ariadne.onboarding import documents as docs
from ariadne.onboarding import profile as profile_svc
from ariadne.outreach.initial import draft_initial
from tests.conftest import signup
from tests.fakes import FakeLLM
from tests.test_outreach import FakeGmail, TODAY, _email, _pos


@pytest.fixture
def client(make_client, monkeypatch):
    gmail = FakeGmail()
    llm = {"v": None}
    monkeypatch.setattr(drafts_routes, "gmail_for", lambda uid: gmail)
    monkeypatch.setattr(drafts_routes, "llm_for", lambda uid: llm["v"])
    c = make_client()
    c.uid = signup(c).json()["id"]
    c.gmail, c.llm = gmail, llm
    with tenant_session(c.uid) as s:
        profile_svc.save(s, profile_svc.ProfileData(full_name="Ada Lovelace", fee_status="home",
                         education=[profile_svc.Education(degree="MSc", institution="U")]))
        profile_svc.confirm(s)
        docs.add(s, get_store(), kind="cv", filename="CV.pdf", data=b"%PDF-1.4 cv")
    return c


def make(c, **kw):
    with tenant_session(c.uid) as s:
        return draft_initial(s, _pos(s, **kw), FakeLLM({"initial_email": [_email()]}), TODAY).id


def test_overview_and_list(client):
    make(client)
    cats = client.get("/api/drafts/overview").json()["categories"]
    assert cats == [{"kind": "reply", "title": "Replies to supervisors", "count": 0},
                    {"kind": "initial", "title": "New first emails", "count": 1},
                    {"kind": "reminder", "title": "Reminders", "count": 0}]
    d = client.get("/api/drafts?kind=initial").json()[0]
    assert d["position_title"] == "Learning robots" and d["attachments"][0]["name"] == "CV.pdf" and d["blocked"] is None
    assert client.get("/api/drafts?kind=bogus").status_code == 422


def test_approve_sends_and_records(client):
    did = make(client)
    r = client.post(f"/api/drafts/{did}/approve")
    assert r.status_code == 200 and r.json()["status"] == "sent"
    assert client.gmail.outbox[0]["attachments"] == ["CV.pdf"]
    assert client.post(f"/api/drafts/{did}/approve").status_code == 422          # already sent
    assert client.get("/api/drafts/history").json()[0]["id"] == did


def test_blocked_draft_is_not_sent(client):
    did = make(client)
    with tenant_session(client.uid) as s:
        s.get(Draft, did).issues = ["missing attachment: the email says the transcript is attached, but it is not"]
    assert client.get(f"/api/drafts/{did}").json()["blocked"].startswith(f"draft #{did} was not sent")
    r = client.post(f"/api/drafts/{did}/approve")
    assert r.status_code == 422 and client.gmail.outbox == []


def test_deny_and_edit(client):
    did = make(client)
    r = client.post(f"/api/drafts/{did}/edit", json={"text": "Dear Dr Smith,\n\nNew text - here.\n\nBest regards,\nAda"})
    assert r.json()["version"] == 2 and " - " not in r.json()["body"]
    client.llm["v"] = FakeLLM({"edit_email": [EditedEmail(subject="S2", body="Dear Dr Smith,\n\nShort.\n\nBest regards,\nAda")]})
    assert client.post(f"/api/drafts/{did}/edit", json={"text": "shorter please"}).json()["subject"] == "S2"
    assert client.post(f"/api/drafts/{did}/deny").json()["status"] == "denied"
    assert client.post(f"/api/drafts/{did}/edit", json={"text": "x"}).status_code == 422


def test_approve_all_needs_confirmation(client):
    a, b = make(client, title="one"), make(client, title="two", supervisor_contact="Dr Bob Green (b.green@leeds.ac.uk)")
    assert client.post("/api/drafts/approve-all", json={"kind": "initial"}).status_code == 422
    r = client.post("/api/drafts/approve-all", json={"kind": "initial", "confirm": True}).json()
    assert [x["ok"] for x in r["results"]] == [True, True] and len(client.gmail.outbox) == 2


def test_approve_without_gmail_says_so(client, monkeypatch):
    from ariadne.mail.gmail_auth import GmailAuthError

    def no_gmail(uid):
        raise GmailAuthError("Gmail is not connected yet.")
    monkeypatch.setattr(drafts_routes, "gmail_for", no_gmail)
    did = make(client)
    r = client.post(f"/api/drafts/{did}/approve")
    assert r.status_code == 422 and "Gmail is not connected" in r.json()["detail"]
    assert client.post(f"/api/drafts/{did}/deny").json()["status"] == "denied"         # deny works without Gmail


def test_other_users_drafts_are_invisible(client, make_client, monkeypatch):
    from ariadne.core.config import get_settings
    monkeypatch.setenv("ARIADNE_PROFILE", "local_multi")
    get_settings.cache_clear()
    did = make(client)
    b = make_client()
    signup(b, email="b@example.org", name="Bo")
    assert b.get("/api/drafts").json() == [] and b.get(f"/api/drafts/{did}").status_code == 404
    for action in ("approve", "deny"):
        assert b.post(f"/api/drafts/{did}/{action}").status_code == 404
    assert b.post("/api/drafts/approve-all", json={"kind": "initial", "confirm": True}).json()["results"] == []
    assert client.get(f"/api/drafts/{did}").json()["status"] == "pending"


def test_tasks_and_outreach_run(client):
    with tenant_session(client.uid) as s:
        s.add(UserTask(text="Find the supervisor's email"))
    t = client.get("/api/tasks").json()
    assert t[0]["text"] == "Find the supervisor's email"
    assert client.post(f"/api/tasks/{t[0]['id']}/done").status_code == 204 and client.get("/api/tasks").json() == []
    assert client.post("/api/outreach/run").json()["run"]["kind"] == "outreach"


def test_telegram_linking_endpoints(client, monkeypatch):
    assert client.get("/api/telegram").json()["configured"] is False
    assert client.post("/api/telegram/link").status_code == 422
    from ariadne.core.config import get_settings
    monkeypatch.setenv("ARIADNE_TELEGRAM_BOT_TOKEN", "123:abc")
    get_settings.cache_clear()
    monkeypatch.setattr(telegram_routes, "bot_username", lambda token: "ariadne_test_bot")
    r = client.post("/api/telegram/link").json()
    assert len(r["code"]) == 8 and r["url"] == f"https://t.me/ariadne_test_bot?start={r['code']}"
    st = client.get("/api/telegram").json()
    assert st == {"configured": True, "bot_username": "ariadne_test_bot", "linked": False, "linked_at": None}
    assert client.delete("/api/telegram/link").status_code == 204


def test_settings_away_offers_review_once(client):
    client.patch("/api/me/settings", json={"mode": "hybrid", "away": True})
    with tenant_session(client.uid) as s:
        assert [n.kind for n in s.scalars(select(Notification))] == ["review"]
    client.patch("/api/me/settings", json={"away": True})                 # already away: nothing new
    with tenant_session(client.uid) as s:
        assert len(s.scalars(select(Notification)).all()) == 1


def test_outreach_run_in_the_worker(client, monkeypatch):
    from ariadne.discovery import runs
    with tenant_session(client.uid) as s:
        _pos(s)
    monkeypatch.setattr(runs, "make_llm", lambda u, r: FakeLLM({"initial_email": [_email()]}))
    monkeypatch.setattr(runs, "make_gmail", lambda u: client.gmail)
    monkeypatch.setattr(runs, "make_fetcher", lambda kind: None)
    client.post("/api/outreach/run")
    assert runs.work_queue() == 1
    with tenant_session(client.uid) as s:
        r = s.scalars(select(Run)).one()
        assert (r.status, r.report["initial"], r.report["pushed"]) == ("done", 1, 1)
    assert client.get("/api/drafts/overview").json()["categories"][1]["count"] == 1
