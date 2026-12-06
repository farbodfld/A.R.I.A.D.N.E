"""Saved web pages (fixtures) can carry the site's own keys; they must be redacted before they are committed.
GitHub secret scanning flagged jobs.ac.uk's Google Maps key in jobsac_list.html (6 Dec 2026)."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PATTERNS = {
    "Google API key": r"AIza[0-9A-Za-z_\-]{35}",
    "Anthropic API key": r"sk-ant-[A-Za-z0-9_\-]{30,}",
    "Telegram bot token": r"\b\d{8,10}:AA[A-Za-z0-9_\-]{30,}\b",
    "Google OAuth token": r"ya29\.[A-Za-z0-9_\-]{20,}",
    "GitHub token": r"\bgh[pousr]_[A-Za-z0-9]{30,}",
    "private key": r"-----BEGIN [A-Z ]*PRIVATE KEY-----",
}


def test_no_secrets_in_tests_and_code():
    found = []
    for path in list((ROOT / "tests").rglob("*")) + list((ROOT / "ariadne").rglob("*")):
        if not path.is_file() or path.suffix in (".pyc",) or path.name == "test_no_secrets.py":
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        for name, pat in PATTERNS.items():
            if re.search(pat, text):
                found.append(f"{name} in {path.relative_to(ROOT)}")
    assert not found, "Redact before committing: " + "; ".join(found)
