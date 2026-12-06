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
    sub.add_parser("gen-key", help="print a new encryption key for ARIADNE_SECRET_KEYS")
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
    elif args.cmd == "bot":
        from ariadne.bot.main import run
        run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
