from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from ariadne.api.deps import tenant_db
from ariadne.onboarding import status as svc

router = APIRouter(prefix="/api/onboarding", tags=["onboarding"])


@router.get("")
def read(s: Session = Depends(tenant_db)):
    return svc.steps(s)


@router.post("/finish")
def finish(s: Session = Depends(tenant_db)):
    try:
        return svc.finish(s)
    except svc.NotReady as e:
        raise HTTPException(422, str(e))
