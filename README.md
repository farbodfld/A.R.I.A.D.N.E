# ARIADNE

**Academic Research Intelligent Assistant for Doctoral Navigation & Enrollment.**

Ariadne gave Theseus a thread to find his way through the labyrinth. Here the labyrinth is hundreds of PhD adverts, deadlines and university portals, and the threads are email threads.

ARIADNE finds funded PhD positions in the UK in any subject, scores them against your own profile, drafts emails to supervisors, follows up, reads replies, prepares documents and portal applications, and never sends or submits anything without your approval.

> **Status: all planned features are built (phases 0 to 8) and tested automatically, but not yet run against real accounts and real university portals.** Expect rough edges on first use, and report them. See `docs/PLAN.md` and `docs/STATUS.md`.

**New here? Read this file from top to bottom once.** It takes you from nothing to a running ARIADNE: what you need, how to start it, every setup step, how each feature works, and how to keep it running.

## How ARIADNE is meant to be used

ARIADNE is source code you run yourself. Nobody hosts it for you, and nothing is shared between installs:

- your own database, on your own machine (or your own server);
- your own Anthropic API key, which pays for the model calls;
- your own Google Cloud OAuth client for Gmail;
- your own Telegram bot (optional).

Your documents, OAuth tokens, API key and bot token are encrypted at rest with a key that only your install has.

## What you need before you start

