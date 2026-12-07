"""Copied from phd-assistant tests/test_reminders_scheduler.py and the reminder tests in test_outreach.py;
adapted: spacing, maximum and minimum score from the user's settings (default every 14 days, at most 4)."""
from datetime import date, datetime, timezone

import pytest
from sqlalchemy import select

from ariadne.accounts import settings as user_settings
from ariadne.core.storage import get_store
from ariadne.db.models import Draft, EmailMessage, Notification, Position
from ariadne.db.tenancy import tenant_session
from ariadne.mail.reminders import reminders_due
from ariadne.onboarding import documents as docs
from ariadne.onboarding import profile as profile_svc
from ariadne.outreach.reminder import ReminderEmail, draft_due_reminders
from tests.fakes import FakeLLM

UTC = timezone.utc


@pytest.fixture
def s(make_user):
    uid = make_user()
    with tenant_session(uid) as s:
        profile_svc.save(s, profile_svc.ProfileData(full_name="Ada Lovelace", fee_status="international",
                         education=[profile_svc.Education(degree="MSc", institution="U")]))
        profile_svc.confirm(s)
        docs.add(s, get_store(), kind="cv", filename="CV.pdf", data=b"%PDF-1.4 cv")
        s.commit()
        yield s


def _pos(s, title, **kw):
    base = dict(source="findaphd", university="Leeds", supervisor_contact="Dr Jane Smith", score=70, email_done=True)
    base.update(kw)
    p = Position(title=title, **base)
    s.add(p)
    s.flush()
    return p


def _mail(s, p, direction, when, thread="t1", category=None):
    n = s.scalar(select(EmailMessage.id).order_by(EmailMessage.id.desc())) or 0
    s.add(EmailMessage(gmail_id=f"g{n + 1}", thread_id=thread, position_id=p.id, direction=direction,
                       sender="me@x.com" if direction == "out" else "j.smith@leeds.ac.uk",
                       recipients="j.smith@leeds.ac.uk" if direction == "out" else "me@x.com",
                       subject="PhD enquiry", body="Dear Dr Smith", sent_at=when.replace(tzinfo=UTC),
                       message_id_header=f"<g{n + 1}@mail>", category=category, processed=True))
    s.flush()


def test_reminders(s):
    user_settings.get(s).reminder_spacing_days = 21          # phd-assistant's spacing, set by the user
    today = date(2026, 11, 10)
    due1 = _pos(s, "no reply 28 days")
    _mail(s, due1, "out", datetime(2026, 10, 13))
    replied = _pos(s, "replied")
    _mail(s, replied, "out", datetime(2026, 10, 13), "t2")
    _mail(s, replied, "in", datetime(2026, 10, 14), "t2")
    recent = _pos(s, "recent")
    _mail(s, recent, "out", datetime(2026, 11, 5), "t3")
    _pos(s, "second", reminder_1="2026-10-20", email_sent="2026-10-01")
    _pos(s, "two sent", reminder_1="2026-10-01", reminder_2="2026-10-15")
    _pos(s, "tracker date only", email_sent="2026-11-01")
    _pos(s, "four sent", reminder_1="2026-09-01", reminder_2="2026-09-15", reminder_3="2026-09-29",
         reminder_4="2026-10-13")
    _pos(s, "low fit", score=10, email_sent="2026-09-01")
    _pos(s, "expired", email_sent="2026-09-01", deadline_date=date(2026, 11, 1))
    due = {d.position.title: d for d in reminders_due(s, today)}
    assert set(due) == {"no reply 28 days", "second", "two sent"}
    assert due["no reply 28 days"].number == 1 and due["no reply 28 days"].thread_id == "t1"
    assert due["second"].number == 2 and due["second"].thread_id is None
    assert due["two sent"].number == 3


def test_default_spacing_is_two_weeks(s):
    p = _pos(s, "quiet")
    _mail(s, p, "out", datetime(2026, 11, 1))
    assert reminders_due(s, date(2026, 11, 14)) == []
    assert [d.position.title for d in reminders_due(s, date(2026, 11, 15))] == ["quiet"]


def test_auto_reply_is_not_a_reply_and_groups_are_skipped(s):
    main = _pos(s, "main project")
    _mail(s, main, "out", datetime(2026, 10, 1))
    _mail(s, main, "in", datetime(2026, 10, 1, 1), category="auto_reply")
    other = _pos(s, "same supervisor", email_sent="2026-10-01", grouped_into=main.id)
    due = [d.position.title for d in reminders_due(s, date(2026, 11, 10))]
    assert due == ["main project"] and other.title not in due


