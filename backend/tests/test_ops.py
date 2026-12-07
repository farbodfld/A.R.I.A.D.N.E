"""Phase 8: the daily chain halts at a failed step and resumes; housekeeping (copied from phd-assistant
tests for close_expired and pipeline_summary); costs; export; delete my data."""
import io
import json
import zipfile
from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from ariadne.core.storage import get_store
from ariadne.db.models import Draft, LLMCall, Notification, Position, Run
from ariadne.db.tenancy import system_session, tenant_session
from ariadne.discovery import runs
from ariadne.ops.housekeeping import close_expired, pipeline_summary, run_housekeeping
from ariadne.portal.pack import position_dir
from tests.conftest import signup
from tests.test_runs import ready_user

TODAY = date(2026, 11, 17)


def test_a_failed_step_halts_the_rest_of_the_day_and_resume_goes_on(make_user, monkeypatch):
    from ariadne.llm.client import BudgetExceeded
    uid = ready_user(make_user)
    assert runs.schedule_due(datetime(2026, 11, 17, 9, 0, tzinfo=timezone.utc)) == 4  # findaphd, outreach, portals, housekeeping
    with tenant_session(uid) as s:
        for r in s.scalars(select(Run).where(Run.kind == "findaphd")):
            r.status = "done"

    def broke(user_id, run_id, today):
        raise BudgetExceeded("daily model budget of $3.00 reached")
    monkeypatch.setattr(runs, "outreach", broke)
    monkeypatch.setattr(runs, "local_today", lambda tz, now=None: TODAY)
    job = runs.claim_next()
    assert job[2] == "outreach"
    runs.execute(*job)
    assert runs.claim_next() is None                                   # portals and housekeeping wait
    with tenant_session(uid) as s:
        h = runs.halted(s, TODAY)
        assert h["failed"] == "outreach" and h["waiting"] == ["portals", "housekeeping"] and "budget" in h["error"]
        note = s.scalars(select(Notification).where(Notification.kind == "error")).one().text
        assert "Email drafting failed: daily model budget" in note and "press Resume" in note and "/resume" in note
    # the next scheduled check does not queue today's chain again
    assert runs.schedule_due(datetime(2026, 11, 17, 10, 0, tzinfo=timezone.utc)) == 0
    monkeypatch.setattr(runs, "outreach", lambda user_id, run_id, today: {"errors": []})
    with tenant_session(uid) as s:
        started = runs.resume(s, TODAY)
        assert [r.kind for r in started] == ["outreach", "portals", "housekeeping"]
        assert runs.halted(s, TODAY) is None and runs.resume(s, TODAY) == []
    assert runs.work_queue() == 3
    with tenant_session(uid) as s:
        done = [(r.kind, r.status) for r in s.scalars(select(Run).where(Run.trigger == "resume").order_by(Run.id))]
        assert done == [("outreach", "done"), ("portals", "done"), ("housekeeping", "done")]


def test_a_user_run_failing_halts_nothing(make_user, monkeypatch):
    uid = ready_user(make_user)
    with tenant_session(uid) as s:
        runs.request(s, ["outreach"])
        runs.request(s, ["portals"])
    monkeypatch.setattr(runs, "outreach", lambda *a: (_ for _ in ()).throw(RuntimeError("x")))
    runs.work_queue()
    with tenant_session(uid) as s:
        assert [r.status for r in s.scalars(select(Run).order_by(Run.id))] == ["failed", "done"]


@pytest.fixture
def s(make_user):
    uid = make_user()
    with tenant_session(uid) as s:
        yield s


def test_housekeeping_closes_expired_never_applied_and_reports(s):
    old = Position(source="jobsac", title="Expired", university="X", score=80, deadline_date=TODAY - timedelta(days=1))
    applied = Position(source="jobsac", title="Applied", university="Y", score=80, deadline_date=TODAY - timedelta(days=3),
                       portal_done=True, portal_submitted="2026-11-01", apply_method="Portal")
    soon = Position(source="jobsac", title="Soon", university="Z", score=80, deadline_date=TODAY + timedelta(days=3),
                    apply_method="Portal")
    low = Position(source="jobsac", title="Low", university="Z", score=20, apply_method="Email")
    s.add_all([old, applied, soon, low])
    s.flush()
    s.add(Draft(position_id=old.id, kind="initial", to="a@x.ac.uk", subject="s", body="b", attachments=[], notes=[], issues=[]))
    s.flush()
    out = run_housekeeping(s, TODAY)
    assert out["closed"] == [old.id] and old.closed and not applied.closed           # never closes an application
    assert s.scalars(select(Draft)).one().status == "denied"
    sm = pipeline_summary(s, TODAY)
    assert sm["open"] == 3 and sm["by_stage"]["Applied, waiting for the result"] == 1
    assert sm["by_stage"]["Below your minimum score (no action)"] == 1
    assert [x["title"] for x in sm["deadline_within_7_days"]] == ["Soon"]
    note = s.scalars(select(Notification)).one().text
    assert "3 open positions" in note and "were closed" in note and "#%d Expired" % old.id in note
    assert close_expired(s, TODAY) == []


