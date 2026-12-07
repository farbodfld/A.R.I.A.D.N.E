"""Copied from phd-assistant tests/test_inbox.py, test_inbox_lookback.py and test_mail_quality.py; adapted: per
user, English, settings for the last check, the user's documents on replies."""
from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from ariadne.accounts import settings as user_settings
from ariadne.core.storage import get_store
from ariadne.db.models import Contact, Draft, EmailMessage, Insight, LLMCall, Notification, Position, UserTask
from ariadne.db.tenancy import tenant_session
from ariadne.mail.analysis import EmailAnalysis, InsightOut, Relevance
from ariadne.mail.inbox import apply_analysis, backfill, check_inbox
from ariadne.mail.parse import ParsedEmail
from ariadne.mail.reminders import reminders_due
from ariadne.onboarding import documents as docs
from ariadne.onboarding import profile as profile_svc
from tests.fakes import FakeInboxGmail, FakeLLM, make_msg

ME = "applicant@example.com"
NOW = datetime(2026, 11, 10, 9, 0, tzinfo=timezone.utc)
UTC = timezone.utc


@pytest.fixture
def s(make_user):
    uid = make_user()
    with tenant_session(uid) as s:
        profile_svc.save(s, profile_svc.ProfileData(full_name="Ada Lovelace", fee_status="international",
                         education=[profile_svc.Education(degree="MSc", institution="University of Essex")]))
        profile_svc.confirm(s)
        docs.add(s, get_store(), kind="cv", filename="CV.pdf", data=b"%PDF-1.4 cv")
        s.commit()
        yield s


def _setup(s):
    p = Position(source="findaphd", title="Securing Agentic AI: Trustworthy Delegation",
                 university="University of Manchester", supervisor_contact="Dr Zhipeng Wang",
                 score=70, email_done=True, email_sent="2026-10-13", apply_method="Email + Portal")
    p.contacts.append(Contact(name="Dr Zhipeng Wang", email="zhipeng.wang@manchester.ac.uk"))
    s.add(p)
    s.add(Position(source="findaphd", title="Learning to Optimize for Data Science",
                   university="University of Birmingham", supervisor_contact="Dr Junqi Tang", score=40))
    s.flush()
    return p


def _analysis(**kw):
    base = dict(category="positive", summary="The supervisor is interested.", status_note="Positive, apply via portal")
    base.update(kw)
    return EmailAnalysis(**base)


def test_rejection_closes_position_and_records_everything(s):
    p = _setup(s)
    gmail = FakeInboxGmail([make_msg("in1", "t1", "Zhipeng Wang <zhipeng.wang@manchester.ac.uk>", ME,
                                     "Re: Securing Agentic AI", "Sorry, the position is filled.", datetime(2026, 11, 9))])
    llm = FakeLLM({"analyse_email": [_analysis(
        category="rejection", close_position=True, close_reason="Position filled",
        insights=[InsightOut(scope_type="university", scope_value="Manchester",
                             text="School scholarships for 2027 are already allocated.")],
        needs_reply=True, reply_body="Dear Dr Wang,\n\nThank you — I appreciate it.\n\nBest regards,\nAda Lovelace",
        user_tasks=["Check the Manchester portal"])]})
    r = check_inbox(s, gmail, llm, NOW)
    assert r.analysed == 1 and r.drafts == 1 and r.closed == [p.title]
    assert p.closed and p.status.startswith("2026-11-10: CLOSED: Position filled")
    ins = s.scalars(select(Insight)).one()
    assert ins.scope_type == "university" and ins.source_ref == "Zhipeng Wang"
    d = s.scalars(select(Draft)).one()
    assert "—" not in d.body and d.subject == "Re: Securing Agentic AI" and d.in_reply_to == "<in1@mail>"
    assert d.to == "zhipeng.wang@manchester.ac.uk" and d.status == "pending" and d.kind == "reply"
    assert s.scalars(select(UserTask)).one().text == "Check the Manchester portal"
    note = s.scalars(select(Notification)).one()
    assert "A reply draft is ready" in note.text and note.ref_type == "draft"
    assert llm.calls[0][0] == "analyse_email"
    assert "Inbox: 1 new PhD email(s), 1 reply draft(s) ready" in r.summary() and "Zhipeng Wang (rejection)" in r.summary()


