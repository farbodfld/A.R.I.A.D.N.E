"""Sign up, log in, log out, the signed in account."""
from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ariadne.accounts import service
from ariadne.api.deps import current_user, system_db, tenant_db
from ariadne.auth import sessions
from ariadne.auth.passwords import WeakPassword
from ariadne.auth.throttle import login_throttle
from ariadne.core.config import get_settings
from ariadne.core.storage import get_store
from ariadne.db.models import User

router = APIRouter(prefix="/api", tags=["auth"])


class SignupIn(BaseModel):
    email: str
    password: str
    display_name: str


class LoginIn(BaseModel):
    email: str
    password: str


class PasswordChangeIn(BaseModel):
    current_password: str
    new_password: str


class DeleteIn(BaseModel):
    password: str


class MeOut(BaseModel):
    id: int
    email: str
    display_name: str


class MePatch(BaseModel):
    model_config = {"extra": "forbid"}
    display_name: str


def _me(u: User) -> MeOut:
    return MeOut(id=u.id, email=u.email, display_name=u.display_name)


def _set_cookie(response: Response, token: str) -> None:
    cfg = get_settings()
    response.set_cookie(sessions.COOKIE_NAME, token, max_age=cfg.session_days * 86400, httponly=True,
                        samesite="lax", secure=cfg.secure_cookies, path="/")


def _client(request: Request) -> str:
    return f"ip:{request.client.host}" if request.client else ""


@router.get("/auth/status")
def auth_status(s: Session = Depends(system_db)):
    cfg = get_settings()
    return {"signup_open": service.signup_open(s), "profile": cfg.profile.value,
            "multi_user": cfg.multi_user}


@router.post("/auth/signup", response_model=MeOut, status_code=201)
def signup(body: SignupIn, request: Request, response: Response, s: Session = Depends(system_db)):
    try:
        user = service.signup(s, body.email, body.password, body.display_name)
    except service.SignupClosed as e:
        raise HTTPException(status.HTTP_403_FORBIDDEN, str(e))
    except (service.AccountError, WeakPassword) as e:
        raise HTTPException(422, str(e))
    _set_cookie(response, sessions.create(s, user, request.headers.get("user-agent")))
    return _me(user)


@router.post("/auth/login", response_model=MeOut)
def login(body: LoginIn, request: Request, response: Response, s: Session = Depends(system_db)):
    keys = (f"email:{body.email.strip().lower()}", _client(request))
    if login_throttle.blocked(*keys):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS,
                            "Too many failed attempts. Try again in 15 minutes.")
    user = service.authenticate(s, body.email, body.password)
    if user is None:
        login_throttle.fail(*keys)
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Wrong email or password.")
    login_throttle.reset(keys[0])
    _set_cookie(response, sessions.create(s, user, request.headers.get("user-agent")))
    return _me(user)


@router.post("/auth/logout", status_code=204)
def logout(request: Request, response: Response, s: Session = Depends(system_db)):
    sessions.revoke(s, request.cookies.get(sessions.COOKIE_NAME))
    response.delete_cookie(sessions.COOKIE_NAME, path="/")
    response.status_code = 204
    return response


@router.get("/me", response_model=MeOut)
def me(user: User = Depends(current_user)):
    return _me(user)


@router.patch("/me", response_model=MeOut)
def update_me(body: MePatch, user: User = Depends(current_user), s: Session = Depends(tenant_db)):
    name = body.display_name.strip()
    if not name or len(name) > 120:
        raise HTTPException(422, "Enter your name (up to 120 characters).")
    row = s.get(User, user.id)
    row.display_name = name
    return _me(row)


@router.post("/me/password", status_code=204)
def change_password(body: PasswordChangeIn, request: Request, response: Response,
                    user: User = Depends(current_user), s: Session = Depends(system_db)):
    row = s.get(User, user.id)
    try:
        service.change_password(s, row, body.current_password, body.new_password)
    except (service.AccountError, WeakPassword) as e:
        raise HTTPException(422, str(e))
    sessions.revoke_all(s, row.id)                       # sign out everywhere else
    _set_cookie(response, sessions.create(s, row, request.headers.get("user-agent")))
    response.status_code = 204
    return response


@router.delete("/me", status_code=204)
def delete_me(body: DeleteIn, response: Response, user: User = Depends(current_user),
              s: Session = Depends(system_db)):
    row = s.get(User, user.id)
    try:
        service.delete_account(s, row, body.password, store=get_store())
    except service.AccountError as e:
        raise HTTPException(422, str(e))
    response.delete_cookie(sessions.COOKIE_NAME, path="/")
    response.status_code = 204
    return response
