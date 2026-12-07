"""The assistant (copied from phd-assistant's chat agent; adapted per user): tool use, answers from the user's own
data only, edits through the shared approval rules, never sends, and history per user."""
from datetime import date, timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from ariadne.approvals.service import EditedEmail
from ariadne.chat.agent import TOOLS, Agent, reset
from ariadne.db.models import ChatHistory, Draft, Position, Run
from ariadne.db.tenancy import tenant_session
from ariadne.onboarding import profile as profile_svc
from tests.fakes import FakeLLM

TODAY = date(2026, 11, 18)


class ChatLLM(FakeLLM):
    """Scripted assistant turns: each item is the list of content blocks the model returns."""

    def __init__(self, turns, outputs=None):
        super().__init__(outputs or {})
        self.turns, self.seen = list(turns), []

    def converse(self, task, messages, *, system, tools):
        self.seen.append((task, [m for m in messages], system, tools))
        return SimpleNamespace(content=self.turns.pop(0))


def tool(name, **args):
    return {"type": "tool_use", "id": f"t-{name}", "name": name, "input": args}


def text(t):
    return {"type": "text", "text": t}


@pytest.fixture
def s(make_user):
    uid = make_user()
    with tenant_session(uid) as s:
        profile_svc.save(s, profile_svc.ProfileData(full_name="Ada Lovelace", fee_status="international",
                         education=[profile_svc.Education(degree="MSc", institution="U")]))
        profile_svc.confirm(s)
        s.add_all([Position(source="findaphd", title="Learning robots", university="Leeds", score=80,
                            apply_method="Email", deadline_date=TODAY + timedelta(days=5)),
                   Position(source="jobsac", title="Kelp forests", university="Bangor", score=60, apply_method="Portal")])
        s.commit()
        yield s


def test_answers_with_tools_and_keeps_history(s):
    llm = ChatLLM([[tool("search_positions", query="robots")], [text("#1 Learning robots at Leeds, deadline in 5 days.")]])
    agent = Agent(llm, TODAY)
    answer = agent.ask(s, "Which robot positions do I have?")
    assert answer.startswith("#") and "Learning robots" in answer
    task, messages, system, tools = llm.seen[1]
    assert task == "chat" and tools == TOOLS
    result = messages[-1]["content"][0]
    assert result["type"] == "tool_result" and "Learning robots" in result["content"] and "Kelp" not in result["content"]
    assert "Ada Lovelace's PhD search assistant" in system[-1]["text"] and "Farbod" not in system[-1]["text"]
    turns = s.scalar(select(ChatHistory)).turns
    assert [t["role"] for t in turns] == ["user", "assistant"]
    llm2 = ChatLLM([[text("Yes.")]])
    Agent(llm2, TODAY).ask(s, "And?")
    assert llm2.seen[0][1][0]["content"] == "Which robot positions do I have?"     # history carried over
    reset(s)
    assert s.scalar(select(ChatHistory)).turns == []


def test_pipeline_overview_counts_the_whole_table(s):
    llm = ChatLLM([[tool("pipeline_overview")], [text("2 open.")]])
    Agent(llm, TODAY).ask(s, "How many are open?")
    assert '"open": 2' in llm.seen[1][1][-1]["content"][0]["content"]


def test_edit_draft_uses_the_approval_rules_and_shows_it_never_sends(s):
    p = s.scalars(select(Position)).first()
    d = Draft(position_id=p.id, kind="initial", to="j@leeds.ac.uk", subject="PhD", body="Dear Dr J,\n\nLong.",
              attachments=[], notes=[], issues=[])
    s.add(d)
    s.commit()
    llm = ChatLLM([[tool("edit_draft", draft_id=d.id, instruction="shorter")], [text("Here is the shorter version.")]],
                  {"edit_email": [EditedEmail(subject="PhD", body="Dear Dr J,\n\nShort.")]})
    agent = Agent(llm, TODAY)
    agent.ask(s, "make draft shorter")
    assert "Short." in d.body and d.status == "pending" and agent.shown == [d.id]


def test_first_email_and_document_are_queued_for_the_worker(s):
    p = s.scalars(select(Position)).first()
    llm = ChatLLM([[tool("draft_first_email", position_id=p.id), tool("write_document", position_id=p.id, kind="statement")],
                   [text("Queued both.")]])
    Agent(llm, TODAY).ask(s, "email the supervisor and write a statement")
    assert sorted((r.kind, r.params["position_id"]) for r in s.scalars(select(Run))) == [
        ("document", p.id), ("first_email", p.id)]


def test_tool_errors_do_not_break_the_answer_and_other_users_rows_are_invisible(s, make_user):
    other = make_user()
    with tenant_session(other) as o:
        o.add(Position(source="jobsac", title="Secret project", university="Elsewhere", score=90))
        o.commit()
        oid = o.scalars(select(Position)).one().id
    llm = ChatLLM([[tool("get_position", position_id=oid), tool("nope")], [text("I could not find it.")]])
    assert Agent(llm, TODAY).ask(s, f"what about #{oid}?") == "I could not find it."
    results = llm.seen[1][1][-1]["content"]
    assert "no such position" in results[0]["content"] and "unknown tool" in results[1]["content"]


def test_telegram_free_text_goes_to_the_assistant_and_resume_command(make_user):
    from tests.test_telegram import FakeAPI, _msg, make_account
    from ariadne.telegram.bot import Bot
    uid = make_account(make_user)
    with tenant_session(uid) as s2:
        p = Position(source="findaphd", title="Robots", university="Leeds", score=80, apply_method="Portal",
                     deadline_date=TODAY + timedelta(days=5))
        s2.add(p)
        s2.commit()
        pid = p.id
    llm = ChatLLM([[tool("prepare_portal_pack", position_id=pid)], [text(f"Pack #{pid} is ready.")]])
    api = FakeAPI()
    bot = Bot(api, gmail_factory=lambda u: None, llm_factory=lambda u: llm, sleep=lambda *_: None)
    bot.handle(_msg("prepare the portal for robots please"))
    texts = [t for _, t, _ in api.sent]
    assert any(f"Pack #{pid} is ready." in t for t in texts) and any(f"Portal #{pid}" in t for t in texts)
    bot.handle(_msg("/resume"))
    assert "Nothing is paused today." in api.sent[-1][1]
    bot.handle(_msg("/newchat"))
    assert "new conversation" in api.sent[-1][1]
