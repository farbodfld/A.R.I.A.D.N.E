"""Copied from phd-assistant tests/test_telegram.py; adapted: many users (chats linked with a code), English,
approvals through the shared service, Away mode. Nothing reaches a professor without Approve."""
from datetime import date

import pytest
from sqlalchemy import select

from ariadne.accounts import settings as st
from ariadne.core.storage import get_store
from ariadne.db.models import Draft, Notification, Position, TelegramLink
from ariadne.db.tenancy import system_session, tenant_session
from ariadne.onboarding import documents as docs
from ariadne.onboarding import profile as profile_svc
from ariadne.outreach.gmail_sync import push_drafts
from ariadne.outreach.initial import draft_initial
from ariadne.telegram import linking
from ariadne.telegram.api import chunks
from ariadne.telegram.bot import Bot
from ariadne.approvals.service import EditedEmail
from tests.fakes import FakeLLM
from tests.test_outreach import FakeGmail, TODAY, _email, _pos

CHAT, OTHER_CHAT, STRANGER = 777, 888, 999


class FakeAPI:
    def __init__(self):
        self.sent, self.closed, self.answered, self.updates = [], [], [], []

    def send(self, chat_id, text, rows=None):
        import html
        self.sent.append((chat_id, html.unescape(text), rows))
        return len(self.sent)

    def edit_buttons(self, chat_id, message_id, rows=None):
        self.closed.append(message_id)

    def answer(self, callback_id, text=""):
        self.answered.append(callback_id)

    def typing(self, chat_id):
        pass

    def get_updates(self, offset, timeout=30):
        out, self.updates = self.updates, []
        return out


class SendingGmail(FakeGmail):
    def send_draft(self, draft_id):
        return "via-draft"


def _cb(data, chat=CHAT):
    return {"callback_query": {"id": "c1", "from": {"id": chat}, "data": data, "message": {"chat": {"id": chat}}}}


def _msg(text, chat=CHAT, reply_to=None):
    m = {"text": text, "from": {"id": chat}, "chat": {"id": chat}}
    if reply_to:
        m["reply_to_message"] = {"message_id": reply_to}
    return {"message": m}


def make_account(make_user, chat=CHAT, name="Ada Lovelace"):
    uid = make_user()
    with tenant_session(uid) as s:
        profile_svc.save(s, profile_svc.ProfileData(full_name=name, fee_status="international",
                         education=[profile_svc.Education(degree="MSc", institution="U")]))
        profile_svc.confirm(s)
        docs.add(s, get_store(), kind="cv", filename="CV.pdf", data=b"%PDF-1.4 cv")
        st.update(s, st.SettingsPatch(mode="telegram"))
        code = linking.new_code(s)
    if chat is not None:
        with system_session() as s:
            linking.link_chat(s, code, chat)
    return uid


def make_draft(uid, **kw):
    with tenant_session(uid) as s:
        p = _pos(s, **kw)
        d = draft_initial(s, p, FakeLLM({"initial_email": [_email()]}), TODAY)
        return d.id


def draft(uid, did) -> Draft:
    with tenant_session(uid) as s:
        d = s.get(Draft, did)
        s.expunge(d)
        return d


@pytest.fixture
def bot():
    gmail = SendingGmail()
    holder = {"llm": None}
    b = Bot(FakeAPI(), gmail_factory=lambda uid: gmail, llm_factory=lambda uid: holder["llm"],
            store_factory=get_store, sleep=lambda *_: None)
    b.gmail_fake, b.holder = gmail, holder
    return b


@pytest.fixture(autouse=True)
def _today(monkeypatch):
    monkeypatch.setattr(Bot, "today", lambda self, s: TODAY)


