import pytest

from tests.conftest import signup
from tests.test_sources import FINDAPHD, JOBSAC


@pytest.fixture
def client(make_client):
    c = make_client()
    signup(c)
    return c


def test_preferences_round_trip_and_cleaning(client):
    assert client.get("/api/search/preferences").json()["exclude_self_funded"] is True
    r = client.put("/api/search/preferences", json={
        "research_interests": "Coral reef resilience", "keywords": ["coral", "Coral ", "  reef  ecology"],
        "exclude_topics": ["fisheries"], "exclude_cities": ["London"], "exclude_home_fees_only": True,
        "start_wanted": "October 2027"})
    body = r.json()
    assert body["keywords"] == ["coral", "reef ecology"] and body["exclude_home_fees_only"] is True


def test_links_add_list_patch_delete(client):
    r = client.post("/api/search/links", json={"url": FINDAPHD, "label": "CS international"})
    assert r.status_code == 201 and r.json()["site"] == "findaphd" and r.json()["warnings"] == []
    j = client.post("/api/search/links", json={"url": "https://www.jobs.ac.uk/search/?keywords=x"}).json()
    assert j["warnings"]
    assert client.post("/api/search/links", json={"url": FINDAPHD}).status_code == 422   # duplicate
    assert client.post("/api/search/links", json={"url": "https://example.com"}).status_code == 422
    assert len(client.get("/api/search/links").json()) == 2
    assert client.patch(f"/api/search/links/{j['id']}", json={"active": False}).json()["active"] is False
    assert client.delete(f"/api/search/links/{j['id']}").status_code == 204
    assert len(client.get("/api/search/links").json()) == 1


def test_link_limit(client):
    for i in range(10):
        assert client.post("/api/search/links", json={"url": f"{JOBSAC}&keywords=k{i}"}).status_code == 201
    assert client.post("/api/search/links", json={"url": f"{JOBSAC}&keywords=k99"}).status_code == 422


def test_check_and_suggest(client):
    assert client.post("/api/search/links/check", json={"url": JOBSAC}).json()["site"] == "jobsac"
    client.put("/api/search/preferences", json={"keywords": ["glaciology"]})
    s = client.post("/api/search/links/suggest", json={}).json()["suggestions"]
    assert "glaciology" in s[0]["url"]


def test_links_are_per_user(make_client, monkeypatch):
    from ariadne.core.config import get_settings
    monkeypatch.setenv("ARIADNE_PROFILE", "local_multi")
    get_settings.cache_clear()
    a, b = make_client(), make_client()
    signup(a)
    signup(b, email="b@example.org", name="Bo")
    link = a.post("/api/search/links", json={"url": FINDAPHD}).json()
    assert b.get("/api/search/links").json() == []
    assert b.delete(f"/api/search/links/{link['id']}").status_code == 404
    assert b.patch(f"/api/search/links/{link['id']}", json={"active": False}).status_code == 404
    assert b.post("/api/search/links", json={"url": FINDAPHD}).status_code == 201     # same link, own copy
