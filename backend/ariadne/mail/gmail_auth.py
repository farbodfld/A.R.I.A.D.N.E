"""Each user connects their own Gmail, with their own Google Cloud OAuth client (README, "Gmail").

Flow (web application client, redirect URI = <web origin>/api/gmail/callback):
  1. the user pastes their OAuth client JSON (stored encrypted);
  2. /connect builds Google's consent URL; state and PKCE verifier are kept encrypted for 15 minutes;
  3. Google redirects back to /callback with a code; the token is stored encrypted.
Scopes are the narrowest that do the job: read mail (whole threads) and write drafts / send after
the user's Approve. ARIADNE never deletes mail or changes labels.
"""
import json
import os
import secrets as pysecrets
import time

from ariadne.accounts import secrets
from ariadne.core.config import get_settings
from ariadne.db.tenancy import tenant_session

SCOPES = ["https://www.googleapis.com/auth/gmail.readonly",
          "https://www.googleapis.com/auth/gmail.compose"]
STATE_TTL = 15 * 60


class GmailAuthError(RuntimeError):
    pass


def redirect_uri() -> str:
    return get_settings().web_origin.rstrip("/") + "/api/gmail/callback"


def parse_client_json(text: str) -> dict:
    try:
        data = json.loads(text)
    except (ValueError, TypeError):
        raise GmailAuthError("This is not the JSON file Google gave you. Download it again from the Credentials page.")
    if "installed" in data:
        raise GmailAuthError("This is a Desktop app client. Create an OAuth client of type 'Web application' "
                             f"with the redirect URI {redirect_uri()} (README, Gmail step).")
    web = data.get("web") if isinstance(data, dict) else None
    if not isinstance(web, dict) or not web.get("client_id") or not web.get("client_secret"):
        raise GmailAuthError("The file has no 'web' client id and secret. Download the OAuth client JSON again.")
    uris = web.get("redirect_uris") or []
    if uris and redirect_uri() not in uris:
        raise GmailAuthError(f"Add {redirect_uri()} to the client's Authorised redirect URIs in Google Cloud, "
                             "then download the JSON again.")
    return {"web": {k: web[k] for k in ("client_id", "client_secret", "auth_uri", "token_uri", "redirect_uris")
                    if k in web}}


def _allow_local_http() -> None:
    # oauthlib refuses http redirects unless told otherwise; only allowed for a localhost origin.
    if redirect_uri().startswith(("http://localhost", "http://127.0.0.1")):
        os.environ["OAUTHLIB_INSECURE_TRANSPORT"] = "1"
    os.environ["OAUTHLIB_RELAX_TOKEN_SCOPE"] = "1"      # Google may return scopes in another order


def make_flow(config: dict, state: str | None = None, code_verifier: str | None = None):
    """Replaced in tests."""
    from google_auth_oauthlib.flow import Flow
    _allow_local_http()
    flow = Flow.from_client_config(config, scopes=SCOPES, state=state, redirect_uri=redirect_uri())
    if code_verifier:
        flow.code_verifier = code_verifier
    return flow


def fetch_email(creds) -> str:
    """Replaced in tests."""
    from googleapiclient.discovery import build
    svc = build("gmail", "v1", credentials=creds, cache_discovery=False)
    return svc.users().getProfile(userId="me").execute()["emailAddress"].lower()


def revoke(token: str) -> None:
    """Replaced in tests."""
    import httpx
    try:
        httpx.post("https://oauth2.googleapis.com/revoke", params={"token": token}, timeout=15)
    except httpx.HTTPError:
        pass


def save_client(user_id: int, text: str) -> None:
    config = parse_client_json(text)
    with tenant_session(user_id) as s:
        secrets.set_secret(s, "gmail_oauth_client", json.dumps(config))


def _client(s) -> dict:
    raw = secrets.get_secret(s, "gmail_oauth_client")
    if not raw:
        raise GmailAuthError("Add your Google OAuth client first.")
    return json.loads(raw)


