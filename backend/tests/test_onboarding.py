import json

from ariadne.accounts import secrets
from ariadne.db.tenancy import tenant_session
from tests.conftest import signup
from tests.test_documents import PDF, up
from tests.test_sources import FINDAPHD


def test_onboarding_walkthrough(make_client):
    c = make_client()
    uid = signup(c).json()["id"]
    st = c.get("/api/onboarding").json()
    assert [s["key"] for s in st["steps"]] == ["api_key", "documents", "profile", "interests", "search_links",
                                              "gmail", "preferences"]
    assert st["next"] == "api_key" and not st["ready_to_finish"] and not st["complete"]
    r = c.post("/api/onboarding/finish")
    assert r.status_code == 422 and "Anthropic API key" in r.json()["detail"]

    with tenant_session(uid) as s:
        secrets.set_secret(s, "anthropic_api_key", "sk-ant-x")
        secrets.set_secret(s, "gmail_token", json.dumps({"credentials": {}, "email": "a@gmail.com"}))
    up(c, "cv", "cv.pdf", PDF)
    c.put("/api/profile", json={"full_name": "Ada", "fee_status": "home",
                                "education": [{"degree": "BSc Biology", "institution": "Uni"}]})
    c.post("/api/profile/confirm")
    c.put("/api/search/preferences", json={"keywords": ["coral"]})
    c.post("/api/search/links", json={"url": FINDAPHD})
    st = c.get("/api/onboarding").json()
    assert st["ready_to_finish"] and st["next"] == "preferences"
    st = c.post("/api/onboarding/finish").json()
    assert st["complete"] and st["next"] is None
