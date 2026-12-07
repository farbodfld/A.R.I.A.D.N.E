"""Reminder drafts (SOP 20): a short neutral reply in that project's own thread.

Copied from phd-assistant app/outreach/reminder.py; adapted: per user, signed with the user's name, English; a
denied reminder number and a missing thread are remembered through the drafts and notifications themselves
instead of Meta keys. The live check is kept: before a reminder is drafted (and again at Approve), Gmail is asked
whether the supervisor already replied in this thread; such a reply is imported, no reminder is made, and no
reply is drafted to it automatically. A reply about one project does not stop reminders for another project.
"""
from datetime import date

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ariadne.db.models import Draft, EmailMessage, Notification
from ariadne.knowledge.loader import build_context
from ariadne.mail.reminders import DueReminder, reminders_due
from ariadne.onboarding import profile as profile_svc
from ariadne.onboarding import search as search_svc
from ariadne.rules.text_checks import check_outgoing_text, fix_dash_connectors


class ReminderEmail(BaseModel):
    body: str = Field(description="2 to 4 sentences plus greeting and sign-off")


INSTRUCTIONS = """Write reminder number {n} for this PhD enquiry, following SOP 20. It is a reply in the same
thread. Greeting with the supervisor's name if known, then only: whether they had a chance to read the earlier
email, and whether there is any update. No re-pitch, no mention of submitting, no request or offer of a meeting,
call or conversation, no offer of proposals.
2 to 4 sentences. Sign off exactly:
Best regards,
{name}
Never use a dash as a sentence connector."""


def _open_reminder(s: Session, position_id: int) -> bool:
    return bool(s.scalar(select(Draft.id).where(Draft.position_id == position_id, Draft.kind == "reminder",
                                                Draft.status.in_(("pending", "approved"))).limit(1)))


def _denied(s: Session, position_id: int, number: int) -> bool:
    for notes in s.scalars(select(Draft.notes).where(Draft.position_id == position_id, Draft.kind == "reminder",
                                                     Draft.status == "denied")):
        if f"reminder {number}" in (notes or []):
            return True
    return False


def draft_reminder(s: Session, d: DueReminder, llm, today: date) -> Draft | None:
    p = d.position
    if _open_reminder(s, p.id) or _denied(s, p.id, d.number):
        return None
    if not d.thread_id or not d.to:
        text = f"⏰ Reminder {d.number} for {p.title} is due, but the earlier email thread was not found. Reply from Gmail yourself."
        if not s.scalar(select(Notification.id).where(Notification.ref_type == "position", Notification.ref_id == p.id,
                                                      Notification.text == text)):
            s.add(Notification(kind="task", ref_type="position", ref_id=p.id, text=text))
        return None
    last = s.scalars(select(EmailMessage).where(EmailMessage.thread_id == d.thread_id)
                     .order_by(EmailMessage.sent_at.desc())).first()
    subject = (last.subject or p.title) if last else p.title
    if not subject.lower().startswith("re:"):
        subject = f"Re: {subject}"
    prof = profile_svc.data_of(profile_svc.get(s))
    prompt = (f"Project: {p.title} ({p.university})\nSupervisor: {p.supervisor_contact}\nTo: {d.to}\n"
              f"Our last email ({d.last_sent}):\n{(last.body or '')[:2500] if last else ''}")
    s.commit()
    r = llm.complete("reminder_email", prompt, context=build_context("reminder_email", prof, search_svc.get_preferences(s)),
                     instructions=INSTRUCTIONS.format(n=d.number, name=prof.full_name or "[your name]"), output=ReminderEmail)
    body = fix_dash_connectors(r.body)
    issues = [f"{i.kind}: {i.message} [{i.snippet}]" for i in check_outgoing_text(body, prof, outreach=True)]
    draft = Draft(position_id=p.id, kind="reminder", to=d.to, subject=subject, body=body, thread_id=d.thread_id,
                  in_reply_to=last.message_id_header if last else None, attachments=[],
                  notes=[f"reminder {d.number}", f"Last email or reminder: {d.last_sent}"], issues=issues)
    s.add(draft)
    s.flush()
    p.add_status(f"Reminder {d.number} drafted (draft #{draft.id}).", on=today)
    s.add(Notification(kind="email", ref_type="draft", ref_id=draft.id,
                       text=f"⏰ Reminder {d.number} ready: {p.title} ({p.university})\nTo: {d.to}"
                            + "".join(f"\n⚠️ {i}" for i in issues)))
    return draft


def gmail_reply(s: Session, gmail, p, thread_id: str | None, today: date | None = None) -> bool:
    """Has the supervisor answered in THIS thread (straight from Gmail)? A reply that was missed is stored
    (no analysis, no reply drafted) so this project gets no more reminders. Other projects are not affected."""
    if gmail is None or not thread_id or p is None:
        return False
    try:
        ids = gmail.replies_in_thread(thread_id)
    except Exception:
        return False
    if not ids:
        return False
    from ariadne.mail.inbox import _already, _store
    from ariadne.mail.parse import parse_message
    new = 0
    for mid in ids:
        if _already(s, mid):
            continue
        try:
            e = parse_message(gmail.get(mid), gmail.me)
        except Exception:
            continue
        _store(s, e, p, processed=True)
        new += 1
    if new:
        p.add_status("A reply in Gmail had been missed; imported, no reminder for this project.", on=today or date.today())
        s.add(Notification(kind="report", ref_type="position", ref_id=p.id,
                           text=f"⚠️ The supervisor of {p.title} had replied in this thread, but ARIADNE had not seen it. "
                                f"The reply is recorded and no reminder will be sent. Read it in Gmail."))
    return True


def draft_due_reminders(s: Session, llm, today: date, gmail=None) -> list[Draft]:
    out = []
    for d in reminders_due(s, today):
        if gmail_reply(s, gmail, d.position, d.thread_id, today):
            s.commit()
            continue
        draft = draft_reminder(s, d, llm, today)
        if draft:
            out.append(draft)
            s.commit()
    return out
