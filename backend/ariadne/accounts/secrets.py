"""The user's encrypted credentials. Always used through a tenant session."""
from sqlalchemy import select
from sqlalchemy.orm import Session

from ariadne.core.crypto import Cipher, get_cipher
from ariadne.db.models import SECRET_KINDS, UserSecret
from ariadne.db.tenancy import TenancyError, current_tenant


def _check(s: Session, kind: str) -> None:
    if current_tenant(s) is None:
        raise TenancyError("secrets are only read or written in a tenant session")
    if kind not in SECRET_KINDS:
        raise ValueError(f"unknown secret kind {kind}")


def set_secret(s: Session, kind: str, value: str, cipher: Cipher | None = None) -> None:
    _check(s, kind)
    token = (cipher or get_cipher()).encrypt_str(value)
    row = s.scalar(select(UserSecret).where(UserSecret.kind == kind))
    if row:
        row.ciphertext = token
    else:
        s.add(UserSecret(kind=kind, ciphertext=token))
    s.flush()


def get_secret(s: Session, kind: str, cipher: Cipher | None = None) -> str | None:
    _check(s, kind)
    row = s.scalar(select(UserSecret).where(UserSecret.kind == kind))
    return (cipher or get_cipher()).decrypt_str(row.ciphertext) if row else None


def has_secret(s: Session, kind: str) -> bool:
    _check(s, kind)
    return s.scalar(select(UserSecret.id).where(UserSecret.kind == kind)) is not None


def delete_secret(s: Session, kind: str) -> None:
    _check(s, kind)
    row = s.scalar(select(UserSecret).where(UserSecret.kind == kind))
    if row:
        s.delete(row)
        s.flush()
