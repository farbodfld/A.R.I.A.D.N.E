"""Inbox processing: backfill history, then check at the user's times.

Copied from phd-assistant app/mail/inbox.py; adapted: per user (tenant session, their Gmail, their last check
time on UserSettings), English, reply attachments are the user's documents, the user's name signs replies.
The rules learned there are kept:
- our own sent mail is stored before incoming mail, so a reply we already sent means no duplicate draft;
- the last few days are always re-read (a late or mislabelled reply is not missed); stored mail is skipped by id;
- auto replies (out of office) are stored but never count as replies;
- the history is continuous: a backfill imports past threads, and the first live check starts where it ended;
- an email that failed analysis stays unprocessed and is retried next time.
"""
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from ariadne.accounts import settings as user_settings
from ariadne.db.models import Draft, EmailMessage, Insight, Notification, Position, UserTask
from ariadne.knowledge.loader import build_context
from ariadne.mail.analysis import EmailAnalysis, Relevance, analyse_instructions, relevance_instructions
from ariadne.mail.matching import match_by_university, match_position, relevance, remember_contact
from ariadne.mail.parse import ParsedEmail, parse_message
from ariadne.onboarding import profile as profile_svc
from ariadne.onboarding import search as search_svc
from ariadne.outreach import files
from ariadne.rules.text_checks import check_outgoing_text, fix_dash_connectors

LOOKBACK_DAYS = 5          # every check re-reads at least this many days
UTC = timezone.utc


@dataclass
class InboxReport:
    fetched: int = 0
    stored: int = 0
    analysed: int = 0
    skipped: int = 0
    drafts: int = 0
    closed: list[str] = field(default_factory=list)
    items: list[str] = field(default_factory=list)          # one line per analysed email
    errors: list[str] = field(default_factory=list)

    def summary(self) -> str:
        if not self.analysed and not self.errors:
            return "Inbox: no new PhD email."
        lines = [f"Inbox: {self.analysed} new PhD email(s)" + (f", {self.drafts} reply draft(s) ready" if self.drafts else "")]
        lines += [f"• {x}" for x in self.items]
        if self.closed:
            lines.append("Closed after a rejection: " + "; ".join(self.closed))
        return "\n".join(lines + [f"⚠️ {e}" for e in self.errors[:5]])


def _store(s: Session, e: ParsedEmail, position: Position | None, processed: bool) -> EmailMessage:
    row = EmailMessage(gmail_id=e.gmail_id, thread_id=e.thread_id, position_id=position.id if position else None,
                       direction=e.direction, sender=e.sender, recipients=", ".join(e.to + e.cc),
                       subject=e.subject, sent_at=e.sent_at, body=e.body, message_id_header=e.message_id,
                       processed=processed)
    s.add(row)
    s.flush()
    return row


def _already(s: Session, gmail_id: str) -> bool:
    return s.scalar(select(EmailMessage.id).where(EmailMessage.gmail_id == gmail_id)) is not None


def _profile(s: Session):
    return profile_svc.data_of(profile_svc.get(s))


# ------------------------------------------------------------------ backfill
def _is_relevant(s: Session, llm, e: ParsedEmail) -> bool:
    """When the model cannot decide, keep the thread: losing a real email is worse than storing noise."""
    from ariadne.llm.client import LLMOutputError
    prof = _profile(s)
    try:
        v = llm.complete("email_relevance", f"From: {e.sender_name} <{e.sender}>\nTo: {', '.join(e.to)}\n"
                         f"Subject: {e.subject}\n\n{e.body[:1500]}", context=build_context("email_relevance"),
                         instructions=relevance_instructions([x.institution for x in prof.education]), output=Relevance)
    except LLMOutputError:
        return True
    return v.relevant


