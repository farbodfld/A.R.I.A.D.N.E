# ARIADNE build plan

Status: approved 6 Dec 2026. Phase 0 done.
Source brief: `phd-assistant/Claude outputs/ARIADNE_BRIEF.md` (read only; phd-assistant is never modified).

## 1. Decisions taken (6 Dec 2026)

| Topic | Decision |
|---|---|
| Interface | Web app (Next.js) and Telegram, with three communication modes (section 3) |
| Hosting | Local first: each user runs ARIADNE on their own laptop with Docker Compose. Code stays host agnostic so a server deploy needs no rewrite |
| Multi-user | One user per install in practice, but every table carries `user_id` and every query is user scoped (multi-tenant ready, with tests that prove isolation) |
| Model costs | The user's own Anthropic API key (encrypted), with a daily budget the user sets |
| Mailbox | Gmail OAuth per user, scopes `gmail.readonly` + `gmail.compose`. Mail provider behind an interface so Outlook can be added |
| Privacy | Documents, OAuth tokens, API keys and bot tokens encrypted at rest with a local key; full delete-my-data and export; logs never contain email bodies or document text |
| Portals | Depends on the mode (section 4) |
| Web stack | Next.js (frontend) + FastAPI (backend) + PostgreSQL |

## 2. Architecture

```
Ariadne/
  backend/            FastAPI app + worker + Telegram bot (Python 3.11, SQLAlchemy 2, Alembic)
    ariadne/
      api/            REST endpoints used by the web app (and by the bot through services)
      core/           config, crypto (Fernet), auth (argon2 + session cookie), tenancy guard
      db/             models, repositories (always user scoped), startup migrations
      onboarding/     CV parsing, profile extraction and confirmation, search link builder
      discovery/      findaphd, jobsac parsers; screen (cheap model); score (strong model)
      outreach/       contact policy, first emails (grouped per supervisor), recipients
      mail/           provider interface; gmail/ implementation; inbox, analysis, reminders
      documents/      statements, proposals (docx + pdf, versioned, JSON copy)
      portal/         packs, Claude session kit, browser filler
      approvals/      drafts, review queue by category, send guard (attachments, greeting, text checks)
      notify/         notification outbox, channel router (web, telegram, away mode)
      telegram/       bot (long polling, works on localhost, no public URL needed)
      chat/           chat agent with tools over the user's own data
      ops/            scheduler (per user timezone), housekeeping, budgets, alerts
      rules/          text checks, funding rules, institution knowledge
      llm/            router (cheap / strong), pricing, per user key and budget
      sops/           English SOP templates, filled from the user's profile at run time
      knowledge/      institutions.yaml, programmes.yaml (public facts only)
    tests/
  web/                Next.js app: sign up, onboarding wizard, documents, positions, review dashboard, chat, settings
  docker-compose.yml  postgres, api, worker, bot, web
  docs/PLAN.md, STATUS.md
```

Processes: `api` (FastAPI), `worker` (scheduler: morning chain and inbox checks per user), `bot` (Telegram, one bot per install, created by the user with BotFather during onboarding), `web` (Next.js on localhost:3000). All share one Postgres. Documents live in an encrypted file store (`data/blobs/`, local volume; S3 compatible later).

## 3. Communication modes

The user picks a mode in onboarding and can change it any time.

| Mode | Where the user sees and decides things |
|---|---|
| `web` | Dashboard only. Notifications wait in the web inbox |
| `telegram` | Everything that needs a decision goes to Telegram (Approve / Edit / Deny, questions, reports). The web app is still used for onboarding, uploads and profile edits |
| `hybrid` | Web while the user is at the laptop. An **Away** switch (button in the web app, `/away` and `/back` in Telegram) moves all notifications and approvals to Telegram while the laptop keeps working |

One notification outbox, one channel router. A draft can be decided from either channel; the first decision wins and the other channel's message is updated (idempotent).

Note: because the web app runs on localhost, it is not reachable from a phone. Telegram is the only remote channel, which is why `hybrid` exists.

## 4. Portals by mode

The user always presses Submit. ARIADNE never types passwords, pays fees, or answers immigration or visa questions.

