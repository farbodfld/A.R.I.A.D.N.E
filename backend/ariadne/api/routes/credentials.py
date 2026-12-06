"""The user's own Anthropic API key: saved encrypted, after a live check that Anthropic accepts it."""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ariadne.accounts import secrets
from ariadne.api.deps import current_user, tenant_db
from ariadne.db.models import User
from ariadne.llm.client import budget_for, spent_today

router = APIRouter(prefix="/api", tags=["credentials"])


class KeyIn(BaseModel):
    api_key: str


class KeyProblem(Exception):
    pass


def validate_anthropic_key(key: str) -> None:
    """Lists models with the key: costs nothing and proves the key works. Replaced in tests."""
    import anthropic
    try:
        anthropic.Anthropic(api_key=key, max_retries=1, timeout=20).models.list(limit=1)
    except anthropic.AuthenticationError:
        raise KeyProblem("Anthropic rejected this key. Check that you copied all of it.")
    except anthropic.PermissionDeniedError:
        raise KeyProblem("This key has no permission to use the API.")
    except anthropic.APIConnectionError:
        raise KeyProblem("Could not reach Anthropic to check the key. Check the internet connection and try again.")


def _hint(key: str | None) -> str | None:
    return f"...{key[-4:]}" if key else None


@router.get("/credentials")
def status(s: Session = Depends(tenant_db)):
    return {"anthropic": {"set": secrets.has_secret(s, "anthropic_api_key"),
                          "hint": _hint(secrets.get_secret(s, "anthropic_api_key"))}}


@router.put("/credentials/anthropic")
def set_key(body: KeyIn, s: Session = Depends(tenant_db)):
    key = body.api_key.strip()
    if not key.startswith("sk-ant-") or len(key) < 20 or len(key) > 300:
        raise HTTPException(422, "An Anthropic API key starts with sk-ant-. Copy it from console.anthropic.com.")
    try:
        validate_anthropic_key(key)
    except KeyProblem as e:
        raise HTTPException(422, str(e))
    secrets.set_secret(s, "anthropic_api_key", key)
    return {"set": True, "hint": _hint(key)}


@router.delete("/credentials/anthropic", status_code=204)
def delete_key(s: Session = Depends(tenant_db)):
    secrets.delete_secret(s, "anthropic_api_key")


@router.get("/usage/today")
def usage_today(user: User = Depends(current_user)):
    return {"spent_usd": round(spent_today(user.id), 4), "budget_usd": budget_for(user.id)}
