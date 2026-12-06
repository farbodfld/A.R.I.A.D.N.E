"""Copied from phd-assistant tests/test_outreach.py (first emails and the Gmail drafts bridge); adapted: per user,
the user's uploaded CV and transcripts (encrypted documents), English notes, state on the position. Tests of
reminders, documents and portals move with those phases."""
from datetime import date, datetime

import pytest
from sqlalchemy import select

from ariadne.core.storage import get_store
from ariadne.db.models import Draft, EmailMessage, Notification, Position, UserTask
from ariadne.db.tenancy import tenant_session
from ariadne.llm.client import BudgetExceeded, LLMRefused
from ariadne.onboarding import documents as docs
from ariadne.onboarding import profile as profile_svc
from ariadne.outreach.gmail_sync import push_drafts, sync_drafts
from ariadne.outreach.initial import GroupEmail, InitialEmail, draft_initial, needs_initial
from ariadne.outreach.recipients import recipient
from ariadne.outreach.run import run_outreach
from tests.fakes import FakeLLM

TODAY = date(2026, 11, 18)
BODY = ("Dear Dr Smith,\n\nI am writing about your project on robots - it fits my work.\n\n"
        "Best regards,\nAda Lovelace")
PDF = b"%PDF-1.4 cv"


@pytest.fixture
def s(make_user):
    uid = make_user()
    with tenant_session(uid) as s:
        profile_svc.save(s, profile_svc.ProfileData(full_name="Ada Lovelace", fee_status="international",
                         education=[profile_svc.Education(degree="MSc Robotics", institution="U", classification="Merit")]))
        profile_svc.confirm(s)
        docs.add(s, get_store(), kind="cv", filename="Ada_Lovelace_CV.pdf", data=PDF)
        s.commit()
        yield s


def _pos(s, **kw):
    base = dict(source="findaphd", title="Learning robots", university="University of Leeds", score=80,
                apply_method="Email", supervisor_contact="Dr Jane Smith (j.smith@leeds.ac.uk)",
                link="https://www.findaphd.com/phds/project/robots/?p1", deadline_date=date(2027, 1, 10))
    base.update(kw)
    p = Position(**base)
    s.add(p)
    s.flush()
    return p


def _email(**kw):
    return InitialEmail(**{"skip": False, "subject": "PhD enquiry: Learning robots", "body": BODY, **kw})


class FakeGmail:
    def __init__(self):
        self.drafts, self.sent, self.deleted, self.outbox = {}, {}, set(), []

    def create_draft(self, to, subject, body, *, thread_id=None, in_reply_to=None, attachments=()):
        n = len(self.drafts) + 1
        self.drafts[f"d{n}"] = dict(to=to, subject=subject, body=body, thread=thread_id or f"t{n}",
                                    attachments=[a[0] for a in attachments], data=[a[1] for a in attachments],
                                    in_reply_to=in_reply_to)
        return {"draft": f"d{n}", "message": f"m{n}", "thread": thread_id or f"t{n}"}

    def draft_exists(self, draft_id):
        return draft_id in self.drafts and draft_id not in self.deleted

    def delete_draft(self, draft_id):
        self.deleted.add(draft_id)

    def sent_in_thread(self, thread_id, after_ms):
        return self.sent.get(thread_id)

    def send_draft(self, draft_id):
        self.sent[self.drafts[draft_id]["thread"]] = f"s-{draft_id}"
        return f"s-{draft_id}"

    def send(self, to, subject, body, *, thread_id=None, in_reply_to=None, attachments=()):
        self.outbox.append(dict(to=to, subject=subject, body=body, thread=thread_id, attachments=[a[0] for a in attachments]))
        return f"direct{len(self.outbox)}"