def test_reply_is_signed_with_the_users_name(s):
    _setup(s)

    class Spy(FakeLLM):
        def complete(self, task, prompt, *, context=(), instructions=None, output=None):
            self.instructions = instructions
            return super().complete(task, prompt)
    llm = Spy({"analyse_email": [_analysis()]})
    check_inbox(s, FakeInboxGmail([make_msg("in9", "t9", "zhipeng.wang@manchester.ac.uk", ME, "Re: x", "ok",
                                            datetime(2026, 11, 9))]), llm, NOW)
    assert "Best regards,\nAda Lovelace" in llm.instructions and "Farbod" not in llm.instructions


def test_apply_method_change(s):
    p = _setup(s)
    gmail = FakeInboxGmail([make_msg("in2", "t2", "zhipeng.wang@manchester.ac.uk", ME, "Re: PhD",
                                     "I do not hold individual discussions.", datetime(2026, 11, 9))])
    check_inbox(s, gmail, FakeLLM({"analyse_email": [_analysis(category="other", new_apply_method="Portal")]}), NOW)
    assert p.apply_method == "Portal" and not p.closed and p.portal_invited_on == date(2026, 11, 10)


def test_alerts_are_skipped_and_unknown_academics_are_screened(s):
    _setup(s)
    gmail = FakeInboxGmail([
        make_msg("a1", "t3", "noreply@jobs.ac.uk", ME, "New PhDs", "x", datetime(2026, 11, 9)),
        make_msg("a2", "t4", "dr.smith@essex.ac.uk", ME, "Seminar next week", "x", datetime(2026, 11, 9)),
        make_msg("a4", "t6", "events@essex.ac.uk", ME, "Alumni party", "x", datetime(2026, 11, 9)),
        make_msg("a3", "t5", "someone@gmail.com", ME, "Hello", "x", datetime(2026, 11, 9)),
    ])

    class Spy(FakeLLM):
        def complete(self, task, prompt, *, context=(), instructions=None, output=None):
            self.instructions = instructions
            return super().complete(task, prompt)
    llm = Spy({"email_relevance": [Relevance(relevant=False, reason="event")]})
    r = check_inbox(s, gmail, llm, NOW)
    assert r.skipped == 4 and r.stored == 0
    assert [c[0] for c in llm.calls] == ["email_relevance"]      # bulk mailboxes never reach the model
    assert "University of Essex" in llm.instructions             # the user's own university, from the profile


def test_idempotent(s):
    _setup(s)
    msg = make_msg("in3", "t6", "zhipeng.wang@manchester.ac.uk", ME, "Re: x", "ok", datetime(2026, 11, 9))
    llm = FakeLLM({"analyse_email": [_analysis()]})
    check_inbox(s, FakeInboxGmail([msg]), llm, NOW)
    r = check_inbox(s, FakeInboxGmail([msg]), llm, NOW)
    assert r.stored == 0 and len(llm.calls) == 1


def test_auto_reply_is_stored_but_not_analysed(s):
    _setup(s)
    msg = make_msg("ar", "t1", "zhipeng.wang@manchester.ac.uk", ME, "Automatic reply: PhD", "away", datetime(2026, 11, 9))
    llm = FakeLLM({})
    r = check_inbox(s, FakeInboxGmail([msg]), llm, NOW)
    assert r.stored == 1 and r.analysed == 0 and llm.calls == []
    assert s.scalars(select(EmailMessage)).one().category == "auto_reply"


def test_no_draft_when_we_already_replied(s):
    """Our sent mail is stored first: an email we already answered from Gmail gets no duplicate draft."""
    _setup(s)
    gmail = FakeInboxGmail([
        make_msg("in7", "t7", "Zhipeng Wang <zhipeng.wang@manchester.ac.uk>", ME, "Re: PhD",
                 "Happy to chat next week.", datetime(2026, 11, 9, 9)),
        make_msg("out7", "t7", ME, "zhipeng.wang@manchester.ac.uk", "Re: PhD", "Thank you, Tuesday works.",
                 datetime(2026, 11, 9, 12)),
    ])
    llm = FakeLLM({"analyse_email": [_analysis(needs_reply=True, reply_body="Dear Dr Wang,\n\nThanks.")]})
    r = check_inbox(s, gmail, llm, NOW)
    assert r.analysed == 1 and r.drafts == 0 and s.scalars(select(Draft)).all() == []


def test_failed_analysis_is_retried(s):
    from ariadne.mail.inbox import InboxReport, retry_unprocessed
    _setup(s)
    msg = make_msg("in8", "t8", "zhipeng.wang@manchester.ac.uk", ME, "Re: x", "ok", datetime(2026, 11, 9))
    gmail = FakeInboxGmail([msg])

    class Failing(FakeLLM):
        def complete(self, task, prompt, **kw):
            raise RuntimeError("model down")
    r = check_inbox(s, gmail, Failing({}), NOW)
    assert r.errors and not s.scalars(select(EmailMessage)).one().processed
    rep = InboxReport()
    assert retry_unprocessed(s, gmail, FakeLLM({"analyse_email": [_analysis()]}), NOW.date(), rep) == 1
    assert s.scalars(select(EmailMessage)).one().processed and rep.analysed == 1