def test_link_with_code_then_strangers_and_other_users_get_nothing(make_user, bot):
    uid = make_account(make_user, chat=None)
    did = make_draft(uid)
    bot.handle(_msg("/drafts", chat=STRANGER))
    assert "link it to your ARIADNE account" in bot.api.sent[-1][1]
    bot.handle(_cb(f"a:{did}", chat=STRANGER))
    assert draft(uid, did).status == "pending"
    bot.handle(_msg("/start WRONGCODE", chat=CHAT))
    assert "not valid" in bot.api.sent[-1][1]
    with tenant_session(uid) as s:
        code = linking.new_code(s)
    bot.handle(_msg(f"/start {code}", chat=CHAT))
    assert "now linked" in bot.api.sent[-1][1]
    bot.handle(_msg(f"/start {code}", chat=OTHER_CHAT))          # a code works once
    assert "not valid" in bot.api.sent[-1][1]
    # another account, its own chat: cannot see or act on the first user's draft
    other = make_account(make_user, chat=OTHER_CHAT, name="Bo")
    bot.handle(_msg(f"#{did}", chat=OTHER_CHAT))
    assert "not found" in bot.api.sent[-1][1]
    bot.handle(_cb(f"a:{did}", chat=OTHER_CHAT))
    assert draft(uid, did).status == "pending" and other


def test_a_chat_linked_to_one_account_cannot_be_taken_by_another(make_user, bot):
    make_account(make_user, chat=CHAT)
    uid2 = make_account(make_user, chat=None, name="Bo")
    with tenant_session(uid2) as s:
        code = linking.new_code(s)
    bot.handle(_msg(f"/start {code}", chat=CHAT))
    assert "already linked to another" in bot.api.sent[-1][1]


def test_hash_number_shows_that_draft(make_user, bot):
    uid = make_account(make_user)
    did = make_draft(uid)
    bot.handle(_msg(f"#{did}"))
    chat, text, rows = bot.api.sent[-1]
    assert chat == CHAT and "Dear Dr Smith" in text and "Attached: CV.pdf" in text
    assert rows == [[("✅ Approve", f"a:{did}"), ("✏️ Edit", f"e:{did}"), ("❌ Deny", f"d:{did}")]]


def test_stages_overview_numbered_and_checked_before_moving_on(make_user, bot):
    uid = make_account(make_user)
    d1 = make_draft(uid, title="one")
    bot.handle(_msg("/drafts"))
    text, rows = bot.api.sent[-1][1], bot.api.sent[-1][2]
    assert "1. Replies to supervisors: 0" in text and "2. New first emails: 1" in text and "3. Reminders: 0" in text
    assert rows[0][0] == ("▶️ Start", "stage:initial")
    bot.handle(_cb("stage:initial"))
    assert "1 of 1" in bot.api.sent[-2][1] and "Score: 80" in bot.api.sent[-2][1]
    assert bot.api.sent[-1][2] == [[("✅ Done with this category", "done:initial")]]
    bot.handle(_cb("done:initial"))                       # not finished yet
    assert "1 left" in bot.api.sent[-1][1] and f"#{d1}" in bot.api.sent[-1][1]
    bot.handle(_cb(f"a:{d1}"))
    assert "sent to j.smith@leeds.ac.uk" in bot.api.sent[-1][1]
    bot.handle(_cb("done:initial"))
    assert "All emails are reviewed" in bot.api.sent[-1][1]


def test_approve_sends_the_gmail_draft_and_records_it(make_user, bot):
    uid = make_account(make_user)
    did = make_draft(uid)
    with tenant_session(uid) as s:
        push_drafts(s, bot.gmail_fake, get_store())
    bot.handle(_msg(f"#{did}"))                               # shown with buttons
    bot.handle(_cb(f"a:{did}"))
    d = draft(uid, did)
    assert d.status == "sent" and d.sent_gmail_id == "via-draft" and d.decided_via == "telegram"
    with tenant_session(uid) as s:
        assert s.scalars(select(Position)).one().email_done
    assert bot.api.closed                                     # the buttons are closed


def test_approve_without_gmail_draft_sends_directly_with_cv(make_user, bot):
    uid = make_account(make_user)
    did = make_draft(uid)
    bot.handle(_cb(f"a:{did}"))
    assert bot.gmail_fake.outbox[0]["attachments"] == ["CV.pdf"] and draft(uid, did).status == "sent"


def test_approve_refuses_a_draft_with_a_missing_attachment(make_user, bot):
    uid = make_account(make_user)
    did = make_draft(uid)
    with tenant_session(uid) as s:
        s.get(Draft, did).issues = ["missing transcripts: the advert asks for them"]
    bot.handle(_cb(f"a:{did}"))
    assert draft(uid, did).status == "pending" and bot.gmail_fake.outbox == [] and "not sent" in bot.api.sent[-1][1]


