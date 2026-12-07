"""Operations for the user: the assistant, resuming today's work after a failed step, costs, and export."""
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ariadne.accounts import settings as user_settings
from ariadne.api.deps import current_user, tenant_db
from ariadne.core.storage import get_store
from ariadne.db.models import Draft, User
from ariadne.discovery import runs
from ariadne.llm.client import BudgetExceeded, MissingAPIKey

router = APIRouter(prefix="/api", tags=["ops"])


class ChatIn(BaseModel):
    message: str = Field(min_length=1, max_length=4000)


def _today(s):
    return runs.local_today(user_settings.get(s).timezone)


@router.post("/chat")
def chat(body: ChatIn, user: User = Depends(current_user), s: Session = Depends(tenant_db)):
    from ariadne.api.routes.drafts import gmail_for, llm_for
    from ariadne.chat.agent import Agent
    gmail = None
    try:
        gmail = gmail_for(user.id)
    except Exception:
        pass
    try:
        agent = Agent(llm_for(user.id), _today(s), get_store(), gmail)
        answer = agent.ask(s, body.message)
    except MissingAPIKey as e:
        raise HTTPException(422, str(e))
    except BudgetExceeded as e:
        raise HTTPException(429, f"{e}. Raise it in Set up ARIADNE, step 7, or try tomorrow.")
    drafts = [s.get(Draft, i) for i in dict.fromkeys(agent.shown)]
    return {"answer": answer, "drafts": [{"id": d.id, "subject": d.subject, "to": d.to, "status": d.status}
                                         for d in drafts if d], "packs": list(dict.fromkeys(agent.packs))}


@router.post("/chat/reset", status_code=204)
def chat_reset(s: Session = Depends(tenant_db)):
    from ariadne.chat.agent import reset
    reset(s)


@router.get("/chat/history")
def chat_history(s: Session = Depends(tenant_db)):
    from sqlalchemy import select

    from ariadne.db.models import ChatHistory
    row = s.scalar(select(ChatHistory))
    return [t for t in (row.turns if row else []) if isinstance(t.get("content"), str)]


@router.get("/runs/halted")
def halted(s: Session = Depends(tenant_db)):
    h = runs.halted(s, _today(s))
    if h is None:
        return None
    return {**h, "failed_label": runs.what(h["failed"]) if h["failed"] else None,
            "waiting_labels": [runs.what(k) for k in h["waiting"]]}


@router.post("/runs/resume")
def resume(s: Session = Depends(tenant_db)):
    started = runs.resume(s, _today(s))
    if not started:
        raise HTTPException(422, "Nothing is paused today.")
    return {"queued": [r.kind for r in started]}


@router.get("/costs")
def costs(s: Session = Depends(tenant_db)):
    from ariadne.ops.costs import report
    return report(s)


@router.get("/export")
def export(s: Session = Depends(tenant_db)):
    from ariadne.ops.export import build_export
    data = build_export(s, get_store())
    name = f"ariadne-export-{_today(s).isoformat()}.zip"
    return Response(data, media_type="application/zip",
                    headers={"Content-Disposition": f"attachment; filename={name}", "Cache-Control": "no-store"})