def _after(q):
    return datetime.fromtimestamp(int(q.split("after:")[1].split()[0]), tz=UTC)


def test_inbox_always_rereads_five_days(s):
    g = FakeInboxGmail([])
    check_inbox(s, g, FakeLLM({}), NOW)                     # first run: five days back
    assert NOW - _after(g.queries[-1]) >= timedelta(days=5)
    assert user_settings.get(s).last_inbox_check is not None
    user_settings.get(s).last_inbox_check = NOW - timedelta(hours=3)
    g2 = FakeInboxGmail([])
    check_inbox(s, g2, FakeLLM({}), NOW)                    # last check 3 hours ago: still five days
    assert NOW - _after(g2.queries[-1]) >= timedelta(days=5)
    user_settings.get(s).last_inbox_check = NOW - timedelta(days=12)
    g3 = FakeInboxGmail([])
    check_inbox(s, g3, FakeLLM({}), NOW)                    # a long gap: back to the last check, no hole
    assert NOW - _after(g3.queries[-1]) >= timedelta(days=12)


def test_backfill_links_by_surname_and_learns_contact(s):
    _setup(s)
    gmail = FakeInboxGmail([make_msg("o1", "t7", ME, "junqi.tang@bham.ac.uk",
                                     "PhD enquiry: Learning to Optimize for Data Science", "Dear Dr Tang",
                                     datetime(2026, 8, 26))])
    r = backfill(s, gmail, date(2026, 7, 1))
    row = s.scalars(select(EmailMessage)).one()
    p = s.get(Position, row.position_id)
    assert r.stored == 1 and p.title.startswith("Learning to Optimize") and row.processed
    assert "junqi.tang@bham.ac.uk" in [c.email for c in p.contacts]


def test_backfill_quality(s):
    men = Position(source="findaphd", title="Multimodal Learning for Human-Centered Healthcare",
                   university="University of Cambridge", supervisor_contact="Dr Men", score=60,
                   email_done=True, email_sent="2026-10-01")
    men.contacts.append(Contact(name="Dr Men", email="qm@cam.ac.uk"))
    medsci = Position(source="jobsac", title="PhD in Medical Science AI", university="University of Cambridge",
                      supervisor_contact="", score=55, portal_done=True)
    clin = Position(source="findaphd", title="Clinical AI Decision Support", university="University of Exeter",
                    supervisor_contact="Dr Wijekoon", score=65, email_done=True, email_sent="2026-10-01")
    clin.contacts.append(Contact(name="Dr Wijekoon", email="a.wijekoon@exeter.ac.uk"))
    s.add_all([men, medsci, clin])
    s.flush()
    msgs = [
        make_msg("c1", "tc", ME, "a.wijekoon@exeter.ac.uk", "PhD enquiry: Clinical AI Decision Support", "Dear",
                 datetime(2026, 10, 1)),
        make_msg("c2", "tc", "a.wijekoon@exeter.ac.uk", ME, "Automatic reply: PhD enquiry", "I am away",
                 datetime(2026, 10, 1, 1)),
        make_msg("p1", "tp", "onlinepayments@findivsales.admin.cam.ac.uk", ME,
                 "Payment Confirmation: PhD in Medical Science AI", "Thanks for paying for Human-Centered care",
                 datetime(2026, 10, 3)),
        make_msg("m1", "tm", "harvardonline@harvardonline.harvard.edu", ME, "Learn AI", "sale", datetime(2026, 10, 4)),
        make_msg("w1", "tw", "itservices@essex.ac.uk", ME, "Wi-Fi password reset", "reset", datetime(2026, 10, 4)),
        make_msg("j1", "tj", "teesside-ktp@tees.ac.uk", ME, "Your KTP Associate application", "thanks",
                 datetime(2026, 10, 5)),
    ]
    llm = FakeLLM({"email_relevance": [Relevance(relevant=False, reason="staff job")]})
    r = backfill(s, FakeInboxGmail(msgs), date(2026, 7, 1), llm=llm)
    rows = {m.gmail_id: m for m in s.scalars(select(EmailMessage))}
    assert set(rows) == {"c1", "c2", "p1"}
    assert rows["c2"].category == "auto_reply" and rows["c2"].position_id == clin.id
    assert rows["p1"].position_id == medsci.id
    assert r.skipped == 3
    due = {d.position.title for d in reminders_due(s, date(2026, 11, 10))}
    assert clin.title in due                                 # an auto reply is not a reply