def test_recipient_prefers_the_supervisor_over_a_generic_address():
    p = Position(title="x", supervisor_contact="See advert")
    assert recipient(p, "Enquiries: pgr-admissions@leeds.ac.uk or Dr A Jones a.jones@leeds.ac.uk.") == \
        ("", "a.jones@leeds.ac.uk")
    assert recipient(p, "Contact pgr@leeds.ac.uk") == ("", "pgr@leeds.ac.uk")


def test_queue_skips_done_closed_late_portal_and_already_written(s):
    ok = _pos(s, title="A")
    _pos(s, title="closed", closed=True)
    _pos(s, title="emailed", email_done=True)
    _pos(s, title="late", deadline_date=date(2026, 11, 1))
    _pos(s, title="portal only", apply_method="Portal")
    out = _pos(s, title="out mail")
    s.add(EmailMessage(gmail_id="g", thread_id="t", position_id=out.id, direction="out", sender="me",
                       sent_at=datetime(2026, 11, 1)))
    _pos(s, title="B", apply_method="Email + Portal", deadline_date=date(2026, 12, 1))
    assert [p.title for p in needs_initial(s, TODAY)] == ["B", "A"]
    assert ok.id


def test_first_email_draft_with_cv_and_contact(s):
    p = _pos(s)
    llm = FakeLLM({"initial_email": [_email(notes=["Check the dates."])]})
    d = draft_initial(s, p, llm, TODAY)
    assert d.to == "j.smith@leeds.ac.uk" and d.kind == "initial" and " - " not in d.body
    assert [a["name"] for a in d.attachments] == ["Ada_Lovelace_CV.pdf"] and d.attachments[0]["kind"] == "cv"
    assert "Dr Jane Smith" in llm.calls[0][1] and not d.issues
    assert "Check the dates." in d.notes and any(n.startswith("📌") for n in d.notes)
    assert s.scalars(select(Notification).where(Notification.ref_type == "draft")).one()
    assert p.contacts[0].email == "j.smith@leeds.ac.uk"
    assert not needs_initial(s, TODAY)


def test_sign_off_uses_the_users_own_name(s):
    p = _pos(s)

    class Spy(FakeLLM):
        def complete(self, task, prompt, *, context=(), instructions=None, output=None):
            self.instructions, self.context = instructions, "\n".join(context)
            return super().complete(task, prompt)
    llm = Spy({"initial_email": [_email()]})
    draft_initial(s, p, llm, TODAY)
    assert llm.instructions.rstrip().endswith("Best regards,\nAda Lovelace")
    assert "Farbod" not in llm.instructions and "Ada Lovelace" in llm.context


def test_missing_cv_is_an_issue_not_a_silent_send(s):
    for d in docs.listing(s):
        docs.remove(s, get_store(), d.id)
    d = draft_initial(s, _pos(s), FakeLLM({"initial_email": [_email()]}), TODAY)
    assert d.attachments == [] and any("missing CV" in i for i in d.issues)


def test_no_address_creates_a_task_once(s):
    p = _pos(s, supervisor_contact="See advert")
    llm = FakeLLM({})
    assert draft_initial(s, p, llm, TODAY) is None and llm.calls == []
    assert s.scalars(select(UserTask)).one() and not needs_initial(s, TODAY)


def test_advert_says_do_not_email(s):
    p = _pos(s)
    llm = FakeLLM({"initial_email": [InitialEmail(skip=True, skip_reason="Apply directly; no enquiries")]})
    assert draft_initial(s, p, llm, TODAY) is None
    assert p.outreach_note.startswith("skip") and "No first email" in p.status


