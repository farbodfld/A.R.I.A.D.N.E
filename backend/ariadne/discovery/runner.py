"""Discovery for one user and one site, across all of the user's active search links of that site.

Adapted from phd-assistant app/discovery/worker.py `discover()`: per user instead of one owner, several
search links instead of one fixed URL. Each link is archived and screened in turn; the check of tracked rows
(deadline changes, adverts taken down) runs once at the end over everything all links listed, and only when
every link was read completely (a row missing from one search may simply sit under another filter).
"""
import logging
from dataclasses import asdict, dataclass, field
from datetime import date
from pathlib import Path

from filelock import FileLock, Timeout
from sqlalchemy import select

from ariadne.core.config import get_settings
from ariadne.core.timeutil import utcnow
from ariadne.db.models import Notification, SearchLink
from ariadne.db.tenancy import tenant_session
from ariadne.discovery import findaphd, pipeline
from ariadne.discovery.fetch import HttpFetcher
from ariadne.discovery.screen import Criteria
from ariadne.discovery.sources import LinkError, source_for_link
from ariadne.knowledge.loader import build_context
from ariadne.onboarding import profile as profile_svc
from ariadne.onboarding import search as search_svc

log = logging.getLogger(__name__)
SOURCES = ("jobsac", "findaphd")
SITE_NAME = {"jobsac": "jobs.ac.uk", "findaphd": "FindAPhD"}


class NotReady(RuntimeError):
    """The user's setup is not complete enough to run discovery."""


@dataclass
class SiteReport:
    source: str
    links: list[dict] = field(default_factory=list)     # per link: label, url, summary, added, errors
    added: int = 0
    errors: list[str] = field(default_factory=list)

    def summary(self) -> str:
        if not self.links:
            return f"{SITE_NAME[self.source]}: no active search links."
        parts = []
        for l in self.links:
            parts.append(f"[{l['label']}]\n{l['summary']}")
        return "\n\n".join(parts)


def archive_folder() -> Path:
    """Public advert pages, shared by all users of the install (no user data in it)."""
    return get_settings().data_dir / "findaphd"


def user_inputs(s) -> tuple[Criteria, list[str], int]:
    """Criteria, scoring context and the user's minimum score, from their confirmed profile and preferences."""
    row = profile_svc.get(s)
    if row.status != "confirmed":
        raise NotReady("Confirm your profile first (Set up ARIADNE, step 3).")
    prof = profile_svc.data_of(row)
    prefs = search_svc.get_preferences(s)
    crit = Criteria(fee_status=prof.fee_status, exclude_self_funded=prefs.exclude_self_funded,
                    exclude_home_fees_only=prefs.exclude_home_fees_only, exclude_cities=list(prefs.exclude_cities))
    return crit, build_context("score_position", prof, prefs), 0


def default_fetcher(source: str):
    if source == "findaphd":
        from ariadne.discovery.findaphd_browser import FindAPhDBrowser
        return FindAPhDBrowser(archive_folder())
    return HttpFetcher()


def discover(user_id: int, source: str, llm, today: date, *, fetcher=None, max_pages=None) -> SiteReport:
    if source not in SOURCES:
        raise ValueError(f"unknown discovery source {source}")
    rep = SiteReport(source)
    with tenant_session(user_id) as s:
        crit, context, _ = user_inputs(s)
        links = [(l.id, l.label or l.url, l.url) for l in
                 s.scalars(select(SearchLink).where(SearchLink.site == source, SearchLink.active.is_(True))
                           .order_by(SearchLink.id))]
    if not links:
        return rep
    folder = archive_folder()
    folder.mkdir(parents=True, exist_ok=True)
    lock = FileLock(folder / f"{source}.lock")             # one sweep of a site at a time on this install
    try:
        lock.acquire(timeout=600)
    except Timeout:
        rep.errors.append(f"another {SITE_NAME[source]} search was still running")
        return rep
    own_fetcher = fetcher is None
    fetcher = fetcher or default_fetcher(source)
    try:
        complete, codes, cards = True, set(), {}
        for link_id, label, url in links:
            try:
                src = source_for_link(url)
            except LinkError as e:
                rep.links.append({"label": label, "url": url, "summary": f"Link not usable: {e}", "added": 0,
                                  "errors": [str(e)]})
                complete = False
                continue
            with tenant_session(user_id) as s:
                if source == "jobsac":
                    r = pipeline.run_jobsac(s, fetcher, llm, src, today, max_pages if max_pages else 10,
                                            progress=lambda *_: None, context=context, crit=crit,
                                            link_id=link_id, check_removed=False, notify=False)
                    added, ok = len(r.new), r.complete and not r.errors
                    codes |= r.codes
                else:
                    r = findaphd.run_findaphd(s, fetcher, llm, folder, today, src, max_pages, context=context,
                                              crit=crit, link_id=link_id, check_rows=False, notify=False)
                    added, ok = r.added, not r.errors
                    cards.update(getattr(r, "_cards", {}) or {})
                link = s.get(SearchLink, link_id)
                if link is not None:
                    link.last_checked_at = utcnow()
            complete = complete and ok
            rep.added += added
            rep.errors += r.errors
            rep.links.append({"label": label, "url": url, "summary": r.summary(), "added": added,
                              "errors": list(r.errors)})
            if any("budget" in e for e in r.errors):
                break
        with tenant_session(user_id) as s:
            if complete:
                if source == "jobsac":
                    extra = pipeline.DiscoveryReport()
                    pipeline._check_removed(s, fetcher, codes, extra, today)
                    removed, active = extra.removed, extra.removed_active
                else:
                    extra = findaphd.Report()
                    findaphd._check_tracker_rows(s, fetcher, extra, cards, today)
                    removed, active = extra.removed, extra.removed_active
                if removed or active:
                    rep.links.append({"label": "Tracked rows", "url": "", "added": 0, "errors": [],
                                      "summary": "\n".join([f"Closed, taken down: {t}" for t in removed]
                                                           + [f"Taken down but kept open: {t}" for t in active])})
            s.add(Notification(kind="report", ref_type="discovery",
                               text=f"{SITE_NAME[source]} search\n\n{rep.summary()}"))
    finally:
        if own_fetcher:
            fetcher.close()
        lock.release()
    return rep


def report_json(rep: SiteReport) -> dict:
    return asdict(rep)
