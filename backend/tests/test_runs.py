"""Discovery runs per user: several links, queue, schedule, failures. (Replaces phd-assistant's
single owner worker tests in tests/test_discovery_findaphd.py.)"""
from datetime import date, datetime, timezone

import pytest
from sqlalchemy import select

from ariadne.accounts import secrets
from ariadne.db.models import Notification, Position, Run, SearchLink, UserSettings
from ariadne.db.tenancy import system_session, tenant_session
from ariadne.discovery import runner, runs
from ariadne.discovery.fetch import Page
from ariadne.onboarding import profile as profile_svc
from ariadne.onboarding import search as search_svc
from tests.fakes import FakeLLM
from tests.test_discovery_findaphd import AD, LIST, URL
from tests.test_discovery_jobsac import _v

LINK_A = "https://www.findaphd.com/phds/united-kingdom/biology/?Keywords=coral"
LINK_B = "https://www.findaphd.com/phds/united-kingdom/ecology/"
TODAY = date(2026, 11, 17)


class Pages:
    def __init__(self, pages):
        self.pages, self.calls = pages, []

    def get(self, url):
        self.calls.append(url)
        html = self.pages.get(url)
        return Page(url, 200 if html else 403, html or "challenge", "http", blocked=html is None)

    def close(self):
        pass


def ready_user(make_user, links=(LINK_A,), onboarded=True, fee="international"):
    uid = make_user()
    with tenant_session(uid) as s:
        profile_svc.save(s, profile_svc.ProfileData(full_name="Ada", fee_status=fee,
                                                    education=[profile_svc.Education(degree="BSc", institution="U")]))
        profile_svc.confirm(s)
        search_svc.save_preferences(s, search_svc.PreferencesIO(research_interests="coral reefs", keywords=["coral"]))
        for url in links:
            search_svc.add_link(s, url)
        if onboarded:
            from ariadne.accounts import settings as st
            st.get(s).onboarded_at = datetime(2026, 11, 1, tzinfo=timezone.utc)
        secrets.set_secret(s, "anthropic_api_key", "sk-ant-x")
    return uid


@pytest.fixture(autouse=True)
def folder(tmp_path, monkeypatch):
    monkeypatch.setattr(runner, "archive_folder", lambda: tmp_path / "archive")


def test_runner_reads_every_link_and_screens_each_advert_once(make_user):
    uid = ready_user(make_user, links=(LINK_A, LINK_B))
    pages = Pages({LINK_A: LIST, LINK_B: LIST, URL: AD})
    llm = FakeLLM({"score_position": [_v()]})
    rep = runner.discover(uid, "findaphd", llm, TODAY, fetcher=pages)
    assert rep.added == 1 and not rep.errors and len(rep.links) == 2
    assert pages.calls.count(URL) == 1 and len(llm.calls) == 1        # the same advert under both links
    with tenant_session(uid) as s:
        p = s.scalars(select(Position)).one()
        assert p.search_link_id is not None
        assert all(l.last_checked_at for l in s.scalars(select(SearchLink)))
        note = s.scalars(select(Notification)).one().text
        assert note.startswith("FindAPhD search") and "[coral]" not in note
        # the scoring context is the user's own facts and interests
    task, prompt = llm.calls[0]
    assert task == "score_position" and "Robots" in prompt


def test_scoring_context_uses_the_users_profile(make_user):
    uid = ready_user(make_user, fee="home")
    seen = {}

    class Spy(FakeLLM):
        def complete(self, task, prompt, *, context=(), instructions=None, output=None):
            seen["context"] = "\n".join(context)
            return super().complete(task, prompt)
    runner.discover(uid, "findaphd", Spy({"score_position": [_v()]}), TODAY, fetcher=Pages({LINK_A: LIST, URL: AD}))
    assert "fee_status: home" in seen["context"] and "coral reefs" in seen["context"]
    assert "SOP 50_scoring" in seen["context"]


