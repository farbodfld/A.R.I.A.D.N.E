# Copied from phd-assistant app/discovery/pipeline.py; adapted: per user (tenant session), the user's own
# search link (Source) instead of the fixed URL, SeenAdvert instead of the Meta table, user criteria in decide(),
# English report, link stored on excluded rows, removal check runnable once across all links.
"""Daily discovery run for jobs.ac.uk: new positions in, removed adverts greyed, report out."""
import re
from dataclasses import dataclass, field
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from ariadne.core.config import get_settings
from ariadne.db.models import ExcludedPosition, Notification, Position, SeenAdvert
from ariadne.discovery.jobsac import Advert, job_code, parse_advert, parse_list
from ariadne.discovery.screen import SCREEN_INSTRUCTIONS, Criteria, Screen, advert_prompt, decide
from ariadne.discovery.sources import Source
from ariadne.llm.client import BudgetExceeded, LLMRefused
from ariadne.rules.text_checks import fix_dash_connectors

REMOVED = "Listing removed from jobs.ac.uk"
_STOP = {"phd", "studentship", "the", "and", "for", "of", "in", "a", "an", "to", "with", "on", "fully", "funded",
         "project", "doctoral", "research", "2026", "2027"}


def _words(t: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9]+", (t or "").lower()) if len(w) > 2 and w not in _STOP}


def same_title(a: str, b: str) -> bool:
    x, y = _words(a), _words(b)
    return bool(x and y) and len(x & y) / min(len(x), len(y)) >= 0.8


def university_of(employer: str) -> str:
    return employer.split(" - ")[0].strip()


@dataclass
class DiscoveryReport:
    pages: int = 0
    listings: int = 0
    complete: bool = False
    new: list[str] = field(default_factory=list)
    excluded: list[str] = field(default_factory=list)
    off_topic: int = 0
    low_fit: int = 0
    duplicates: list[str] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)
    removed_active: list[str] = field(default_factory=list)
    review: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    codes: set = field(default_factory=set)

    def summary(self):
        return report_text(self)


def seen_codes(s: Session, source: str) -> dict[str, str]:
    """{code: verdict} of adverts this user's discovery already decided on."""
    return dict(s.execute(select(SeenAdvert.code, SeenAdvert.verdict).where(SeenAdvert.source == source)).all())


def remember(s: Session, source: str, code: str, verdict: str, title: str, today: date):
    row = s.scalar(select(SeenAdvert).where(SeenAdvert.source == source, SeenAdvert.code == code))
    if row is None:
        s.add(SeenAdvert(source=source, code=code, verdict=verdict, title=title[:200], seen_on=today))
    else:
        row.verdict, row.title, row.seen_on = verdict, title[:200], today


def _collect(fetcher, src: Source, rep: DiscoveryReport, max_pages: int | None):
    listings, n = [], 1
    while max_pages is None or n <= max_pages:
        page = fetcher.get(src.page_url(n))
        if not page.ok:
            rep.errors.append(f"list page {n}: {'blocked' if page.blocked else page.error or page.status}")
            return listings
        lp = parse_list(page.html)
        if not lp.listings or lp.page != n:
            rep.errors.append(f"unexpected or empty results page {n}")
            return listings
        listings += lp.listings
        rep.pages = n
        if not lp.has_next or n >= lp.pages:
            rep.complete = True
            return listings
        n += 1
    rep.errors.append(f"stopped after {max_pages} pages")
    return listings


def _add_position(s: Session, a: Advert, v: Screen, today: date, source: str = "jobsac",
                  link_id: int | None = None) -> Position:
    fix = fix_dash_connectors
    p = Position(source=source, title=a.title, university=university_of(a.employer),
                 supervisor_contact=fix(v.supervisor_contact), score=v.score, deadline_text=a.closes or None,
                 deadline_date=a.closes_date, apply_method=v.apply_method, fit_note=fix(v.funding_note),
                 fit_reason=fix(v.fit_reason), application_route=fix(v.application_route), type=fix(v.area),
                 link=a.url, funding=v.funding, search_link_id=link_id)
    site = "FindAPhD" if source == "findaphd" else "jobs.ac.uk"
    p.add_status(f"NEW. Found on {site}, funding for: {a.funding_for or 'not stated'}.", on=today)
    s.add(p)
    s.flush()
    return p


def _exclude(s: Session, a: Advert, reason: str, source: str = "jobsac"):
    order = (s.scalar(select(ExcludedPosition.sort_order).order_by(ExcludedPosition.sort_order.desc()).limit(1)) or 0) + 1
    s.add(ExcludedPosition(source=source, title=f"{university_of(a.employer)}: {a.title}", reason=reason,
                           link=a.url, sort_order=order))


