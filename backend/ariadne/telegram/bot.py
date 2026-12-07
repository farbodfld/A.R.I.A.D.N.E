"""ARIADNE's Telegram bot: one bot per install, many users. Each chat is linked to one account (/start CODE from
the web app) and only ever sees that account's drafts, positions and reports.

Adapted from phd-assistant app/telegram/bot.py: the same guided review (replies, first emails, reminders; every
category with its count, jump to any; a stage is checked against the database and Gmail before moving on), the
same Approve / Edit / Deny with a confirmation before "Approve all", a Reply to a draft's message edits it,
"#27" shows draft 27. Changed: many users (chat -> user, tenant sessions), English, Away mode, the approval rules
come from ariadne.approvals.service (shared with the web app). Portals, chat and backfill arrive in later phases.
"""
import logging
import re
import time
from datetime import date

from sqlalchemy import func, select

from ariadne.accounts import settings as user_settings
from ariadne.approvals import service
from ariadne.approvals.service import ApprovalError, STAGE, STAGES
from ariadne.core.timeutil import utcnow
from ariadne.db.models import AppMeta, Draft, Notification, Position, TelegramLink, TelegramMessage, UserTask
from ariadne.db.tenancy import system_session, tenant_session
from ariadne.discovery.runs import local_today
from ariadne.llm.client import BudgetExceeded, budget_for, spent_today
from ariadne.notify.router import telegram_active
from ariadne.outreach.gmail_sync import reminder_number, sync_drafts
from ariadne.telegram import linking
from ariadne.telegram.api import TelegramAPI
from ariadne.telegram.fmt import bold, esc, lines, quote

log = logging.getLogger("telegram")
COMMANDS = [("drafts", "Review drafts, category by category"), ("status", "Positions, drafts, today's cost"),
            ("tasks", "Things only you can do"), ("show", "Show a draft: /show 27"),
            ("away", "Send everything here while you are away"), ("back", "Back at the computer: web app again"),
            ("backfill", "Import past PhD email: /backfill 2026-09-01"),
            ("portals", "Portal packs ready and to choose"), ("done", "Record a portal Submit: /done 301 REF123"),
            ("skip", "Not applying through this portal: /skip 301"),
            ("resume", "Go on with today's work after a step failed"), ("newchat", "Start a new conversation"),
            ("cancel", "Cancel an edit"), ("unlink", "Unlink this chat from ARIADNE"), ("help", "Help")]
HELP = ("I am ARIADNE. I show you every email before it is sent: ✅ Approve sends it, ✏️ Edit changes it, ❌ Deny drops it.\n"
        "To change a draft, press Edit and send the new email (starting with Dear) or say what to change, "
        "e.g. \"make it shorter\". You can also Reply to a draft's message.\n\n"
        "/drafts review drafts\n/show 27 show draft 27 (or just send #27)\n/status where things stand\n/tasks your tasks\n"
        "/away I am away: send everything here\n/back I am at the computer again\n/backfill 2026-09-01 import past PhD email "
        "from that date (no replies are drafted for it)\n/portals portal packs\n/done 301 REF123 record that you pressed "
        "Submit\n/skip 301 not applying through that portal\n/resume go on after a step failed\n/newchat start a new "
        "conversation\n/cancel cancel an edit\n/unlink unlink this chat\n\nAnything else you write goes to the "
        "assistant: ask about positions, emails and deadlines, or ask it to prepare things.")
OPEN = service.OPEN


def uid_of(s) -> int:
    from ariadne.db.tenancy import current_tenant
    return current_tenant(s)


def _rows(d: Draft):
    return [[("✅ Approve", f"a:{d.id}"), ("✏️ Edit", f"e:{d.id}"), ("❌ Deny", f"d:{d.id}")]]


