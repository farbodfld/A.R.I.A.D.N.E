"""Start-up migrations.

1. Schema: Alembic upgrade to head.
2. One-off fixes: functions registered with @fix("YYYY-MM-DD-name"). Each runs once per install,
   in name order, and is recorded in app_meta as "fix:<name>". A fix commits its own work; if it
   raises, it is not recorded and runs again on the next start.
"""
import logging
from pathlib import Path
from typing import Callable

from alembic import command
from alembic.config import Config
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from ariadne.db.base import get_engine
from ariadne.db.models import AppMeta

log = logging.getLogger(__name__)
MIGRATIONS = Path(__file__).resolve().parent / "migrations"

FIXES: dict[str, Callable[[Session], None]] = {}


def fix(name: str):
    def register(fn: Callable[[Session], None]):
        if name in FIXES:
            raise ValueError(f"duplicate fix name {name}")
        FIXES[name] = fn
        return fn
    return register


def alembic_config(engine: Engine) -> Config:
    cfg = Config()
    cfg.set_main_option("script_location", str(MIGRATIONS))
    # configparser treats % as interpolation: escape it (passwords and socket paths may contain it)
    cfg.set_main_option("sqlalchemy.url", engine.url.render_as_string(hide_password=False).replace("%", "%%"))
    return cfg


def upgrade_schema(engine: Engine) -> None:
    cfg = alembic_config(engine)
    with engine.begin() as conn:
        cfg.attributes["connection"] = conn
        command.upgrade(cfg, "head")


def run_fixes(engine: Engine) -> list[str]:
    applied = []
    for name in sorted(FIXES):
        with Session(engine) as s:
            if s.get(AppMeta, f"fix:{name}"):
                continue
            log.info("applying one-off fix %s", name)
            FIXES[name](s)
            s.add(AppMeta(key=f"fix:{name}", value="done"))
            s.commit()
            applied.append(name)
    return applied


def migrate(url: str | None = None) -> list[str]:
    engine = get_engine(url)
    upgrade_schema(engine)
    from ariadne.db import fixes  # noqa: F401  (register fixes)
    return run_fixes(engine)
