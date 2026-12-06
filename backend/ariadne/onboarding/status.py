"""Where the user stands in onboarding. Computed from their data, never stored twice."""
from sqlalchemy import select
from sqlalchemy.orm import Session

from ariadne.accounts import secrets
from ariadne.accounts import settings as user_settings
from ariadne.core.timeutil import utcnow
from ariadne.db.models import SearchLink
from ariadne.onboarding import documents, profile, search

STEPS = [
    ("api_key", "Anthropic API key"),
    ("documents", "Your documents"),
    ("profile", "Your profile"),
    ("interests", "Research interests"),
    ("search_links", "Search links"),
    ("gmail", "Connect Gmail"),
    ("preferences", "How ARIADNE works for you"),
]


def steps(s: Session) -> dict:
    prefs = search.get_preferences(s)
    st = user_settings.get(s)
    done = {
        "api_key": secrets.has_secret(s, "anthropic_api_key"),
        "documents": documents.current_cv(s) is not None,
        "profile": profile.get(s).status == "confirmed",
        "interests": bool(prefs.research_interests.strip() or prefs.keywords),
        "search_links": s.scalar(select(SearchLink.id).where(SearchLink.active.is_(True))) is not None,
        "gmail": secrets.has_secret(s, "gmail_token"),
        "preferences": st.onboarded_at is not None,
    }
    items = [{"key": k, "title": t, "done": done[k]} for k, t in STEPS]
    ready = all(done[k] for k, _ in STEPS if k != "preferences")
    nxt = next((i["key"] for i in items if not i["done"]), None)
    return {"steps": items, "ready_to_finish": ready, "complete": st.onboarded_at is not None, "next": nxt}


class NotReady(ValueError):
    pass


def finish(s: Session) -> dict:
    cur = steps(s)
    if not cur["ready_to_finish"]:
        todo = [i["title"] for i in cur["steps"] if not i["done"] and i["key"] != "preferences"]
        raise NotReady("Finish these steps first: " + ", ".join(todo) + ".")
    st = user_settings.get(s)
    if st.onboarded_at is None:
        st.onboarded_at = utcnow()
    s.flush()
    return steps(s)