def test_rows_are_not_closed_when_a_link_failed(make_user):
    uid = ready_user(make_user, links=(LINK_A, LINK_B))
    gone = "https://www.findaphd.com/phds/project/gone/?p9"
    with tenant_session(uid) as s:
        s.add(Position(source="findaphd", title="Gone", link=gone))
    pages = Pages({LINK_A: LIST, URL: AD, gone: "<p>no longer listed</p>"})     # LINK_B is blocked
    rep = runner.discover(uid, "findaphd", FakeLLM({"score_position": [_v()]}), TODAY, fetcher=pages)
    assert rep.errors and gone not in pages.calls
    with tenant_session(uid) as s:
        assert not s.scalar(select(Position).where(Position.title == "Gone")).closed


def test_not_ready_without_confirmed_profile(make_user):
    uid = make_user()
    with pytest.raises(runner.NotReady):
        runner.discover(uid, "findaphd", FakeLLM({}), TODAY, fetcher=Pages({}))


def test_queue_claim_execute_and_reuse(make_user, monkeypatch):
    uid = ready_user(make_user)
    monkeypatch.setattr(runs, "make_llm", lambda u, r: FakeLLM({"score_position": [_v()]}))
    monkeypatch.setattr(runs, "make_fetcher", lambda kind: Pages({LINK_A: LIST, URL: AD}))
    with tenant_session(uid) as s:
        first = runs.request(s, ["findaphd"])[0].id
        assert runs.request(s, ["findaphd"])[0].id == first          # a waiting run is reused
    assert runs.work_queue() == 1 and runs.work_queue() == 0
    with tenant_session(uid) as s:
        r = s.get(Run, first)
        assert (r.status, r.ok, r.report["added"]) == ("done", True, 1)
        assert r.started_at and r.finished_at and r.run_on


def test_failed_run_is_recorded_and_the_worker_carries_on(make_user, monkeypatch):
    a, b = ready_user(make_user), ready_user(make_user)
    with tenant_session(a) as s:
        secrets.delete_secret(s, "anthropic_api_key")
    from ariadne.llm.client import LLMClient
    monkeypatch.setattr(runs, "make_llm", lambda u, r: LLMClient(u) if u == a else FakeLLM({"score_position": [_v()]}))
    monkeypatch.setattr(runs, "make_fetcher", lambda kind: Pages({LINK_A: LIST, URL: AD}))
    for uid in (a, b):
        with tenant_session(uid) as s:
            runs.request(s, ["findaphd"])
    assert runs.work_queue() == 2
    with tenant_session(a) as s:
        r = s.scalars(select(Run)).one()
        assert r.status == "failed" and "API key" in r.report["error"]
        assert "API key" in s.scalars(select(Notification)).one().text
    with tenant_session(b) as s:
        assert s.scalars(select(Run)).one().status == "done"


def test_schedule_once_per_local_day_after_morning_time(make_user):
    uid = ready_user(make_user)
    not_onboarded = ready_user(make_user, onboarded=False)
    early = datetime(2026, 11, 17, 7, 0, tzinfo=timezone.utc)          # 07:00 London, before 08:00
    late = datetime(2026, 11, 17, 9, 0, tzinfo=timezone.utc)
    assert runs.schedule_due(early) == 0
    assert runs.schedule_due(late) == 4              # findaphd, outreach, portals, housekeeping (no jobs.ac.uk link)
    assert runs.schedule_due(late) == 0
    with tenant_session(uid) as s:
        rs = s.scalars(select(Run).order_by(Run.id)).all()
        assert [(r.kind, r.trigger, r.run_on) for r in rs] == [("findaphd", "schedule", date(2026, 11, 17)),
                                                               ("outreach", "schedule", date(2026, 11, 17)),
                                                               ("portals", "schedule", date(2026, 11, 17)),
                                                               ("housekeeping", "schedule", date(2026, 11, 17))]
    with tenant_session(not_onboarded) as s:
        assert s.scalars(select(Run)).all() == []
    with tenant_session(uid) as s:                    # done today: not queued again even after it finished
        for r in s.scalars(select(Run)):
            r.status = "done"
    assert runs.schedule_due(late) == 0
    assert runs.schedule_due(datetime(2026, 11, 18, 9, 0, tzinfo=timezone.utc)) == 4


