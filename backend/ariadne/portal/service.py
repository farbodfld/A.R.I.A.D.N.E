"""The portal browser service (option A): claims "portal_fill" runs and keeps one visible Chrome window open per
application until the user presses Stop or records the submission.

Runs in its own container (Chrome on a virtual display, shown to the user through noVNC at
http://localhost:6080), so a long portal session never blocks the worker. The user talks to it through ARIADNE:
Continue (fill from the current page), Stop (close the window). State and messages are on the portal application.
"""
import logging
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from shutil import which

from ariadne.core.config import get_settings
from ariadne.db.models import Notification, Position, Run
from ariadne.db.tenancy import tenant_session
from ariadne.discovery import runs
from ariadne.portal.pack import FILES_DIR, position_dir
from ariadne.portal.queue import state

log = logging.getLogger("portal")
POLL = 2
IDLE_LIMIT = 2 * 60 * 60          # a window nobody touches for two hours is closed
VIEW_URL = "http://localhost:6080/vnc.html?autoconnect=1&resize=scale"


def set_fill(user_id: int, pid: int, status: str, message: str, log_entries: list | None = None, notify: bool = False):
    with tenant_session(user_id) as s:
        pa = state(s, pid)
        pa.fill_status, pa.fill_message = status, message
        if log_entries:
            pa.fill_log = (list(pa.fill_log or []) + log_entries)[-200:]
        if notify:
            p = s.get(Position, pid)
            s.add(Notification(kind="task", ref_type="position", ref_id=pid,
                               text=f"🖥 Portal #{pid} ({p.title if p else ''}): {message}"))


def take_command(user_id: int, pid: int) -> str | None:
    with tenant_session(user_id) as s:
        pa = state(s, pid)
        cmd, pa.fill_command = pa.fill_command, None
        return cmd


def wait_command(user_id: int, pid: int, sleep=time.sleep, limit: float = IDLE_LIMIT) -> str:
    """continue | stop | timeout"""
    start = time.monotonic()
    while time.monotonic() - start < limit:
        cmd = take_command(user_id, pid)
        if cmd in ("continue", "stop"):
            return cmd
        sleep(POLL)
    return "timeout"


@contextmanager
def open_browser(user_id: int):
    """A visible Chrome with this user's own profile (sign-ins to portals are kept between sessions)."""
    from patchright.sync_api import sync_playwright
    folder = get_settings().data_dir / "browser" / f"u{user_id}"
    folder.mkdir(parents=True, exist_ok=True)
    chromium = which("chromium") if not which("google-chrome") else None
    browser = {"executable_path": chromium} if chromium else {"channel": "chrome"}
    with sync_playwright() as driver:
        context = driver.chromium.launch_persistent_context(folder / "profile", headless=False, no_viewport=True,
                                                            accept_downloads=False, **browser)
        try:
            yield context.pages[0] if context.pages else context.new_page()
        finally:
            context.close()


def session(run_id: int, user_id: int, params: dict, browser=open_browser, llm_factory=None, sleep=time.sleep) -> dict:
    """One portal window: open the start page, then fill on each Continue until Stop, submission or idle."""
    from ariadne.discovery.runs import make_llm
    from ariadne.onboarding import profile as profile_svc
    from ariadne.onboarding import search as search_svc
    from ariadne.portal.filler import BrowserPage, fill
    pid = params["position_id"]
    with tenant_session(user_id) as s:
        pa = state(s, pid)
        p = s.get(Position, pid)
        pack = dict(pa.pack or {})
        import re
        routed = re.search(r"https?://\S+", p.application_route or "")
        start = params.get("url") or (routed.group(0).rstrip(".,)") if routed else None) or p.link
        prof = profile_svc.data_of(profile_svc.get(s))
        prefs = search_svc.get_preferences(s)
    files_dir = position_dir(user_id, pid) / FILES_DIR
    llm = (llm_factory or make_llm)(user_id, run_id)
    pages = 0
    set_fill(user_id, pid, "opening", "Opening the portal window...")
    with browser(user_id) as raw:
        page = BrowserPage(raw) if not hasattr(raw, "snapshot") else raw
        if start and hasattr(raw, "goto"):
            raw.goto(start, wait_until="domcontentloaded", timeout=45000)
        set_fill(user_id, pid, "waiting_user",
                 f"The portal window is open at {VIEW_URL}. Find the application form, log in or create the account "
                 f"there yourself, then press Continue in ARIADNE.", notify=True)
        while True:
            cmd = wait_command(user_id, pid, sleep)
            if cmd != "continue":
                break
            set_fill(user_id, pid, "filling", "Filling the portal...")
            result = fill(page, llm, pack, files_dir, prof, prefs,
                          should_stop=lambda: take_command(user_id, pid) == "stop")
            pages += len(result.log)
            stamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
            set_fill(user_id, pid, result.status, result.message, [{"at": stamp, **e} for e in result.log],
                     notify=result.status in ("waiting_user", "ready_for_submit"))
    set_fill(user_id, pid, "stopped", "The portal window is closed. Press Fill with ARIADNE to open it again.")
    return {"pages": pages, "errors": []}


def execute(run_id: int, user_id: int, kind: str) -> None:
    from ariadne.core.timeutil import utcnow
    with tenant_session(user_id) as s:
        params = dict(s.get(Run, run_id).params or {})
    ok, report = False, None
    try:
        report = session(run_id, user_id, params)
        ok = True
    except Exception as exc:
        log.exception("portal session %s failed", run_id)
        report = {"error": f"{type(exc).__name__}: {str(exc)[:200]}"}
        try:
            set_fill(user_id, params.get("position_id"), "failed", f"The portal window failed: {report['error']}",
                     notify=True)
        except Exception:
            pass
    with tenant_session(user_id) as s:
        run = s.get(Run, run_id)
        run.status = "done" if ok else "failed"
        run.ok, run.report, run.finished_at = ok, report, utcnow()


def serve(poll: int = 5, iterations: int | None = None) -> None:
    n = runs.recover_interrupted(browser=True)
    if n:
        log.warning("%d portal session(s) interrupted by the last stop were marked failed", n)
    i = 0
    while iterations is None or i < iterations:
        job = runs.claim_next(browser=True)
        if job:
            execute(*job)
        else:
            time.sleep(poll)
        i += 1
