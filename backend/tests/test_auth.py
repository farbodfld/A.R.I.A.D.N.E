from datetime import timedelta

from sqlalchemy import select

from ariadne.auth.throttle import Throttle
from ariadne.core.timeutil import utcnow
from ariadne.db.models import AuthSession, User, UserSecret, UserSettings
from ariadne.db.tenancy import system_session, tenant_session
from tests.conftest import signup


def test_first_signup_creates_settings_and_session(make_client):
    c = make_client()
    assert c.get("/api/auth/status").json()["signup_open"] is True
    r = signup(c, email="Ada@Example.org ")
    assert r.status_code == 201
    body = r.json()
    assert body["email"] == "ada@example.org" and "is_admin" not in body
    assert "ariadne_session" in r.cookies
    cookie = r.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=lax" in cookie and "secure" not in cookie
    assert c.get("/api/me").json()["display_name"] == "Ada"
    assert c.get("/api/me/settings").json()["mode"] == "web"


def test_local_single_allows_only_one_account(make_client):
    signup(make_client())
    c2 = make_client()
    assert c2.get("/api/auth/status").json()["signup_open"] is False
    assert signup(c2, email="b@example.org").status_code == 403


def test_local_multi_allows_more_accounts(monkeypatch, make_client):
    monkeypatch.setenv("ARIADNE_PROFILE", "local_multi")
    from ariadne.core.config import get_settings
    get_settings.cache_clear()
    signup(make_client())
    r = signup(make_client(), email="b@example.org", name="Bo")
    assert r.status_code == 201


def test_signup_closed_setting(monkeypatch, make_client):
    monkeypatch.setenv("ARIADNE_PROFILE", "local_multi")
    monkeypatch.setenv("ARIADNE_SIGNUP", "closed")
    from ariadne.core.config import get_settings
    get_settings.cache_clear()
    assert signup(make_client()).status_code == 201           # the very first account is always allowed
    assert signup(make_client(), email="b@example.org").status_code == 403


def test_signup_validation(make_client):
    c = make_client()
    assert signup(c, email="not-an-email").status_code == 422
    assert signup(c, password="short").status_code == 422
    assert signup(c, password="a@example.org").status_code == 422
    assert signup(c, name="  ").status_code == 422


def test_duplicate_email(monkeypatch, make_client):
    monkeypatch.setenv("ARIADNE_PROFILE", "local_multi")
    from ariadne.core.config import get_settings
    get_settings.cache_clear()
    signup(make_client())
    assert signup(make_client(), email="A@example.org").status_code == 422


def test_login_logout(make_client):
    signup(make_client())
    c = make_client()
    assert c.get("/api/me").status_code == 401
    assert c.post("/api/auth/login", json={"email": "a@example.org", "password": "wrong password!"}).status_code == 401
    assert c.post("/api/auth/login", json={"email": "nobody@example.org", "password": "x"}).status_code == 401
    r = c.post("/api/auth/login", json={"email": "A@example.org", "password": "correct horse battery"})
    assert r.status_code == 200
    assert c.get("/api/me").status_code == 200
    assert c.post("/api/auth/logout").status_code == 204
    assert c.get("/api/me").status_code == 401


def test_login_throttled_after_repeated_failures(make_client):
    signup(make_client())
    c = make_client()
    for _ in range(10):
        c.post("/api/auth/login", json={"email": "a@example.org", "password": "wrong password!"})
    r = c.post("/api/auth/login", json={"email": "a@example.org", "password": "correct horse battery"})
    assert r.status_code == 429


def test_throttle_window():
    t = [0.0]
    th = Throttle(max_failures=2, window_seconds=10, clock=lambda: t[0])
    th.fail("k"), th.fail("k")
    assert th.blocked("k")
    t[0] = 11
    assert not th.blocked("k")


def test_csrf_header_and_origin_required(make_client):
    c = make_client()
    r = c.post("/api/auth/signup", headers={"X-Ariadne-Client": ""},
               json={"email": "a@example.org", "password": "correct horse battery", "display_name": "A"})
    assert r.status_code == 403
    r = c.post("/api/auth/signup", headers={"Origin": "https://evil.example"},
               json={"email": "a@example.org", "password": "correct horse battery", "display_name": "A"})
    assert r.status_code == 403
    r = c.post("/api/auth/signup", headers={"Origin": "http://localhost:3000"},
               json={"email": "a@example.org", "password": "correct horse battery", "display_name": "A"})
    assert r.status_code == 201


