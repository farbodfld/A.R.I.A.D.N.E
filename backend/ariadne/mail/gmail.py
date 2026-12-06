# Copied from phd-assistant app/gmail/client.py; adapted: per user OAuth (ariadne/mail/gmail_auth.py),
# narrower scopes (gmail.readonly + gmail.compose), user neutral wording.
"""Thin wrapper over the Gmail API.

Auth: each user connects their own Gmail with their own Google OAuth client (gmail_auth.py).
The token is stored encrypted and refreshed automatically.
"""
import json
import re
import time
from email.message import EmailMessage as MimeMessage
import base64
from pathlib import Path

from ariadne.mail.gmail_auth import SCOPES, GmailAuthError, load_credentials  # noqa: F401


def build_service(user_id: int):
    from googleapiclient.discovery import build
    return build("gmail", "v1", credentials=load_credentials(user_id), cache_discovery=False)


RETRY_REASONS = {"rateLimitExceeded", "userRateLimitExceeded", "backendError", "internalError"}


def _retryable(exc) -> bool:
    status = getattr(getattr(exc, "resp", None), "status", None)
    if status in (429, 500, 502, 503, 504):
        return True
    if status == 403:
        try:
            errors = json.loads(exc.content.decode()).get("error", {}).get("errors", [])
            return any(e.get("reason") in RETRY_REASONS for e in errors)
        except Exception:
            return b"rateLimitExceeded" in (exc.content or b"")
    return False


def _drop_connections(request):
    http = getattr(request, "http", None)
    inner = getattr(http, "http", http)                 # AuthorizedHttp wraps httplib2.Http
    conns = getattr(inner, "connections", None)
    if isinstance(conns, dict):
        for conn in list(conns.values()):
            try:
                conn.close()
            except Exception:
                pass
        conns.clear()


