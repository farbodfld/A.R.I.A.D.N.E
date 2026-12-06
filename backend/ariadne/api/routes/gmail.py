from urllib.parse import urlencode

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field

from ariadne.api.deps import current_user
from ariadne.core.config import get_settings
from ariadne.db.models import User
from ariadne.mail import gmail_auth as auth

router = APIRouter(prefix="/api/gmail", tags=["gmail"])


class ClientIn(BaseModel):
    client_json: str = Field(max_length=20000)


@router.get("/status")
def status(user: User = Depends(current_user)):
    return auth.status(user.id)


@router.put("/client")
def save_client(body: ClientIn, user: User = Depends(current_user)):
    try:
        auth.save_client(user.id, body.client_json)
    except auth.GmailAuthError as e:
        raise HTTPException(422, str(e))
    return auth.status(user.id)


@router.delete("/client", status_code=204)
def remove_client(user: User = Depends(current_user)):
    auth.remove_client(user.id)


@router.post("/connect")
def connect(user: User = Depends(current_user)):
    try:
        return {"url": auth.start(user.id)}
    except auth.GmailAuthError as e:
        raise HTTPException(422, str(e))


@router.get("/callback")
def callback(state: str = "", code: str = "", error: str = "", user: User = Depends(current_user)):
    back = get_settings().web_origin.rstrip("/") + "/app/onboarding?"
    if error:
        msg = "You cancelled the Google sign in." if error == "access_denied" else f"Google said: {error}"
        return RedirectResponse(back + urlencode({"step": "gmail", "gmail_error": msg}), status_code=303)
    try:
        auth.finish(user.id, state, code)
    except auth.GmailAuthError as e:
        return RedirectResponse(back + urlencode({"step": "gmail", "gmail_error": str(e)}), status_code=303)
    return RedirectResponse(back + urlencode({"step": "gmail", "gmail": "connected"}), status_code=303)


@router.delete("", status_code=204)
def disconnect(user: User = Depends(current_user)):
    auth.disconnect(user.id)