def test_approve_refuses_when_an_attached_document_was_deleted(make_user, bot):
    uid = make_account(make_user)
    did = make_draft(uid)
    with tenant_session(uid) as s:
        for d in docs.listing(s):
            docs.remove(s, get_store(), d.id)
    bot.handle(_cb(f"a:{did}"))
    assert draft(uid, did).status == "pending" and "no longer exists" in bot.api.sent[-1][1]


def test_deny_is_final_and_deletes_the_gmail_draft(make_user, bot):
    uid = make_account(make_user)
    did = make_draft(uid)
    with tenant_session(uid) as s:
        push_drafts(s, bot.gmail_fake, get_store())
    bot.handle(_cb(f"d:{did}"))
    assert draft(uid, did).status == "denied" and "d1" in bot.gmail_fake.deleted
    with tenant_session(uid) as s:
        assert s.scalars(select(Position)).one().outreach_note == "denied by you"


def test_edit_with_full_text(make_user, bot):
    uid = make_account(make_user)
    did = make_draft(uid)
    with tenant_session(uid) as s:
        push_drafts(s, bot.gmail_fake, get_store())
    bot.handle(_cb(f"e:{did}"))
    with tenant_session(uid) as s:
        assert s.scalar(select(TelegramLink.editing_draft_id)) == did
    bot.handle(_msg("Dear Dr Smith,\n\nShorter text - with a dash.\n\nBest regards,\nAda Lovelace"))
    d = draft(uid, did)
    assert d.version == 2 and " - " not in d.body and "Shorter text" in d.body
    assert "d1" in bot.gmail_fake.deleted and d.gmail_draft_id == "d2"
    with tenant_session(uid) as s:
        assert s.scalar(select(TelegramLink.editing_draft_id)) is None
    assert "Edited version" in bot.api.sent[-1][1]


def test_edit_by_instruction_uses_the_model_and_reply_to_a_draft_message(make_user, bot):
    uid = make_account(make_user)
    did = make_draft(uid)
    bot.holder["llm"] = FakeLLM({"edit_email": [EditedEmail(subject="New subject",
                                                             body="Dear Dr Smith,\n\nShort.\n\nBest regards,\nAda Lovelace")]})
    bot.handle(_msg(f"#{did}"))
    shown = len(bot.api.sent)                                 # message id of the draft shown
    bot.handle(_msg("make it shorter", reply_to=shown))
    assert "make it shorter" in bot.holder["llm"].calls[0][1]
    d = draft(uid, did)
    assert d.subject == "New subject" and d.body.endswith("Ada Lovelace")


def test_approve_all_asks_first(make_user, bot):
    uid = make_account(make_user)
    d1, d2 = make_draft(uid, title="one"), make_draft(uid, title="two",
                                                     supervisor_contact="Dr Bob Green (b.green@leeds.ac.uk)")
    bot.handle(_cb("all:initial"))
    assert draft(uid, d1).status == draft(uid, d2).status == "pending" and "cannot be undone" in bot.api.sent[-1][1]
    bot.handle(_cb("allyes:initial"))
    assert draft(uid, d1).status == draft(uid, d2).status == "sent"
    assert any(t.count("sent to") == 2 for _, t, _ in bot.api.sent)


def test_flush_only_when_telegram_is_active_and_review_is_offered(make_user, bot):
    uid = make_account(make_user)
    make_draft(uid)                                           # its own notification is shown in the review
    with tenant_session(uid) as s:
        s.add(Notification(kind="report", text="FindAPhD search\n\n1 new"))
        s.add(Notification(kind="review", text="review"))
    assert bot.flush() == 2
    texts = [t for _, t, _ in bot.api.sent]
    assert "FindAPhD search" in texts[-2] and "Emails are ready" in texts[-1]
    assert bot.flush() == 0
    with tenant_session(uid) as s:                            # web mode: nothing goes to Telegram
        st.update(s, st.SettingsPatch(mode="web"))
        s.add(Notification(kind="report", text="later report"))
    n = len(bot.api.sent)
    assert bot.flush() == 0 and len(bot.api.sent) == n


