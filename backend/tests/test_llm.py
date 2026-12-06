"""Copied from phd-assistant tests/test_llm.py; adapted: per user client, key, budget and cost log."""
from datetime import datetime, timezone

import pytest
from pydantic import BaseModel
from sqlalchemy import select

from ariadne.accounts import secrets
from ariadne.accounts import settings as user_settings
from ariadne.db.models import LLMCall
from ariadne.db.tenancy import system_session, tenant_session
from ariadne.llm.client import (BudgetExceeded, LLMClient, MissingAPIKey, day_start_utc, spent_today)
from tests.fakes import fake_sdk


class Category(BaseModel):
    category: str


@pytest.fixture
def fake(make_user):
    uid = make_user()
    sdk, msgs = fake_sdk()
    return LLMClient(uid, sdk), msgs, uid


def test_routes_cheap_and_strong(fake):
    client, msgs, _ = fake
    client.complete("classify_email", "x")
    client.complete("initial_email", "x")
    assert msgs.calls[0][1]["model"] == "claude-haiku-5-5"
    assert msgs.calls[1][1]["model"] == "claude-opus-5-5"


def test_unknown_task_is_an_error(fake):
    client, _, _ = fake
    with pytest.raises(KeyError):
        client.complete("no_such_task", "x")


def test_context_is_cached_and_instructions_follow(fake):
    client, msgs, _ = fake
    client.complete("initial_email", "x", context=["SOP text", "profile"], instructions="write it")
    system = msgs.calls[0][1]["system"]
    assert system[1]["cache_control"] == {"type": "ephemeral"}   # last stable block
    assert "cache_control" not in system[2]                         # task part not cached


def test_structured_output(fake):
    client, _, _ = fake
    assert client.complete("classify_email", "x", output=Category).category == "positive"


def test_cost_is_recorded_for_the_user_only(fake, make_user):
    client, _, uid = fake
    other = make_user()
    client.complete("initial_email", "x")
    with tenant_session(uid) as s:
        rows = s.scalars(select(LLMCall)).all()
        assert len(rows) == 1 and rows[0].cost_usd > 0
    with tenant_session(other) as s:
        assert s.scalars(select(LLMCall)).all() == []
    assert spent_today(other) == 0.0


def test_budget_per_user(fake, make_user):
    client, _, uid = fake
    with tenant_session(uid) as s:
        user_settings.update(s, user_settings.SettingsPatch(daily_budget_usd=0.001))
    client.complete("initial_email", "x")          # first call is allowed, then the budget is spent
    with pytest.raises(BudgetExceeded):
        client.complete("initial_email", "x")
    other = make_user()
    sdk, _ = fake_sdk()
    LLMClient(other, sdk).complete("initial_email", "x")   # another user's budget is untouched


def test_zero_budget_means_no_limit(fake):
    client, _, uid = fake
    with tenant_session(uid) as s:
        user_settings.update(s, user_settings.SettingsPatch(daily_budget_usd=0))
    for _ in range(3):
        client.complete("initial_email", "x")


def test_day_starts_in_user_timezone():
    now = datetime(2026, 7, 1, 23, 30, tzinfo=timezone.utc)     # 00:30 on 2 July in London (BST)
    assert day_start_utc("Europe/London", now) == datetime(2026, 7, 1, 23, 0, tzinfo=timezone.utc)
    assert day_start_utc("UTC", now) == datetime(2026, 7, 1, 0, 0, tzinfo=timezone.utc)


def test_missing_key(make_user):
    uid = make_user()
    with pytest.raises(MissingAPIKey):
        LLMClient(uid)


def test_client_uses_the_users_own_key(make_user, monkeypatch):
    import anthropic
    seen = {}
    monkeypatch.setattr(anthropic, "Anthropic", lambda api_key=None, **kw: seen.setdefault("key", api_key))
    uid = make_user()
    with tenant_session(uid) as s:
        secrets.set_secret(s, "anthropic_api_key", "sk-ant-user-one-key")
    LLMClient(uid)
    assert seen["key"] == "sk-ant-user-one-key"