class GmailClient:
    MIN_INTERVAL = 0.06          # ~16 calls/second, well under Gmail's per-user quota
    MAX_RETRIES = 7

    def __init__(self, user_id: int | None = None, service=None, sleep=time.sleep):
        if service is None and user_id is None:
            raise ValueError("GmailClient needs a user id or a service")
        self._svc = service or build_service(user_id)
        self._sleep = sleep
        self._last = 0.0
        self.me = self._exec(self._svc.users().getProfile(userId="me"))["emailAddress"].lower()

    def _exec(self, request):
        """Execute with throttling and exponential backoff on quota/server errors."""
        from googleapiclient.errors import HttpError
        delay = 2.0
        for attempt in range(self.MAX_RETRIES + 1):
            wait = self.MIN_INTERVAL - (time.monotonic() - self._last)
            if wait > 0:
                self._sleep(wait)
            self._last = time.monotonic()
            try:
                return request.execute()
            except HttpError as exc:
                if attempt == self.MAX_RETRIES or not _retryable(exc):
                    raise
                self._sleep(delay)
                delay = min(delay * 2, 64)
            except (OSError, ConnectionError, TimeoutError) as exc:   # ssl.SSLError is an OSError
                # A connection left idle during long model calls goes stale ("[SYS] unknown error").
                # Drop the pooled connections and try again on a fresh one.
                if attempt >= 2:
                    raise
                _drop_connections(request)
                self._sleep(1.0)

    def search(self, query: str, limit: int = 2000) -> list[str]:
        ids, token = [], None
        while len(ids) < limit:
            resp = self._exec(self._svc.users().messages().list(userId="me", q=query, pageToken=token,
                                                                maxResults=min(500, limit - len(ids))))
            ids += [m["id"] for m in resp.get("messages", [])]
            token = resp.get("nextPageToken")
            if not token:
                break
        return ids

    def get(self, msg_id: str) -> dict:
        return self._exec(self._svc.users().messages().get(userId="me", id=msg_id, format="full"))

    @staticmethod
    def _mime(me: str, to: str, subject: str, body: str, in_reply_to: str | None,
              attachments: list[Path]) -> dict:
        msg = MimeMessage()
        msg["To"], msg["From"], msg["Subject"] = to, me, subject
        if in_reply_to:
            msg["In-Reply-To"] = msg["References"] = in_reply_to
        msg.set_content(body)
        for item in attachments:
            if isinstance(item, tuple):          # ARIADNE: (filename, bytes, mime type) of a decrypted document
                name, data, mime = item
                maintype, _, subtype = (mime or "application/octet-stream").partition("/")
            else:
                path = Path(item)
                name, data = path.name, path.read_bytes()
                maintype, subtype = ("application", "pdf") if path.suffix.lower() == ".pdf" else ("application", "octet-stream")
            msg.add_attachment(data, maintype=maintype, subtype=subtype or "octet-stream", filename=name)
        return {"raw": base64.urlsafe_b64encode(msg.as_bytes()).decode()}

    def send(self, to: str, subject: str, body: str, *, thread_id: str | None = None,
             in_reply_to: str | None = None, attachments: list[Path] = ()) -> str:
        """Used only after the user approves the exact text and attachments."""
        payload = self._mime(self.me, to, subject, body, in_reply_to, attachments)
        if thread_id:
            payload["threadId"] = thread_id
        return self._exec(self._svc.users().messages().send(userId="me", body=payload))["id"]

    def create_draft(self, to: str, subject: str, body: str, *, thread_id: str | None = None,
                     in_reply_to: str | None = None, attachments: list[Path] = ()) -> dict:
        """A Gmail draft the user can review in Gmail. -> {"draft": id, "message": id, "thread": id}"""
        message = self._mime(self.me, to, subject, body, in_reply_to, attachments)
        if thread_id:
            message["threadId"] = thread_id
        resp = self._exec(self._svc.users().drafts().create(userId="me", body={"message": message}))
        return {"draft": resp["id"], "message": resp["message"]["id"], "thread": resp["message"].get("threadId")}

    def send_draft(self, draft_id: str) -> str:
        """Send a Gmail draft exactly as it is now (with any edits the user made in Gmail). -> message id"""
        return self._exec(self._svc.users().drafts().send(userId="me", body={"id": draft_id}))["id"]

    def delete_draft(self, draft_id: str) -> None:
        from googleapiclient.errors import HttpError
        try:
            self._exec(self._svc.users().drafts().delete(userId="me", id=draft_id))
        except HttpError as exc:
            if getattr(getattr(exc, "resp", None), "status", None) != 404:
                raise

    def draft_exists(self, draft_id: str) -> bool:
        from googleapiclient.errors import HttpError
        try:
            self._exec(self._svc.users().drafts().get(userId="me", id=draft_id, format="minimal"))
            return True
        except HttpError as exc:
            if getattr(exc, "status_code", None) == 404 or getattr(getattr(exc, "resp", None), "status", None) == 404:
                return False
            raise

    def replies_in_thread(self, thread_id: str) -> list[str]:
        """Ids of real replies (not sent by the user, not drafts, not out-of-office) in this thread, straight from
        Gmail. Checked before a reminder is drafted or sent: the tracker can miss a reply."""
        from googleapiclient.errors import HttpError
        try:
            thread = self._exec(self._svc.users().threads().get(
                userId="me", id=thread_id, format="metadata", metadataHeaders=["From", "Subject"]))
        except HttpError as exc:
            if getattr(getattr(exc, "resp", None), "status", None) == 404:
                return []
            raise
        out = []
        for m in thread.get("messages", []):
            labels = m.get("labelIds", [])
            if "SENT" in labels or "DRAFT" in labels:
                continue
            h = {x["name"].lower(): x["value"] for x in m.get("payload", {}).get("headers", [])}
            if self.me and self.me.lower() in h.get("from", "").lower():
                continue
            if re.search(r"automatic reply|auto.?reply|out of (the )?office", h.get("subject", ""), re.I):
                continue
            out.append(m["id"])
        return out

    def sent_in_thread(self, thread_id: str, after_ms: int) -> str | None:
        """Id of a message the user sent in this thread after `after_ms` (epoch milliseconds), if any."""
        from googleapiclient.errors import HttpError
        try:
            thread = self._exec(self._svc.users().threads().get(userId="me", id=thread_id, format="minimal"))
        except HttpError as exc:
            if getattr(getattr(exc, "resp", None), "status", None) == 404:
                return None
            raise
        for m in thread.get("messages", []):
            if "SENT" in m.get("labelIds", []) and int(m.get("internalDate", 0)) >= after_ms:
                return m["id"]
        return None
