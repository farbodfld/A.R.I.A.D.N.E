from datetime import date

import pytest

from ariadne.db.models import ExcludedPosition, Position
from ariadne.db.tenancy import tenant_session
from tests.conftest import signup


@pytest.fixture
def client(make_client):
    c = make_client()
    c.uid = signup(c).json()["id"]
    with tenant_session(c.uid) as s:
        s.add_all([
            Position(source="findaphd", title="Coral reefs", university="Exeter", score=82, funding="full_international",
                     deadline_date=date(2099, 1, 10), link="https://www.findaphd.com/phds/project/x/?p1"),
            Position(source="jobsac", title="Kelp forests", university="Plymouth", score=55, funding="unclear"),
            Position(source="jobsac", title="Seagrass", university="Bangor", score=40, funding="competition"),
            Position(source="jobsac", title="Old", university="X", score=90, closed=True),
        ])
        s.add(ExcludedPosition(source="jobsac", title="U: Fisheries", reason="Home fees only"))
    return c


def test_list_sort_filter(client):
    assert [p["title"] for p in client.get("/api/positions").json()] == ["Coral reefs", "Kelp forests", "Seagrass"]
    assert [p["title"] for p in client.get("/api/positions?state=closed").json()] == ["Old"]
    assert [p["title"] for p in client.get("/api/positions?q=kelp").json()] == ["Kelp forests"]
    assert client.get("/api/positions?sort=deadline").json()[0]["title"] == "Coral reefs"
    assert client.get("/api/positions?state=bogus").status_code == 422


def test_summary_counts_whole_table(client):
    s = client.get("/api/positions/summary").json()
    assert s == {"open": 3, "closed": 1, "green": 1, "yellow": 1, "orange": 1, "deadline_within_14_days": 0,
                 "excluded": 1}


def test_detail_close_reopen(client):
    pid = client.get("/api/positions").json()[0]["id"]
    d = client.get(f"/api/positions/{pid}").json()
    assert d["title"] == "Coral reefs" and d["email_done"] is False
    c = client.post(f"/api/positions/{pid}/close", json={"reason": "not for me"}).json()
    assert c["closed"] and "CLOSED by you: not for me." in c["status"]
    assert not client.post(f"/api/positions/{pid}/reopen").json()["closed"]


def test_excluded_list(client):
    assert client.get("/api/positions/excluded").json()[0]["reason"] == "Home fees only"


def test_run_now_and_history(client):
    r = client.post("/api/discovery/run", json={"source": "all"}).json()
    assert [x["kind"] for x in r["runs"]] == ["jobsac", "findaphd"] and all(x["status"] == "queued" for x in r["runs"])
    again = client.post("/api/discovery/run", json={"source": "findaphd"}).json()["runs"][0]
    assert again["id"] == r["runs"][1]["id"]
    assert len(client.get("/api/discovery/runs").json()) == 2
    assert client.post("/api/discovery/run", json={"source": "nope"}).status_code == 422


def test_other_users_positions_are_invisible(client, make_client, monkeypatch):
    from ariadne.core.config import get_settings
    monkeypatch.setenv("ARIADNE_PROFILE", "local_multi")
    get_settings.cache_clear()
    b = make_client()
    signup(b, email="b@example.org", name="Bo")
    pid = client.get("/api/positions").json()[0]["id"]
    assert b.get("/api/positions").json() == [] and b.get(f"/api/positions/{pid}").status_code == 404
    assert b.post(f"/api/positions/{pid}/close", json={}).status_code == 404
    assert b.get("/api/positions/summary").json()["open"] == 0
    assert b.get("/api/positions/excluded").json() == []


def test_notifications(client):
    from ariadne.db.models import Notification
    with tenant_session(client.uid) as s:
        s.add(Notification(kind="report", text="FindAPhD search\n\n1 new"))
    n = client.get("/api/notifications").json()
    assert n[0]["text"].startswith("FindAPhD") and n[0]["read"] is False
    assert client.post("/api/notifications/read").status_code == 204
    assert client.get("/api/notifications").json()[0]["read"] is True


def test_run_history_lists_only_searches(client):
    """The Positions page shows the newest of these as "Last search": inbox, outreach or portal runs must not
    take its place (found while filming the demo)."""
    from ariadne.db.models import Run
    with tenant_session(client.uid) as s:
        s.add_all([Run(kind="findaphd", status="done", trigger="schedule", report={"added": 2, "errors": []}),
                   Run(kind="outreach", status="done", trigger="schedule", report={"errors": []}),
                   Run(kind="housekeeping", status="done", trigger="schedule", report={"errors": []})])
    rows = client.get("/api/discovery/runs").json()
    assert [r["kind"] for r in rows] == ["findaphd"] and rows[0]["added"] == 2
