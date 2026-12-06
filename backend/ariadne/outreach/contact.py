# Copied from phd-assistant app/outreach/contact.py; adapted: English labels, policy stored on the position
# (Position.contact_policy) instead of Meta.
"""What an advert says about contacting the supervisor before applying (no model call).

required: the advert says to contact (and usually get the support of) the supervisor before applying.
          A first email is needed, and the portal waits for the supervisor's answer.
optional: contact is invited for questions or an informal chat; the formal application does not depend on it.
none:     nothing about contacting the supervisor, or only an application system.
"""
import re

REQUIRED = re.compile("|".join([
    r"\bmust\s+(?:first\s+)?(?:make\s+(?:direct\s+)?)?contact",
    r"\b(?:are|is)\s+required\s+to\s+contact",
    r"\bcontact\b[^.]{0,90}\b(?:prior\s+to|before)\s+(?:submitting|applying|making|you\s+apply|an\s+application)",
    r"\bprior\s+to\s+(?:applying|submitting|making\s+(?:an|your)\s+application)",
    r"\bbefore\s+(?:submitting|making)\s+(?:an|your)\s+(?:formal\s+)?application",
    r"\b(?:agreement|approval|support|endorsement|consent)\s+(?:of|from)\s+(?:a|the|your)\s+(?:potential\s+|prospective\s+|proposed\s+)?supervisor\b",
    r"\bsupervisor\s+(?:must|needs?\s+to|has\s+to)\s+(?:agree|approve|support|endorse)",
    r"\bcheck\s+your\s+suitability\s+before",
    r"\b(?:identify|secure|find)\s+(?:a|your)\s+(?:potential\s+)?supervisor\s+(?:before|prior)",
]), re.I)

OPTIONAL = re.compile("|".join([
    r"\binformal\s+(?:enquir|discussion|chat|conversation)",
    r"\binitial\s+conversation",
    r"\b(?:encouraged|welcome|invited|free)\s+to\s+(?:contact|get\s+in\s+touch|email|e-mail)",
    r"\bcontact\b[^.]{0,80}\bto\s+(?:informally\s+)?discuss",
    r"\b(?:questions|enquiries)\s+about\s+the\s+(?:project|research|topic)",
    r"\bfurther\s+(?:details|information)\b[^.]{0,80}\bcontact",
    r"\bplease\s+(?:contact|email|e-mail)\b",
    r"\bfor\s+(?:more|further)\s+information\b[^.]{0,40}\b(?:contact|email)",
]), re.I)

LABEL = {
    "required": "The advert says to contact the supervisor before applying: this email goes first, and the portal "
                "waits for their answer.",
    "optional": "Contacting the supervisor is optional (questions or an informal introduction); the portal "
                "application does not depend on it.",
    "none": "The advert says nothing about contacting the supervisor.",
}


def contact_policy(advert: str) -> str:
    text = advert.split("Advert text:", 1)[1] if "Advert text:" in advert else advert
    text = re.sub(r"\s+", " ", text)
    if REQUIRED.search(text):
        return "required"
    if OPTIONAL.search(text):
        return "optional"
    return "none"


def stored_policy(s, pid: int) -> str | None:
    from ariadne.db.models import Position
    p = s.get(Position, pid)
    return p.contact_policy if p else None


def remember(s, pid: int, policy: str):
    from ariadne.db.models import Position
    p = s.get(Position, pid)
    if p is not None:
        p.contact_policy = policy


def promote_required(s, today, read_advert) -> list[int]:
    """Portal-only rows whose advert says the supervisor must be contacted first become 'Email + Portal'.
    Each row is read once (Position.contact_policy). read_advert(p) -> advert text or ''. -> promoted ids"""
    from sqlalchemy import select
    from ariadne.db.models import Position
    out = []
    rows = s.scalars(select(Position).where(Position.closed.is_(False), Position.portal_done.is_(False),
                                            Position.apply_method == "Portal"))
    for p in rows:
        if p.portal_submitted or (p.deadline_date and p.deadline_date < today) or stored_policy(s, p.id):
            continue
        advert = read_advert(p) or ""
        if "Advert text:" not in advert:
            continue                                   # no advert to read: leave it for a later run
        policy = contact_policy(advert)
        remember(s, p.id, policy)
        s.commit()          # one short write per row
        if policy == "required":
            p.apply_method = "Email + Portal"
            p.add_status("Advert says to contact the supervisor before applying: apply method set to "
                         "Email + Portal (first email first, then the portal after their answer).", on=today)
            out.append(p.id)
            s.commit()
    return out