def render(s, d: Draft, position_in_stage: str = "") -> tuple[str, str]:
    """-> (header, the email). Telegram HTML."""
    p = service.position_of(s, d)
    title = STAGE.get(d.kind, (d.kind, d.kind))[1].capitalize()
    if d.kind == "reminder" and reminder_number(d):
        title += f" {reminder_number(d)}"
    head = [bold(f"✉️ {title} {position_in_stage} · draft #{d.id}".replace("  ", " "))]
    if d.version > 1:
        head.append(esc(f"Version {d.version} (edited)"))
    if p:
        head.append(esc(f"Position: {p.title} ({p.university})"))
        extra = [f"Deadline: {p.deadline_date.isoformat()}" if p.deadline_date else "",
                 f"Score: {p.score}" if d.kind == "initial" and p.score else ""]
        if any(extra):
            head.append(esc(" · ".join(x for x in extra if x)))
    head.append(esc(f"To: {d.to}"))
    head.append(esc(f"Subject: {d.subject}"))
    if d.attachments:
        head.append(esc("Attached: " + ", ".join(a.get("name", "?") for a in d.attachments)))
    notes = [n for n in (d.notes or []) if not str(n).startswith("reminder ")]
    if notes:
        head.append(bold("Notes:"))
        head += [esc(f"• {n}") for n in notes]
    head += [esc(f"⚠️ {i}") for i in (d.issues or [])]
    return "\n".join(head), quote(d.body)