def test_gmail_bridge_records_sent_and_deleted(s):
    gmail = FakeGmail()
    p1, p2 = _pos(s, title="one"), _pos(s, title="two")
    llm = FakeLLM({"initial_email": [_email(), _email()]})
    d1, d2 = draft_initial(s, p1, llm, TODAY), draft_initial(s, p2, llm, TODAY)
    s.commit()
    assert push_drafts(s, gmail, get_store()) == 2 and push_drafts(s, gmail, get_store()) == 0
    assert gmail.drafts["d1"]["attachments"] == ["Ada_Lovelace_CV.pdf"] and gmail.drafts["d1"]["data"] == [PDF]
    assert d1.thread_id == "t1" and d1.gmail_draft_id == "d1"
    gmail.sent["t1"] = "sent1"
    gmail.deleted.add("d2")
    assert sync_drafts(s, gmail, TODAY) == {"sent": [d1.id], "deleted": [d2.id]}
    assert (d1.status, d2.status) == ("sent", "denied") and (d1.decided_via, d2.decided_via) == ("gmail", "gmail")
    assert p1.email_done and p1.email_sent == "2026-11-18" and not p2.email_done
    assert p2.outreach_note == "denied by you"


def test_budget_stops_and_leaves_the_rest_for_tomorrow(s):
    class Budget(FakeLLM):
        def complete(self, task, prompt, **kw):
            if self.calls:
                raise BudgetExceeded("daily budget")
            return super().complete(task, prompt, **kw)

    for t in ("a", "b", "c"):
        _pos(s, title=t, supervisor_contact=f"Dr Tom {t}jones ({t}.{t}jones@leeds.ac.uk)")
    s.commit()
    r = run_outreach(s, Budget({"initial_email": [_email()]}), TODAY, gmail=FakeGmail(), store=get_store())
    assert (r.initial, r.waiting, r.pushed) == (1, 2, 1) and "budget" in r.errors[0]
    assert len(s.scalars(select(Draft)).all()) == 1
    assert s.scalars(select(Notification).where(Notification.kind == "review")).one()


def test_daily_email_limit_is_the_users_setting(s):
    from ariadne.accounts import settings as st
    st.update(s, st.SettingsPatch(daily_email_limit=1))
    for t in ("a", "b"):
        _pos(s, title=t, supervisor_contact=f"Dr Tom {t}jones ({t}.{t}jones@leeds.ac.uk)")
    s.commit()
    r = run_outreach(s, FakeLLM({"initial_email": [_email(), _email()]}), TODAY)
    assert (r.initial, r.waiting) == (1, 1)


def test_generic_addresses_and_semicolon_names():
    from ariadne.outreach.recipients import is_generic
    assert is_generic("nw-dmsrecruitment@liverpool.ac.uk") and is_generic("pgr-admissions@leeds.ac.uk")
    assert not is_generic("p.muhle-karbe@bham.ac.uk") and not is_generic("j.smith@leeds.ac.uk")
    for office in ("made4manufacturing@sheffield.ac.uk", "aerosol-science@bristol.ac.uk", "bbsrcdtp@liverpool.ac.uk",
                   "boldexec-team@eng.ox.ac.uk", "irisk@mailbox.lboro.ac.uk"):
        assert is_generic(office), office
    assert not is_generic("mjw@ecs.soton.ac.uk") and not is_generic("l.zhang.16@bham.ac.uk")
    p = Position(title="x", supervisor_contact="Dr A Jones ; Dr B Lee (a.jones@leeds.ac.uk)")
    assert recipient(p) == ("Dr A Jones", "a.jones@leeds.ac.uk")


def test_generic_inbox_is_never_pitched(s):
    p = _pos(s, supervisor_contact="apply to nw-dmsrecruitment@liverpool.ac.uk")
    llm = FakeLLM({})
    assert draft_initial(s, p, llm, TODAY) is None and llm.calls == []          # no model call, no email
    assert "general address" in s.scalars(select(UserTask.text)).one() and not needs_initial(s, TODAY)


def test_model_refusal_for_a_first_email_is_recorded_once(s):
    class Refusing(FakeLLM):
        def complete(self, task, prompt, **kw):
            self.calls.append(task)
            raise LLMRefused("initial_email: declined")

    _pos(s)
    s.commit()
    r = run_outreach(s, Refusing({}), TODAY)
    assert r.refused == 1 and not r.errors and s.scalars(select(UserTask)).one()
    llm = Refusing({})
    run_outreach(s, llm, TODAY)
    assert llm.calls == []                                   # not asked again tomorrow