def test_reply_saying_transcripts_are_attached_carries_them(s):
    """phd-assistant regression (4 Dec): the reply said the transcripts were attached, but replies never carried files."""
    for name in ("MSc transcript.pdf", "BSc transcript.pdf"):
        docs.add(s, get_store(), kind="transcript", filename=name, data=b"%PDF-1.4 t")
    body = ("Dear Dr Smith,\n\nI have attached my MSc and BSc transcripts.\n\nBest regards,\nAda Lovelace")
    p = Position(source="findaphd", title="Robots", university="Leeds")
    s.add(p)
    s.flush()
    row = EmailMessage(gmail_id="m1", thread_id="t1", position_id=p.id, direction="in", sender="x",
                       recipients="me", sent_at=datetime(2026, 12, 4, 13, tzinfo=UTC))
    s.add(row)
    e = ParsedEmail(gmail_id="m1", thread_id="t1", direction="in", sender="j.smith@leeds.ac.uk",
                    sender_name="Jane Smith", to=[ME], cc=[], subject="Re: PhD enquiry",
                    body="Could you share your grades?", sent_at=datetime(2026, 12, 4, 13, tzinfo=UTC), message_id="<x@y>")
    a = EmailAnalysis(category="question", summary="Asks for grades", status_note="asked for grades",
                      needs_reply=True, reply_body=body, attach=["transcripts"])
    d = apply_analysis(s, row, e, p, a, date(2026, 12, 4))
    assert [x["name"] for x in d.attachments] == ["MSc transcript.pdf", "BSc transcript.pdf"]
    assert not any(str(i).startswith("missing") for i in d.issues)
    d2 = apply_analysis(s, row, e, p, a.model_copy(update={"attach": []}), date(2026, 12, 4))
    assert any(str(i).startswith("missing attachment") for i in d2.issues)     # blocks Approve


def test_statement_asked_in_a_reply_blocks_until_documents_exist(s):
    p = Position(source="findaphd", title="Robots", university="Leeds")
    s.add(p)
    s.flush()
    row = EmailMessage(gmail_id="m2", thread_id="t2", position_id=p.id, direction="in", sender="x",
                       recipients="me", sent_at=datetime(2026, 12, 4, 13, tzinfo=UTC))
    s.add(row)
    e = ParsedEmail(gmail_id="m2", thread_id="t2", direction="in", sender="j.smith@leeds.ac.uk",
                    sender_name="Jane Smith", to=[ME], cc=[], subject="Re: PhD", body="Please send a statement.",
                    sent_at=datetime(2026, 12, 4, 13, tzinfo=UTC), message_id="<x@y>")
    a = EmailAnalysis(category="request_docs", summary="Asks for a statement", status_note="asked for statement",
                      needs_reply=True, reply_body="Dear Dr Smith,\n\nMy statement is attached.\n\nBest regards,\nAda",
                      attach=["statement"])
    d = apply_analysis(s, row, e, p, a, date(2026, 12, 4))
    assert any(str(i).startswith("missing statement") for i in d.issues)


def test_inbox_is_per_user(make_user):
    a, b = make_user(), make_user()
    for uid in (a, b):
        with tenant_session(uid) as s:
            profile_svc.save(s, profile_svc.ProfileData(full_name="X", fee_status="home",
                             education=[profile_svc.Education(degree="BSc", institution="U")]))
    with tenant_session(a) as s:
        _setup(s)
        check_inbox(s, FakeInboxGmail([make_msg("in1", "t1", "zhipeng.wang@manchester.ac.uk", ME, "Re: x", "ok",
                                                datetime(2026, 11, 9))]), FakeLLM({"analyse_email": [_analysis()]}), NOW)
    with tenant_session(b) as s:
        assert s.scalars(select(EmailMessage)).all() == [] and s.scalars(select(Insight)).all() == []
        # the same Gmail message id can exist for another user (one table, user scoped unique key)
        _setup(s)
        r = check_inbox(s, FakeInboxGmail([make_msg("in1", "t1", "zhipeng.wang@manchester.ac.uk", ME, "Re: x", "ok",
                                                    datetime(2026, 11, 9))]), FakeLLM({"analyse_email": [_analysis()]}), NOW)
        assert r.stored == 1