def backfill(s: Session, gmail, since: date, llm=None, progress=lambda *_: None) -> InboxReport:
    """Import past PhD conversations, thread by thread, without analysing them.

    A thread is kept when it matches a position or a known contact; other university threads are screened once by
    the cheap model (newsletters, Wi-Fi, job applications are dropped). Nothing is drafted or sent."""
    r = InboxReport()
    q = f"after:{since:%Y/%m/%d} (from:ac.uk OR to:ac.uk OR from:edu OR to:edu)"
    ids = [i for i in gmail.search(q) if not _already(s, i)]
    progress(f"{len(ids)} new candidate messages")
    threads: dict[str, list[ParsedEmail]] = {}
    for mid in ids:
        e = parse_message(gmail.get(mid), gmail.me)
        threads.setdefault(e.thread_id, []).append(e)
    r.fetched = len(ids)
    for msgs in threads.values():
        msgs.sort(key=lambda m: m.sent_at)
        kinds = {relevance(s, m) for m in msgs}
        if kinds == {"skip"}:
            r.skipped += len(msgs)
            continue
        p = next((x for x in (match_position(s, m) for m in msgs) if x), None)
        if p is None and "known" not in kinds:
            first_in = next((m for m in msgs if m.direction == "in"), msgs[0])
            if llm is not None and not _is_relevant(s, llm, first_in):
                r.skipped += len(msgs)
                continue
            p = next((x for x in (match_by_university(s, m) for m in msgs) if x), None)
        for m in msgs:
            if p:
                remember_contact(s, p, m)
            row = _store(s, m, p, processed=True)
            if m.auto_reply:
                row.category = "auto_reply"
            r.stored += 1
        s.commit()
    return r


# ------------------------------------------------------------------ analysis
def _thread_history(s: Session, thread_id: str, exclude: str, limit: int = 4) -> str:
    rows = list(s.scalars(select(EmailMessage).where(EmailMessage.thread_id == thread_id,
                                                     EmailMessage.gmail_id != exclude)
                          .order_by(EmailMessage.sent_at)))[-limit:]
    return "\n\n".join(f"[{r.sent_at:%Y-%m-%d}] {'Applicant' if r.direction == 'out' else r.sender}:\n{(r.body or '')[:1500]}"
                       for r in rows) or "(none)"


def _prompt(s: Session, e: ParsedEmail, p: Position | None) -> str:
    if p:
        pos = (f"Title: {p.title}\nUniversity: {p.university}\nSupervisor/contact: {p.supervisor_contact}\n"
               f"Deadline: {p.deadline_text}\nApply method: {p.apply_method}\nClosed: {p.closed}\n"
               f"Status history: {(p.status or '')[:800]}")
    else:
        pos = "No matching position is tracked."
    return (f"## Position\n{pos}\n\n## Earlier messages in this thread\n{_thread_history(s, e.thread_id, e.gmail_id)}\n\n"
            f"## NEW email\nFrom: {e.sender_name} <{e.sender}>\nDate: {e.sent_at:%Y-%m-%d %H:%M}\n"
            f"Subject: {e.subject}\n\n{e.body}")


def write_for_reply(s: Session, p: Position | None, kind: str, llm, notes: list[str], issues: list[str]) -> dict | None:
    """A statement or proposal written for this project, as an attachment (shown to the user before Approve)."""
    if not (p and llm):
        issues.append(f"missing {kind}: the reply says a {kind} is attached, but the email is not linked to a "
                      f"position. Upload yours on the position and edit the reply, or remove the sentence.")
        return None
    from ariadne.core.storage import get_store
    from ariadne.outreach.advert import advert_text
    from ariadne.outreach.documents import write_document
    doc = write_document(s, get_store(), p, kind, llm, advert_text(p))
    notes.extend(doc.notes)
    issues.extend(doc.issues)
    return doc.ref


