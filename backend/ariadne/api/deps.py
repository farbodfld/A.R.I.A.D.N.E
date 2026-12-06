"""Request dependencies: database sessions, the signed in user, and their tenant session."""
from collections.abc import Iterator

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from ariadne.auth import sessions
from ariadne.db.base import new_session
from ariadne.db.models import User
from ariadne.db.tenancy import open_tenant_session


def system_db() -> Iterator[Session]:
    s = new_session()
    try:
        yield s
        s.commit()
    except Exception:
        s.rollback()
        raise
    finally:
        s.close()


def current_user(request: Request, s: Session = Depends(system_db)) -> User:
    user = sessions.resolve(s, request.cookies.get(sessions.COOKIE_NAME))
    s.commit()        # keep the sliding renewal, or the removal of an expired session, whatever happens next
    if user is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Not signed in.")
    return user


def tenant_db(user: User = Depends(current_user)) -> Iterator[Session]:
    """Everything a signed in user does with their data goes through this session."""
    s = open_tenant_session(user.id)
    try:
        yield s
        s.commit()
    except Exception:
        s.rollback()
        raise
    finally:
        s.close()
