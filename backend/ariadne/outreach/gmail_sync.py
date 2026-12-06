"""Every pending draft also lives in the user's Gmail Drafts, so it can be read, edited or sent from Gmail too.
Approve in ARIADNE sends that Gmail draft; a draft sent or deleted in Gmail is noticed and recorded.

Copied from phd-assistant app/outreach/gmail_sync.py; adapted: the Gmail draft reference is a column on the draft
(not Meta), attachments are the user's encrypted documents (decrypted only to build the Gmail draft), a group's
positions come from Draft.position_ids, and a denied first email is remembered on the position.
"""
import calendar
from datetime import date, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from ariadne.core.storage import BlobStore
from ariadne.db.models import Draft, EmailMessage, Position
from ariadne.outreach import files


def push_drafts(s: Session, gmail, store: BlobStore) -> int:
    """Create a Gmail draft for each pending draft that does not have one yet (also after it was deleted or
    rewritten: the reference is cleared then, so it is recreated on the next run or start)."""
    n = 0
    for d in s.scalars(select(Draft).where(Draft.status == "pending", Draft.gmail_draft_id.is_(None))):
        if not d.to or files.missing(s, d.attachments):
            continue
        ref = gmail.create_draft(d.to, d.subject, d.body, thread_id=d.thread_id, in_reply_to=d.in_reply_to,
                                 attachments=files.materialise(s, store, d.attachments))
        if not d.thread_id:
            d.thread_id = ref["thread"]
        d.gmail_draft_id = ref["draft"]
        s.commit()
        n += 1
    return n


def refresh_gmail_draft(s: Session, d: Draft, gmail, store: BlobStore):
    """Keep Gmail Drafts in step after an edit: delete the old Gmail draft and make a new one."""
    if d.gmail_draft_id:
        gmail.delete_draft(d.gmail_draft_id)
        d.gmail_draft_id = None
        if d.kind == "initial" and not d.in_reply_to:
            d.thread_id = None                 # a first email's new Gmail draft starts its own thread
    if d.status == "pending" and not files.missing(s, d.attachments):
        ref = gmail.create_draft(d.to, d.subject, d.body, thread_id=d.thread_id, in_reply_to=d.in_reply_to,
                                 attachments=files.materialise(s, store, d.attachments))
        d.gmail_draft_id = ref["draft"]
        if not d.thread_id:
            d.thread_id = ref["thread"]


def reminder_number(d: Draft) -> int | None:
    for note in d.notes or []:
        if str(note).startswith("reminder "):
            try:
                return int(str(note).split()[1])
            except (IndexError, ValueError):
                return None
    return None


def record_sent(s: Session, d: Draft, message_id: str, today: date, via: str = "web"):
    """The draft went out: mark it and write it on the position (every position of a group email)."""
    d.status, d.sent_gmail_id, d.decided_via = "sent", message_id, d.decided_via or via
    p = s.get(Position, d.position_id) if d.position_id else None
    if not p:
        return
    stamp = today.isoformat()
    ids = d.all_position_ids
    if d.kind == "initial":
        for pid in ids:
            x = s.get(Position, pid)
            if not x:
                continue
            x.email_done, x.email_sent = True, x.email_sent or stamp
            x.add_status(f"First email sent to {d.to}" + (" (one email about several projects)." if len(ids) > 1 else "."),
                         on=today)
            if d.thread_id:
                # every row gets the thread, so reminders and replies find it
                s.add(EmailMessage(position_id=pid, direction="out", thread_id=d.thread_id,
                                   gmail_id=message_id if pid == d.position_id else f"{message_id}#{pid}",
                                   subject=d.subject, sender="me", recipients=d.to, processed=True,
                                   sent_at=datetime.combine(today, datetime.min.time()), body=d.body))
    elif d.kind == "reminder":
        for field in ("reminder_1", "reminder_2", "reminder_3", "reminder_4"):
            if not getattr(p, field, None):
                setattr(p, field, stamp)
                break
        p.add_status("Reminder sent.", on=today)
    else:
        p.add_status(f"Reply sent to {d.to}.", on=today)


def mark_denied(s: Session, d: Draft, today: date, via: str = "web"):
    """The user said no: never draft the same email again by itself."""
    d.status, d.decided_via = "denied", via
    if d.kind == "initial":
        for pid in d.all_position_ids:
            x = s.get(Position, pid)
            if x:
                x.outreach_note = "denied by you"
                x.add_status("First email draft denied; no new draft unless you ask.", on=today)
    elif d.kind == "reminder" and d.position_id:
        p = s.get(Position, d.position_id)
        if p:
            p.add_status(f"Reminder {reminder_number(d) or 1} draft denied.", on=today)


def _ms(d: Draft) -> int:
    return calendar.timegm(d.created_at.timetuple()) * 1000 if d.created_at else 0


def sync_drafts(s: Session, gmail, today: date) -> dict:
    """Record drafts the user sent from Gmail, and treat drafts deleted in Gmail as denied."""
    sent, gone = [], []
    for d in s.scalars(select(Draft).where(Draft.status.in_(("pending", "approved")), Draft.gmail_draft_id.is_not(None))):
        msg = gmail.sent_in_thread(d.thread_id, _ms(d)) if d.thread_id else None
        if msg:
            record_sent(s, d, msg, today, via="gmail")
            sent.append(d.id)
        elif not gmail.draft_exists(d.gmail_draft_id):
            mark_denied(s, d, today, via="gmail")
            gone.append(d.id)
        s.commit()
    return {"sent": sent, "deleted": gone}