def test_transcripts_attached_when_the_advert_asks(s):
    for name in ("MSc_Transcript.pdf", "BSc Transcript.pdf"):
        docs.add(s, get_store(), kind="transcript", filename=name, data=b"%PDF-1.4 t")
    p = _pos(s)
    llm = FakeLLM({"initial_email": [_email(needs_transcripts=True)]})
    d = draft_initial(s, p, llm, TODAY)
    assert [a["name"] for a in d.attachments] == ["Ada_Lovelace_CV.pdf", "MSc_Transcript.pdf", "BSc Transcript.pdf"]
    assert "Will be attached: CV, degree transcripts" in llm.calls[0][1] and not d.issues


def test_an_email_never_claims_an_attachment_that_is_missing(s):
    """Regression from phd-assistant (20 Nov): the email said transcripts were attached; they were not."""
    body = ("Dear Dr Bolognesi,\n\nAs requested in the advert, I have attached my CV, my degree transcripts and a "
            "motivation letter.\n\nBest regards,\nAda Lovelace")
    p = _pos(s)
    llm = FakeLLM({"initial_email": [_email(body=body, needs_transcripts=True)]})
    d = draft_initial(s, p, llm, TODAY)
    assert "NOT available to attach" in llm.calls[0][1] and "transcripts" in llm.calls[0][1].split("NOT available")[1]
    assert any(i.startswith("missing transcripts") for i in d.issues)
    assert any("transcript is attached" in i for i in d.issues)
    assert any("statement is attached" in i for i in d.issues)


def test_statement_asked_by_the_advert_is_a_note_never_a_claim(s):
    p = _pos(s)
    d = draft_initial(s, p, FakeLLM({"initial_email": [_email(needs_statement=True)]}), TODAY)
    assert [a["kind"] for a in d.attachments] == ["cv"]
    assert any("asks for a statement" in n for n in d.notes)


def test_meeting_suggested_by_the_advert_is_left_to_the_user(s):
    from ariadne.outreach.initial import STYLE
    p = _pos(s)
    d = draft_initial(s, p, FakeLLM({"initial_email": [_email(advert_suggests_meeting=True)]}), TODAY)
    assert "Never ask for a meeting" in STYLE
    assert any("suggests talking to the supervisor" in n for n in d.notes) and not d.issues


def test_a_meeting_request_in_a_first_email_is_an_issue(s):
    p = _pos(s)
    body = BODY.replace("it fits my work.", "it fits my work. I would be grateful for a short conversation.")
    d = draft_initial(s, p, FakeLLM({"initial_email": [_email(body=body)]}), TODAY)
    assert any(i.startswith("meeting:") for i in d.issues)


def test_fabrication_against_the_users_profile_is_an_issue(s):
    p = _pos(s)
    body = BODY.replace("it fits my work.", "I graduated with Distinction.")
    d = draft_initial(s, p, FakeLLM({"initial_email": [_email(body=body)]}), TODAY)
    assert any(i.startswith("fabrication:") for i in d.issues)


def test_contact_policy_categories():
    from ariadne.outreach.contact import contact_policy
    assert contact_policy("Applicants must make direct contact with preferred supervisors before applying.") == "required"
    assert contact_policy("We therefore recommend that you contact the lead supervisor prior to applying.") == "required"
    assert contact_policy("Project leader. For an initial conversation, email j.smith@soton.ac.uk") == "optional"
    assert contact_policy("Informal enquiries are welcome.") == "optional"
    assert contact_policy("Apply online through the university portal by 5 January.") == "none"


def test_contact_policy_edge_cases():
    from ariadne.outreach.contact import contact_policy
    assert contact_policy("You will refine your project with support from your supervisory team.") == "none"
    assert contact_policy("For information or an informal discussion: Professor Jan Boehm") == "optional"


