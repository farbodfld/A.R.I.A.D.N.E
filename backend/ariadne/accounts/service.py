"""Accounts: sign up, log in, change password, delete everything."""
import re

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ariadne.auth import passwords
from ariadne.core.config import Profile, get_settings
from ariadne.core.timeutil import utcnow
from ariadne.db.models import User, UserSettings

_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class AccountError(ValueError):
    pass


class SignupClosed(AccountError):
    pass


def normalise_email(email: str) -> str:
    e = (email or "").strip().lower()
    if not _EMAIL.match(e) or len(e) > 320:
        raise AccountError("Enter a valid email address.")
    return e


def user_count(s: Session) -> int:
    return s.scalar(select(func.count()).select_from(User)) or 0


def signup_open(s: Session) -> bool:
    cfg = get_settings()
    if cfg.signup == "open":
        return True
    if cfg.signup == "closed":
        return user_count(s) == 0          # an install always allows its very first account
    if cfg.profile is Profile.LOCAL_SINGLE:
        return user_count(s) == 0
    return True


def signup(s: Session, email: str, password: str, display_name: str) -> User:
    """System session. Creates the user and their default settings."""
    if not signup_open(s):
        raise SignupClosed("Sign up is closed on this ARIADNE install.")
    email = normalise_email(email)
    name = (display_name or "").strip()
    if not name or len(name) > 120:
        raise AccountError("Enter your name (up to 120 characters).")
    passwords.check_strength(password, email)
    if s.scalar(select(User.id).where(User.email == email)):
        raise AccountError("An account with this email already exists.")
    user = User(email=email, password_hash=passwords.hash_password(password), display_name=name,
                is_active=True)
    s.add(user)
    s.flush()
    s.add(UserSettings(user_id=user.id))
    s.flush()
    return user


def authenticate(s: Session, email: str, password: str) -> User | None:
    """System session. None for a wrong email or password (same time either way)."""
    try:
        email = normalise_email(email)
    except AccountError:
        passwords.verify_password(passwords.DUMMY_HASH, password or "")
        return None
    user = s.scalar(select(User).where(User.email == email))
    if user is None or not user.is_active:
        passwords.verify_password(passwords.DUMMY_HASH, password or "")
        return None
    if not passwords.verify_password(user.password_hash, password or ""):
        return None
    if passwords.needs_rehash(user.password_hash):
        user.password_hash = passwords.hash_password(password)
    user.last_login_at = utcnow()
    return user


def change_password(s: Session, user: User, current: str, new: str) -> None:
    if not passwords.verify_password(user.password_hash, current or ""):
        raise AccountError("The current password is wrong.")
    passwords.check_strength(new, user.email)
    user.password_hash = passwords.hash_password(new)


def delete_account(s: Session, user: User, password: str, store=None) -> None:
    """System session. Removes the user, every row they own (ON DELETE CASCADE) and their files."""
    if not passwords.verify_password(user.password_hash, password or ""):
        raise AccountError("The password is wrong.")
    uid = user.id
    if store is not None:
        store.delete_user(uid)
    remove_local_files(uid)
    s.delete(user)
    s.flush()


def remove_local_files(uid: int) -> None:
    """Portal packs (decrypted copies), the option B kit and the portal browser profile of this user."""
    import shutil

    from ariadne.core.config import get_settings
    st = get_settings()
    for folder in (st.portals_dir / f"u{uid}", st.data_dir / "browser" / f"u{uid}"):
        shutil.rmtree(folder, ignore_errors=True)
