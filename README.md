# ARIADNE

**Academic Research Intelligent Assistant for Doctoral Navigation & Enrollment.**

Ariadne gave Theseus a thread to find his way through the labyrinth. Here the labyrinth is hundreds of PhD adverts, deadlines and university portals, and the threads are email threads.

ARIADNE finds funded PhD positions in the UK in any subject, scores them against your own profile, drafts emails to supervisors, follows up, reads replies, prepares documents and portal applications, and never sends or submits anything without your approval.

> **Status: early development (Phase 4 of 8 done).** Setup, the daily search, and first emails to supervisors with your approval in the web app or Telegram. Reading replies and reminders arrive in the next phase. See `docs/PLAN.md` and `docs/STATUS.md`.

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

### The daily search

Once setup is finished, every morning after your chosen time (in your timezone) ARIADNE reads each of your search links. For every advert it has not seen before it:

1. reads the advert page (once; it never downloads an advert it already screened);
2. asks Claude (the cheaper model) to judge funding, location and fit against your confirmed profile and interests, and to score it from 0 to 100: how well it matches your interests (40), how well your skills fit (40), how close it is to your past work (20);
3. applies the rules in code: outside the UK, a city you excluded, or funding you cannot use (for international applicants: home only or home rate fees; self funded if you chose to skip it) goes to **Checked and excluded** with the reason; positions below 35 are not tracked;
4. adds the rest to **Positions**, coloured green (70+), yellow (50 to 69) or orange (35 to 49).

It also updates deadlines that changed on the site, and closes positions whose advert was taken down (never one you already acted on). Press **Search now** on the Positions page to search immediately. The report of each search appears on your dashboard.

FindAPhD is read through a real Chrome window inside the worker container (the site blocks simple downloads), which is why the worker image is larger and the first build takes a few minutes.

If you change your research interests, press **Screen skipped adverts again** (setup step 4) so the next search looks again at adverts it skipped as off topic or low fit.

### First emails to supervisors

After each morning search, ARIADNE drafts first emails for positions whose advert invites contacting the supervisor (or says to contact them before applying), scoring at least your minimum, up to your daily number:

- one email per supervisor, even when several of their projects fit you (a paragraph for each);
- 120 to 180 words, specific to the advert, using only facts from your confirmed profile, signed with your name;
- your CV attached, and your transcripts when the advert asks for them; never "attached" when it is not;
- never asking for a meeting or call; a funding question only when the advert is unclear, once per university.

Each draft is also placed in your Gmail Drafts. Review them on **Review emails** (or in Telegram): **Approve** sends exactly what you see, **Edit** takes a full new text or an instruction such as "make it shorter", **Deny** drops it for good. A draft with a problem (for example it says transcripts are attached but you have not uploaded any) cannot be approved until it is fixed. Sending a draft yourself from Gmail, or deleting it there, is noticed too. Things only you can do (a missing supervisor address, a general office address) appear under **Your tasks**.

### Replies and reminders

ARIADNE reads your Gmail at your inbox times (setup step 7; by default 08:00, 14:00, 17:00 and 20:00 in your timezone; the morning check runs before the search). Each check looks back five days, so nothing is missed if a check fails. Press **Check inbox now** on **PhD email** to check at once.

- Only PhD correspondence is kept: mail from or to a supervisor or admissions office of a position you track, or an academic address that Claude judges to be about a PhD. Newsletters, job alerts, events and your own university's IT mail are skipped without reaching the model.
- Each new reply is read by Claude, which writes a one line summary, notes anything useful about the university or programme, and records tasks only you can do. A rejection or "position filled" closes the position; "apply through the portal" changes its apply method.
- When a reply needs an answer, a reply draft (in the same thread, signed with your name) waits on **Review emails**. If you already answered from Gmail, no draft is made. If the reply asks for files (transcripts, certificates), they are attached from your documents, and a statement or proposal is written for the project (see below); if a file is missing, the draft is blocked until you fix it.
- Automatic replies ("I am away") are recorded but do not count as a reply.
- The correspondence of each position is shown in its details on **Positions**.

**Reminders.** When a supervisor has not replied, ARIADNE drafts a short follow-up in the same thread after your reminder spacing (default every 14 days), at most your maximum (default 4, never more). There is no reminder after any real reply, for positions below your minimum score, for expired deadlines, or for a project grouped into another one from the same supervisor. A denied reminder is not drafted again. Just before drafting, ARIADNE checks the thread in Gmail once more: if a reply was missed, it is recorded and the reminder is dropped. If the original thread cannot be found, you get a task instead of a fresh email.

**Past email.** When you connect Gmail for the first time, ARIADNE imports your PhD email of the last 120 days (no replies are drafted for it), so reminders know who you already wrote to and who answered. To import from an earlier date, use **Import past email from** on **PhD email**, or send `/backfill 2026-09-01` to the bot.

### Statements and proposals

When an advert asks for a personal statement or a research proposal with the first email, or a supervisor asks for one in a reply, ARIADNE writes it for that project and attaches the PDF to the email. It uses only facts from your confirmed profile and follows the advert's length limit (otherwise 600 to 900 words for a statement, 1000 to 1500 for a proposal). Each document is kept with its position as Word (to edit) and PDF (to send), versioned v1, v2 and so on.

- **Read it before Approve.** The file is linked on **Review emails**, and in Telegram it is sent with the email.
- **Ask for changes.** Press **Edit** and say what to change, e.g. "make the statement shorter" (in Telegram, Reply to the file or the email). A new version replaces the old one on the email; the email text stays as it is.
- **Use your own.** On the position (Positions, then the position's details, **Statements and proposals**) you can upload your own statement or proposal. It replaces ARIADNE's version on emails of that position waiting for review, and unblocks a reply that was waiting for it.
- **University templates.** If the university has its own form or template, upload it there as **University template** (PDF or Word). Documents for that position then follow its sections, questions and word limits.
- You can also press **Write a statement** or **Write a proposal** on any position.

### Telegram bot (optional)

Each install has its own bot; nothing is shared with anyone.

1. In Telegram, open **@BotFather**, send `/newbot`, choose a name (e.g. "Ariadne") and a username ending in `bot` (e.g. `ariadne_yourname_bot`). BotFather replies with a token.
2. Put the token in `.env`: `ARIADNE_TELEGRAM_BOT_TOKEN=...`, then `docker compose up -d` again.
3. In ARIADNE choose the **Telegram** or **Both** mode (setup step 7), press **Link Telegram**, and open the link it shows (or send `/start CODE` to your bot). The code works for 15 minutes.

The bot answers only chats linked to an account on this install, and each chat only sees its own account. In **Both** mode, press **I am going away** on the dashboard (or send `/away` to the bot) and everything comes to Telegram until you press **I am back** (or `/back`). Commands: `/drafts`, `/show 27` (or `#27`), `/status`, `/tasks`, `/away`, `/back`, `/backfill 2026-09-01`, `/cancel`, `/unlink`.

### Coming in later phases

Portal filling and the option B setup (Phase 7), backups, updates and deleting all your data (Phase 8).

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
