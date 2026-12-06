# Copied from phd-assistant app/outreach/recipients.py; adapted: import paths.
"""Who a first email goes to: the supervisor's own address, from the tracker, contacts or the advert."""
import re

from ariadne.db.models import Position
from ariadne.core.parsing import EMAIL_RE, parse_contacts

GENERIC = re.compile(r"(^|[._-])(pgr|phd|admissions?|graduate|postgrad|research|enquir\w*|info|study|doctoral|apply|"
                     r"recruit\w*|studentships?|office|school|dtp|cdt|dla)([._-]|$)|recruit|admission", re.I)


def is_generic(email: str) -> bool:
    """Office or programme inboxes (pgr-admissions@, made4manufacturing@, bbsrcdtp@) rather than a person.
    A person's address has a dot (j.smith@), or is short initials (mjw@)."""
    local = email.split("@")[0].lower()
    if GENERIC.search(local):
        return True
    return "." not in local and len(local) > 4 and not any(ch.isdigit() for ch in local[-2:])


TITLES = {"dr", "prof", "professor", "mr", "mrs", "ms", "miss", "assoc", "associate", "assistant", "lecturer",
          "sir", "the", "and", "of", "for", "on", "lead", "supervisor"}


def name_parts(name: str) -> list[str]:
    return [w for w in re.findall(r"[a-z]+", (name or "").lower()) if w not in TITLES and len(w) >= 2]


def name_matches(name: str, email: str) -> bool:
    """Does this address plausibly belong to this person? (surname, or first name, or initials in it)"""
    parts = name_parts(name)
    if not parts:
        return True                                    # no name to check against
    raw = email.split("@")[0].lower()
    if re.search(r"\d", raw):
        return True                                    # a username such as aj2883@: cannot be checked
    tokens = set(re.split(r"[._-]+", raw))
    local = re.sub(r"[^a-z]", "", raw)
    if any((len(w) >= 3 and w in local) or w in tokens or local.endswith(w) for w in parts):
        return True
    if len(local) <= 4 and local[-1] == parts[-1][0]:
        return True                                    # initials such as mjw@ for "Professor Weal"
    initials = "".join(w[0] for w in parts)
    return local.startswith(initials) or local.startswith(parts[0][0] + parts[-1][:3])


def name_problem(name: str, email: str) -> str | None:
    """A reason the greeting name or the address is wrong, or None."""
    if name and len(name.split()) > 5:
        return f"recipient name looks broken: «{name}»"
    if name and not name_matches(name, email):
        return f"recipient name «{name}» does not match the address {email}"
    return None


def recipient(p: Position, advert: str = "") -> tuple[str, str] | None:
    """(name, email) of the supervisor to write to, or None when no address is known.
    A personal address wins over a generic one such as pgr-admissions@."""
    found: list[tuple[str, str]] = []
    for name, email in parse_contacts(p.supervisor_contact):
        if email:
            found.append((name.split(";")[0].strip() if not name.startswith("General contact") else "", email))
    for c in p.contacts:
        if c.email:
            found.append(((c.name or "").split(";")[0].strip() if "@" not in (c.name or "") else "", c.email))
    for email in EMAIL_RE.findall(advert or ""):
        found.append(("", email))
    seen, ordered = set(), []
    for name, email in found:
        key = email.lower().rstrip(".")
        if key not in seen:
            seen.add(key)
            ordered.append((name, key))
    personal = [x for x in ordered if not is_generic(x[1])]
    pick = (personal or ordered or [None])[0]
    if pick and pick[0] and not name_matches(pick[0], pick[1]):
        # The named supervisor's own address may be further down (e.g. the advert): prefer the one that matches.
        for _, email in ordered:
            if name_matches(pick[0], email) and not is_generic(email):
                return (pick[0], email)
    return pick
