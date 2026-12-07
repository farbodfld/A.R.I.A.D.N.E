"""The daily outreach step: sync drafts with Gmail, read contact policies, draft first emails, mirror to Gmail.

Copied from phd-assistant app/outreach/run.py; adapted: per user (tenant session, their daily email limit),
English report, refusals recorded on the position.
"""
from dataclasses import dataclass, field
from datetime import date

from sqlalchemy.orm import Session

from ariadne.accounts import settings as user_settings
from ariadne.db.models import Notification, UserTask
from ariadne.llm.client import BudgetExceeded, LLMRefused
from ariadne.outreach.advert import advert_text
from ariadne.outreach.contact import promote_required
from ariadne.outreach.gmail_sync import push_drafts, sync_drafts
from ariadne.outreach.initial import draft_group, group_by_recipient, needs_initial
from ariadne.outreach.reminder import draft_due_reminders


@dataclass
class OutreachReport:
    sent: int = 0
    deleted: int = 0
    reminders: int = 0
    initial: int = 0
    no_email: int = 0
    skipped: int = 0
    refused: int = 0
    waiting: int = 0            # positions left for the next run (budget or daily limit)
    promoted: list = field(default_factory=list)   # Portal rows switched to Email + Portal (contact required)
    pushed: int = 0
    errors: list[str] = field(default_factory=list)

    def summary(self) -> str:
        lines = [f"Emails | {self.initial} first email(s) and {self.reminders} reminder(s) drafted"]
        if self.pushed:
            lines.append(f"{self.pushed} also placed in your Gmail Drafts.")
        if self.sent:
            lines.append(f"{self.sent} email(s) you sent from Gmail were recorded")
        if self.deleted:
            lines.append(f"{self.deleted} draft(s) you deleted in Gmail were treated as denied")
        if self.no_email:
            lines.append(f"{self.no_email} position(s) had no supervisor email address (see your tasks)")
        if self.skipped:
            lines.append(f"{self.skipped} position(s) should not get an email, according to the advert")
        if self.refused:
            lines.append(f"{self.refused} position(s) the model declined to write for (see your tasks)")
        if self.waiting:
            lines.append(f"{self.waiting} position(s) wait for the next run (daily limit or budget)")
        if self.promoted:
            lines.append("These adverts say to contact the supervisor before applying, so they became Email + Portal: "
                         + ", ".join(f"#{i}" for i in self.promoted))
        return "\n".join(lines + [f"⚠️ {e}" for e in self.errors[:5]])


def run_outreach(s: Session, llm, today: date, gmail=None, store=None, fetcher=None, limit: int | None = None) -> OutreachReport:
    r = OutreachReport()
    if gmail is not None:
        try:
            done = sync_drafts(s, gmail, today)
            r.sent, r.deleted = len(done["sent"]), len(done["deleted"])
        except Exception as exc:
            r.errors.append(f"Gmail sync: {type(exc).__name__}: {exc}")
    try:
        r.reminders = len(draft_due_reminders(s, llm, today, gmail=gmail))
    except BudgetExceeded:
        r.errors.append("daily model budget reached; reminders resume next run")
    except Exception as exc:
        s.rollback()
        r.errors.append(f"reminders: {type(exc).__name__}: {exc}")
    try:
        r.promoted = promote_required(s, today, lambda p: advert_text(p, fetcher))
        s.commit()
    except Exception as exc:
        s.rollback()
        r.errors.append(f"contact policy: {type(exc).__name__}: {exc}")

    if limit is None:
        limit = user_settings.get(s).daily_email_limit or None        # 0 = no limit
    groups = group_by_recipient(s, needs_initial(s, today), fetcher)
    for i, ps in enumerate(groups):
        p = ps[0]
        if limit is not None and r.initial >= limit:
            r.waiting = sum(len(g) for g in groups[i:])
            break
        try:
            draft = draft_group(s, ps, llm, today, fetcher)
        except LLMRefused:
            # The model declines this advert. Retrying gives the same answer: record it once, leave it to the user.
            s.rollback()
            for x in ps:
                x.outreach_note = "model declined; write it yourself"
            s.add(UserTask(position_id=p.id, due_on=p.deadline_date,
                           text=f"The model declined to write the first email for {p.title} ({p.university}). "
                                f"Write it yourself if you want to."))
            r.refused += 1
            s.commit()
            continue
        except BudgetExceeded:
            s.rollback()
            r.waiting = sum(len(g) for g in groups[i:])
            r.errors.append("daily model budget reached; first emails resume next run")
            break
        except Exception as exc:
            s.rollback()
            r.errors.append(f"first email for #{p.id}: {type(exc).__name__}: {str(exc)[:150]}")
            continue
        if draft:
            r.initial += 1
        elif str(p.outreach_note or "").startswith("skip"):
            r.skipped += 1
        else:
            r.no_email += 1
        s.commit()

    if gmail is not None and store is not None:
        try:
            r.pushed = push_drafts(s, gmail, store)
        except Exception as exc:
            r.errors.append(f"Gmail drafts: {type(exc).__name__}: {exc}")
    s.add(Notification(kind="report", ref_type="outreach", text=r.summary()))
    s.add(Notification(kind="review", ref_type="outreach", text="review"))     # opens the review in Telegram
    s.commit()
    return r
