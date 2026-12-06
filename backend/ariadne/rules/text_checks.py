# Copied from phd-assistant app/rules/text_checks.py; adapted: fabrication rules come from the user's confirmed
# profile instead of hard-coded facts; user neutral messages.
"""Code checks run on every text before the user sees it."""
import re
from dataclasses import dataclass


@dataclass
class Issue:
    kind: str       # dash | fabrication | tone | meeting | template | forbidden
    message: str
    snippet: str


def _snip(text: str, m: re.Match, width: int = 30) -> str:
    a, b = max(0, m.start() - width), min(len(text), m.end() + width)
    return text[a:b].replace("\n", " ")


# em dash anywhere; en dash or hyphen only when used between words with spaces.
# Number ranges like "2019-2024" or "2019–2024" are allowed.
_DASH = re.compile(r"—|(?<=\S)\s+[–-]\s+(?=\S)|(?<=[A-Za-z])–(?=[A-Za-z])")


def find_dash_connectors(text: str) -> list[Issue]:
    return [Issue("dash", "dash used as a sentence connector; use a comma or period", _snip(text, m))
            for m in _DASH.finditer(text)]


def fix_dash_connectors(text: str) -> str:
    """Safe automatic fix: replace connector dashes with a comma."""
    text = re.sub(r"\s*—\s*", ", ", text)
    text = re.sub(r"(?<=\S)\s+[–-]\s+(?=\S)", ", ", text)
    return text


_TONE = [
    (r"\bshould i (?:apply|strengthen)\b", "asks the supervisor whether to apply"),
    (r"\bdo you (?:recommend|think) (?:that )?i (?:should )?apply\b", "asks the supervisor whether to apply"),
    (r"\bis it worth (?:my )?applying\b", "asks the supervisor whether to apply"),
    (r"\bi am not sure (?:if|whether) i\b", "sounds unsure"),
]


# Emails to supervisors never ask for a meeting, call or conversation. A meeting is only accepted when the
# supervisor offers one.
_MEETING = [
    r"\b(?:short|brief|quick|informal|online|virtual|zoom|teams|video|phone)\s+(?:conversation|chat|call|meeting|discussion)\b",
    r"\b(?:a|an)\s+(?:conversation|chat|call|meeting)\s+(?:with you|about the project|to discuss)\b",
    r"\b(?:meet|speak|talk|chat)\s+(?:with|to)\s+you\b",
    r"\b(?:arrange|schedule|set up|book)\s+(?:a\s+)?(?:time|call|meeting|chat|conversation)\b",
    r"\bwould you be available\b",
    r"\b(?:opportunity|chance)\s+to\s+(?:discuss|speak|talk|meet)\b",
]


def find_meeting_requests(text: str) -> list[Issue]:
    out = []
    for pat in _MEETING:
        for m in re.finditer(pat, text, re.I):
            out.append(Issue("meeting", "asks the supervisor for a meeting or call; only accept one the "
                                        "supervisor offers", _snip(text, m)))
    return out


# Stock phrases that made every first email look the same (review of 3 Dec 2026). Warnings, not blocks.
_TEMPLATE = [
    r"\bi (?:pick up|learn) (?:new|unfamiliar)[^.]{0,30}\bquickly\b",
    r"\bexactly (?:the kind of|where i want|what i want)\b",
    r"\bi am writing to express my (?:strong )?interest\b",
    r"\bis exactly the\b",
    r"\bgives? me a (?:solid|strong) (?:base|foundation|footing|starting point)\b",
]


def find_template_phrases(text: str) -> list[Issue]:
    out = []
    for pat in _TEMPLATE:
        for m in re.finditer(pat, text, re.I):
            out.append(Issue("template", "stock phrase that makes the email look generic; say it specifically",
                             _snip(text, m)))
    return out


def find_tone_problems(text: str) -> list[Issue]:
    out = []
    for pat, msg in _TONE:
        for m in re.finditer(pat, text, re.I):
            out.append(Issue("tone", msg, _snip(text, m)))
    return out


def find_fabrications(text: str, profile=None) -> list[Issue]:
    """Claims the user's confirmed profile does not support. Not exhaustive; the strong model also self-checks.
    `profile` is an ariadne.onboarding.profile.ProfileData (None: only the generic checks)."""
    rules: list[tuple[str, str]] = []
    if profile is not None:
        classes = " ".join(f"{e.classification} {e.overall_mark}" for e in profile.education).lower()
        if "first" not in classes:
            rules.append((r"\bfirst[- ]class\b", "the profile has no first class degree"))
        if "distinction" not in classes:
            rules.append((r"\bDistinction\b", "the profile has no Distinction"))
        if not profile.publications:
            rules.append((r"\b(?:I|my|we)\b[^.\n]{0,40}\b(?:published|publication|co-authored|paper (?:was )?accepted)\b",
                          "the profile has no publications"))
        if profile.english_test is None or not profile.english_test.overall:
            rules.append((r"\b(?:IELTS|TOEFL|PTE|Duolingo)\b[^.\n]{0,15}\d", "the profile has no English test score"))
        for item in profile.do_not_mention:
            if item.strip():
                rules.append((re.escape(item.strip()), f"'{item.strip()}' must never be mentioned"))
    out = []
    for pat, msg in rules:
        for m in re.finditer(pat, text, re.I):
            out.append(Issue("fabrication", msg, _snip(text, m)))
    return out


def check_outgoing_text(text: str, profile=None, *, outreach: bool = False) -> list[Issue]:
    issues = find_dash_connectors(text) + find_fabrications(text, profile)
    if outreach:
        issues += find_tone_problems(text) + find_meeting_requests(text) + find_template_phrases(text)
    return issues
