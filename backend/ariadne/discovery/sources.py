"""Search pages per site.

Copied from phd-assistant app/discovery/sources.py. Adapted: the fixed computer science URLs are
gone; each user gives their own FindAPhD and jobs.ac.uk search links (filters applied on the site),
and `source_for_link` turns a link into a Source with the same paging rules as before:
FindAPhD adds `&PG=n` (page 1 has no PG), jobs.ac.uk uses `pageSize=25&startIndex=...`.
"""
import re
from dataclasses import dataclass
from urllib.parse import parse_qsl, quote_plus, urlencode, urlsplit, urlunsplit


@dataclass(frozen=True)
class Source:
    key: str            # "jobsac" | "findaphd"  (matches Position.source)
    list_url: str       # "{page}" or "{start}" placeholder
    detail_pattern: str  # regex for detail links found on a list page
    page_size: int
    base: str

    def page_url(self, n: int) -> str:
        """n starts at 1."""
        if self.key == "findaphd" and n == 1:
            return self.list_url.removesuffix("&PG={page}").removesuffix("?PG={page}")
        return self.list_url.format(page=n, start=(n - 1) * self.page_size + 1)


SITE = {
    "jobsac": dict(detail_pattern=r'href="(/job/[A-Z0-9]+/[^"#?]*)"', page_size=25, base="https://www.jobs.ac.uk"),
    "findaphd": dict(detail_pattern=r'href="(/phds/project/[^"#?]+/\?p\d+)"', page_size=15,
                     base="https://www.findaphd.com"),
}
HOSTS = {"www.jobs.ac.uk": "jobsac", "jobs.ac.uk": "jobsac", "www.findaphd.com": "findaphd", "findaphd.com": "findaphd"}
UK_MARKERS = ("united-kingdom", "england", "scotland", "wales", "northern-ireland")


class LinkError(ValueError):
    pass


@dataclass
class LinkCheck:
    site: str
    url: str                 # normalised (https, www host, no fragment)
    warnings: list[str]


def _braces(s: str) -> str:
    return s.replace("{", "{{").replace("}", "}}")


def check_link(raw: str) -> LinkCheck:
    """Is this a usable search results page? Errors stop it; warnings are shown to the user."""
    url = (raw or "").strip()
    if not url:
        raise LinkError("Paste the address of a search results page.")
    if not re.match(r"^https?://", url, re.I):
        url = "https://" + url
    parts = urlsplit(url)
    site = HOSTS.get(parts.netloc.lower())
    if site is None:
        raise LinkError("Use a search page from findaphd.com or jobs.ac.uk.")
    host = "www.findaphd.com" if site == "findaphd" else "www.jobs.ac.uk"
    path = parts.path or "/"
    query = parts.query
    warnings: list[str] = []
    if site == "findaphd":
        if not path.startswith("/phds/") or path.startswith("/phds/project/"):
            raise LinkError("This is not a FindAPhD search page. Search on findaphd.com, apply your filters, "
                            "then copy the address of the results page.")
        if not any(m in path.lower() for m in UK_MARKERS):
            warnings.append("Pick a UK country filter (e.g. United Kingdom) on FindAPhD: ARIADNE only handles UK positions.")
        if "funded" not in path and "students" not in path:
            warnings.append("Consider the funding filter on FindAPhD (e.g. funded PhDs, or 'non-EU students' if you "
                            "need international fees covered) so fewer unfunded projects are read.")
    else:
        if not path.startswith("/search"):
            raise LinkError("This is not a jobs.ac.uk search page. Search on jobs.ac.uk, apply your filters, "
                            "then copy the address of the results page.")
        if "phds" not in query:
            warnings.append("Filter by job type 'PhDs' on jobs.ac.uk, otherwise most results are jobs, not PhDs.")
    return LinkCheck(site, urlunsplit(("https", host, path, query, "")), warnings)


def source_for_link(raw: str) -> Source:
    """A user's link as a paged Source (list_url with the {page} or {start} placeholder)."""
    chk = check_link(raw)
    parts = urlsplit(chk.url)
    if chk.site == "findaphd":
        q = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if k.upper() != "PG"]
        query = "&".join(k if v == "" else urlencode({k: v}) for k, v in q)
        base = urlunsplit(("https", parts.netloc, parts.path, query, ""))
        list_url = _braces(base) + ("&PG={page}" if query else "?PG={page}")
    else:
        q = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True)
             if k not in ("pageSize", "startIndex")]
        query = urlencode(q, safe="")
        base = urlunsplit(("https", parts.netloc, parts.path, query, ""))
        list_url = _braces(base) + ("&" if query else "?") + "pageSize=25&startIndex={start}"
    return Source(key=chk.site, list_url=list_url, **SITE[chk.site])


def suggest_links(keywords: list[str], fee_status: str = "unknown") -> list[dict]:
    """Starting points built from keywords. The user opens them, refines the filters on the site and
    pastes back the final address. Not checked live: the sites change their filters over time."""
    words = " ".join(k.strip() for k in keywords if k.strip())[:200]
    if not words:
        return []
    fp = "https://www.findaphd.com/phds/united-kingdom/"
    if fee_status == "international":
        fp += "non-eu-students/"
    return [
        {"site": "findaphd", "url": f"{fp}?Keywords={quote_plus(words)}",
         "note": "Open it, check the results, adjust the subject and funding filters, then copy the address."},
        {"site": "jobsac", "url": f"https://www.jobs.ac.uk/search/?keywords={quote_plus(words)}&jobTypeFacet%5B0%5D=phds",
         "note": "Open it, add a discipline filter if you like, then copy the address."},
    ]
