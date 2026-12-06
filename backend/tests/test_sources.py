"""Paging rules copied from phd-assistant tests/test_discovery_fetch.py, now on users' own links."""
import pytest

from ariadne.discovery.sources import LinkError, check_link, source_for_link, suggest_links

FINDAPHD = "https://www.findaphd.com/phds/united-kingdom/computer-science/non-eu-students/?h1M7gc11"
JOBSAC = ("https://www.jobs.ac.uk/search/?jobTypeFacet%5B0%5D=phds"
          "&academicDisciplineFacet%5B0%5D=computer-sciences&pageSize=25&startIndex=1")


def test_page_urls_match_phd_assistant():
    """The old fixed URLs, given as user links, page exactly as they did in phd-assistant."""
    j = source_for_link(JOBSAC)
    assert j.page_url(1).endswith("startIndex=1") and j.page_url(3).endswith("startIndex=51")
    assert j.page_url(1) == ("https://www.jobs.ac.uk/search/?jobTypeFacet%5B0%5D=phds"
                             "&academicDisciplineFacet%5B0%5D=computer-sciences&pageSize=25&startIndex=1")
    f = source_for_link(FINDAPHD)
    assert f.page_url(1) == FINDAPHD
    assert f.page_url(2) == FINDAPHD + "&PG=2"


def test_findaphd_link_copied_from_page_2_and_without_query():
    f = source_for_link(FINDAPHD + "&PG=4")
    assert f.page_url(1) == FINDAPHD and f.page_url(3) == FINDAPHD + "&PG=3"
    g = source_for_link("findaphd.com/phds/united-kingdom/biology/")
    assert g.page_url(1) == "https://www.findaphd.com/phds/united-kingdom/biology/"
    assert g.page_url(2) == "https://www.findaphd.com/phds/united-kingdom/biology/?PG=2"


def test_braces_in_user_url_do_not_break_paging():
    f = source_for_link("https://www.findaphd.com/phds/united-kingdom/?Keywords=%7Bx%7D{y}")
    assert f.page_url(2).endswith("Keywords=%7Bx%7D%7By%7D&PG=2")
    assert f.page_url(1).endswith("Keywords=%7Bx%7D%7By%7D")


def test_rejects_other_sites_and_pages():
    for bad in ("", "https://example.com/phds/", "https://www.findaphd.com/phds/project/some-project/?p123",
                "https://www.findaphd.com/universities/", "https://www.jobs.ac.uk/job/ABC123/phd"):
        with pytest.raises(LinkError):
            check_link(bad)


def test_warnings():
    assert check_link(FINDAPHD).warnings == []
    w = check_link("https://www.findaphd.com/phds/biology/")
    assert any("UK" in x for x in w.warnings) and any("funding" in x for x in w.warnings)
    assert any("PhDs" in x for x in check_link("https://www.jobs.ac.uk/search/?keywords=x").warnings)
    assert check_link(JOBSAC).warnings == []


def test_suggestions():
    s = suggest_links(["marine biology", " coral reefs "], "international")
    assert s[0]["url"] == ("https://www.findaphd.com/phds/united-kingdom/non-eu-students/"
                           "?Keywords=marine+biology+coral+reefs")
    assert "jobTypeFacet%5B0%5D=phds" in s[1]["url"]
    assert all(check_link(x["url"]) for x in s)
    assert "non-eu" not in suggest_links(["x"], "home")[0]["url"]
    assert suggest_links([" "]) == []
