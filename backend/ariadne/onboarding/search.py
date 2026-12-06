"""Research interests, exclusions and the user's search links."""
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ariadne.db.models import SearchLink, SearchPreferences
from ariadne.db.tenancy import TenancyError, current_tenant
from ariadne.discovery.sources import LinkError, check_link

MAX_LINKS = 10


def _words(v: list[str]) -> list[str]:
    out, seen = [], set()
    for x in v:
        x = " ".join(x.split())[:80]
        if x and x.lower() not in seen:
            seen.add(x.lower())
            out.append(x)
    return out


class PreferencesIO(BaseModel):
    model_config = {"from_attributes": True}
    research_interests: str = Field(default="", max_length=4000)
    keywords: list[str] = Field(default_factory=list, max_length=40)
    exclude_topics: list[str] = Field(default_factory=list, max_length=40)
    exclude_cities: list[str] = Field(default_factory=list, max_length=40)
    exclude_self_funded: bool = True
    exclude_home_fees_only: bool = False
    start_wanted: str = Field(default="", max_length=40)

    @field_validator("keywords", "exclude_topics", "exclude_cities")
    @classmethod
    def _clean(cls, v):
        return _words(v)


def _tenant(s: Session):
    if current_tenant(s) is None:
        raise TenancyError("search settings are handled in a tenant session")


def get_preferences(s: Session) -> SearchPreferences:
    _tenant(s)
    row = s.scalar(select(SearchPreferences))
    if row is None:
        row = SearchPreferences(keywords=[], exclude_topics=[], exclude_cities=[])
        s.add(row)
        s.flush()
    return row


def save_preferences(s: Session, data: PreferencesIO) -> SearchPreferences:
    row = get_preferences(s)
    for k, v in data.model_dump().items():
        setattr(row, k, v)
    s.flush()
    return row


def add_link(s: Session, url: str, label: str = "") -> tuple[SearchLink, list[str]]:
    _tenant(s)
    chk = check_link(url)
    if s.scalar(select(func.count()).select_from(SearchLink)) >= MAX_LINKS:
        raise LinkError(f"You can keep up to {MAX_LINKS} search links. Remove one first.")
    if s.scalar(select(SearchLink.id).where(SearchLink.url == chk.url)):
        raise LinkError("You already added this search link.")
    row = SearchLink(site=chk.site, url=chk.url, label=(label or "").strip()[:120], active=True)
    s.add(row)
    s.flush()
    return row, chk.warnings


def links(s: Session) -> list[SearchLink]:
    _tenant(s)
    return list(s.scalars(select(SearchLink).order_by(SearchLink.site, SearchLink.id)))