def test_away_and_back_in_hybrid_mode(make_user, bot):
    uid = make_account(make_user)
    bot.handle(_msg("/away"))
    assert "only applies" in bot.api.sent[-1][1]              # telegram mode, not hybrid
    with tenant_session(uid) as s:
        st.update(s, st.SettingsPatch(mode="hybrid"))
        s.add(Notification(kind="report", text="while at the computer"))
    assert bot.flush() == 0
    bot.handle(_msg("/away"))
    with tenant_session(uid) as s:
        assert st.get(s).away is True
    with tenant_session(uid) as s:
        s.add(Notification(kind="report", text="while away"))
    bot.flush()
    assert "while away" in bot.api.sent[-1][1] and not any("while at the computer" in t for _, t, _ in bot.api.sent)
    bot.handle(_msg("/back"))
    with tenant_session(uid) as s:
        assert st.get(s).away is False


def test_turning_away_on_in_the_web_app_offers_the_review_once(make_user, bot):
    uid = make_account(make_user)
    with tenant_session(uid) as s:
        st.update(s, st.SettingsPatch(mode="web"))
        s.add(Notification(kind="report", text="old report"))
    make_draft(uid)
    with tenant_session(uid) as s:
        st.update(s, st.SettingsPatch(mode="hybrid", away=True))
    bot.flush()
    texts = [t for _, t, _ in bot.api.sent]
    assert any("Emails are ready" in t for t in texts) and not any("old report" in t for t in texts)


def test_unlink(make_user, bot):
    uid = make_account(make_user)
    bot.handle(_msg("/unlink"))
    with tenant_session(uid) as s:
        assert linking.get(s).chat_id is None
    bot.handle(_msg("/drafts"))
    assert "link it to your ARIADNE account" in bot.api.sent[-1][1]


def test_status_counts_and_cost(make_user, bot):
    uid = make_account(make_user)
    make_draft(uid)
    bot.handle(_msg("/status"))
    text = bot.api.sent[-1][1]
    assert "Open positions: 1" in text and "New first emails: 1" in text and "Model cost today: $0.00" in text


def test_long_messages_are_split():
    parts = chunks("line\n" * 2000)
    assert len(parts) == 3 and all(len(p) <= 4000 for p in parts)


def test_menu_lists_every_command():
    from ariadne.telegram.bot import COMMANDS

    class MenuAPI(FakeAPI):
        def set_commands(self, commands):
            self.commands = commands

    api = MenuAPI()
    Bot(api).setup_menu()
    assert [c for c, _ in api.commands] == ["drafts", "status", "tasks", "show", "away", "back", "backfill", "portals", "done", "skip",
                                               "resume", "newchat", "cancel", "unlink", "help"]
    assert all(d for _, d in COMMANDS)


def test_poll_saves_the_offset_before_handling(make_user, bot):
    from ariadne.db.models import AppMeta
    bot.api.updates = [{"update_id": 41, "message": {"text": "/help", "chat": {"id": STRANGER}}}]
    bot.poll_once(timeout=0)
    with system_session() as s:
        assert s.get(AppMeta, "tg:offset").value == 42


def test_backfill_command_queues_an_import(make_user, bot):
    from ariadne.accounts import secrets
    from ariadne.db.models import Run
    uid = make_account(make_user)
    bot.handle(_msg("/backfill yesterday"))
    assert "For example: /backfill" in bot.api.sent[-1][1]
    bot.handle(_msg("/backfill 2026-09-01"))
    assert "Connect Gmail" in bot.api.sent[-1][1]
    with tenant_session(uid) as s:
        secrets.set_secret(s, "gmail_token", "{}")
    bot.handle(_msg("/backfill 2026-09-01"))
    assert "Importing PhD email since 2026-09-01" in bot.api.sent[-1][1]
    with tenant_session(uid) as s:
        r = s.scalars(select(Run)).one()
        assert r.kind == "backfill" and r.params == {"since": "2026-09-01"}


