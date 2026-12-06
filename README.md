# ARIADNE

**Academic Research Intelligent Assistant for Doctoral Navigation & Enrollment.**

Ariadne gave Theseus a thread to find his way through the labyrinth. Here the labyrinth is hundreds of PhD adverts, deadlines and university portals, and the threads are email threads.

ARIADNE finds funded PhD positions in the UK in any subject, scores them against your own profile, drafts emails to supervisors, follows up, reads replies, prepares documents and portal applications, and never sends or submits anything without your approval.

> **Status: early development (Phase 1 of 8 done).** You can create your account and log in; the features below arrive phase by phase. See `docs/PLAN.md` and `docs/STATUS.md`.

## How ARIADNE is meant to be used

ARIADNE is source code you run yourself. Nobody hosts it for you, and nothing is shared between installs:

- your own database, on your own machine (or your own server);
- your own Anthropic API key, which pays for the model calls;
- your own Google Cloud OAuth client for Gmail;
- your own Telegram bot (optional).

Your documents, OAuth tokens, API key and bot token are encrypted at rest with a key that only your install has.

## Quick start (Docker)

Prerequisites: [Docker Desktop](https://www.docker.com/products/docker-desktop/) (or Docker Engine with Compose) and Git.

```bash
git clone <this repository> ariadne
cd ariadne
cp .env.example .env
# edit .env: set POSTGRES_PASSWORD to a long random string
docker compose up -d --build
```

Open http://localhost:3000 and create your account. On the default `local_single` profile only the first account can be created; after that the install is yours and sign up closes.

**Back up your encryption key.** On first start ARIADNE creates `data/secret.key` (unless you set `ARIADNE_SECRET_KEYS`). Without it your stored documents cannot be decrypted.

## Full setup guide

The complete step by step guide is written as each phase lands:

1. Anthropic API key (Phase 2)
2. Google Cloud project, Gmail API, OAuth consent screen published to Production, OAuth client (Phase 2)
3. Telegram bot with BotFather, linking your account (Phase 4)
4. Onboarding: documents, profile, research interests, FindAPhD and jobs.ac.uk search links (Phase 2)
5. Communication modes: web, Telegram, hybrid with Away (Phase 4)
6. Portals: option A (built in browser filler) and option B (Claude in Chrome portal session), and how to switch (Phase 7)
7. Backups, updates, deleting all your data (Phase 8)

## Deployment profiles

| `ARIADNE_PROFILE` | Use |
|---|---|
| `local_single` (default) | One person on their own laptop |
| `local_multi` | Several accounts sharing one install and one Telegram bot |
| `server` | Same as `local_multi` on a server behind HTTPS; requires `ARIADNE_SECRET_KEYS` and an https `ARIADNE_WEB_ORIGIN` |

Whatever the profile, each user only ever sees their own data: every table is scoped by user, and a test suite checks every table for it. `ARIADNE_SIGNUP` (`auto`, `open`, `closed`) controls who may create accounts.

## Development

```bash
# backend
cd backend
python -m venv .venv && . .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
pytest                                   # SQLite
TEST_POSTGRES_URL=postgresql+psycopg://postgres:pw@localhost:5432/postgres pytest   # PostgreSQL, a fresh database per test

# web
cd web
npm install
npm test
npm run dev        # http://localhost:3000, proxies /api to http://localhost:8000
```

Run the API locally against the Compose database with `ARIADNE_DATABASE_URL=postgresql+psycopg://ariadne:<password>@localhost:5432/ariadne ariadne api` (expose port 5432 in `docker-compose.yml` first).

## Repository layout

```
backend/   FastAPI API, worker and Telegram bot (Python, SQLAlchemy, Alembic)
web/       Next.js web app
docs/      PLAN.md (build plan), STATUS.md (progress)
data/      created at run time: encrypted documents, portal folders, key file (never committed)
```

## License

MIT. See [LICENSE](LICENSE).