def test_housekeeping_removes_stale_portal_copies(s):
    from ariadne.db.tenancy import current_tenant
    from ariadne.portal.run import prepare
    p = Position(source="findaphd", title="Robots", university="Leeds", score=80, apply_method="Portal",
                 deadline_date=TODAY + timedelta(days=5))
    s.add(p)
    s.flush()
    prepare(s, get_store(), p, TODAY)
    assert position_dir(current_tenant(s), p.id).exists()
    p.closed = True
    assert run_housekeeping(s, TODAY)["copies_removed"] == 1 and not position_dir(current_tenant(s), p.id).exists()


def test_costs_by_day_and_task_in_the_users_timezone(s):
    from ariadne.ops.costs import report
    now = datetime(2026, 11, 17, 12, tzinfo=timezone.utc)
    s.add_all([LLMCall(task="initial_email", model="m", cost_usd=0.10, created_at=now - timedelta(hours=1)),
               LLMCall(task="initial_email", model="m", cost_usd=0.05, created_at=now - timedelta(days=1)),
               LLMCall(task="screen_listing", model="m", cost_usd=0.01, created_at=now - timedelta(days=2)),
               LLMCall(task="old", model="m", cost_usd=9.0, created_at=now - timedelta(days=40))])
    s.flush()
    r = report(s, days=30, now=now)
    assert r["today_usd"] == 0.1 and r["total_usd"] == 0.16 and r["calls"] == 3
    assert r["by_task"][0] == {"task": "initial_email", "usd": 0.15} and len(r["by_day"]) == 30
    assert r["by_day"][-1] == {"date": "2026-11-17", "usd": 0.1}


@pytest.fixture
def client(make_client):
    c = make_client()
    c.uid = signup(c).json()["id"]
    return c


def test_export_has_the_data_and_decrypted_files_but_no_secrets(client):
    from ariadne.accounts import secrets
    from ariadne.onboarding import documents as docs
    with tenant_session(client.uid) as s:
        secrets.set_secret(s, "anthropic_api_key", "sk-ant-secret-value")
        docs.add(s, get_store(), kind="cv", filename="CV.pdf", data=b"%PDF-1.4 my cv")
        s.add(Position(source="findaphd", title="Robots", university="Leeds", score=80))
    r = client.get("/api/export")
    assert r.status_code == 200 and r.headers["content-type"] == "application/zip"
    z = zipfile.ZipFile(io.BytesIO(r.content))
    names = z.namelist()
    assert "README.txt" in names and "data.json" in names
    cv = next(n for n in names if n.endswith("_CV.pdf"))
    assert z.read(cv) == b"%PDF-1.4 my cv"
    data = json.loads(z.read("data.json"))
    assert data["account"]["email"] == "a@example.org"
    assert [p["title"] for p in data["tables"]["positions"]] == ["Robots"]
    raw = z.read("data.json").decode()
    assert "sk-ant-secret-value" not in raw and "user_secrets" not in data["tables"] and "password_hash" not in raw


def test_delete_my_data_removes_rows_files_packs_and_browser_profile(client):
    from ariadne.core.config import get_settings
    from ariadne.db.models import User
    from ariadne.portal.run import prepare
    with tenant_session(client.uid) as s:
        p = Position(source="findaphd", title="Robots", university="Leeds", score=80, apply_method="Portal")
        s.add(p)
        s.flush()
        prepare(s, get_store(), p, TODAY)
        pid = p.id
    browser = get_settings().data_dir / "browser" / f"u{client.uid}"
    browser.mkdir(parents=True)
    (browser / "cookies").write_text("x")
    assert position_dir(client.uid, pid).exists()
    assert client.request("DELETE", "/api/me", json={"password": "wrong password here"}).status_code in (400, 401, 403, 422)
    assert client.request("DELETE", "/api/me", json={"password": "correct horse battery"}).status_code == 204
    assert not position_dir(client.uid, pid).exists() and not browser.exists()
    with system_session() as s:
        assert s.get(User, client.uid) is None and s.scalars(select(Position)).all() == []


def test_halted_and_resume_api(client, monkeypatch):
    assert client.get("/api/runs/halted").json() is None
    assert client.post("/api/runs/resume").status_code == 422
    today = runs.local_today("Europe/London")
    with tenant_session(client.uid) as s:
        failed = Run(kind="outreach", status="failed", trigger="schedule", run_on=today, report={"error": "boom"})
        s.add(failed)
        s.flush()
        s.add(Run(kind="portals", status="halted", trigger="schedule", run_on=today, report={"halted_by": failed.id}))
    h = client.get("/api/runs/halted").json()
    assert h["failed_label"] == "Email drafting" and h["waiting_labels"] == ["Portal packs"] and h["error"] == "boom"
    assert client.post("/api/runs/resume").json()["queued"] == ["outreach", "portals"]
