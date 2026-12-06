# ARIADNE status

- 2026-12-06: Brief read, section 5 decisions taken with Farbod, plan written (docs/PLAN.md). Waiting for plan approval and the three open points before Phase 0.
- 2026-12-06: Farbod's feedback applied: own bot and own OAuth per install, portal option A default plus option B (one time Claude session setup), open source distribution with a 0 to 100 README. One open point left (decrypted files in portal folder).
- 2026-12-06: Three deployment profiles (local single, local multi, server) fixed; Telegram bot per install, chat id routing inside an install.
- 2026-12-06: Decrypted copies only in data/portals/<id>/ for open portals, removed by housekeeping (approved). Plan approved.
- 2026-12-06: **Phase 0 done.** Backend skeleton (config with 3 profiles, Fernet encryption with rotation and key file, encrypted per user blob store, SQLAlchemy base, Alembic + run once start-up fixes, FastAPI /api/health, worker and bot stubs, `ariadne` CLI, secret redacting logs): 26 tests pass. Web skeleton (Next.js 16, /api proxy, health badge): 6 tests pass, build and typecheck pass. Docker Compose (db, api, worker, bot, web on 127.0.0.1), .env.example, README stub. Not yet run under Docker (no Docker in the build VM).
- Next: Phase 1, multi-tenant data model and auth.
- 2026-12-06: MIT license added (LICENSE, README, pyproject, package.json).