def _check_removed(s: Session, fetcher, live_codes: set[str], rep: DiscoveryReport, today: date):
    """Tracker adverts missing from today's list may simply sit in another discipline, so open each one."""
    for p in s.scalars(select(Position).where(Position.source == "jobsac", Position.closed.is_(False))):
        code = job_code(p.link)
        if not code or code in live_codes or REMOVED in (p.status or ""):
            continue
        page = fetcher.get(p.link)
        if page.blocked or page.error or page.status in (429, 500, 502, 503):
            continue                       # cannot tell; try again tomorrow
        gone = page.status in (404, 410) or (page.ok and re.search(
            r"(?i)this (?:job|advert|vacancy) (?:has (?:now )?expired|is no longer available)", page.html))
        if not gone:
            continue
        if p.email_done or p.portal_done:
            p.add_status(f"{REMOVED} (already in progress, row kept active)", on=today)
            rep.removed_active.append(p.title)
        else:
            p.closed = True
            p.add_status(f"CLOSED: {REMOVED}", on=today)
            rep.removed.append(p.title)


def run_jobsac(s: Session, fetcher, llm, src: Source, today: date | None = None, max_pages: int | None = 10,
               progress=print, *, context: list[str] = (), crit: Criteria | None = None, link_id: int | None = None,
               check_removed: bool = True, notify: bool = True) -> DiscoveryReport:
    """One jobs.ac.uk search link of the user (s is the user's tenant session)."""
    today = today or date.today()
    rep = DiscoveryReport()
    listings = _collect(fetcher, src, rep, max_pages)
    rep.listings = len(listings)
    rep.codes = {l.code for l in listings}
    progress(f"{len(listings)} listings on {rep.pages} page(s)")

    seen = seen_codes(s, "jobsac")
    positions = list(s.scalars(select(Position)))
    known_codes = {job_code(p.link) for p in positions if job_code(p.link)}
    excluded_titles = [e.title for e in s.scalars(select(ExcludedPosition))]

    for l in listings:
        if l.code in known_codes or l.code in seen:
            continue
        dup = next((p for p in positions if same_title(p.title, l.title)), None) or \
            next((t for t in excluded_titles if same_title(t, l.title)), None)
        if dup is not None:
            label = dup.title if isinstance(dup, Position) else dup
            remember(s, "jobsac", l.code, f"duplicate of: {label[:80]}", l.title, today)
            seen[l.code] = "duplicate"
            rep.duplicates.append(l.title)
            s.commit()
            continue
        page = fetcher.get(l.url)
        if not page.ok:
            rep.errors.append(f"{l.code}: {'blocked' if page.blocked else page.error or page.status}")
            continue
        a = parse_advert(page.html, l.url)
        if not a.title or not a.description:
            failed = get_settings().data_dir / "samples" / "failed"
            failed.mkdir(parents=True, exist_ok=True)
            (failed / f"jobsac_{l.code}.html").write_text(page.html, encoding="utf-8")
            rep.errors.append(f"{l.code}: unrecognised advert layout (saved for inspection)")
            continue
        if a.closes_date and a.closes_date < today:
            remember(s, "jobsac", l.code, "expired", a.title, today)
            s.commit()
            continue
        try:
            v = llm.complete("score_position", advert_prompt(a), context=list(context),
                             instructions=SCREEN_INSTRUCTIONS, output=Screen)
        except LLMRefused:                 # repeats on every retry: record once, show for a manual look
            remember(s, "jobsac", l.code, "needs manual review: model declined", a.title, today)
            rep.review.append(f"{a.title} ({university_of(a.employer)}) {l.url}")
            s.commit()
            continue
        except BudgetExceeded:
            rep.errors.append("daily model budget reached; screening resumes next run")
            break
        except Exception as e:             # one bad advert must not stop the run
            rep.errors.append(f"{l.code}: screening failed ({type(e).__name__})")
            continue
        verdict, reason = decide(v, crit, a.funding_for, a.funding_amount, a.description, location=a.location)
        if verdict == "off_topic":
            remember(s, "jobsac", l.code, "off-topic", a.title, today)
            rep.off_topic += 1
        elif verdict == "low_fit":
            remember(s, "jobsac", l.code, f"low fit: {reason}", a.title, today)
            rep.low_fit += 1
        elif verdict == "exclude":
            _exclude(s, a, fix_dash_connectors(reason))
            remember(s, "jobsac", l.code, f"excluded: {reason}", a.title, today)
            rep.excluded.append(a.title)
        else:
            p = _add_position(s, a, v, today, link_id=link_id)
            positions.append(p)
            remember(s, "jobsac", l.code, f"added #{p.id}", a.title, today)
            rep.new.append(f"{a.title} ({university_of(a.employer)}, score {v.score})")
        s.commit()

    if rep.complete and check_removed:
        _check_removed(s, fetcher, rep.codes, rep, today)
    if notify:
        s.add(Notification(kind="report", text=report_text(rep), ref_type="discovery"))
    s.commit()
    return rep


