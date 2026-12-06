"""Copied from phd-assistant tests/test_discovery_jobsac.py; adapted: per user session and link, SeenAdvert,
generalised score parts, decide() with the user's criteria (plus new tests for home and international users)."""
from datetime import date
from pathlib import Path

from sqlalchemy import func, select

from ariadne.db.models import ExcludedPosition, Notification, Position, SeenAdvert
from ariadne.db.tenancy import tenant_session
from ariadne.discovery.fetch import Page
from ariadne.discovery.jobsac import parse_advert, parse_list, tidy_date
from ariadne.discovery.pipeline import run_jobsac, same_title
from ariadne.discovery.screen import Criteria, Screen
from ariadne.discovery.sources import source_for_link
from tests.fakes import FakeLLM

JOBSAC_URL = ("https://www.jobs.ac.uk/search/?jobTypeFacet%5B0%5D=phds"
              "&academicDisciplineFacet%5B0%5D=computer-sciences&pageSize=25&startIndex=1")
SRC = source_for_link(JOBSAC_URL)

FIX = Path(__file__).parent / "fixtures"
LIST = (FIX / "jobsac_list.html").read_text(encoding="utf-8")
UK_ONLY = (FIX / "jobsac_advert_uk_only.html").read_text(encoding="utf-8")
INTL = (FIX / "jobsac_advert_2.html").read_text(encoding="utf-8")
TODAY = date(2026, 11, 16)


def test_parse_list_and_advert():
    lp = parse_list(LIST)
    assert len(lp.listings) == 25 and lp.pages == 5 and lp.has_next
    first = lp.listings[0]
    assert first.code == "DTR061" and first.employer == "University of Bristol" and first.location == "Bristol"
    a = parse_advert(UK_ONLY, first.url)
    assert a.funding_for == "UK Students" and a.closes == "6 Jan 2027" and a.closes_date == date(2027, 1, 6)
    assert "Computer Sciences" in a.subjects and a.description
    b = parse_advert(INTL, "https://www.jobs.ac.uk/job/DTQ702/x")
    assert "International Students" in b.funding_for


def test_tidy_date_and_titles():
    assert tidy_date("31st January 2027") == "31 Jan 2027"
    assert same_title("PhD Studentship: Learning and Decision-Making Under Uncertainty in Public Health",
                      "Learning and Decision-Making Under Uncertainty in Public Health")
    assert not same_title("Medical AI for imaging", "Agentic AI for code")


class FakeFetcher:
    """Serves one list page (pretending it is the last) and two adverts; other adverts 404."""
    def __init__(self, removed_url=None):
        self.calls = []
        self.removed_url = removed_url

    def get(self, url):
        self.calls.append(url)
        if "/search/" in url:
            return Page(url, 200, LIST.replace("Page 1 of 5", "Page 1 of 1").replace(">\n                Next", ">x"), "http")
        if "DTR061" in url:
            return Page(url, 200, UK_ONLY, "http")
        if "DTQ" in url and url != self.removed_url:
            return Page(url, 200, INTL, "http")
        if url == self.removed_url:
            return Page(url, 404, "not found", "http")
        return Page(url, 200, INTL, "http")


def _v(**kw):
    score = kw.pop("score", 66)
    if "interest_match" in kw:
        return Screen(**{**_BASE, **kw})
    return Screen.with_score(score, **{**_BASE, **kw})


_BASE = dict(topic_relevant=True, funding="full_international",
             funding_note="Full tuition and UKRI stipend, open to international students.", in_uk=True,
             city="Bristol", supervisor_contact="See advert", apply_method="Portal",
             application_route="Bristol PGR portal", area="AI / decision making", fit_reason="Close to the interests.")


def test_run_adds_excludes_dedupes_and_greys(make_user):
    uid = make_user()
    with tenant_session(uid) as s:
        # already tracked (from FindAPhD): the same project must not be added twice
        s.add(Position(source="findaphd", title="Learning and Decision-Making Under Uncertainty in Public Health",
                       university="University of Bristol", score=60))
        # tracked jobs.ac.uk advert that has disappeared and was never acted on
        gone = Position(source="jobsac", title="Old advert", university="X",
                        link="https://www.jobs.ac.uk/job/DZZ999/old-advert")
        s.add(gone)
        s.flush()
        lp = parse_list(LIST)
        n_new = len(lp.listings) - 2       # minus the duplicate and the music one
        outputs = [_v(topic_relevant=False)]                         # DTR061 music: off topic
        outputs += [_v(funding="home_only", exclude_reason="Home fees only")]  # next one: excluded
        outputs += [_v(score=70 - i % 15) for i in range(n_new)]     # the rest: added
        llm = FakeLLM({"score_position": outputs})
        f = FakeFetcher(removed_url=gone.link)
        rep = run_jobsac(s, f, llm, SRC, today=TODAY, progress=lambda *_: None)

        assert rep.complete and rep.listings == 25
        assert rep.off_topic == 1 and len(rep.excluded) == 1 and len(rep.duplicates) == 1
        assert len(rep.new) == 25 - 3
        new = s.scalars(select(Position).where(Position.source == "jobsac", Position.closed.is_(False))).all()
        assert all(p.status.startswith("2026-11-16: NEW.") for p in new)
        assert gone.closed and "Listing removed" in gone.status and rep.removed == ["Old advert"]
        assert s.scalar(select(ExcludedPosition.reason)) == "Home fees only"
        note = s.scalars(select(Notification).where(Notification.ref_type == "discovery")).one().text
        assert "jobs.ac.uk" in note

        # second run: nothing is screened again
        llm2 = FakeLLM({"score_position": []})
        rep2 = run_jobsac(s, FakeFetcher(), llm2, SRC, today=TODAY, progress=lambda *_: None)
        assert llm2.calls == [] and rep2.new == [] and s.scalar(select(func.count()).select_from(SeenAdvert)) == 25

    other = make_user()                      # another user's discovery starts from nothing
    with tenant_session(other) as s:
        assert s.scalars(select(Position)).all() == [] and s.scalars(select(SeenAdvert)).all() == []