def reply_attachments(s: Session, p: Position | None, wanted: list[str], llm=None,
                      notes: list[str] | None = None, issues: list[str] | None = None) -> list[dict]:
    """Real files for what a reply says is attached: the user's own documents, and a statement or proposal
    written for this project."""
    notes = notes if notes is not None else []
    issues = issues if issues is not None else []
    out: list[dict] = []
    if "cv" in wanted:
        cv = files.cv(s)
        out += [cv] if cv else []
    if "transcripts" in wanted:
        out += files.transcripts(s)
    if "certificates" in wanted:
        out += files.certificates(s)
    for kind in ("statement", "proposal"):
        if kind in wanted:
            doc = write_for_reply(s, p, kind, llm, notes, issues)
            if doc:
                out.append(doc)
    return out


def apply_analysis(s: Session, row: EmailMessage, e: ParsedEmail, p: Position | None, a: EmailAnalysis,
                   today: date, llm=None) -> Draft | None:
    from ariadne.outreach.initial import claimed_but_missing
    row.category, row.summary, row.processed = a.category, a.summary, True
    title = p.title if p else e.subject
    if p:
        if a.close_position:
            p.closed = True
            p.add_status(f"CLOSED: {a.close_reason or a.status_note} ({e.sender_name})", today)
        else:
            p.add_status(f"{a.category} reply from {e.sender_name}: {a.status_note}", today)
        if a.new_apply_method:
            p.apply_method = a.new_apply_method
            if "Portal" in a.new_apply_method:      # Phase 7: a pack is prepared in the next morning run
                p.portal_invited_on = today
    for ins in a.insights:
        scope_value = (p.title if (ins.scope_type == "position" and p) else ins.scope_value)[:120]
        s.add(Insight(scope_type=ins.scope_type, scope_value=scope_value, text=ins.text, source="email",
                      source_ref=e.sender_name, learned_on=e.sent_at.date()))
    for t in a.user_tasks:
        s.add(UserTask(position_id=p.id if p else None, text=t, due_on=p.deadline_date if p else None))

    draft = None
    if a.needs_reply and a.reply_body:
        body = fix_dash_connectors(a.reply_body)
        issues = [f"{i.kind}: {i.message} [{i.snippet}]" for i in check_outgoing_text(body, _profile(s))]
        notes = list(a.reply_notes)
        attached = reply_attachments(s, p, a.attach, llm=llm, notes=notes, issues=issues)
        issues += claimed_but_missing(body, attached)
        subject = e.subject if e.subject.lower().startswith("re:") else f"Re: {e.subject}"
        draft = Draft(position_id=p.id if p else None, reply_to_email_id=row.id, kind="reply", to=e.sender,
                      subject=subject, body=body, thread_id=e.thread_id, in_reply_to=e.message_id,
                      attachments=attached, notes=notes, issues=issues)
        s.add(draft)
        s.flush()

    lines = [f"📧 {e.sender_name}: {title}", f"Category: {a.category}", a.summary]
    if a.close_position:
        lines.append("🔒 This position was closed.")
    if a.new_apply_method:
        lines.append(f"↪️ Apply method changed to {a.new_apply_method}.")
    lines += [f"✅ For you: {t}" for t in a.user_tasks]
    if draft:
        lines.append("✍️ A reply draft is ready.")
    s.add(Notification(kind="email", text="\n".join(lines), ref_type="draft" if draft else "email",
                       ref_id=draft.id if draft else row.id))
    return draft


def _analyse(s: Session, llm, e: ParsedEmail, p: Position | None) -> EmailAnalysis:
    prof = _profile(s)
    return llm.complete("analyse_email", _prompt(s, e, p),
                        context=build_context("analyse_email", prof, search_svc.get_preferences(s)),
                        instructions=analyse_instructions(prof.full_name), output=EmailAnalysis)


def _item(e: ParsedEmail, p: Position | None, a: EmailAnalysis) -> str:
    return f"{e.sender_name} ({a.category}): {p.title if p else e.subject}"