def test_no_reminder_after_any_reply_and_thread_follow_ups_count(s):
    user_settings.get(s).reminder_spacing_days = 21
    today = date(2026, 11, 18)
    talked = _pos(s, "supervisor replied, we thanked")
    _mail(s, talked, "out", datetime(2026, 8, 26), "a")
    _mail(s, talked, "in", datetime(2026, 9, 29), "a")
    _mail(s, talked, "out", datetime(2026, 9, 29, 12), "a")
    followed = _pos(s, "one follow-up not in the tracker")
    _mail(s, followed, "out", datetime(2026, 9, 29), "b")
    _mail(s, followed, "out", datetime(2026, 10, 13), "b")
    done = _pos(s, "two follow-ups in the thread")
    for d in (datetime(2026, 8, 1), datetime(2026, 8, 20), datetime(2026, 9, 10)):
        _mail(s, done, "out", d, "c")
    stopped = _pos(s, "four follow-ups in the thread")
    for d in (datetime(2026, 7, 1), datetime(2026, 7, 15), datetime(2026, 8, 1), datetime(2026, 8, 15),
              datetime(2026, 9, 1)):
        _mail(s, stopped, "out", d, "e")
    due = {d.position.title: d.number for d in reminders_due(s, today)}
    assert due == {"one follow-up not in the tracker": 2, "two follow-ups in the thread": 3}
    assert {d.position.title for d in reminders_due(s, today, max_reminders=2)} == {"one follow-up not in the tracker"}
    user_settings.get(s).max_reminders = 2                  # the user's own maximum
    assert {d.position.title for d in reminders_due(s, today)} == {"one follow-up not in the tracker"}


class NoReplyGmail:
    me = "me@x.com"

    def __init__(self, replies=()):
        self.replies = list(replies)

    def replies_in_thread(self, thread_id):
        return [m["id"] for m in self.replies]

    def get(self, mid):
        return next(m for m in self.replies if m["id"] == mid)


def _reminder_llm():
    return FakeLLM({"reminder_email": [ReminderEmail(
        body="Dear Dr Smith,\n\nI wanted to ask whether you had a chance to read my earlier email.\n\n"
             "Best regards,\nAda Lovelace")]})


def test_reminder_is_drafted_in_the_thread_once(s):
    p = _pos(s, "quiet")
    _mail(s, p, "out", datetime(2026, 10, 1))
    out = draft_due_reminders(s, _reminder_llm(), date(2026, 11, 10), gmail=NoReplyGmail())
    assert len(out) == 1
    d = out[0]
    assert d.kind == "reminder" and d.thread_id == "t1" and d.subject == "Re: PhD enquiry"
    assert d.in_reply_to == "<g1@mail>" and d.to == "j.smith@leeds.ac.uk" and "reminder 1" in d.notes
    assert "Reminder 1 ready" in s.scalars(select(Notification)).one().text
    assert draft_due_reminders(s, _reminder_llm(), date(2026, 11, 11)) == []      # one open reminder at a time


def test_denied_reminder_is_not_redrafted(s):
    p = _pos(s, "quiet")
    _mail(s, p, "out", datetime(2026, 10, 1))
    d = draft_due_reminders(s, _reminder_llm(), date(2026, 11, 10))[0]
    d.status = "denied"
    s.flush()
    assert draft_due_reminders(s, _reminder_llm(), date(2026, 11, 11)) == []


def test_missing_thread_becomes_a_task_not_a_fresh_email(s):
    _pos(s, "no thread", email_sent="2026-10-01")
    llm = _reminder_llm()
    assert draft_due_reminders(s, llm, date(2026, 11, 10)) == [] and llm.calls == []
    assert draft_due_reminders(s, llm, date(2026, 11, 11)) == []
    notes = s.scalars(select(Notification)).all()
    assert len(notes) == 1 and "thread was not found" in notes[0].text


def test_a_missed_reply_in_gmail_stops_the_reminder(s):
    from tests.fakes import make_msg
    p = _pos(s, "quiet")
    _mail(s, p, "out", datetime(2026, 10, 1))
    reply = make_msg("r1", "t1", "j.smith@leeds.ac.uk", "me@x.com", "Re: PhD enquiry", "Thanks, will read.",
                     datetime(2026, 10, 20))
    llm = _reminder_llm()
    assert draft_due_reminders(s, llm, date(2026, 11, 10), gmail=NoReplyGmail([reply])) == [] and llm.calls == []
    assert s.scalars(select(Draft)).all() == []
    assert reminders_due(s, date(2026, 11, 10)) == []
    assert "had replied in this thread" in s.scalars(select(Notification)).one().text
