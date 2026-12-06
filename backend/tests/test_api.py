from fastapi.testclient import TestClient

from ariadne.api.main import create_app
from ariadne.db.migrate import migrate


def test_health():
    migrate()
    r = TestClient(create_app()).get("/api/health")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok" and body["database"] is True
    assert body["profile"] == "local_single"


def test_health_reports_degraded_database(monkeypatch, tmp_path):
    monkeypatch.setenv("ARIADNE_DATABASE_URL", "postgresql+psycopg://x:y@127.0.0.1:1/none")
    r = TestClient(create_app()).get("/api/health")
    assert r.json()["status"] == "degraded"
