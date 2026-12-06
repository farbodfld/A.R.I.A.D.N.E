# Copied from phd-assistant app/llm/client.py; adapted: per user API key, per user budget and cost log.
"""One entry point for every model call.

- picks the model from the task (router.py)
- puts the stable context (SOPs, profile, CV facts) first and caches it
- returns plain text or a validated Pydantic object
- records tokens and cost, and refuses to run past the daily budget
- ARIADNE: every client belongs to one user, uses that user's own API key, and their own daily
  budget (UserSettings.daily_budget_usd, counted from midnight in the user's timezone; 0 = no limit)
"""
from datetime import datetime, time, timezone
from typing import Any, TypeVar
from zoneinfo import ZoneInfo

from pydantic import BaseModel
from sqlalchemy import func, select

from ariadne.accounts import settings as user_settings
from ariadne.accounts.secrets import get_secret
from ariadne.core.timeutil import utcnow
from ariadne.db.models import LLMCall
from ariadne.db.tenancy import tenant_session
from ariadne.llm.pricing import cost_usd
from ariadne.llm.router import model_for

T = TypeVar("T", bound=BaseModel)


class BudgetExceeded(RuntimeError):
    pass


class MissingAPIKey(RuntimeError):
    """The user has not added their Anthropic API key yet."""


class LLMOutputError(RuntimeError):
    """The model did not return a valid structured answer, even after a retry."""


class LLMRefused(LLMOutputError):
    """The model declined this input (stop_reason=refusal). Retrying gives the same answer."""


def day_start_utc(tz: str, now: datetime | None = None) -> datetime:
    """Midnight today in the user's timezone, as an aware UTC datetime."""
    zone = ZoneInfo(tz)
    local = (now or utcnow()).astimezone(zone)
    return datetime.combine(local.date(), time.min, tzinfo=zone).astimezone(timezone.utc)


def spent_today(user_id: int, now: datetime | None = None) -> float:
    with tenant_session(user_id) as s:
        start = day_start_utc(user_settings.get(s).timezone, now)
        return float(s.scalar(select(func.coalesce(func.sum(LLMCall.cost_usd), 0.0))
                              .where(LLMCall.created_at >= start)) or 0.0)


def budget_for(user_id: int) -> float:
    with tenant_session(user_id) as s:
        return float(user_settings.get(s).daily_budget_usd or 0.0)


class LLMClient:
    def __init__(self, user_id: int, sdk_client: Any | None = None, run_id: int | None = None):
        self.user_id = user_id
        if sdk_client is None:
            import anthropic
            with tenant_session(user_id) as s:
                key = get_secret(s, "anthropic_api_key")
            if not key:
                raise MissingAPIKey("Add your Anthropic API key in Settings first.")
            sdk_client = anthropic.Anthropic(api_key=key)
        self._sdk = sdk_client
        self.run_id = run_id

    def _system(self, context: list[str], instructions: str | None) -> list[dict]:
        """Stable context first (cached), task-specific instructions after it."""
        blocks = [{"type": "text", "text": c} for c in context if c]
        if blocks:
            blocks[-1]["cache_control"] = {"type": "ephemeral"}
        if instructions:
            blocks.append({"type": "text", "text": instructions})
        return blocks

    def _guard(self):
        limit = budget_for(self.user_id)
        if limit and spent_today(self.user_id) >= limit:
            raise BudgetExceeded(f"daily model budget of ${limit:.2f} reached")

    def _record(self, task: str, model: str, usage) -> float:
        inp = getattr(usage, "input_tokens", 0) or 0
        out = getattr(usage, "output_tokens", 0) or 0
        cr = getattr(usage, "cache_read_input_tokens", 0) or 0
        cw = getattr(usage, "cache_creation_input_tokens", 0) or 0
        cost = cost_usd(model, inp, out, cr, cw)
        with tenant_session(self.user_id) as s:
            s.add(LLMCall(run_id=self.run_id, task=task, model=model, input_tokens=inp,
                          output_tokens=out, cache_read_tokens=cr, cache_write_tokens=cw, cost_usd=cost,
                          created_at=utcnow()))
        return cost

    def converse(self, task: str, messages: list[dict], *, system: list[dict] | str, tools: list[dict]):
        """One turn of a tool-using conversation (the chat assistant). -> the raw response."""
        self._guard()
        model, max_tokens = model_for(task)
        resp = self._sdk.messages.create(model=model, max_tokens=max_tokens, system=system, tools=tools,
                                         messages=messages)
        self._record(task, model, resp.usage)
        return resp

    def complete(self, task: str, prompt: str | list[dict], *, context: list[str] = (),
                 instructions: str | None = None, output: type[T] | None = None) -> str | T:
        self._guard()
        model, max_tokens = model_for(task)
        messages = [{"role": "user", "content": prompt}] if isinstance(prompt, str) else prompt
        kwargs = dict(model=model, max_tokens=max_tokens, messages=messages,
                      system=self._system(list(context), instructions))
        if output is not None:
            from pydantic import ValidationError
            problem = "?"
            for attempt in range(3):
                try:
                    resp = self._sdk.messages.parse(output_format=output, **kwargs)
                except ValidationError as err:
                    # the SDK validates the JSON itself: a cut-off or malformed answer lands here
                    problem = "invalid output: " + "; ".join(
                        f"{'.'.join(map(str, e.get('loc', ()))) or 'answer'}: {e.get('msg', e.get('type', '?'))}"
                        for e in err.errors()[:3])
                else:
                    self._record(task, model, resp.usage)
                    if resp.parsed_output is not None:
                        return resp.parsed_output
                    if getattr(resp, "stop_reason", None) == "refusal":
                        raise LLMRefused(f"{task}: the model declined to answer (stop_reason=refusal)")
                    problem = f"stop_reason={getattr(resp, 'stop_reason', '?')}"
                # try again with more room to finish
                kwargs["max_tokens"] = kwargs["max_tokens"] * 2
            raise LLMOutputError(f"{task}: no valid {output.__name__} after 3 attempts ({problem})")
        resp = self._sdk.messages.create(**kwargs)
        self._record(task, model, resp.usage)
        return "".join(b.text for b in resp.content if getattr(b, "type", "") == "text")