def test_expired_session_is_rejected(make_client):
    c = make_client()
    signup(c)
    with system_session() as s:
        for row in s.scalars(select(AuthSession)):
            row.expires_at = utcnow() - timedelta(minutes=1)
    assert c.get("/api/me").status_code == 401
    with system_session() as s:
        assert s.scalars(select(AuthSession)).all() == []


def test_settings_validation_and_away_rule(make_client):
    c = make_client()
    signup(c)
    assert c.patch("/api/me/settings", json={"timezone": "Mars/Base"}).status_code == 422
    assert c.patch("/api/me/settings", json={"max_reminders": 5}).status_code == 422
    assert c.patch("/api/me/settings", json={"mode": "pigeon"}).status_code == 422
    assert c.patch("/api/me/settings", json={"portal_fill_mode": "robot"}).status_code == 422
    assert c.patch("/api/me/settings", json={"unknown": 1}).status_code == 422
    assert c.patch("/api/me/settings", json={"inbox_check_times": ["25:00"]}).status_code == 422
    r = c.patch("/api/me/settings", json={"mode": "hybrid", "away": True, "portal_fill_mode": "claude_session",
                                          "inbox_check_times": ["17:00", "08:00", "08:00"]})
    assert r.status_code == 200
    body = r.json()
    assert body["away"] is True and body["inbox_check_times"] == ["08:00", "17:00"]
    assert c.patch("/api/me/settings", json={"mode": "web"}).json()["away"] is False


def test_users_have_independent_settings(monkeypatch, make_client):
    monkeypatch.setenv("ARIADNE_PROFILE", "local_multi")
    from ariadne.core.config import get_settings
    get_settings.cache_clear()
    a, b = make_client(), make_client()
    signup(a)
    signup(b, email="b@example.org", name="Bo")
    a.patch("/api/me/settings", json={"min_fit_score": 80})
    assert b.get("/api/me/settings").json()["min_fit_score"] == 50
    assert a.get("/api/me").json()["email"] == "a@example.org"
    assert b.get("/api/me").json()["email"] == "b@example.org"


def test_update_name(make_client):
    c = make_client()
    signup(c)
    assert c.patch("/api/me", json={"display_name": "Ada L"}).json()["display_name"] == "Ada L"
    assert c.patch("/api/me", json={"display_name": ""}).status_code == 422


def test_change_password_signs_out_other_sessions(make_client):
    a = make_client()
    signup(a)
    other = make_client()
    other.post("/api/auth/login", json={"email": "a@example.org", "password": "correct horse battery"})
    assert a.post("/api/me/password", json={"current_password": "nope", "new_password": "another long one"}).status_code == 422
    assert a.post("/api/me/password", json={"current_password": "correct horse battery",
                                            "new_password": "another long one"}).status_code == 204
    assert a.get("/api/me").status_code == 200
    assert other.get("/api/me").status_code == 401


def test_delete_account_removes_everything(monkeypatch, make_client):
    monkeypatch.setenv("ARIADNE_PROFILE", "local_multi")
    from ariadne.core.config import get_settings
    from ariadne.core.storage import get_store
    get_settings.cache_clear()
    a, b = make_client(), make_client()
    a_id = signup(a).json()["id"]
    b_id = signup(b, email="b@example.org", name="Bo").json()["id"]
    store = get_store()
    store.put(a_id, b"cv of a")
    keep = store.put(b_id, b"cv of b")
    with tenant_session(a_id) as s:
        from ariadne.accounts import secrets
        secrets.set_secret(s, "anthropic_api_key", "k")

    r = a.request("DELETE", "/api/me", json={"password": "wrong password!"})
    assert r.status_code == 422
    assert a.request("DELETE", "/api/me", json={"password": "correct horse battery"}).status_code == 204
    assert a.get("/api/me").status_code == 401
    with system_session() as s:
        assert s.get(User, a_id) is None
        for model in (UserSettings, UserSecret, AuthSession):
            assert all(uid != a_id for uid in s.scalars(select(model.user_id)))
    assert not (get_settings().blobs_dir / str(a_id)).exists()
    assert store.get(b_id, keep) == b"cv of b"
    assert b.get("/api/me").status_code == 200


def test_secure_cookie_on_server_profile(monkeypatch, make_client):
    from ariadne.core.crypto import generate_key
    monkeypatch.setenv("ARIADNE_PROFILE", "server")
    monkeypatch.setenv("ARIADNE_SECRET_KEYS", generate_key())
    monkeypatch.setenv("ARIADNE_WEB_ORIGIN", "https://ariadne.example.org")
    from ariadne.core.config import get_settings
    get_settings.cache_clear()
    r = signup(make_client())
    assert "secure" in r.headers["set-cookie"].lower()
