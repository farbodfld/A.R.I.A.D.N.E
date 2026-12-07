"""Portals: packs to choose and prepared, option A (ARIADNE's browser window) and option B (the Claude session
kit), and recording the submission. The user always presses Submit."""
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from ariadne.accounts import settings as user_settings
from ariadne.api.deps import tenant_db
from ariadne.core.config import get_settings
from ariadne.core.storage import get_store
from ariadne.db.models import PortalApplication, Position
from ariadne.discovery import runs
from ariadne.portal import kit as kit_svc
from ariadne.portal import queue
from ariadne.portal.pack import user_dir
from ariadne.portal.run import how_to_start, prepare
from ariadne.portal.submitted import ingest, record_submission, submission_info, summary

router = APIRouter(prefix="/api/portals", tags=["portals"])
ACTIVE_FILL = ("queued", "opening", "waiting_user", "filling", "ready_for_submit")


class SubmittedIn(BaseModel):
    reference: str | None = Field(default=None, max_length=200)


def _today(s):
    return runs.local_today(user_settings.get(s).timezone)


def _host_path(path) -> str:
    """The folder as the user sees it on their computer (data/ next to docker-compose.yml)."""
    try:
        return "data/" + path.relative_to(get_settings().data_dir).as_posix()
    except ValueError:
        return str(path)


def _item(s, p: Position, today) -> dict:
    pa = queue.state(s, p.id)
    days = (p.deadline_date - today).days if p.deadline_date else None
    return {"id": p.id, "title": p.title, "university": p.university, "score": p.score, "link": p.link,
            "deadline": p.deadline_date.isoformat() if p.deadline_date else None, "days_left": days,
            "apply_method": p.apply_method, "invited": queue.invited(s, p),
            "status": pa.status if pa else None, "packed_on": pa.packed_on.isoformat() if pa and pa.packed_on else None,
            "issues": list(pa.issues or []) if pa else [], "fill_status": pa.fill_status if pa else None,
            "fill_message": pa.fill_message if pa else None,
            "submitted_on": pa.submitted_on.isoformat() if pa and pa.submitted_on else None,
            "reference": pa.reference if pa else None, "how_to_start": how_to_start(s, p.id),
            "cap": (pa.pack or {}).get("programme_cap") if pa else None}


def _position(s, pid: int) -> Position:
    p = s.get(Position, pid)
    if p is None:
        raise HTTPException(404, "Position not found.")
    return p


@router.get("")
def overview(s: Session = Depends(tenant_db)):
    today = _today(s)
    st = user_settings.get(s)
    done = [s.get(Position, pa.position_id) for pa in s.scalars(
        select(PortalApplication).where(PortalApplication.status == "submitted").order_by(PortalApplication.submitted_on.desc()))]
    return {"mode": st.portal_fill_mode, "away": st.mode == "telegram" or (st.mode == "hybrid" and st.away),
            "ready": [_item(s, p, today) for p in queue.packed(s, today)],
            "choose": [_item(s, p, today) for p in queue.candidates(s, today)[:30]],
            "submitted": [_item(s, p, today) for p in done if p][:30],
            "portals_folder": _host_path(user_dir(_uid(s))),
            "view_url": "http://localhost:6080/vnc.html?autoconnect=1&resize=scale"}


def _uid(s) -> int:
    from ariadne.db.tenancy import current_tenant
    return current_tenant(s)


@router.get("/kit")
def kit(s: Session = Depends(tenant_db)):
    out = kit_svc.kit_files(s)
    return {**out, "folder": _host_path(kit_svc.kit_dir(_uid(s))), "portals_folder": _host_path(user_dir(_uid(s)))}


@router.get("/kit/portal-apply.zip")
def kit_zip(s: Session = Depends(tenant_db)):
    folder = kit_svc.build_kit(s)
    return Response((folder / "portal-apply.zip").read_bytes(), media_type="application/zip",
                    headers={"Content-Disposition": "attachment; filename=portal-apply.zip", "Cache-Control": "no-store"})