def start(user_id: int) -> str:
    with tenant_session(user_id) as s:
        config = _client(s)
        state = pysecrets.token_urlsafe(24)
        flow = make_flow(config, state=state)
        url, _ = flow.authorization_url(access_type="offline", prompt="consent", include_granted_scopes="false")
        secrets.set_secret(s, "gmail_oauth_state", json.dumps(
            {"state": state, "verifier": getattr(flow, "code_verifier", None), "at": time.time()}))
    return url


def finish(user_id: int, state: str, code: str) -> str:
    """Exchange the code for a token. -> the Gmail address connected."""
    with tenant_session(user_id) as s:
        raw = secrets.get_secret(s, "gmail_oauth_state")
        secrets.delete_secret(s, "gmail_oauth_state")
        config = _client(s)
    if not raw:
        raise GmailAuthError("The connection request expired. Start again.")
    saved = json.loads(raw)
    if not state or not pysecrets.compare_digest(saved["state"], state):
        raise GmailAuthError("The connection request does not match. Start again.")
    if time.time() - saved["at"] > STATE_TTL:
        raise GmailAuthError("The connection request expired. Start again.")
    flow = make_flow(config, state=state, code_verifier=saved.get("verifier"))
    try:
        flow.fetch_token(code=code)
    except Exception as e:
        raise GmailAuthError(f"Google did not accept the sign in ({type(e).__name__}). Start again.")
    creds = flow.credentials
    granted = set(getattr(creds, "granted_scopes", None) or creds.scopes or [])
    missing = [x.rsplit("/", 1)[-1] for x in SCOPES if x not in granted]
    if missing:
        revoke(creds.refresh_token or creds.token)
        raise GmailAuthError("ARIADNE needs both permissions (read your email, and manage drafts and send email). "
                             f"Missing: {', '.join(missing)}. Connect again and tick both boxes.")
    if not creds.refresh_token:
        raise GmailAuthError("Google gave no refresh token. Remove ARIADNE's access at myaccount.google.com/permissions, then connect again.")
    email = fetch_email(creds)
    with tenant_session(user_id) as s:
        first = not secrets.has_secret(s, "gmail_token")
        secrets.set_secret(s, "gmail_token", json.dumps({"credentials": json.loads(creds.to_json()), "email": email}))
        if first:
            # A continuous history from the start: import past PhD threads before the first live inbox check.
            from datetime import date, timedelta

            from ariadne.discovery import runs
            runs.request(s, ["backfill"], params={"since": (date.today() - timedelta(days=runs.BACKFILL_DAYS)).isoformat()})
    return email


def status(user_id: int) -> dict:
    with tenant_session(user_id) as s:
        client_set = secrets.has_secret(s, "gmail_oauth_client")
        raw = secrets.get_secret(s, "gmail_token")
    email = json.loads(raw).get("email") if raw else None
    return {"client_set": client_set, "connected": bool(raw), "email": email, "redirect_uri": redirect_uri()}


def disconnect(user_id: int) -> None:
    with tenant_session(user_id) as s:
        raw = secrets.get_secret(s, "gmail_token")
        secrets.delete_secret(s, "gmail_token")
    if raw:
        c = json.loads(raw)["credentials"]
        revoke(c.get("refresh_token") or c.get("token"))


def remove_client(user_id: int) -> None:
    disconnect(user_id)
    with tenant_session(user_id) as s:
        secrets.delete_secret(s, "gmail_oauth_client")


def load_credentials(user_id: int):
    """The user's Google credentials, refreshed (and saved back) when expired."""
    from google.auth.exceptions import RefreshError
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    with tenant_session(user_id) as s:
        raw = secrets.get_secret(s, "gmail_token")
    if not raw:
        raise GmailAuthError("Gmail is not connected yet.")
    saved = json.loads(raw)
    creds = Credentials.from_authorized_user_info(saved["credentials"])
    if creds.expired and creds.refresh_token:
        try:
            creds.refresh(Request())
        except RefreshError:
            raise GmailAuthError("Gmail access was withdrawn or expired. Connect Gmail again in Settings.")
        saved["credentials"] = json.loads(creds.to_json())
        with tenant_session(user_id) as s:
            secrets.set_secret(s, "gmail_token", json.dumps(saved))
    if not creds.valid:
        raise GmailAuthError("Gmail access is not valid. Connect Gmail again in Settings.")
    return creds