def check_inbox(s: Session, gmail, llm, now: datetime | None = None, lookback_days: int = LOOKBACK_DAYS) -> InboxReport:
    now = now or datetime.now(UTC)
    if now.tzinfo is None:
        now = now.replace(tzinfo=UTC)
    r = InboxReport()
    st = user_settings.get(s)
    window = now - timedelta(days=lookback_days)
    last = st.last_inbox_check.replace(tzinfo=UTC) if st.last_inbox_check and st.last_inbox_check.tzinfo is None \
        else st.last_inbox_check
    since = min(last, window) if last else window
    since -= timedelta(minutes=10)                      # overlap; duplicates are skipped by gmail_id
    ids = gmail.search(f"after:{int(since.timestamp())} -in:drafts -in:chats")
    # Parse everything first and handle our own sent mail before incoming mail, so a reply already sent
    # (from Gmail itself) is known when the supervisor's email is analysed: no duplicate draft.
    new = []
    for mid in ids:
        r.fetched += 1
        if _already(s, mid):
            continue
        new.append(parse_message(gmail.get(mid), gmail.me))
    new.sort(key=lambda e: (e.direction != "out", e.sent_at or datetime.min.replace(tzinfo=UTC)))
    for e in new:
        s.commit()                                      # no long open write while the model works
        kind = relevance(s, e)
        if kind == "skip":
            r.skipped += 1
            continue
        if kind == "academic" and e.direction == "in":
            if not _is_relevant(s, llm, e):
                r.skipped += 1
                continue
        p = match_position(s, e) or (match_by_university(s, e) if e.direction == "in" else None)
        if p:
            remember_contact(s, p, e)
        row = _store(s, e, p, processed=(e.direction == "out" or e.auto_reply))
        r.stored += 1
        if e.auto_reply:
            row.category = "auto_reply"
        if e.direction == "out" or e.auto_reply:
            continue
        s.commit()
        try:
            a = _analyse(s, llm, e, p)
        except Exception as exc:                        # keep going; the email stays unprocessed for the next run
            r.errors.append(f"{e.subject}: {type(exc).__name__}")
            continue
        r.analysed += 1
        if answered(s, e):                             # we already replied in this thread after this email
            a.needs_reply, a.reply_body = False, None
        if apply_analysis(s, row, e, p, a, now.date(), llm=llm):
            r.drafts += 1
        r.items.append(_item(e, p, a))
        if a.close_position and p:
            r.closed.append(p.title)
    st.last_inbox_check = now
    s.commit()
    return r


def answered(s: Session, e: ParsedEmail) -> bool:
    """True when we already sent something in this thread after this email (no reply draft needed)."""
    if not e.thread_id or not e.sent_at:
        return False
    return s.scalar(select(EmailMessage.id).where(EmailMessage.thread_id == e.thread_id,
                                                  EmailMessage.direction == "out",
                                                  EmailMessage.sent_at > e.sent_at)) is not None


def retry_unprocessed(s: Session, gmail, llm, today: date, r: InboxReport | None = None) -> int:
    """Re-analyse incoming emails whose analysis failed last time."""
    n = 0
    rows = list(s.scalars(select(EmailMessage).where(EmailMessage.processed.is_(False), EmailMessage.direction == "in")))
    for row in rows:
        e = parse_message(gmail.get(row.gmail_id), gmail.me)
        p = s.get(Position, row.position_id) if row.position_id else None
        s.commit()
        try:
            a = _analyse(s, llm, e, p)
        except Exception as exc:
            if r is not None:
                r.errors.append(f"{e.subject}: {type(exc).__name__} (will retry)")
            continue
        if answered(s, e):
            a.needs_reply, a.reply_body = False, None
        d = apply_analysis(s, row, e, p, a, today, llm=llm)
        if r is not None:
            r.analysed += 1
            r.drafts += 1 if d else 0
            r.items.append(_item(e, p, a))
        n += 1
    return n