1. **Every mode: portal pack** in a fixed local folder, `data/portals/<id>/`: `portal_pack.md`, `portal_pack.json` (position, deadline, programme cap and the user's other open positions in that programme, institution rules, contact history, referees, what is left for the user) and the files to upload.
2. **Web mode, option A (default): ARIADNE's own browser filler.** Playwright opens a visible Chrome window with a dedicated profile and fills the portal page by page with the user's API key, then stops before Submit.
3. **Option B: Claude in Chrome portal session (no API cost).** Set up once, then reused for every portal:
   - ARIADNE generates `claude-portal-kit/` once: `PROJECT_INSTRUCTIONS.md` and a `portal-apply` skill (SKILL.md), both written from the user's settings, not per position.
   - One time setup (fully described in the README): create a Claude Project (any name, e.g. "Find PhD"), paste the instructions, add the skill, connect the local `data/portals/` folder, enable Claude in Chrome.
   - After that the user only types `portal 301` in that session. The session reads `data/portals/301/portal_pack.json` locally, opens the advert and portal in Chrome, writes documents on the university's template, fills the portal and stops before Submit.
   - The README has a step by step guide for switching from A to B (and back): one setting in ARIADNE plus the one time setup.
4. **Telegram mode or Away:** only packs are prepared (no browser while the user is away). Telegram tells the user "Portal #301 is ready" so they can run option A or B when back at the laptop.

## 5. Rules from the brief, built in with tests

Every rule in brief section 3 becomes a guard in code plus a test, for example:
- Approve is blocked when the text says "attached" and no file is attached, when the greeting name does not match the address, or when text checks fail (dash connectors, stock phrases, meeting requests, length 120 to 180 words for first emails).
- No meeting request unless the supervisor offered one.
- Reminders: live thread check before drafting and again at Approve; auto replies ignored; max 4; not for expired or under 50 fit.
- Status counts computed by SQL over the whole table, never by a model.
- Housekeeping never closes a position the user applied to.
- Programme cap check before any portal work.
- Honesty: generated text is checked against the confirmed profile (grades, publications, test scores must appear there).
- Tenancy: a test suite that creates two users and asserts that no endpoint, repository or tool leaks across them.

## 6. Phases (each ends with passing tests and a STATUS.md update)

| # | Phase | Delivers |
|---|---|---|
| 0 | Skeleton | Repo layout, Docker Compose, config, crypto, Alembic, startup migrations, pytest + Next.js test setup |
| 1 | Data model + auth | Multi-tenant models, user scoped repositories, sign up / log in, tenancy tests |
| 2 | Onboarding | Upload documents (encrypted), CV to profile extraction, confirm/correct form, interests and exclusions, search link builder (guide + suggestion from keywords), API key, preferences, mode choice, Telegram link, Gmail connect |
| 3 | Discovery + scoring | FindAPhD and jobs.ac.uk parsers copied from phd-assistant with their fixtures, per user links, advert archive, one screening call per advert (cheap model, as in phd-assistant) giving funding category and fit score 0 to 100, eligibility decided in code from fee status and preferences |
| 4 | Outreach + approvals | Contact policy, grouped first emails, review dashboard by category with counts, Telegram Approve / Edit / Deny, send guard, Gmail drafts recreated on start |
| 5 | Inbox + reminders | Whole thread reading, continuous history + backfill command, classification, insights, rejections close positions, reply drafts with real attachments, reminders with live checks |
| 6 | Documents | Statements and proposals per project (docx + pdf, versioned), university templates, revise on request and replace on the email |
| 7 | Portals | Packs, Claude session kit, browser fill (option A or B) |
| 8 | Operations | Per user scheduler (timezone, chain that halts and resumes), housekeeping, budgets and cost report, chat agent, delete-my-data, export |

## 7. Not copied from phd-assistant

`data/`, `knowledge/profile.yaml`, `knowledge/private.yaml`, `secrets/`, `.env`, `project_dump.txt`, all Persian text and RTL helpers, hard coded search URLs, single owner assumptions, Farbod specific SOP lines (e.g. named referees, employer exclusions). 

## 7a. Reuse of phd-assistant code (decided 6 Dec 2026)

The phd-assistant code is tested and debugged in daily use, so ARIADNE **copies it file by file and adapts it**, rather than rewriting it. Each phase starts by copying the matching modules and tests, then changes only what the product needs:
- fixed values become user settings (e.g. the search URLs in `discovery/sources.py` become each user's own links; everything else in the FindAPhD and jobs.ac.uk code stays as it is);
- queries go through tenant sessions and new tables get `user_id`;
- Persian text and RTL helpers are replaced by English; Farbod specific facts come from the user's profile instead;
- single owner settings (`TELEGRAM_OWNER_ID`, one Gmail token, one documents folder) become per user.
Each copied file keeps a header line naming its phd-assistant source, so later fixes can be carried across.

There is **no AI writing ban rule** in ARIADNE: `ai_writing` entries in `institutions.yaml`, `ai_writing_banned()` and the related flags, pack fields and SOP lines are left out when copying.

## 8. Distribution and setup (decided 6 Dec 2026)

- ARIADNE is open source code on GitHub. Nothing is hosted or provided by Farbod: no shared bot, no shared OAuth client, no shared API key, no shared database.
- Each install is self contained on the user's laptop: its own PostgreSQL in Docker, its own Telegram bot, its own Google OAuth client, its own Anthropic API key.
- `README.md` is a complete 0 to 100 setup guide: prerequisites (Docker, Git), clone, `.env` and encryption key, Anthropic API key, Google Cloud project with Gmail API, OAuth consent screen **published to Production** (avoids the 7 day token expiry of Testing; the "unverified app" warning is expected for personal use), OAuth client, Telegram bot via BotFather, first start, onboarding in the web app, choosing a mode, portal option A or B, backups, updating, deleting all data.
- Telegram: every install creates its own bot (it can be named Ariadne). Telegram chats with a bot are private per person by design, and the bot only answers the chat ids linked to users of that install. Farbod's own install gets a new bot, separate from the phd-assistant bot.
- Deployment profiles, all from the same code (decided 6 Dec 2026):
  1. Local, one user (default): one laptop, one database, one bot.
  2. Local, several users: separate accounts on one install; one bot shared by those users, each Telegram chat id linked to one account through a one time link code from the web app.
  3. Server: same as 2 behind HTTPS, with a webhook instead of long polling, secure cookies and S3 compatible document storage.
  Every row has `user_id`, every query is user scoped, and the tenancy test suite runs in all three profiles. Settings switch the profile; no code changes.
- Telegram per install: one bot token per install, never shared between installs. Inside an install the bot routes by chat id to the linked user, and ignores unknown chat ids.

## 9. Open points

1. Encrypted documents vs portal folder: the Claude session and the browser need plain files to upload. Proposal: ARIADNE writes decrypted copies only into `data/portals/<id>/` for open portal packs, and housekeeping deletes them once the portal is submitted, closed or expired.
