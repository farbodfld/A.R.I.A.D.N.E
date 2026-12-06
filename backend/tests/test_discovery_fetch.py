"""Copied from phd-assistant tests/test_discovery_fetch.py (fetcher parts; paging moved to test_sources.py)."""
from ariadne.discovery.fetch import HttpFetcher, looks_blocked


def test_not_content_detection():
    assert looks_blocked(403, "<html>forbidden</html>")
    assert looks_blocked(200, "<html><head><title>Just a moment...</title></head></html>")
    assert not looks_blocked(200, "<html><title>PhD in AI</title></html>")


class _Resp:
    def __init__(self, code, text="ok", headers=None):
        self.status_code, self.text, self.headers, self.url = code, text, headers or {}, "u"
        self.content = text.encode()


class _Client:
    def __init__(self, codes):
        self.codes = list(codes)

    def get(self, url):
        return _Resp(self.codes.pop(0))


def test_http_backs_off_on_429():
    slept = []
    f = HttpFetcher(delay=0, sleep=slept.append, client=_Client([429, 429, 200]))
    p = f.get("u")
    assert p.ok and [s for s in slept if s >= 15] == [15, 30]


def test_network_error_is_reported_not_raised():
    class Broken:
        def get(self, url):
            raise ConnectionError("down")
    p = HttpFetcher(delay=0, sleep=lambda *_: None, client=Broken()).get("u")
    assert not p.ok and "ConnectionError" in p.error