def test_decide_minimum_score_and_funding():
    """International applicant (the default), as in phd-assistant."""
    from ariadne.discovery.screen import decide
    assert decide(_v(score=34)) == ("low_fit", "score 34 below 35")
    assert decide(_v(score=35))[0] == "add"
    assert decide(_v(score=20, funding="home_only"))[0] == "exclude"   # funding reason wins over low score
    assert decide(_v(score=80, topic_relevant=False))[0] == "off_topic"
    assert decide(_v(funding_note="Stipend and tuition at home-fee level via CENTA3 DLA"))[0] == "exclude"
    assert decide(_v(), None, "Funding for: UK Students", "fees at the UK rate")[0] == "exclude"
    assert decide(_v(funding="unclear"))[0] == "add"
    assert decide(_v(funding_note="Fees at the international rate are waived, for a limited number "
                                  "of international studentships"))[0] == "add"


def test_decide_for_a_home_student():
    from ariadne.discovery.screen import decide
    home = Criteria(fee_status="home")
    assert decide(_v(funding="home_only", funding_note="UK students only"), home)[0] == "add"
    assert decide(_v(), home, "Funding for: UK Students", "fees at the UK rate")[0] == "add"
    assert decide(_v(funding="self_funded", funding_note="Self-funded only"), home)[0] == "exclude"
    keep_self = Criteria(fee_status="home", exclude_self_funded=False)
    assert decide(_v(funding="self_funded", funding_note="Self-funded only"), keep_self)[0] == "add"
    no_home_only = Criteria(fee_status="home", exclude_home_fees_only=True)
    assert decide(_v(funding="home_only", funding_note="UK students only"), no_home_only)[0] == "exclude"


def test_decide_location_and_unknown_fee_status():
    from ariadne.discovery.screen import decide
    assert decide(_v(in_uk=False, exclude_reason="In Ireland")) == ("exclude", "In Ireland")
    assert decide(_v(city="Glasgow"))[0] == "add"                               # the whole UK counts now
    crit = Criteria(exclude_cities=["London"])
    assert decide(_v(city=""), crit, location="King's College London, London") == ("exclude",
                                                                                    "In London, which you excluded")
    unknown = Criteria(fee_status="unknown")                                    # treated as international
    assert decide(_v(funding="home_only", funding_note="UK only"), unknown)[0] == "exclude"


def test_score_is_the_sum_of_its_parts():
    v = _v(score=99, interest_match=30, skills_fit=25, topic_proximity=5)
    assert v.score == 60                                          # the model's own total is ignored
    assert _v(score=66).score == 66 and _v(score=95).score == 95


def test_recheck_moves_unfunded_rows_out_and_rescore(make_user):
    from ariadne.discovery.pipeline import forget_skipped, recheck_discovered, remember
    with tenant_session(make_user()) as s:
        def row(title, score, note, code, **kw):
            p = Position(source="jobsac", title=title, university="U", score=score, funding="full_international",
                         fit_note=note, link=f"https://www.jobs.ac.uk/job/{code}/x", **kw)
            p.add_status("NEW. Found on jobs.ac.uk, funding for: x.", on=TODAY)
            s.add(p)
            return p
        row("Agentic AI", 75, "Full fees and stipend for international students", "DA1")
        row("Aviation fuels with ML", 35, "Full fees and stipend for international students", "DA2")
        row("Control", 60, "fees at the UK rate", "DA3")
        row("Emailed already", 40, "fees at the UK rate", "DA4", email_done=True)
        s.flush()
        assert [p.title for p, _, _ in recheck_discovered(s)] == ["Control"]
        recheck_discovered(s, apply=True)
        assert {p.title for p in s.scalars(select(Position))} == {"Agentic AI", "Aviation fuels with ML",
                                                                   "Emailed already"}
        assert s.scalar(select(ExcludedPosition.title)) == "U: Control"

        # rescore: reopen the advert and screen again with the new rubric
        llm = FakeLLM({"score_position": [_v(score=0, interest_match=35, skills_fit=30, topic_proximity=10),
                                          _v(score=0, interest_match=20, skills_fit=20, topic_proximity=2)]})
        out = recheck_discovered(s, apply=True, fetcher=FakeFetcher(), llm=llm)
        assert sorted(v for _, v, _ in out) == ["rescored", "rescored"]
        assert {p.title: p.score for p in s.scalars(select(Position)) if p.title != "Emailed already"} == \
            {"Agentic AI": 75, "Aviation fuels with ML": 42}

        remember(s, "jobsac", "DX1", "off-topic", "x", TODAY)
        remember(s, "jobsac", "DX2", "low fit: score 40", "y", TODAY)
        s.flush()
        assert forget_skipped(s) == 2
        assert "DX1" not in set(s.scalars(select(SeenAdvert.code)))


def test_enhanced_advert_layout():
    html = (FIX / "jobsac_advert_enhanced.html").read_text(encoding="utf-8")
    a = parse_advert(html, "https://www.jobs.ac.uk/job/DTN265/x")
    assert a.title == "UKRI Funded PhD in Safe Artificial Intelligence" and a.employer == "University of York"
    assert a.funding_for == "UK Students" and a.closes == "11 Jan 2027" and len(a.description) > 1000
