from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from ariadne.accounts import settings as svc
from ariadne.api.deps import tenant_db

router = APIRouter(prefix="/api/me/settings", tags=["settings"])


@router.get("", response_model=svc.SettingsOut)
def read(s: Session = Depends(tenant_db)):
    return svc.to_out(svc.get(s))


@router.patch("", response_model=svc.SettingsOut)
def patch(body: svc.SettingsPatch, s: Session = Depends(tenant_db)):
    return svc.to_out(svc.update(s, body))
