"""Doctoral programmes with a cap on projects per applicant (knowledge/programmes.yaml).

Copied from phd-assistant app/portal/programmes.py; adapted: the loader from ariadne.knowledge, queries in the
user's tenant session."""
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from ariadne.db.models import Position
from ariadne.knowledge.loader import load_programmes


def _text(p: Position) -> str:
    return f"{p.title or ''} {p.university or ''}".lower()


def programme_of(p: Position) -> dict | None:
    t = _text(p)
    for prog in load_programmes():
        if any(m in t for m in prog.get("match", [])) and all(a in t for a in prog.get("also", [])):
            return prog
    return None


def members(s: Session, prog: dict) -> list[Position]:
    pats = prog.get("match", [])
    out = []
    for p in s.scalars(select(Position)):
        t = _text(p)
        if any(m in t for m in pats) and all(a in t for a in prog.get("also", [])):
            out.append(p)
    return out


def submitted_in(s: Session, prog: dict) -> list[Position]:
    return [p for p in members(s, prog) if p.portal_done or p.portal_submitted]


def cap_status(s: Session, p: Position) -> dict | None:
    """The programme this position belongs to, how many are submitted and whether the cap is reached."""
    prog = programme_of(p)
    if not prog:
        return None
    done = submitted_in(s, prog)
    return {"name": prog["name"], "max": prog["max"], "note": prog.get("note", ""),
            "submitted": [x.id for x in done], "full": len(done) >= prog["max"],
            "open_in_programme": [x.id for x in members(s, prog) if x.id != p.id and not x.closed
                                  and not (x.portal_done or x.portal_submitted)]}


def close_capped(s: Session, p: Position, today: date) -> list[int]:
    """After a submission: when the programme's cap is reached, close its other open positions."""
    prog = programme_of(p)
    if not prog or len(submitted_in(s, prog)) < prog["max"]:
        return []
    closed = []
    for x in members(s, prog):
        if x.closed or x.portal_done or x.portal_submitted:
            continue
        x.closed = True
        x.add_status(f"Closed: {prog['name']} cap of {prog['max']} projects reached.", on=today)
        closed.append(x.id)
    return closed
