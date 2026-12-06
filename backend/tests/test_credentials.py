import pytest

from ariadne.api.routes import credentials
from tests.conftest import signup


@pytest.fixture
def client(make_client, monkeypatch):
    calls = []

    def fake_validate(key):
        calls.append(key)
        if key.endswith("bad-key-0000"):
            raise credentials.KeyProblem("Anthropic rejected this key. Check that you copied all of it.")
    monkeypatch.setattr(credentials, "validate_anthropic_key", fake_validate)
    c = make_client()
    signup(c)
    c.calls = calls
    return c


def test_key_saved_after_check_and_only_hint_returned(client):
    assert client.get("/api/credentials").json()["anthropic"] == {"set": False, "hint": None}
    r = client.put("/api/credentials/anthropic", json={"api_key": " sk-ant-api03-goodkey-1234 "})
    assert r.status_code == 200 and r.json() == {"set": True, "hint": "...1234"}
    assert client.calls == ["sk-ant-api03-goodkey-1234"]
    body = client.get("/api/credentials").json()
    assert body["anthropic"] == {"set": True, "hint": "...1234"}
    assert "goodkey" not in str(body)


def test_rejected_and_malformed_keys_not_saved(client):
    assert client.put("/api/credentials/anthropic", json={"api_key": "sk-ant-api03-bad-key-0000"}).status_code == 422
    assert client.put("/api/credentials/anthropic", json={"api_key": "hello"}).status_code == 422
    assert client.get("/api/credentials").json()["anthropic"]["set"] is False


def test_delete_key(client):
    client.put("/api/credentials/anthropic", json={"api_key": "sk-ant-api03-goodkey-1234"})
    assert client.delete("/api/credentials/anthropic").status_code == 204
    assert client.get("/api/credentials").json()["anthropic"]["set"] is False


def test_usage_today(client):
    assert client.get("/api/usage/today").json() == {"spent_usd": 0.0, "budget_usd": 3.0}
