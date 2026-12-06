from sqlalchemy import inspect
from sqlalchemy.orm import Session

from ariadne.db import migrate as m
from ariadne.db.base import get_engine
from ariadne.db.models import AppMeta


def test_upgrade_creates_tables_and_is_idempotent():
    m.migrate()
    m.migrate()
    tables = set(inspect(get_engine()).get_table_names())
    assert {"app_meta", "alembic_version"} <= tables


def test_models_match_migrations():
    """Autogenerate finds no difference: every model change ships with a migration."""
    from alembic.autogenerate import compare_metadata
    from alembic.migration import MigrationContext

    from ariadne.db.base import Base
    m.migrate()
    with get_engine().connect() as conn:
        diff = compare_metadata(MigrationContext.configure(conn), Base.metadata)
    assert diff == []


def test_fix_runs_once(monkeypatch):
    calls = []
    monkeypatch.setattr(m, "FIXES", {})

    @m.fix("2026-12-06-test")
    def _f(s):
        calls.append(1)

    assert m.migrate() == ["2026-12-06-test"]
    assert m.migrate() == []
    assert calls == [1]
    with Session(get_engine()) as s:
        assert s.get(AppMeta, "fix:2026-12-06-test").value == "done"


def test_failing_fix_retries_next_start(monkeypatch):
    monkeypatch.setattr(m, "FIXES", {})
    state = {"fail": True}

    @m.fix("2026-12-06-flaky")
    def _f(s):
        if state["fail"]:
            raise RuntimeError("boom")

    try:
        m.migrate()
    except RuntimeError:
        pass
    state["fail"] = False
    assert m.migrate() == ["2026-12-06-flaky"]


def test_url_with_percent_sign():
    """A password like p%40ss must not break the migration config."""
    from sqlalchemy.engine import make_url
    from ariadne.db.base import make_engine
    eng = make_engine("sqlite:///" + str(__import__("tempfile").mkdtemp()) + "/a.db")
    cfg = m.alembic_config(eng)
    eng2 = make_engine("postgresql+psycopg://u:p%25ss@localhost/db")
    cfg2 = m.alembic_config(eng2)
    assert make_url(cfg2.get_main_option("sqlalchemy.url")).password == "p%ss"
    assert cfg.get_main_option("sqlalchemy.url").startswith("sqlite")
