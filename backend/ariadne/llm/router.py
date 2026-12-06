# Copied from phd-assistant app/llm/router.py; adapted: user neutral comments, extract_profile task, models from settings.
"""Which model does which job.

Rule of thumb: code first, the cheap model for judging and sorting, the strong model for anything
a professor or admissions officer will read, and for decisions that matter.
Change a task's tier here; nothing else in the code needs to change.
"""
from dataclasses import dataclass

from ariadne.core.config import get_settings


@dataclass(frozen=True)
class Route:
    tier: str          # "cheap" | "strong"
    max_tokens: int


ROUTES: dict[str, Route] = {
    # cheap: classification, extraction, scoring, summaries
    "classify_email": Route("cheap", 600),
    "email_relevance": Route("cheap", 500),        # is an unknown academic email about the user's PhD search?
    "screen_listing": Route("cheap", 600),        # first-pass funding / topic filter
    "score_position": Route("cheap", 1500),
    "extract_requirements": Route("cheap", 800),
    "daily_report": Route("cheap", 1200),
    "chat_simple": Route("cheap", 800),           # "what are this week's deadlines?"

    # strong: anything sent to a person, and judgement calls
    "reply_to_supervisor": Route("strong", 1500),
    "analyse_email": Route("strong", 3000),        # every supervisor/admissions email: category, insights, actions, reply
    "extract_insights": Route("strong", 1200),
    "initial_email": Route("strong", 1200),
    "initial_email_group": Route("strong", 2500),  # one first email about several projects of one supervisor
    "reminder_email": Route("strong", 500),
    "edit_email": Route("strong", 1500),          # the user's edit instruction (web or Telegram)
    "personal_statement": Route("strong", 4000),
    "research_proposal": Route("strong", 6000),
    "edit_document": Route("strong", 6000),       # a statement or proposal revised after the user's instruction
    "risk_check": Route("strong", 1200),
    "portal_step": Route("strong", 2000),
    "chat": Route("strong", 2000),               # the user's conversation with the assistant

    # onboarding
    "extract_profile": Route("strong", 8000),     # CV -> draft profile the user confirms
}


def model_for(task: str) -> tuple[str, int]:
    route = ROUTES.get(task)
    if route is None:
        raise KeyError(f"unknown LLM task '{task}': add it to app/llm/router.py ROUTES")
    s = get_settings()
    model = s.model_strong if route.tier == "strong" else s.model_cheap
    return model, route.max_tokens