def test_written_statement_is_sent_as_a_file_and_a_reply_to_it_revises_it(make_user, bot):
    """Copied from phd-assistant test_instruction_about_attached_statement_makes_a_new_version."""
    from ariadne.outreach import documents as wd
    from ariadne.outreach.files import ref
    files = []
    bot.api.send_file = lambda chat, name, data, caption="": files.append((name, data[:5])) or 900 + len(files)
    uid = make_account(make_user)
    doc1 = wd.DocText(title="Personal statement", sections=[wd.Section(heading="", paragraphs=["First."])])
    doc2 = wd.DocText(title="Personal statement", sections=[wd.Section(heading="", paragraphs=["Shorter."])])
    bot.holder["llm"] = FakeLLM({"personal_statement": [doc1], "edit_document": [doc2]})
    with tenant_session(uid) as s:
        p = _pos(s)
        w = wd.write_document(s, get_store(), p, "statement", bot.holder["llm"], "advert")
        d = Draft(position_id=p.id, kind="reply", to="j.smith@leeds.ac.uk", subject="Re: x",
                  body="Dear Dr Smith,\n\nMy statement is attached.\n\nBest regards,\nAda Lovelace",
                  attachments=[ref(w.pdf)], notes=[], issues=[])
        s.add(d)
        s.commit()
        did = d.id
    bot.handle(_msg(f"#{did}"))
    assert files == [("Ada_Lovelace_Personal_Statement_v1.pdf", b"%PDF-")]
    bot.handle(_msg("make the statement shorter", reply_to=901))
    d = draft(uid, did)
    assert d.attachments[0]["name"] == "Ada_Lovelace_Personal_Statement_v2.pdf" and "Dear Dr Smith" in d.body
    assert files[-1][0] == "Ada_Lovelace_Personal_Statement_v2.pdf"


def test_portals_card_pack_done_skip(make_user, bot):
    """Copied from phd-assistant test_bot_portal_card_files_done_skip; adapted: English, files sent from memory."""
    from datetime import timedelta
    from ariadne.portal.pack import SUBMITTED_DIR, position_dir
    from ariadne.portal.queue import packed, state
    sent_files = []
    bot.api.send_file = lambda chat, name, data, caption="": sent_files.append(name) or 99
    bot.holder["llm"] = None
    uid = make_account(make_user)
    with tenant_session(uid) as s:
        p = _pos(s, apply_method="Portal", deadline_date=TODAY + timedelta(days=15))
        q = _pos(s, title="second", apply_method="Portal", deadline_date=TODAY + timedelta(days=16))
        s.commit()
        pid, qid = p.id, q.id
    bot.handle(_msg("/portals"))
    assert f"#{pid}" in bot.api.sent[-1][1] and bot.api.sent[-1][2][0][0] == (f"📦 #{pid}", f"pp:{pid}")
    bot.handle(_cb(f"pp:{pid}"))                                     # the pack is built, no model
    assert "Pack ready" in bot.api.sent[-1][1] and "Fill with ARIADNE" in bot.api.sent[-1][1]
    assert bot.api.sent[-1][2][0] == [("📎 Pack", f"pf:{pid}"), ("⏭ Not applying", f"px:{pid}")]
    bot.handle(_cb(f"pf:{pid}"))
    assert sent_files == [f"{pid}_Portal_Pack.md", f"{pid}_portal_pack.json"]
    bot.handle(_msg(f"/done {pid} ABC123"))
    assert "submitted (reference ABC123)" in bot.api.sent[-1][1]
    sub = position_dir(uid, pid) / SUBMITTED_DIR
    sub.mkdir(parents=True)
    (sub / "Proposal.pdf").write_bytes(b"%PDF-1.4 x")
    bot.handle(_msg(f"/done {pid}"))                                 # again later: only the new files
    assert "already recorded" in bot.api.sent[-1][1] and "Proposal.pdf" in bot.api.sent[-1][1]
    bot.handle(_msg(f"/skip {qid}"))
    with tenant_session(uid) as s:
        assert state(s, qid).status == "skipped" and packed(s, TODAY) == [] and state(s, pid).reference == "ABC123"
    bot.handle(_msg("/done"))
    assert "/done 301" in bot.api.sent[-1][1]
