"""The cost report: what the model calls cost, today and over the last 30 days, by day and by task (computed in
code from the user's own call log)."""
from collections import defaultdict
from datetime import timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from ariadne.accounts import settings as user_settings
from ariadne.core.timeutil import utcnow
from ariadne.db.models import LLMCall


def report(s: Session, days: int = 30, now=None) -> dict:
    st = user_settings.get(s)
    zone = ZoneInfo(st.timezone)
    now = now or utcnow()
    today = now.astimezone(zone).date()
    since = now - timedelta(days=days + 1)
    by_day, by_task, calls = defaultdict(float), defaultdict(float), 0
    for c in s.scalars(select(LLMCall).where(LLMCall.created_at >= since)):
        at = c.created_at if c.created_at.tzinfo else c.created_at.replace(tzinfo=ZoneInfo("UTC"))
        d = at.astimezone(zone).date()
        if (today - d).days >= days:
            continue
        by_day[d.isoformat()] += c.cost_usd or 0.0
        by_task[c.task] += c.cost_usd or 0.0
        calls += 1
    return {"today_usd": round(by_day.get(today.isoformat(), 0.0), 4), "daily_budget_usd": st.daily_budget_usd,
            "last_days": days, "total_usd": round(sum(by_day.values()), 4), "calls": calls,
            "by_day": [{"date": (today - timedelta(days=i)).isoformat(),
                        "usd": round(by_day.get((today - timedelta(days=i)).isoformat(), 0.0), 4)}
                       for i in range(days - 1, -1, -1)],
            "by_task": [{"task": k, "usd": round(v, 4)} for k, v in sorted(by_task.items(), key=lambda x: -x[1])]}
