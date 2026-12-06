# ARIADNE

**Academic Research Intelligent Assistant for Doctoral Navigation & Enrollment.**

Ariadne gave Theseus a thread to find his way through the labyrinth. Here the labyrinth is hundreds of PhD adverts, deadlines and university portals, and the threads are email threads.

ARIADNE finds funded PhD positions in the UK in any subject, scores them against your own profile, drafts emails to supervisors, follows up, reads replies, prepares documents and portal applications, and never sends or submits anything without your approval.

> **Status: early development (Phase 2 of 8 done).** You can create your account and complete setup (documents, profile, interests, search links, Gmail). The daily search and outreach arrive in the next phases. See `docs/PLAN.md` and `docs/STATUS.md`.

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

## Setup guide

After `docker compose up`, open http://localhost:3000, create your account, and follow **Set up ARIADNE**. Each step below matches a step there.

### 1. Anthropic API key

ARIADNE uses Claude through your own key, so model costs go to your own Anthropic account.

1. Sign in at [console.anthropic.com](https://console.anthropic.com), add a payment method and some credit (Billing).
2. Settings → API keys → Create key. Copy it (it starts with `sk-ant-`).
3. Paste it in step 1. ARIADNE checks it with Anthropic before saving it, encrypted.

You set a daily spending limit in the last step (default 3 USD). When it is reached, ARIADNE stops model calls until midnight in your timezone.

### 2. Your documents

Upload your CV, transcripts, degree certificates and, if you have one, an English test result. PDF works best (Word, PNG and JPEG are accepted). Files are encrypted on your computer. ARIADNE attaches these real files when a supervisor asks for them, always after your approval.

### 3. Your profile

Press **Read my CV**: Claude reads your CV into a draft profile (degrees, grades, modules, thesis, experience, projects, publications, referees). Check every field, correct anything wrong, choose your fee status (home or international), list anything you never want mentioned, then **Save and confirm**. ARIADNE only ever states facts from this confirmed profile.

### 4. Research interests

Describe what you want to research, add keywords, and say what you will not consider (topics, cities, self funded positions, home fees only positions).

### 5. Search links

ARIADNE checks your own search pages every day:

1. Search on [findaphd.com](https://www.findaphd.com) or [jobs.ac.uk](https://www.jobs.ac.uk) for your field.
2. Apply filters on the site: a UK location, your subject, and funding. On FindAPhD, choose "non-EU students" if you need international fees covered. On jobs.ac.uk, choose job type "PhDs".
3. Copy the address of the results page and paste it in step 5. Add one link per subject area (up to 10).

**Suggest links from my keywords** builds a starting point from your keywords: open it, refine the filters, and paste back the final address.

### 6. Gmail

You connect Gmail through your own Google Cloud project. Nothing passes through anyone else. About 10 minutes, once.

1. Go to [console.cloud.google.com](https://console.cloud.google.com) and create a project (e.g. "ARIADNE").
2. **APIs & Services → Library**: search "Gmail API" and press **Enable**.
3. **Google Auth Platform** (called "OAuth consent screen" in older menus) → **Get started**: app name "ARIADNE", your email as support and contact email, audience **External**. Save.
4. **Data access → Add or remove scopes**: add `.../auth/gmail.readonly` and `.../auth/gmail.compose`. Save.
5. **Audience → Publish app**, and confirm **In production**. Do not skip this: while the app is in Testing, Google disconnects it every 7 days. Google will not review the app; that is fine for your own use.
6. **Clients → Create client**: type **Web application**. Under **Authorised redirect URIs** add exactly the address shown in step 6 of ARIADNE (by default `http://localhost:3000/api/gmail/callback`). Create, then **Download JSON**.
7. In ARIADNE step 6, upload that JSON file and press **Connect Gmail**.
8. Google shows "Google hasn't verified this app". This is expected for an app you made yourself: press **Advanced → Go to ARIADNE (unsafe)**, then **tick both permissions** (read your email; manage drafts and send email) and continue.

What ARIADNE can do with your Gmail: read messages (it reads whole threads, to see supervisors' replies), create drafts, and send an email only after you approve its exact text and attachments. It cannot delete mail or change labels. Disconnecting in ARIADNE also revokes its access at Google.

### 7. How ARIADNE works for you

Choose where you review and approve (web, Telegram, or both with an Away switch), your daily routine, how many first emails a day, the minimum fit score (positions below it are skipped), reminder spacing (at most 4 reminders per position), your daily model budget, and how university portals are filled (A: ARIADNE fills them in a browser window, B: your own Claude session with Claude in Chrome). You always press Submit yourself.

### Coming in later phases

Telegram bot (Phase 4), portal filling and the option B setup (Phase 7), backups, updates and deleting all your data (Phase 8).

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
