"""FastAPI application: the web app and the Telegram bot both work through this API's services."""
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text

from ariadne import __version__
from ariadne.api.routes import (auth, credentials, documents, drafts, gmail, inbox, onboarding, ops, position_documents,
                                portals, positions, profile, search, settings as settings_routes, telegram)
from ariadne.api.security import CSRFMiddleware
from ariadne.core.config import get_settings
from ariadne.db.base import get_engine


def create_app() -> FastAPI:
    s = get_settings()
    app = FastAPI(title="ARIADNE", version=__version__)
    app.add_middleware(CORSMiddleware, allow_origins=[s.web_origin], allow_credentials=True,
                       allow_methods=["*"], allow_headers=["*"])
    app.add_middleware(CSRFMiddleware)
    app.include_router(auth.router)
    app.include_router(settings_routes.router)
    app.include_router(credentials.router)
    app.include_router(documents.router)
    app.include_router(profile.router)
    app.include_router(search.router)
    app.include_router(gmail.router)
    app.include_router(onboarding.router)
    app.include_router(positions.router)
    app.include_router(drafts.router)
    app.include_router(inbox.router)
    app.include_router(position_documents.router)
    app.include_router(portals.router)
    app.include_router(ops.router)
    app.include_router(telegram.router)

    @app.get("/api/health")
    def health():
        db_ok = True
        try:
            with get_engine().connect() as conn:
                conn.execute(text("SELECT 1"))
        except Exception:
            db_ok = False
        return {"status": "ok" if db_ok else "degraded", "version": __version__,
                "profile": s.profile.value, "database": db_ok}

    return app


app = create_app()
