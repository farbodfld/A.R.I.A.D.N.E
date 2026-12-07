import json
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import pytest

from ariadne.accounts import secrets
from ariadne.db.tenancy import tenant_session
from ariadne.mail import gmail_auth as auth
from tests.conftest import signup

REDIRECT = "http://localhost:3000/api/gmail/callback"
CLIENT = json.dumps({"web": {"client_id": "cid.apps.googleusercontent.com", "client_secret": "csecret",
                             "auth_uri": "https://accounts.google.com/o/oauth2/auth",
                             "token_uri": "https://oauth2.googleapis.com/token", "redirect_uris": [REDIRECT]}})


class FakeCreds:
    def __init__(self, scopes, refresh="r-token"):
        self.granted_scopes = scopes
        self.scopes = scopes
        self.refresh_token = refresh
        self.token = "a-token"

    def to_json(self):
        return json.dumps({"token": self.token, "refresh_token": self.refresh_token, "client_id": "cid",
                           "client_secret": "csecret", "token_uri": "https://oauth2.googleapis.com/token",
                           "scopes": self.scopes})


@pytest.fixture
def google(monkeypatch):
    g = SimpleNamespace(scopes=list(auth.SCOPES), refresh="r-token", revoked=[], flows=[])

    class Flow:
        def __init__(self, config, state, verifier):
            self.config, self.state, self.code_verifier = config, state, verifier or "pkce-verifier"
            g.flows.append(self)

        def authorization_url(self, **kw):
            self.kw = kw
            return f"https://accounts.google.com/o/oauth2/auth?state={self.state}&access_type={kw['access_type']}", self.state

        def fetch_token(self, code):
            if code == "bad":
                raise ValueError("invalid_grant")
            self.credentials = FakeCreds(g.scopes, g.refresh)

    monkeypatch.setattr(auth, "make_flow", lambda config, state=None, code_verifier=None: Flow(config, state, code_verifier))
    monkeypatch.setattr(auth, "fetch_email", lambda creds: "ada@gmail.com")
    monkeypatch.setattr(auth, "revoke", lambda token: g.revoked.append(token))
    return g


@pytest.fixture
def client(make_client):
    c = make_client()
    c.uid = signup(c).json()["id"]
    return c


def _connect(client):
    url = client.post("/api/gmail/connect").json()["url"]
    return parse_qs(urlsplit(url).query)["state"][0]


def test_client_json_checks(client):
    assert client.get("/api/gmail/status").json() == {"client_set": False, "connected": False, "email": None,
                                                      "redirect_uri": REDIRECT}
    bad = [("not json", "not the JSON"),
           (json.dumps({"installed": {"client_id": "x", "client_secret": "y"}}), "Desktop app"),
           (json.dumps({"web": {"client_id": "x"}}), "client id and secret"),
           (json.dumps({"web": {"client_id": "x", "client_secret": "y", "redirect_uris": ["http://other/cb"]}}),
            "redirect URIs")]
    for text, msg in bad:
        r = client.put("/api/gmail/client", json={"client_json": text})
        assert r.status_code == 422 and msg in r.json()["detail"]
    assert client.put("/api/gmail/client", json={"client_json": CLIENT}).json()["client_set"] is True


def test_connect_needs_client(client, google):
    assert client.post("/api/gmail/connect").status_code == 422


def test_full_connect_and_disconnect(client, google):
    client.put("/api/gmail/client", json={"client_json": CLIENT})
    state = _connect(client)
    assert google.flows[0].kw == {"access_type": "offline", "prompt": "consent", "include_granted_scopes": "false"}
    r = client.get(f"/api/gmail/callback?state={state}&code=good", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].endswith("step=gmail&gmail=connected")
    assert google.flows[1].code_verifier == "pkce-verifier"          # PKCE verifier carried over
    st = client.get("/api/gmail/status").json()
    assert st["connected"] is True and st["email"] == "ada@gmail.com"
    from sqlalchemy import select

    from ariadne.db.models import Run
    from ariadne.db.tenancy import tenant_session
    with tenant_session(client.uid) as s:
        runs_ = s.scalars(select(Run)).all()
        assert [r.kind for r in runs_] == ["backfill"] and "since" in runs_[0].params   # first connect: history
    assert client.delete("/api/gmail").status_code == 204
    assert google.revoked == ["r-token"]
    assert client.get("/api/gmail/status").json()["connected"] is False


def test_state_must_match_and_is_single_use(client, google):
    client.put("/api/gmail/client", json={"client_json": CLIENT})
    state = _connect(client)
    r = client.get("/api/gmail/callback?state=forged&code=good", follow_redirects=False)
    assert "gmail_error" in r.headers["location"]
    r = client.get(f"/api/gmail/callback?state={state}&code=good", follow_redirects=False)
    assert "gmail_error" in r.headers["location"]                     # state already used
    assert client.get("/api/gmail/status").json()["connected"] is False


def test_missing_scope_is_refused_and_revoked(client, google):
    google.scopes = [auth.SCOPES[0]]                                  # user unticked the compose box
    client.put("/api/gmail/client", json={"client_json": CLIENT})
    state = _connect(client)
    r = client.get(f"/api/gmail/callback?state={state}&code=good", follow_redirects=False)
    assert "gmail.compose" in parse_qs(urlsplit(r.headers["location"]).query)["gmail_error"][0]
    assert google.revoked == ["r-token"]
    assert client.get("/api/gmail/status").json()["connected"] is False


def test_cancelled_and_bad_code(client, google):
    client.put("/api/gmail/client", json={"client_json": CLIENT})
    r = client.get("/api/gmail/callback?error=access_denied", follow_redirects=False)
    assert "cancelled" in parse_qs(urlsplit(r.headers["location"]).query)["gmail_error"][0]
    state = _connect(client)
    r = client.get(f"/api/gmail/callback?state={state}&code=bad", follow_redirects=False)
    assert "did not accept" in parse_qs(urlsplit(r.headers["location"]).query)["gmail_error"][0]


def test_token_is_encrypted_and_per_user(client, google, make_client, monkeypatch):
    client.put("/api/gmail/client", json={"client_json": CLIENT})
    state = _connect(client)
    client.get(f"/api/gmail/callback?state={state}&code=good", follow_redirects=False)
    uid = client.get("/api/me").json()["id"]
    with tenant_session(uid) as s:
        from sqlalchemy import select
        from ariadne.db.models import UserSecret
        rows = {r.kind: r.ciphertext for r in s.scalars(select(UserSecret))}
    assert "r-token" not in rows["gmail_token"] and "csecret" not in rows["gmail_oauth_client"]
    from ariadne.core.config import get_settings
    monkeypatch.setenv("ARIADNE_PROFILE", "local_multi")
    get_settings.cache_clear()
    other = make_client()
    signup(other, email="b@example.org", name="Bo")
    assert other.get("/api/gmail/status").json()["connected"] is False


def test_load_credentials_requires_connection(make_user):
    uid = make_user()
    with pytest.raises(auth.GmailAuthError):
        auth.load_credentials(uid)