@router.get("/{pid}")
def detail(pid: int, s: Session = Depends(tenant_db)):
    p = _position(s, pid)
    pa = queue.state(s, pid)
    return {**_item(s, p, _today(s)), "pack": pa.pack if pa else None,
            "fill_log": list(pa.fill_log or [])[-40:] if pa else [],
            "folder": _host_path(user_dir(_uid(s)) / str(pid)),
            "submission": submission_info(s, p) if pa and pa.status == "submitted" else None}


@router.post("/{pid}/pack")
def make_pack(pid: int, s: Session = Depends(tenant_db)):
    p = _position(s, pid)
    if p.portal_done:
        raise HTTPException(422, "This application is already recorded as submitted.")
    pack = prepare(s, get_store(), p, _today(s))
    return {**_item(s, p, _today(s)), "issues": pack.issues}


@router.post("/{pid}/fill")
def fill(pid: int, s: Session = Depends(tenant_db)):
    p = _position(s, pid)
    st = user_settings.get(s)
    if st.portal_fill_mode != "browser":
        raise HTTPException(422, "Your portal option is your own Claude session (option B). Change it in Set up "
                                 "ARIADNE, step 7, to let ARIADNE fill portals in its browser window.")
    if st.mode == "telegram" or (st.mode == "hybrid" and st.away):
        raise HTTPException(422, "While you are away only packs are prepared. Press I am back first.")
    pa = queue.state(s, pid)
    if pa is None or pa.status != "packed":
        raise HTTPException(422, "Prepare the pack first.")
    other = s.scalar(select(PortalApplication).where(PortalApplication.fill_status.in_(ACTIVE_FILL),
                                                     PortalApplication.position_id != pid))
    if other:
        raise HTTPException(409, f"The portal window for #{other.position_id} is still open. Stop it first.")
    if pa.fill_status in ACTIVE_FILL:
        return _item(s, p, _today(s))
    pa.fill_status, pa.fill_message, pa.fill_command = "queued", "Waiting for the portal window to open...", None
    runs.request(s, ["portal_fill"], params={"position_id": pid})
    return _item(s, p, _today(s))


def _command(s, pid: int, cmd: str, allowed: tuple) -> dict:
    p = _position(s, pid)
    pa = queue.state(s, pid)
    if pa is None or pa.fill_status not in allowed:
        raise HTTPException(422, "The portal window is not open.")
    pa.fill_command = cmd
    if cmd == "continue":
        pa.fill_status, pa.fill_message = "filling", "Filling the portal..."
    return _item(s, p, _today(s))


@router.post("/{pid}/continue")
def resume(pid: int, s: Session = Depends(tenant_db)):
    return _command(s, pid, "continue", ("waiting_user", "filling", "ready_for_submit"))


@router.post("/{pid}/stop")
def stop(pid: int, s: Session = Depends(tenant_db)):
    return _command(s, pid, "stop", ACTIVE_FILL)


@router.post("/{pid}/submitted")
def submitted(pid: int, body: SubmittedIn, s: Session = Depends(tenant_db)):
    p = _position(s, pid)
    if p.portal_done:
        sub = ingest(s, get_store(), p, _today(s))
        return {"already": True, "files": sub.files, "issues": sub.issues, "closed": []}
    sub = record_submission(s, get_store(), p, _today(s), body.reference)
    return {"already": False, "files": sub.files, "issues": sub.issues, "closed": sub.closed, "summary": summary(sub),
            "reference": queue.state(s, pid).reference}


@router.post("/{pid}/skip")
def skip(pid: int, s: Session = Depends(tenant_db)):
    p = _position(s, pid)
    queue.skip(s, p, _today(s))
    from ariadne.portal.pack import remove_copies
    remove_copies(_uid(s), pid)
    return _item(s, p, _today(s))
