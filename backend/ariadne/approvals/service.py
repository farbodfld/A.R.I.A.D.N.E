"""Approve, Edit and Deny a draft: the same rules from the web app and from Telegram.

Extracted from phd-assistant app/telegram/bot.py (Bot.approve, Bot.deny, Bot.apply_edit) so both channels share
one implementation. Nothing is sent without the user's Approve of this exact text and these exact files:
- a "missing ..." issue (e.g. the email says a file is attached that is not) blocks Approve;
- an attachment whose document was deleted blocks Approve;
- a reply found in the thread blocks a reminder (Phase 5 hook);
- an approved draft is sent from its Gmail draft when one exists, so edits made in Gmail are kept.
"""
from datetime import date

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ariadne.db.models import Draft, Position
from ariadne.knowledge.loader import build_context
from ariadne.onboarding import profile as profile_svc
from ariadne.onboarding import search as search_svc
from ariadne.outreach import files
from ariadne.outreach.gmail_sync import mark_denied, record_sent, refresh_gmail_draft
from ariadne.outreach.initial import claimed_but_missing
from ariadne.rules.text_checks import check_outgoing_text, fix_dash_connectors

OPEN = ("pending", "approved")
STAGES = [("reply", "Replies to supervisors", "reply"), ("initial", "New first emails", "first email"),
          ("reminder", "Reminders", "reminder")]
STAGE = {k: (title, one) for k, title, one in STAGES}


class ApprovalError(Exception):
    """Shown to the user as it is."""


class EditedEmail(BaseModel):
    subject: str = Field(description="Subject, unchanged unless the instruction asks to change it")
    body: str = Field(description="The full rewritten email")


EDIT_INSTRUCTIONS = """Rewrite this email following the applicant's instruction. Keep everything they did not ask
to change. English. Follow the SOPs. Never use a dash as a sentence connector. Use only verified profile facts.
Keep the greeting and the sign-off."""


def pending(s: Session, kind: str | None = None) -> list[Draft]:
    q = select(Draft).where(Draft.status == "pending").order_by(Draft.id)
    if kind:
        q = q.where(Draft.kind == kind)
    return list(s.scalars(q))


def overview(s: Session) -> list[dict]:
    """Every category with its count (none hidden behind another)."""
    return [{"kind": k, "title": title, "count": len(pending(s, k))} for k, title, _ in STAGES]


def next_stage(s: Session, after: str | None = None) -> str | None:
    keys = [k for k, _, _ in STAGES]
    start = keys.index(after) + 1 if after in keys else 0
    return next((k for k in keys[start:] if pending(s, k)), None)


def blocking_reason(s: Session, d: Draft) -> str | None:
    if d.status not in OPEN:
        return f"draft #{d.id} is already {d.status}."
    blocking = [i for i in (d.issues or []) if str(i).startswith("missing")]
    if blocking:
        return (f"draft #{d.id} was not sent: {blocking[0]}. Upload the file and edit the draft, or change the text "
                f"so it does not claim the attachment.")
    gone = files.missing(s, d.attachments)
    if gone:
        return f"draft #{d.id} was not sent: the attachment {gone[0]} no longer exists."
    return None


def reply_in_thread(s: Session, gmail, d: Draft) -> bool:
    """A reminder must not go out when the supervisor already replied in its thread (checked live in Gmail)."""
    from ariadne.outreach.reminder import gmail_reply
    return gmail_reply(s, gmail, position_of(s, d), d.thread_id)


def approve(s: Session, d: Draft, gmail, store, today: date, via: str = "web") -> str:
    problem = blocking_reason(s, d)
    if problem:
        raise ApprovalError(problem)
    if d.kind == "reminder" and reply_in_thread(s, gmail, d):
        deny(s, d, gmail, today, via)
        raise ApprovalError(f"draft #{d.id} was not sent: {d.to} has already replied. The reminder was withdrawn.")
    if d.gmail_draft_id and gmail.draft_exists(d.gmail_draft_id):
        try:
            msg = gmail.send_draft(d.gmail_draft_id)
        except Exception:
            msg = gmail.sent_in_thread(d.thread_id, 0) if d.thread_id else None   # already sent from Gmail itself
            if not msg:
                raise
    else:
        # A first email whose Gmail draft was deleted (e.g. rewritten): its old thread id points at nothing.
        thread = None if d.kind == "initial" and not d.in_reply_to else d.thread_id
        if thread is None:
            d.thread_id = None
        msg = gmail.send(d.to, d.subject, d.body, thread_id=thread, in_reply_to=d.in_reply_to,
                         attachments=files.materialise(s, store, d.attachments))
    record_sent(s, d, msg, today, via)
    s.commit()
    return f"✅ draft #{d.id} sent to {d.to}"


def deny(s: Session, d: Draft, gmail, today: date, via: str = "web") -> str:
    if d.status not in OPEN:
        raise ApprovalError(f"draft #{d.id} is already {d.status}.")
    if d.gmail_draft_id and gmail is not None:
        try:
            gmail.delete_draft(d.gmail_draft_id)
        except Exception:
            pass                                   # the Gmail copy may already be gone
    mark_denied(s, d, today, via)
    s.commit()
    return f"❌ draft #{d.id} denied. No new draft will be made for it by itself."


def edit(s: Session, d: Draft, text: str, llm, gmail=None, store=None) -> Draft:
    """A full new email (starting with a greeting) replaces the text; anything else is an instruction for the model."""
    if d.status not in OPEN:
        raise ApprovalError(f"draft #{d.id} is already {d.status}.")
    text = (text or "").strip()
    if not text:
        raise ApprovalError("Write the new email, or say what to change.")
    prof = profile_svc.data_of(profile_svc.get(s))
    if text.lower().startswith(("dear ", "hi ", "hello ")):
        subject, body = d.subject, text
    else:
        out = llm.complete("edit_email", f"Instruction from the applicant:\n{text}\n\nSubject: {d.subject}\n\nEmail:\n{d.body}",
                           context=build_context("edit_email", prof, search_svc.get_preferences(s)),
                           instructions=EDIT_INSTRUCTIONS, output=EditedEmail)
        subject, body = (out.subject or d.subject), out.body
    d.subject, d.body = fix_dash_connectors(subject), fix_dash_connectors(body)
    keep = [i for i in (d.issues or []) if str(i).startswith(("recipient", "missing CV", "missing transcripts"))]
    d.issues = keep + [f"{i.kind}: {i.message} [{i.snippet}]" for i in check_outgoing_text(d.body, prof, outreach=d.kind != "reply")] \
        + claimed_but_missing(d.body, d.attachments)
    d.version += 1
    if gmail is not None and store is not None:
        refresh_gmail_draft(s, d, gmail, store)
    s.commit()
    return d


def position_of(s: Session, d: Draft) -> Position | None:
    return s.get(Position, d.position_id) if d.position_id else None
