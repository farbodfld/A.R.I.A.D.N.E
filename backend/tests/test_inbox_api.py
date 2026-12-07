from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from ariadne.accounts import secrets
from ariadne.db.models import EmailMessage, Position, Run
from ariadne.db.tenancy import tenant_session
from tests.conftest import signup


@pytest.fixture
def client(make_client):
    c = make_client()
    c.uid = signup(c).json()["id"]
    return c


def test_check_and_backfill_need_gmail_then_queue_runs(client):
    assert client.post("/api/inbox/check").status_code == 422
    with tenant_session(client.uid) as s:
        secrets.set_secret(s, "gmail_token", "{}")
    r = client.post("/api/inbox/check")
    assert r.status_code == 200 and r.json()["run"]["kind"] == "inbox"
    old = (date.today() - timedelta(days=800)).isoformat()
    assert client.post("/api/inbox/backfill", json={"since": old}).status_code == 422
    since = (date.today() - timedelta(days=60)).isoformat()
    assert client.post("/api/inbox/backfill", json={"since": since}).json()["run"]["kind"] == "backfill"
    with tenant_session(client.uid) as s:
        rs = s.scalars(select(Run).order_by(Run.id)).all()
        assert [(r.kind, r.params) for r in rs] == [("inbox", {"slot": "manual"}), ("backfill", {"since": since})]


def test_emails_list_filters_and_is_per_user(client, make_user):
    with tenant_session(client.uid) as s:
        p = Position(source="findaphd", title="Robots", university="Leeds")
        s.add(p)
        s.flush()
        pid = p.id
        for i, (d, pos) in enumerate([("out", pid), ("in", pid), ("in", None)]):
            s.add(EmailMessage(gmail_id=f"g{i}", thread_id="t", position_id=pos, direction=d, sender="x@y",
                               recipients="me", subject=f"S{i}", body="hello",
                               sent_at=datetime(2026, 11, 1 + i, tzinfo=timezone.utc)))
    all_ = client.get("/api/emails").json()
    assert [m["subject"] for m in all_] == ["S2", "S1", "S0"]
    assert all_[1]["position_title"] == "Robots" and all_[0]["position_title"] is None
    assert [m["subject"] for m in client.get(f"/api/emails?position_id={pid}").json()] == ["S1", "S0"]
    assert [m["subject"] for m in client.get("/api/emails?direction=out").json()] == ["S0"]
    with tenant_session(make_user()) as s:            # another account sees none of it
        assert s.scalars(select(EmailMessage)).all() == []