def report_text(r: DiscoveryReport) -> str:
    lines = [f"jobs.ac.uk: {r.listings} adverts checked on {r.pages} page(s)."]
    if r.new:
        lines.append(f"{len(r.new)} new position(s) added:")
        lines += [f"• {t}" for t in r.new]
    else:
        lines.append("No new suitable positions.")
    if r.excluded:
        lines.append(f"{len(r.excluded)} excluded for funding or location (see Checked and excluded).")
    if r.off_topic:
        lines.append(f"{r.off_topic} outside your research interests.")
    if r.low_fit:
        lines.append(f"{r.low_fit} scored below the minimum and were not tracked.")
    if r.review:
        lines.append(f"{len(r.review)} adverts the model declined to screen; please look at them yourself:")
        lines += [f"• {t}" for t in r.review]
    if r.removed:
        lines.append(f"{len(r.removed)} adverts were taken down and their rows closed:")
        lines += [f"• {t}" for t in r.removed]
    if r.removed_active:
        lines.append("Taken down, but kept open because you already acted on them:")
        lines += [f"• {t}" for t in r.removed_active]
    if not r.complete or r.errors:
        lines.append(f"⚠️ Not everything was checked: {'; '.join(r.errors[:5])}")
    return "\n".join(lines)


DISCOVERED = "NEW. Found on"


def _apply_verdict(s: Session, p: Position, verdict: str, reason: str):
    from ariadne.discovery.findaphd import project_id
    if verdict == "exclude":
        order = (s.scalar(select(ExcludedPosition.sort_order).order_by(ExcludedPosition.sort_order.desc())
                          .limit(1)) or 0) + 1
        s.add(ExcludedPosition(source=p.source, title=f"{p.university}: {p.title}", link=p.link,
                               reason=fix_dash_connectors(reason), sort_order=order))
    code = job_code(p.link) if p.source == "jobsac" else project_id(p.link)
    if code:
        remember(s, p.source, code, f"{verdict}: {reason} (rechecked)", p.title, date.today())
    s.delete(p)


def _untouched_discovered(s: Session) -> list[Position]:
    return [p for p in s.scalars(select(Position).where(Position.status.contains(DISCOVERED),
                                                        Position.closed.is_(False)))
            if not (p.email_done or p.portal_done or p.email_sent or p.portal_submitted)]


def forget_skipped(s: Session) -> int:
    """Forget adverts skipped as off topic or low fit, so the next discovery run screens them again
    (e.g. after the user changed their research interests)."""
    n = 0
    for row in s.scalars(select(SeenAdvert)):
        if str(row.verdict).startswith(("off-topic", "off_topic", "low fit", "low_fit")):
            s.delete(row)
            n += 1
    return n


def recheck_discovered(s: Session, apply: bool = False, fetcher=None, llm=None, today: date | None = None, *,
                       context: list[str] = (), crit: Criteria | None = None) -> list[tuple[Position, str, str]]:
    """Apply the current screening rule to rows that discovery added and nobody has acted on.

    Without a fetcher and model it uses the stored funding note (no cost). With them (rescore), it
    reopens each jobs.ac.uk advert, screens it again and updates score, area and funding note.
    Rows with an email or portal step are never touched."""
    today = today or date.today()
    out = []
    for p in _untouched_discovered(s):
        if fetcher is not None and llm is not None and p.source == "jobsac":
            page = fetcher.get(p.link)
            if not page.ok:
                continue
            a = parse_advert(page.html, p.link)
            if not a.title or not a.description:
                continue
            try:
                v = llm.complete("score_position", advert_prompt(a), context=list(context),
                                 instructions=SCREEN_INSTRUCTIONS, output=Screen)
            except Exception:
                continue
            verdict, reason = decide(v, crit, a.funding_for, a.funding_amount, a.description, location=a.location)
            if verdict == "add":
                if apply:
                    p.score, p.funding = v.score, v.funding
                    p.fit_note, p.type = fix_dash_connectors(v.funding_note), fix_dash_connectors(v.area)
                    p.fit_reason = fix_dash_connectors(v.fit_reason)
                    s.commit()
                out.append((p, "rescored", f"score {v.score}"))
                continue
        else:
            v = Screen.with_score(p.score or 0, topic_relevant=True, funding=p.funding if p.funding in
                       ("full_international", "competition", "unclear", "home_only", "partial", "self_funded")
                       else "unclear", funding_note=p.fit_note or "", in_uk=True, supervisor_contact="",
                       apply_method="Portal", application_route="", area="", fit_reason="")
            verdict, reason = decide(v, crit, p.fit_note or "")
            if verdict == "add":
                continue
        out.append((p, verdict, reason))
        if apply:
            _apply_verdict(s, p, verdict, reason)
            s.commit()             # one row at a time: a long open write blocks other work
    return out