- A computer that can run [Docker Desktop](https://www.docker.com/products/docker-desktop/) (Windows, macOS or Linux), with about 5 GB free, and [Git](https://git-scm.com/downloads).
- An [Anthropic](https://console.anthropic.com) account with a payment method and some credit: it pays for the model calls (you set a daily limit).
- A Google account with Gmail, which ARIADNE reads and drafts in (you create your own Google Cloud OAuth client, step 6 below, about 10 minutes).
- Your CV, transcripts and degree certificates as PDF files.
- Optional: Telegram, to review and approve from your phone.
- Optional: a Claude subscription with Claude in Chrome, if you want portals filled by your own Claude session (option B) instead of with your API key.

Set aside about an hour for the first setup.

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

FindAPhD is read through a real Chrome window inside the worker container (the site blocks simple downloads), which is why the worker image is larger and the first build takes a few minutes. The `portal` service (option A's browser window) is built from the same image plus a screen viewer.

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

### University portals

Many PhDs are applied for through the university's own application portal. ARIADNE prepares a **portal pack** for each one and helps fill the portal; **you always log in, and you always press Submit yourself**. ARIADNE never types passwords, passport, visa or bank details, never answers immigration questions or declarations, and never pays fees.

**Packs.** Every morning ARIADNE prepares packs for portal positions a supervisor told you to apply to, and for good fits (score 65+) whose deadline is within 10 days. On **Portals** you can also press **Prepare pack** for any other portal position. A pack costs nothing (no model calls) and holds:

- the position, deadline, programme cap (some doctoral programmes allow only 2 or 3 projects per applicant), institution rules, your contact history with the supervisor, your referees, English evidence and fee status (`portal_pack.json` and `Portal_Pack.md`);
- `files/`: copies of the files to upload: your CV, transcripts, certificates, English test, and the statement, proposal and university template of that position.

Packs are in `data/portals/u<your account number>/<position number>/` in your ARIADNE folder. The copies in `files/` are not encrypted (the portal needs real files), so they are removed as soon as you record the application as submitted or skipped. You get reminders 7, 3, 1 and 0 days before the deadline.

There are two ways to fill a portal. Choose one in Set up ARIADNE, step 7 (**University portals**). You can switch at any time.

#### Option A (default): ARIADNE fills the portal in its own browser window

1. On **Portals**, press **Fill with ARIADNE** on a pack.
2. Open the portal window at http://localhost:6080/vnc.html (the link is on the page). It is a real Chrome window running inside ARIADNE, which you see and use in your browser.
3. In that window, go to the application form, and log in or create the account yourself. Then press **Continue** on the Portals page.
4. ARIADNE fills the portal page by page with Claude (your API key; a portal costs roughly the same as a few emails), uploads files from the pack and presses Save or Next. It stops and tells you when only you can do something (a login, passport or visa details, a question your profile cannot answer): do it in the window, then press **Continue** again.
5. When every page is filled, check each page in the window, then press Submit there yourself. Back on Portals, press **I submitted** (with the reference number if you have one), or send `/done 301 REF123` to the bot. If you put files you changed in the pack's `submitted/` folder first, they are stored with the position.
6. **Stop and close the window** closes the browser. Its sign ins are kept for next time (in `data/browser/`).

Only one portal window is open at a time. While you are away (Telegram mode, or Away in Both mode) only packs are prepared.

#### Option B: your own Claude session with Claude in Chrome

No API cost for portals: the work is done by your Claude subscription. Set it up once:

1. In ARIADNE, choose **B. Your Claude session fills it** under University portals (Set up ARIADNE, step 7), then open **Portals** and press **Show the kit**.
2. In Claude, create a Project (any name, e.g. "Find PhD") and paste the **project instructions** into it.
3. Download the **portal-apply** skill and add it to Claude as a skill.
4. Connect the folder `data/portals/u<your account number>/` in your ARIADNE folder to the session (the exact path is shown on the Portals page).
5. Install and turn on Claude in Chrome.

After that, for any pack, type `portal 301` in that session. Claude reads the pack, opens the advert and the portal in your Chrome, writes documents on the university's own template when needed (showing them to you first), fills the portal and stops before Submit. After you press Submit, it puts the final files and `submitted.json` in the pack's `submitted/` folder; then press **I submitted** in ARIADNE (or `/done 301 REF123`) and they are stored with the position.

The kit is also saved in `data/portals/u<your account number>/claude-portal-kit/`. Press **Show the kit** again after changing your name in the profile.

#### Switching between A and B

- **A to B:** do the one time setup above (steps 1 to 5). Existing packs work as they are: type `portal <number>` in your Claude session. If an ARIADNE portal window is open, press **Stop and close the window** first.
- **B to A:** choose **A. ARIADNE fills the portal** in step 7. Packs stay where they are; press **Fill with ARIADNE**. Your Claude Project can stay; it is simply not used.
- A pack is the same for both options, so you can also finish one application with the other option.

### Telegram bot (optional)

Each install has its own bot; nothing is shared with anyone.

1. In Telegram, open **@BotFather**, send `/newbot`, choose a name (e.g. "Ariadne") and a username ending in `bot` (e.g. `ariadne_yourname_bot`). BotFather replies with a token.
2. Put the token in `.env`: `ARIADNE_TELEGRAM_BOT_TOKEN=...`, then `docker compose up -d` again.
3. In ARIADNE choose the **Telegram** or **Both** mode (setup step 7), press **Link Telegram**, and open the link it shows (or send `/start CODE` to your bot). The code works for 15 minutes.

The bot answers only chats linked to an account on this install, and each chat only sees its own account. In **Both** mode, press **I am going away** on the dashboard (or send `/away` to the bot) and everything comes to Telegram until you press **I am back** (or `/back`). Commands: `/drafts`, `/show 27` (or `#27`), `/status`, `/tasks`, `/away`, `/back`, `/backfill 2026-09-01`, `/portals`, `/done 301 REF123`, `/skip 301`, `/resume`, `/newchat`, `/cancel`, `/unlink`. Anything else you write goes to the assistant.

### The assistant

Open **Assistant** (top of the dashboard), or just write to the Telegram bot: anything that is not a command goes to the assistant. Ask about your positions, emails, deadlines and costs ("which deadlines are this week?", "what did Dr Smith say?"), or ask it to prepare things: a first email, a statement or proposal, a portal pack, a change to a draft, a supervisor address you found. It looks everything up in your own data and never guesses; counts come from the whole table, computed in code. **It never sends anything**: the drafts it prepares wait on Review emails for your Approve. **New conversation** (or `/newchat`) starts afresh. It uses the stronger model, so each question costs a little.

### Daily summary and when a step fails

Every morning, after the inbox, the searches, the emails and the portal packs, ARIADNE tidies up: positions whose deadline passed without an application are closed (never one you applied to, and their waiting drafts are dropped), stale portal copies are removed, and you get a summary of where every open position stands and which deadlines are within 7 days.

If a step fails (for example the daily budget is used up, the API key was removed, or Gmail needs connecting again), the steps after it wait instead of running on a half finished state. The dashboard shows **Today's work is paused** with the reason. Fix it, then press **Resume** (or send `/resume`): ARIADNE goes on from the step that failed. The next morning everything runs afresh anyway.

### Costs

**Account and costs** shows what the model calls cost today against your daily budget, each day of the last 30 days, and by task. When the budget is reached, model calls stop until midnight in your timezone, and the step that needed one waits (see above). Change the budget in Set up ARIADNE, step 7. Screening adverts uses the cheaper model; emails, statements, proposals, portal filling and the assistant use the stronger one, so they cost more per call.

### Export and delete your data

On **Account and costs**:
- **Download export** gives you one zip with every record ARIADNE keeps for you (`data.json`) and all your files, decrypted (`files/`). Your API key and tokens are not included.
- **Delete everything** removes your account, every record, every stored file, your portal packs and the portal browser profile from this install. It cannot be undone. Also remove ARIADNE's access in your Google account's security settings (third party apps) and delete your bot in BotFather if you no longer need it.

## Running it

### Updating

```bash
git pull
docker compose up -d --build
```

Database changes are applied automatically when the API starts. Your data in `data/` and in the database volume is kept.

### Backups

Back up three things:
1. `data/secret.key` (or your `ARIADNE_SECRET_KEYS`): without it, nothing stored can be decrypted. Keep a copy somewhere safe, apart from the backups below.
2. The database:
   ```bash
   docker compose exec -T db pg_dump -U ariadne ariadne > ariadne-$(date +%F).sql
   ```
3. The `data/` folder (encrypted files in `data/blobs/`, portal packs, the browser profile).

To restore on a new machine: put back `data/` and your key, start only the database (`docker compose up -d db`), load the dump (`docker compose exec -T db psql -U ariadne ariadne < ariadne-YYYY-MM-DD.sql`), then `docker compose up -d`.

### Troubleshooting

- **`docker compose` says it cannot connect to the Docker engine** (e.g. `dockerDesktopLinuxEngine` not found): Docker Desktop is not running. Start it, wait until it says it is running, then try again.
- **http://localhost:3000 does not open**: check `docker compose ps`; every service should be running or healthy. `docker compose logs api` shows why one is not. Another program may already use port 3000 or 8000.
- **Gmail disconnects after a week**: the Google app is still in Testing. Publish it (step 6, point 5) and connect again.
- **"Google hasn't verified this app"**: expected for your own app; see step 6, point 8.
- **Today's work is paused**: a step failed (often the daily budget or the API key). Fix the cause, then press Resume on the dashboard.
- **The portal window (http://localhost:6080/vnc.html) is blank**: `docker compose logs portal`; press Stop and then Fill with ARIADNE again.
- **The Telegram bot does not answer**: check `ARIADNE_TELEGRAM_BOT_TOKEN` in `.env`, run `docker compose up -d` again, and link the chat from the dashboard.

### Logs and stopping

`docker compose logs -f worker` (or `api`, `bot`, `portal`) shows what is happening. `docker compose stop` stops ARIADNE; `docker compose up -d` starts it again, and runs that were interrupted are marked as failed so they can run again.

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