def test_required_portal_row_becomes_email_and_portal(s):
    from ariadne.outreach.contact import promote_required
    p = _pos(s, apply_method="Portal", score=90, deadline_date=date(2026, 12, 20))
    s.commit()
    ids = promote_required(s, TODAY, lambda x: "Advert text: You must contact the supervisor before applying.")
    assert ids == [p.id] and p.apply_method == "Email + Portal" and p.contact_policy == "required"
    assert promote_required(s, TODAY, lambda x: "Advert text: x") == []


def test_required_contact_without_address_lets_the_portal_go_ahead(s):
    p = _pos(s, apply_method="Email + Portal", supervisor_contact="Dr Jane Smith", contact_policy="required")
    assert draft_initial(s, p, FakeLLM({}), TODAY) is None
    assert "portal only" in p.status and s.scalars(select(UserTask)).all() == []      # no task per position


def test_low_score_uses_the_users_minimum(s):
    from ariadne.accounts import settings as st
    ok = _pos(s, title="ok")
    low = _pos(s, title="low", score=40)
    _pos(s, title="gone", deadline_date=date(2026, 11, 1))
    assert needs_initial(s, TODAY) == [ok]
    st.update(s, st.SettingsPatch(min_fit_score=35))
    assert needs_initial(s, TODAY) == [ok, low]


def test_name_must_match_address():
    from ariadne.outreach.recipients import name_problem
    assert name_problem("Dr Jane Smith", "j.smith@leeds.ac.uk") is None
    assert name_problem("Professor Huanhuan Li", "h.li@ljmu.ac.uk") is None
    assert name_problem("Dr Li", "huanhuan.li@soton.ac.uk") is None
    assert name_problem("Dr Javaloy", "aj2883@bath.ac.uk") is None
    assert name_problem("Dr Jane Smith", "a.brown@leeds.ac.uk")
    assert name_problem("Professor Karim Sorour for guidance on identifying a supervisor", "k.sorour@leeds.ac.uk")


def test_greeting_mismatch_is_flagged(s):
    p = _pos(s, supervisor_contact="Dr Jane Smith (a.brown@leeds.ac.uk)")
    d = draft_initial(s, p, FakeLLM({"initial_email": [_email()]}), TODAY)
    assert d.issues and d.issues[0].startswith("recipient:")


def test_one_email_for_several_projects_of_one_supervisor(s):
    gmail = FakeGmail()
    p1, p2 = _pos(s, title="one"), _pos(s, title="two")
    _pos(s, title="three", supervisor_contact="Dr Bob Green (b.green@leeds.ac.uk)")
    s.commit()
    g = GroupEmail(include_ids=[p1.id, p2.id], subject="PhD enquiry: one and two", body=BODY)
    r = run_outreach(s, FakeLLM({"initial_email_group": [g], "initial_email": [_email()]}), TODAY, gmail=gmail,
                     store=get_store())
    assert r.initial == 2
    d = s.scalars(select(Draft).where(Draft.position_id == p1.id)).one()
    assert d.position_ids == [p1.id, p2.id] and p2.grouped_into == p1.id
    assert not s.scalars(select(Draft).where(Draft.position_id == p2.id)).all()
    assert any("2 projects" in n for n in d.notes)
    gmail.sent[d.thread_id] = "sent-group"
    sync_drafts(s, gmail, TODAY)
    s.commit()
    assert p1.email_done and p2.email_done
    assert {e.position_id for e in s.scalars(select(EmailMessage))} == {p1.id, p2.id}   # both rows find the thread


def test_stock_phrases_are_flagged():
    from ariadne.rules.text_checks import check_outgoing_text
    kinds = {i.kind for i in check_outgoing_text("I pick up new material quickly. This is exactly the kind of work I like.",
                                                 outreach=True)}
    assert "template" in kinds