class Bot:
    def __init__(self, api: TelegramAPI, gmail_factory=None, llm_factory=None, store_factory=None, sleep=time.sleep):
        self.api = api
        self._gmail_factory = gmail_factory
        self._llm_factory = llm_factory
        self._store_factory = store_factory
        self._sleep = sleep

    # ------------------------------------------------------------------ helpers
    def gmail(self, uid: int):
        if self._gmail_factory is None:
            from ariadne.mail.gmail import GmailClient
            self._gmail_factory = lambda u: GmailClient(u)
        return self._gmail_factory(uid)

    def llm(self, uid: int):
        if self._llm_factory is None:
            from ariadne.llm.client import LLMClient
            self._llm_factory = lambda u: LLMClient(u)
        return self._llm_factory(uid)

    def store(self):
        if self._store_factory is None:
            from ariadne.core.storage import get_store
            self._store_factory = get_store
        return self._store_factory()

    def today(self, s) -> date:
        return local_today(user_settings.get(s).timezone)

    def say(self, chat: int, html: str, rows=None, s=None, draft_id: int | None = None) -> int:
        mid = self.api.send(chat, html, rows)
        if s is not None and (draft_id or rows):
            s.add(TelegramMessage(chat_id=chat, message_id=mid, draft_id=draft_id, has_buttons=bool(rows)))
            s.commit()
        return mid

    def tell(self, chat: int, text: str, rows=None, s=None) -> int:
        return self.say(chat, lines(text), rows, s)

    def link(self, s) -> TelegramLink:
        return linking.get(s)

    def show_draft(self, s, chat: int, d: Draft, position_in_stage: str = "", prefix: str = ""):
        head, body = render(s, d, position_in_stage)
        if prefix:
            head = prefix + "\n\n" + head
        text = head + "\n\n" + body
        if len(text) > 3900:                        # header and email as two messages
            self.say(chat, head)
            if len(body) > 3900:                    # a quote block must not be cut in the middle
                body = quote(d.body[:3400] + "\n[...]") + "\n" + esc("The full text is in the web app and in Gmail Drafts.")
            self.say(chat, body, _rows(d), s, d.id)
        else:
            self.say(chat, text, _rows(d), s, d.id)
        self.send_written_docs(s, chat, d)

    def send_written_docs(self, s, chat: int, d: Draft):
        """Statements and proposals ARIADNE wrote for this email, sent as files to read before Approve (copied from
        phd-assistant). A Reply to the file with an instruction about it makes a new version."""
        from ariadne.approvals.service import written_attachments
        from ariadne.onboarding import documents as docs
        for doc in written_attachments(s, d):
            try:
                _, data = docs.read(s, self.store(), doc.id)
                mid = self.api.send_file(chat, doc.filename, data, caption=f"#{d.id} · {doc.filename} (attached to this email)")
            except Exception as exc:
                log.warning("could not send %s: %s", doc.filename, exc)
                continue
            if mid:
                s.add(TelegramMessage(chat_id=chat, message_id=mid, draft_id=d.id, has_buttons=False))
        s.commit()

    def _close_buttons(self, s, chat: int, draft_id: int):
        for m in s.scalars(select(TelegramMessage).where(TelegramMessage.draft_id == draft_id,
                                                         TelegramMessage.has_buttons.is_(True))):
            self.api.edit_buttons(chat, m.message_id)
            m.has_buttons = False
        s.commit()

    # ------------------------------------------------------------------ stages
    def offer_review(self, s, chat: int):
        """Every category with its count, then a start button and a jump to any category."""
        stage = service.next_stage(s)
        if stage is None:
            self.tell(chat, "✅ No draft is waiting for you.")
            return
        out = [bold("📬 Emails are ready. We go through them in this order:")]
        out += [esc(f"{i}. {c['title']}: {c['count']}") for i, c in enumerate(service.overview(s), 1)]
        out.append(esc(f"Start with \"{STAGE[stage][0]}\", or jump to a category:"))
        jump = [(f"{one} ({len(service.pending(s, k))})", f"stage:{k}") for k, _, one in STAGES if service.pending(s, k)]
        self.say(chat, "\n".join(out), [[("▶️ Start", f"stage:{stage}"), ("Later", "later")], jump], s)

    def present_stage(self, s, chat: int, stage: str):
        drafts = service.pending(s, stage)
        if not drafts:
            return self.finish_stage(s, chat, None, stage)
        link = self.link(s)
        link.stage = stage
        s.commit()
        title, _ = STAGE[stage]
        self.say(chat, bold(f"📌 {title}: {len(drafts)}") + "\n" +
                 esc("Approve, Edit or Deny each one. When you are done, tell me and I will check."))
        total = len(drafts)
        for i, d in enumerate(drafts, 1):
            self.show_draft(s, chat, d, f"{i} of {total}")
        rows = [[("✅ Done with this category", f"done:{stage}")]]
        if total >= 2:
            rows.insert(0, [(f"✅ Approve all {total}", f"all:{stage}")])
        self.say(chat, bold(f"End of {title}") + "\n" + esc("When you have looked at all of them:"), rows, s)

    def finish_stage(self, s, chat: int, uid: int | None, stage: str):
        """Check the database and Gmail; move on only when nothing is left in this stage."""
        try:
            if uid is not None:
                sync_drafts(s, self.gmail(uid), self.today(s))   # sent or deleted in Gmail since
        except Exception as exc:
            log.warning("Gmail check failed: %s", type(exc).__name__)
        left = service.pending(s, stage)
        title = STAGE[stage][0]
        if left:
            out = [bold(f"⏳ {len(left)} left in {title}:")] + [esc(f"• draft #{d.id} to {d.to}") for d in left]
            rows = [[("🔁 Show them again", f"stage:{stage}")]]
            nxt = service.next_stage(s, stage)
            if nxt:      # undecided drafts must not hide the next category
                rows.append([(f"⏭ Go to {STAGE[nxt][0]} ({len(service.pending(s, nxt))})", f"stage:{nxt}")])
            self.say(chat, "\n".join(out), rows, s)
            return
        nxt = service.next_stage(s, stage)
        if nxt:
            self.say(chat, bold(f"✅ {title}: done.") + "\n" +
                     esc(f"Nothing left in Gmail either. Next: {STAGE[nxt][0]} ({len(service.pending(s, nxt))}). Ready?"),
                     [[("▶️ Go", f"stage:{nxt}"), ("Later", "later")]], s)
        else:
            self.link(s).stage = None
            s.commit()
            self.say(chat, bold(f"✅ {title}: done. All emails are reviewed."))

    # ------------------------------------------------------------------ outbox
    def flush_user(self, s, chat: int) -> int:
        """Send this user's new notifications, in order, one message each. Drafts are not pushed one by one:
        a 'review' notification (end of an outreach run) opens the review."""
        if not telegram_active(s):
            return 0
        sent = 0
        for n in list(s.scalars(select(Notification).where(Notification.sent_at.is_(None)).order_by(Notification.id))):
            n.sent_at = utcnow()
            s.commit()
            if n.ref_type == "draft" or n.kind == "email":
                continue                            # shown in the review
            if n.kind == "review":
                self.offer_review(s, chat)
            else:
                self.tell(chat, n.text)
            sent += 1
        return sent

    def flush(self) -> int:
        with system_session() as s:
            chats = linking.linked_users(s)
        n = 0
        for uid, chat in chats:
            try:
                with tenant_session(uid) as s:
                    n += self.flush_user(s, chat)
            except Exception:
                log.exception("flush failed for a user")
        return n

    # ------------------------------------------------------------------ portals (copied from phd-assistant, adapted)
    def show_pack(self, s, chat: int, p: Position, prefix: str = ""):
        """The portal card: what the application needs, and how to start it in the user's portal option."""
        from ariadne.portal.queue import state
        from ariadne.portal.run import how_to_start
        pa = state(s, p.id)
        d = (pa.pack if pa else None) or {}
        dl = d.get("deadline") or {}
        days = dl.get("days_left")
        when = (dl.get("date") or "rolling") + (f" ({days} days left)" + (" ⚠️" if days <= 3 else "") if days is not None else "")
        head = [bold(f"🗂 Portal #{p.id}"), esc(p.title), esc(f"University: {p.university or ''}")]
        if p.supervisor_contact:
            head.append(esc(f"Supervisor: {p.supervisor_contact}"))
        head.append(esc(f"Deadline: {when} · score {p.score}"))
        cap = d.get("programme_cap")
        if cap:
            done = ", ".join(f"#{i}" for i in cap["submitted"]) or "none"
            head.append(esc(f"Programme cap: {cap['name']}, at most {cap['max']}. Submitted: {done}")
                        + (" ⛔️ full" if cap["full"] else ""))
        hist = d.get("contact_history") or []
        if hist:
            last = hist[-1]
            head.append(esc(f"Last contact: {last['date']} {'their reply' if last['direction'] == 'in' else 'our email'}: "
                            f"{last['about'][:120]}"))
        files = ", ".join(f["file"].split("/")[-1] for f in d.get("files") or []) or "none"
        head.append(esc(f"Files in the pack: {files}"))
        if p.link:
            head.append(esc(f"🔗 Advert: {p.link}"))
        head += [esc(f"⚠️ {i}") for i in (pa.issues if pa else []) or []]
        head.append(esc("To start: " + how_to_start(s, p.id)))
        head.append(esc(f"After Submit, send: /done {p.id} <reference>"))
        rows = [[("📎 Pack", f"pf:{p.id}"), ("⏭ Not applying", f"px:{p.id}")]]
        self.say(chat, (prefix + "\n\n" if prefix else "") + "\n".join(head), rows, s)

    def present_portals(self, s, chat: int):
        from ariadne.portal.queue import candidates, packed
        today = self.today(s)
        ready, picks = packed(s, today), candidates(s, today)
        if not ready and not picks:
            self.tell(chat, "✅ No portal is waiting.")
            return
        self.say(chat, bold(f"🗂 Portals: {len(ready)} ready") + "\n" +
                 esc("You press Submit yourself, then send /done <number> <reference> here."))
        for p in ready:
            self.show_pack(s, chat, p)
        if picks:
            lines = [bold(f"📦 Other portals ({len(picks)}, by deadline):")]
            for p in picks[:10]:
                when = p.deadline_date.isoformat() if p.deadline_date else "rolling"
                lines.append(esc(f"#{p.id} · {when} · score {p.score} · {p.title[:70]} ({(p.university or '')[:30]})"))
            lines.append(esc("Press one to prepare its pack (no cost)."))
            rows, row = [], []
            for p in picks[:10]:
                row.append((f"📦 #{p.id}", f"pp:{p.id}"))
                if len(row) == 3:
                    rows.append(row)
                    row = []
            if row:
                rows.append(row)
            self.say(chat, "\n".join(lines), rows, s)

    def portal_done(self, s, chat: int, pid: int, reference: str | None = None):
        from ariadne.portal.submitted import ingest, record_submission
        p = s.get(Position, pid)
        if p is None:
            self.tell(chat, f"Position #{pid} was not found.")
            return
        if p.portal_done:                         # already recorded: only bring in files added since
            sub = ingest(s, self.store(), p, self.today(s))
            s.commit()
            got = f"New files recorded: {', '.join(sub.files)}" if sub.files else "No new file in the submitted folder."
            self.tell(chat, f"#{pid} is already recorded as submitted. {got}" + "".join(f"\n⚠️ {i}" for i in sub.issues))
            return
        sub = record_submission(s, self.store(), p, self.today(s), reference)
        s.commit()
        ref = reference or sub.manifest.get("reference")
        msg = f"✅ Recorded: #{pid} submitted" + (f" (reference {ref})" if ref else "") + "."
        if sub.files:
            msg += f"\n📁 Submitted files stored: {', '.join(sub.files)}"
        if sub.manifest.get("referees"):
            msg += f"\nReferees: {', '.join(sub.manifest['referees'])}"
        if sub.closed:
            msg += f"\nThe programme cap is reached; closed: {', '.join('#' + str(i) for i in sub.closed)}"
        msg += "".join(f"\n⚠️ {i}" for i in sub.issues)
        self.tell(chat, msg)

    def portal_skip(self, s, chat: int, pid: int):
        from ariadne.portal.pack import remove_copies
        from ariadne.portal.queue import skip
        p = s.get(Position, pid)
        if p is None:
            self.tell(chat, f"Position #{pid} was not found.")
            return
        skip(s, p, self.today(s))
        s.commit()
        remove_copies(uid_of(s), pid)
        self.tell(chat, f"⏭ OK, no more pack or reminders for portal #{pid}.")

    def portal_action(self, s, chat: int, action: str, pid: int):
        from ariadne.portal.queue import state
        p = s.get(Position, pid)
        if p is None:
            self.tell(chat, "That position was not found.")
            return
        pa = state(s, pid)
        if action == "pp":
            if pa and pa.status == "packed":
                self.show_pack(s, chat, p)
                return
            from ariadne.portal.run import prepare
            prepare(s, self.store(), p, self.today(s))
            s.commit()
            self.show_pack(s, chat, p, prefix=bold("✅ Pack ready:"))
        elif action == "pf":
            from ariadne.portal.pack import JSON_NAME, PACK_NAME
            from pathlib import Path
            sent = 0
            folder = Path(pa.folder) if pa and pa.folder else None
            for name in (PACK_NAME, JSON_NAME):
                f = folder / name if folder else None
                if f and f.exists():
                    self.api.send_file(chat, f"{pid}_{name}", f.read_bytes(), caption=f"#{pid} · {name}")
                    sent += 1
            self.tell(chat, f"📎 Sent {sent} file(s)." if sent else "No pack found. Prepare the pack first.")
        elif action == "px":
            self.portal_skip(s, chat, pid)

    # ------------------------------------------------------------------ actions
    def _callback(self, s, chat: int, uid: int, data: str):
        action, _, ref = data.partition(":")
        if action == "later":
            self.tell(chat, "OK. Send /drafts whenever you like.")
            return
        if action == "no":
            self.tell(chat, "OK, nothing was sent.")
            return
        if action == "stage" and ref in STAGE:
            self.present_stage(s, chat, ref)
            return
        if action == "done" and ref in STAGE:
            self.finish_stage(s, chat, uid, ref)
            return
        if action == "all" and ref in STAGE:
            n = len(service.pending(s, ref))
            self.say(chat, esc(f"⚠️ {n} emails from \"{STAGE[ref][0]}\" will be sent now. This cannot be undone. Sure?"),
                     [[(f"✅ Yes, send all {n}", f"allyes:{ref}"), ("Cancel", "no")]], s)
            return
        if action == "allyes" and ref in STAGE:
            results = []
            for d in service.pending(s, ref):
                try:
                    results.append(service.approve(s, d, self.gmail(uid), self.store(), self.today(s), via="telegram"))
                    self._close_buttons(s, chat, d.id)
                except ApprovalError as e:
                    results.append(f"⛔ {e}")
                except Exception as exc:
                    s.rollback()
                    log.exception("approve draft failed")
                    results.append(f"⚠️ draft #{d.id}: {type(exc).__name__}")
            self.tell(chat, "\n".join(results) or "No draft was waiting.")
            self.finish_stage(s, chat, uid, ref)
            return
        if action in ("pp", "pf", "px") and ref.isdigit():
            self.portal_action(s, chat, action, int(ref))
            return
        d = s.get(Draft, int(ref)) if ref.isdigit() else None       # another user's draft is never found
        if d is None:
            self.tell(chat, "That draft was not found.")
            return
        if action == "a":
            try:
                self.tell(chat, service.approve(s, d, self.gmail(uid), self.store(), self.today(s), via="telegram"))
                self._close_buttons(s, chat, d.id)
            except ApprovalError as e:
                self.tell(chat, f"⛔ {e}")
        elif action == "d":
            try:
                gmail = None
                try:
                    gmail = self.gmail(uid)
                except Exception:
                    pass
                self.tell(chat, service.deny(s, d, gmail, self.today(s), via="telegram"))
                self._close_buttons(s, chat, d.id)
            except ApprovalError as e:
                self.tell(chat, f"⛔ {e}")
        elif action == "e":
            if d.status not in OPEN:
                self.tell(chat, f"draft #{d.id} is already {d.status}.")
                return
            self.link(s).editing_draft_id = d.id
            s.commit()
            self.tell(chat, f"✏️ Editing draft #{d.id}: send the full new email (starting with Dear), or say what to "
                            "change, e.g. \"make it shorter\" or \"make the statement more specific\".\n/cancel to stop")

    def apply_edit(self, s, chat: int, uid: int, d: Draft, text: str):
        gmail = None
        try:
            gmail = self.gmail(uid)
        except Exception:
            pass
        self.api.typing(chat)
        service.edit(s, d, text, self.llm(uid), gmail, self.store() if gmail else None)
        self.link(s).editing_draft_id = None
        s.commit()
        self._close_buttons(s, chat, d.id)
        self.show_draft(s, chat, d, prefix=bold("✏️ Edited version:"))

    def status(self, s, uid: int) -> str:
        open_pos = s.scalar(select(func.count()).select_from(Position).where(Position.closed.is_(False)))
        sent = s.scalar(select(func.count()).select_from(Draft).where(Draft.status == "sent"))
        tasks = s.scalar(select(func.count()).select_from(UserTask).where(UserTask.done.is_(False)))
        waiting = ", ".join(f"{c['title']}: {c['count']}" for c in service.overview(s) if c["count"]) or "none"
        st = user_settings.get(s)
        out = [bold("📊 Status"), esc(f"Open positions: {open_pos}"), esc(f"Drafts waiting: {waiting}"),
               esc(f"Emails sent: {sent}"), esc(f"Your tasks: {tasks}"),
               esc(f"Model cost today: ${spent_today(uid):.2f} of ${budget_for(uid):.2f}"),
               esc(f"Mode: {st.mode}" + (" (away: messages come here)" if st.mode == "hybrid" and st.away else ""))]
        return "\n".join(out)

    def set_away(self, s, chat: int, away: bool):
        st = user_settings.get(s)
        if st.mode != "hybrid":
            self.tell(chat, f"Away only applies in the 'Both' mode; you are in '{st.mode}' mode. Change it in the web app "
                            "(Settings) if you like.")
            return
        # same path as the web app: turning Away on starts Telegram from now (no backlog) and offers the review
        user_settings.update(s, user_settings.SettingsPatch(away=away))
        s.commit()
        if away:
            self.tell(chat, "🧳 Away: from now on everything comes here.")
        else:
            self.tell(chat, "💻 Welcome back: reports and drafts wait in the web app again.")

    def handle(self, update: dict):
        cq = update.get("callback_query")
        msg = update.get("message") or {}
        chat = (cq or {}).get("message", {}).get("chat", {}).get("id") if cq else (msg.get("chat") or {}).get("id")
        if chat is None:
            return
        with system_session() as s:
            uid = linking.user_for_chat(s, chat)
        if cq:
            self.api.answer(cq["id"])
            if uid is None:
                return
            with tenant_session(uid) as s:
                try:
                    self._callback(s, chat, uid, cq.get("data", ""))
                except Exception as exc:
                    s.rollback()
                    log.exception("telegram action failed")
                    self.tell(chat, f"⚠️ That did not work: {type(exc).__name__}")
            return
        text = (msg.get("text") or "").strip()
        if not text:
            return
        if uid is None:
            self._unlinked(chat, text)
            return
        with tenant_session(uid) as s:
            try:
                self._message(s, chat, uid, msg, text)
            except BudgetExceeded:
                self.tell(chat, "⚠️ Today's model budget is used up. Try tomorrow, or raise it in the web app (Settings).")
            except ApprovalError as e:
                self.tell(chat, f"⛔ {e}")
            except Exception as exc:
                s.rollback()
                log.exception("telegram message failed")
                self.tell(chat, f"⚠️ That did not work: {type(exc).__name__}")

    def _unlinked(self, chat: int, text: str):
        """Strangers get only this, and nothing about anyone's data."""
        cmd, _, arg = text.partition(" ")
        if cmd.split("@")[0] == "/start" and arg.strip():
            try:
                with system_session() as s:
                    linking.link_chat(s, arg.strip(), chat)
            except linking.LinkError as e:
                self.tell(chat, str(e))
                return
            self.tell(chat, "✅ This chat is now linked to your ARIADNE account.\n\n" + HELP)
            return
        self.tell(chat, "Hello. To use this bot, link it to your ARIADNE account: in the web app open Settings, "
                        "Telegram, and press \"Link Telegram\".")

    def _message(self, s, chat: int, uid: int, msg: dict, text: str):
        link = self.link(s)
        target = None
        reply_to = (msg.get("reply_to_message") or {}).get("message_id")
        if reply_to:
            m = s.scalar(select(TelegramMessage).where(TelegramMessage.chat_id == chat,
                                                       TelegramMessage.message_id == reply_to))
            target = s.get(Draft, m.draft_id) if m and m.draft_id else None
        if text.startswith("/"):
            cmd, _, arg = text.partition(" ")
            cmd = cmd.split("@")[0]
            if cmd == "/cancel":
                link.editing_draft_id = None
                s.commit()
                self.tell(chat, "Edit cancelled.")
            elif cmd == "/start" and arg.strip():
                try:                                  # a code while already linked: same account is fine
                    with system_session() as sys_s:
                        linking.link_chat(sys_s, arg.strip(), chat)
                except linking.LinkError as e:
                    self.tell(chat, str(e))
                    return
                self.tell(chat, "✅ This chat is linked to your ARIADNE account.")
            elif cmd in ("/drafts", "/start"):
                self.offer_review(s, chat)
            elif cmd == "/show":
                ref = arg.strip().lstrip("#")
                if not ref.isdigit():
                    self.tell(chat, "Send the draft number, e.g. /show 27")
                    return
                d = s.get(Draft, int(ref))
                self.show_draft(s, chat, d) if d else self.tell(chat, "That draft was not found.")
            elif cmd == "/status":
                self.say(chat, self.status(s, uid))
            elif cmd == "/tasks":
                tasks = list(s.scalars(select(UserTask).where(UserTask.done.is_(False)).order_by(UserTask.due_on)))
                out = [bold(f"📝 Your tasks ({len(tasks)})")]
                out += [esc(f"• {t.text}" + (f" (by {t.due_on})" if t.due_on else "")) for t in tasks[:30]]
                self.say(chat, "\n".join(out) if tasks else esc("Nothing is waiting for you."))
            elif cmd == "/backfill":
                from datetime import date as _date

                from ariadne.accounts import secrets as _secrets
                from ariadne.discovery import runs as _runs
                try:
                    since = _date.fromisoformat(arg.strip())
                except ValueError:
                    self.tell(chat, "For example: /backfill 2026-09-01 (past PhD email from that date is recorded, "
                                    "without drafting replies)")
                    return
                if not _secrets.has_secret(s, "gmail_token"):
                    self.tell(chat, "Connect Gmail in the web app first.")
                    return
                _runs.request(s, ["backfill"], params={"since": since.isoformat()})
                s.commit()
                self.tell(chat, f"⏳ Importing PhD email since {since}. I will tell you when it is done.")
            elif cmd == "/portals":
                self.present_portals(s, chat)
            elif cmd in ("/done", "/skip"):
                parts = arg.split()
                ref = parts[0].lstrip("#") if parts else ""
                if not ref.isdigit():
                    self.tell(chat, "For example: /done 301 ABC123  or  /skip 301")
                    return
                if cmd == "/done":
                    self.portal_done(s, chat, int(ref), " ".join(parts[1:]) or None)
                else:
                    self.portal_skip(s, chat, int(ref))
            elif cmd == "/resume":
                from ariadne.discovery import runs as _runs
                started = _runs.resume(s, self.today(s))
                s.commit()
                self.tell(chat, ("🔁 Going on with today's work: " + ", ".join(_runs.what(r.kind) for r in started))
                          if started else "Nothing is paused today.")
            elif cmd == "/newchat":
                from ariadne.chat.agent import reset
                reset(s)
                self.tell(chat, "OK, a new conversation.")
            elif cmd in ("/away", "/back"):
                self.set_away(s, chat, cmd == "/away")
            elif cmd == "/unlink":
                linking.unlink(s)
                s.commit()
                self.tell(chat, "This chat is unlinked. Link it again from the web app whenever you like.")
            else:
                self.tell(chat, HELP)
            return
        only_ref = re.fullmatch(r"#?(\d+)", text)
        if only_ref and not reply_to:
            d = s.get(Draft, int(only_ref.group(1)))
            self.show_draft(s, chat, d) if d else self.tell(chat, "That draft was not found.")
            return
        if target is None and link.editing_draft_id:
            target = s.get(Draft, link.editing_draft_id)
            if target is None or target.status not in OPEN:
                link.editing_draft_id = None
                s.commit()
                self.tell(chat, "That draft is no longer waiting. Edit cancelled.")
                return
        if target is not None:                  # a Reply to a draft (or its file) edits it
            self.apply_edit(s, chat, uid, target, text)
            return
        self.chat(s, chat, uid, text)

    def chat(self, s, chat: int, uid: int, text: str, about_draft: int | None = None):
        """Anything that is not a command or an edit goes to the assistant (copied from phd-assistant Bot.chat)."""
        from ariadne.chat.agent import Agent
        gmail = None
        try:
            gmail = self.gmail(uid)
        except Exception:
            pass
        self.api.typing(chat)
        agent = Agent(self.llm(uid), self.today(s), self.store(), gmail)
        answer = agent.ask(s, text, about_draft)
        self.tell(chat, answer)
        for did in dict.fromkeys(agent.shown):
            d = s.get(Draft, did)
            if d is not None:
                self.show_draft(s, chat, d)
        for pid in dict.fromkeys(agent.packs):
            p = s.get(Position, pid)
            if p is not None:
                self.show_pack(s, chat, p)

    # ------------------------------------------------------------------ loop
    def poll_once(self, timeout: int = 30):
        with system_session() as s:
            m = s.get(AppMeta, "tg:offset")
            offset = int(m.value) if m else None
        updates = self.api.get_updates(offset, timeout=timeout)
        for u in updates:
            with system_session() as s:      # saved before handling: a crashing update is not retried forever
                row = s.get(AppMeta, "tg:offset")
                if row is None:
                    s.add(AppMeta(key="tg:offset", value=u["update_id"] + 1))
                else:
                    row.value = u["update_id"] + 1
            try:
                self.handle(u)
            except Exception:
                log.exception("telegram update failed")
        self.flush()

    def setup_menu(self):
        try:
            self.api.set_commands(COMMANDS)
        except Exception as exc:                # the menu is a convenience; never stop the bot for it
            log.warning("could not set the command menu: %s", type(exc).__name__)

    def run_forever(self):
        self.setup_menu()
        while True:
            try:
                self.poll_once()
            except Exception:
                log.exception("telegram loop error")
                self._sleep(10)
