from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ariadne.api.deps import tenant_db
from ariadne.db.models import SearchLink
from ariadne.discovery.sources import LinkError, check_link, suggest_links
from ariadne.onboarding import profile as profile_svc
from ariadne.onboarding import search as svc

router = APIRouter(prefix="/api/search", tags=["search"])


class LinkIn(BaseModel):
    url: str = Field(max_length=2000)
    label: str = Field(default="", max_length=120)


class LinkPatch(BaseModel):
    model_config = {"extra": "forbid"}
    label: str | None = Field(default=None, max_length=120)
    active: bool | None = None


class LinkOut(BaseModel):
    model_config = {"from_attributes": True}
    id: int
    site: str
    url: str
    label: str
    active: bool
    last_checked_at: datetime | None = None
    warnings: list[str] = []


class SuggestIn(BaseModel):
    keywords: list[str] = Field(default_factory=list, max_length=20)


@router.get("/preferences", response_model=svc.PreferencesIO)
def read_preferences(s: Session = Depends(tenant_db)):
    return svc.PreferencesIO.model_validate(svc.get_preferences(s))


@router.put("/preferences", response_model=svc.PreferencesIO)
def save_preferences(body: svc.PreferencesIO, s: Session = Depends(tenant_db)):
    return svc.PreferencesIO.model_validate(svc.save_preferences(s, body))


@router.get("/links", response_model=list[LinkOut])
def list_links(s: Session = Depends(tenant_db)):
    return [LinkOut.model_validate(x) for x in svc.links(s)]


@router.post("/links/check")
def check(body: LinkIn):
    try:
        c = check_link(body.url)
    except LinkError as e:
        raise HTTPException(422, str(e))
    return {"site": c.site, "url": c.url, "warnings": c.warnings}


@router.post("/links", response_model=LinkOut, status_code=201)
def add(body: LinkIn, s: Session = Depends(tenant_db)):
    try:
        row, warnings = svc.add_link(s, body.url, body.label)
    except LinkError as e:
        raise HTTPException(422, str(e))
    out = LinkOut.model_validate(row)
    out.warnings = warnings
    return out


@router.patch("/links/{link_id}", response_model=LinkOut)
def patch(link_id: int, body: LinkPatch, s: Session = Depends(tenant_db)):
    row = s.get(SearchLink, link_id)
    if row is None:
        raise HTTPException(404, "Search link not found.")
    for k, v in body.model_dump(exclude_none=True).items():
        setattr(row, k, v.strip() if isinstance(v, str) else v)
    return LinkOut.model_validate(row)


@router.delete("/links/{link_id}", status_code=204)
def delete(link_id: int, s: Session = Depends(tenant_db)):
    row = s.get(SearchLink, link_id)
    if row is None:
        raise HTTPException(404, "Search link not found.")
    s.delete(row)


@router.post("/links/suggest")
def suggest(body: SuggestIn, s: Session = Depends(tenant_db)):
    keywords = body.keywords or svc.get_preferences(s).keywords
    fee = profile_svc.data_of(profile_svc.get(s)).fee_status
    return {"suggestions": suggest_links(keywords, fee)}