def test_schedule_respects_the_users_timezone(make_user):
    uid = ready_user(make_user)
    with tenant_session(uid) as s:
        from ariadne.accounts import settings as st
        st.get(s).timezone = "Asia/Tehran"                               # UTC+3:30
    assert runs.schedule_due(datetime(2026, 11, 17, 4, 0, tzinfo=timezone.utc)) == 0      # 07:30 there
    assert runs.schedule_due(datetime(2026, 11, 17, 4, 31, tzinfo=timezone.utc)) == 4     # 08:01 there


def test_interrupted_runs_are_marked_failed(make_user):
    uid = ready_user(make_user)
    with tenant_session(uid) as s:
        s.add(Run(kind="jobsac", status="running"))
    assert runs.recover_interrupted() == 1
    with tenant_session(uid) as s:
        assert s.scalars(select(Run)).one().status == "failed"


def test_worker_tick(make_user, monkeypatch):
    from ariadne.worker import main
    calls = []
    monkeypatch.setattr(runs, "schedule_due", lambda: calls.append("schedule") or 0)
    monkeypatch.setattr(runs, "work_queue", lambda: calls.append("work") or 0)
    main.run(poll_seconds=0, iterations=2)
    assert calls == ["schedule", "work", "schedule", "work"]


def test_schedule_adds_inbox_checks_when_gmail_is_connected(make_user):
    uid = ready_user(make_user)
    with tenant_session(uid) as s:
        secrets.set_secret(s, "gmail_token", "{}")
    assert runs.schedule_due(datetime(2026, 11, 17, 9, 0, tzinfo=timezone.utc)) == 5    # inbox, findaphd, outreach, portals, housekeeping
    with tenant_session(uid) as s:
        rs = s.scalars(select(Run).order_by(Run.id)).all()
        assert [r.kind for r in rs] == ["inbox", "findaphd", "outreach", "portals", "housekeeping"] and rs[0].params == {"slot": "morning"}
        for r in rs:
            r.status = "done"
    assert runs.schedule_due(datetime(2026, 11, 17, 13, 0, tzinfo=timezone.utc)) == 0
    assert runs.schedule_due(datetime(2026, 11, 17, 14, 5, tzinfo=timezone.utc)) == 1    # the 14:00 slot
    assert runs.schedule_due(datetime(2026, 11, 17, 14, 30, tzinfo=timezone.utc)) == 0
    # after a long stop only the latest passed slot runs, not a backlog
    with tenant_session(uid) as s:
        for r in s.scalars(select(Run)):
            r.status = "done"
    assert runs.schedule_due(datetime(2026, 11, 17, 20, 30, tzinfo=timezone.utc)) == 1
    with tenant_session(uid) as s:
        assert s.scalars(select(Run).order_by(Run.id.desc())).first().params == {"slot": "20:00"}


def test_inbox_run_fails_clearly_without_gmail(make_user, monkeypatch):
    uid = ready_user(make_user)
    monkeypatch.setattr(runs, "make_gmail", lambda uid: None)
    from ariadne.mail.gmail_auth import GmailAuthError
    with pytest.raises(GmailAuthError):
        runs.inbox(uid, 0, date(2026, 11, 17))


def test_backfill_run_imports_and_reports(make_user, monkeypatch):
    from tests.fakes import FakeInboxGmail, make_msg
    uid = ready_user(make_user)
    with tenant_session(uid) as s:
        s.add(Position(source="findaphd", title="Learning to Optimize", university="Birmingham",
                       supervisor_contact="Dr Junqi Tang", score=60))
    g = FakeInboxGmail([make_msg("o1", "t1", "applicant@example.com", "junqi.tang@bham.ac.uk",
                                 "PhD enquiry: Learning to Optimize", "Dear Dr Tang", datetime(2026, 9, 2))])
    monkeypatch.setattr(runs, "make_gmail", lambda uid: g)
    monkeypatch.setattr(runs, "make_llm", lambda uid, rid: FakeLLM({}))
    out = runs.backfill(uid, 0, {"since": "2026-09-01"}, date(2026, 11, 17))
    assert out["stored"] == 1 and "after:" in g.queries[0]
    with tenant_session(uid) as s:
        n = s.scalars(select(Notification).where(Notification.ref_type == "inbox")).one()
        assert "since 2026-09-01: 1 PhD email(s)" in n.text
