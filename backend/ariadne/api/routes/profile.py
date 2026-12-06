from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ariadne.api.deps import current_user, tenant_db
from ariadne.core.storage import get_store
from ariadne.db.models import User
from ariadne.llm.client import BudgetExceeded, LLMClient, LLMOutputError, MissingAPIKey
from ariadne.onboarding import profile as svc

router = APIRouter(prefix="/api/profile", tags=["profile"])


class ProfileOut(BaseModel):
    status: str
    data: svc.ProfileData
    missing_for_confirm: list[str]
    extracted_at: datetime | None = None
    confirmed_at: datetime | None = None
    check_these: list[str] = []


class ExtractIn(BaseModel):
    document_id: int | None = None
    replace: bool = False


def _out(row, check=()) -> ProfileOut:
    data = svc.data_of(row)
    return ProfileOut(status=row.status, data=data, missing_for_confirm=svc.missing_for_confirm(data),
                      extracted_at=row.extracted_at, confirmed_at=row.confirmed_at, check_these=list(check))


def llm_for(user_id: int) -> LLMClient:
    """Replaced in tests."""
    return LLMClient(user_id)


@router.get("", response_model=ProfileOut)
def read(s: Session = Depends(tenant_db)):
    return _out(svc.get(s))


@router.put("", response_model=ProfileOut)
def save(body: svc.ProfileData, s: Session = Depends(tenant_db)):
    return _out(svc.save(s, body))


@router.post("/confirm", response_model=ProfileOut)
def confirm(s: Session = Depends(tenant_db)):
    try:
        return _out(svc.confirm(s))
    except svc.ProfileError as e:
        raise HTTPException(422, str(e))


@router.post("/extract", response_model=ProfileOut)
def extract(body: ExtractIn, user: User = Depends(current_user)):
    try:
        row, check = svc.extract(user.id, get_store(), llm_for(user.id), body.document_id, body.replace)
    except LookupError:
        raise HTTPException(404, "Document not found.")
    except svc.ProfileError as e:
        raise HTTPException(409 if "already confirmed" in str(e) else 422, str(e))
    except MissingAPIKey as e:
        raise HTTPException(422, str(e))
    except BudgetExceeded as e:
        raise HTTPException(429, f"{e}. Raise the budget in Settings or try tomorrow.")
    except LLMOutputError:
        raise HTTPException(502, "The model could not read this CV. Try a PDF version, or fill the profile in by hand.")
    return _out(row, check)
