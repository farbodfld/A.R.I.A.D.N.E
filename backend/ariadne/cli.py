"""Command line: `ariadne <command>`."""
import argparse
import sys

from ariadne.core.config import get_settings
from ariadne.core.logs import setup_logging


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="ariadne")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("migrate", help="apply database migrations and one-off fixes")
    api = sub.add_parser("api", help="run the API server (migrates first)")
    api.add_argument("--host", default="0.0.0.0")
    api.add_argument("--port", type=int, default=8000)
    sub.add_parser("worker", help="run the scheduler worker")
    sub.add_parser("bot", help="run the Telegram bot")
    sub.add_parser("portal-browser", help="run the portal browser service (option A)")
    sub.add_parser("gen-key", help="print a new encryption key for ARIADNE_SECRET_KEYS")
    disc = sub.add_parser("discover", help="queue and run a search now for one user (by email)")
    disc.add_argument("email")
    disc.add_argument("--source", choices=["jobsac", "findaphd", "all"], default="all")
    args = p.parse_args(argv)

    if args.cmd == "gen-key":
        from ariadne.core.crypto import generate_key
        print(generate_key())
        return 0

    setup_logging(get_settings().log_level)
    if args.cmd == "migrate":
        from ariadne.db.migrate import migrate
        applied = migrate()
        print(f"database up to date; fixes applied: {len(applied)}")
    elif args.cmd == "api":
        import uvicorn
        from ariadne.db.migrate import migrate
        migrate()
        uvicorn.run("ariadne.api.main:app", host=args.host, port=args.port)
    elif args.cmd == "worker":
        from ariadne.worker.main import run
        run()
    elif args.cmd == "discover":
        from sqlalchemy import select
        from ariadne.db.models import User
        from ariadne.db.tenancy import system_session, tenant_session
        from ariadne.discovery import runs
        with system_session() as s:
            uid = s.scalar(select(User.id).where(User.email == args.email.strip().lower()))
        if uid is None:
            print(f"no user {args.email}")
            return 1
        kinds = ["jobsac", "findaphd"] if args.source == "all" else [args.source]
        with tenant_session(uid) as s:
            runs.request(s, kinds)
        print(f"carried out {runs.work_queue()} run(s); see the web app for the results")
    elif args.cmd == "portal-browser":
        from ariadne.portal.service import serve
        serve()
    elif args.cmd == "bot":
        from ariadne.bot.main import run
        run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
