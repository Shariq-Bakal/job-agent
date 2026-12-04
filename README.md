# Job Agent

Finds hiring posts on LinkedIn, filters out the wrong ones with plain rules, writes a
personal email for each job with two AI models on Groq's free tier (one writes, a different one
reviews), lets **you** approve
every email, sends them safely through Gmail with your PDF resume, and tracks replies and
follow-ups.

It replaces an older script set. See [OLD_SYSTEM_REVIEW.md](OLD_SYSTEM_REVIEW.md) for the 26
problems it fixes, and [LEARN.md](LEARN.md) for an explanation of every part.

## Run it in 3 commands

```bash
./setup.sh                      # once: Python venv, packages, npm install, backend/.env
./backend/run.sh                # terminal 1: API on http://127.0.0.1:8000
cd frontend && npm run dev      # terminal 2: dashboard on http://localhost:3000
```

Port 8000 already taken? Run `PORT=8010 ./backend/run.sh` and put
`NEXT_PUBLIC_API_URL=http://localhost:8010` in `frontend/.env.local`.

The app starts even with empty API keys. A feature that needs a key shows a clear error
naming the missing setting.

## Before using it for real

1. **Fill in `backend/.env`** (see `backend/.env.example`):
   - `GROQ_API_KEY` from [console.groq.com](https://console.groq.com) (free), and optionally
     `GEMINI_API_KEY` from [aistudio.google.com](https://aistudio.google.com) (free) for more
     fallback models. The chains are `WRITER_MODELS` / `REVIEWER_MODELS`.
   - `GMAIL_ADDRESS`, `GMAIL_APP_PASSWORD`: a **new** Gmail app password (revoke the old one)
2. **Put your resume** at `backend/data/Shariq-Firdous-Resume.pdf` and check
   `backend/data/my_profile.json`. These are the only facts the AI may claim.
3. **Scraping only:** by default (`BROWSER_MODE=chrome_profile`) the scraper uses your
   installed Google Chrome with `backend/data/chrome_profile`, a copy of the old project's
   logged-in profile. Check it with:
   ```bash
   cd backend && .venv/bin/python -m app.scraper --check-login   # prints "Logged in" / "Not logged in"
   ```
   If it says "Not logged in", run `.venv/bin/python -m app.scraper --login` once and log in
   in the window that opens. Without Google Chrome, set `BROWSER_MODE=chromium`, run
   `backend/.venv/bin/playwright install chromium`, then `--login`.
4. Use it in DRY RUN mode first. To see exactly what a recruiter gets, send ONE real test
   email (a real draft + your resume) to yourself. It works even with `DRY_RUN=true`, never
   goes to a recruiter, asks before sending and saves nothing:
   ```bash
   cd backend && .venv/bin/python -m scripts.send_test_email --to you@example.com [--job 398]
   ```
   When the emails look right, set `DRY_RUN=false` and restart the backend.

## How it works

```
 LinkedIn ──► scraper.py (Playwright, persistent login, gentle delays)
                 │ RawPost
                 ▼
             filters.py (no AI): email? seeker? TEN? senior? years? hiring? DEVELOPER TITLE on MY STACK? tech? location?
                 │ Job: new | rejected(reason)
                 ▼
             agent.py: classify (writer) → write V1 (writer) → review → V2 (reviewer; writer fallback)
                       → code_checks (numbers must be in my_profile.json, no spam/placeholders)
                 │ Job: drafted, EmailDraft v1 + v2
                 ▼
             YOU: read, edit, Approve in the dashboard            (human in the loop)
                 │ Job: approved
                 ▼
             mailer.py: DRY_RUN · one SMTP login · 70/day · 2/company/day · 45–120 s random delay
                 │ Application(sent, follow_up_on = +6 days)
                 ▼
             /tracker: follow-ups due, replied / interview / rejected / bounced

 Frontend (Next.js, :3000) ──fetch + X-Job-Agent header──► FastAPI (:8000) ──► SQLite (backend/job_agent.db)
```

| Folder | What's inside |
|---|---|
| `backend/app/` | `config`, `db`, `models`, `schemas`, `filters`, `scraper`, `llm`, `agent`, `mailer`, `security`, `timing`, `routes/` |
| `backend/tests/` | 364 tests; LLMs, Gmail and LinkedIn are always mocked |
| `backend/scripts/` | performance seeding and benchmarks (Part F), `import_old_sent.py` + `reject_old_script_jobs.py` (one-time imports/fixes for the old scripts' sent lists) |
| `frontend/` | Dashboard (with Automatic mode), Jobs, Job detail, Tracker, Replies |

## `.env` settings

| Setting | Default | Meaning |
|---|---|---|
| `DRY_RUN` | `true` | Print emails instead of sending. Nothing connects to Gmail. |
| `DAILY_LIMIT` | `100` | Maximum emails per calendar day (new emails + follow-ups) |
| `PER_DOMAIN_LIMIT` | `2` | Maximum per company domain per day (gmail/yahoo/outlook/hotmail excluded) |
| `MIN_DELAY_SECONDS` / `MAX_DELAY_SECONDS` | `45` / `120` | Random wait between emails |
| `FOLLOW_UP_DAYS` | `5` | One follow-up this many days after the first email (if no reply) |
| `MAX_YEARS_EXPERIENCE` | `3` | Jobs asking for more are rejected |
| `ALLOWED_LOCATIONS` | `remote,work from home,wfh,srinagar,jammu,kashmir,j&k` | A job is OK if one of these is named; another city/country without them is rejected; not stated = the AI decides |
| `MY_STACK` | `MERN, React, Node.js, Full Stack, Frontend, Backend, Python, Django, Vue, JavaScript` | Told to the AI relevance check |
| `SCRAPE_SEARCHES` | 9 searches | Comma list of LinkedIn search terms |
| `AUTO_SEND` | `false` | Automatic mode may send emails that pass every check (see below) |
| `SCHEDULE_HOURS` | `2` | How often automatic mode runs |
| `MAX_DRAFTS_PER_RUN` | `20` | AI drafts per run (caps AI cost) |
| `MIN_REVIEW_SCORE` | `8` | Reviewer score needed to auto-send |
| `WRITER_MODELS` | `groq:qwen/qwen3.8-27b,groq:openai/gpt-oss-20b,gemini:gemini-3.8-flash` | Writer fallback chain, tried in order |
| `REVIEWER_MODELS` | `groq:openai/gpt-oss-120b,gemini:gemini-3.8-flash,groq:openai/gpt-oss-20b,gemini:gemini-3.5-flash-lite` | Reviewer chain; never the model that wrote the draft |
| `GEMINI_API_KEY` | empty | Optional (free at aistudio.google.com); without it `gemini:*` models are skipped |
| `MAX_BOUNCE_RATE` | `0.05` | Above 5 % bounces in 24 h, sending pauses |
| `DAILY_SUMMARY_HOUR` | `21` | Daily summary at 9 PM (local time) |
| `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID` | empty | Notifications by Telegram; otherwise a desktop notification |
| `BROWSER_MODE` | `chrome_profile` | `chrome_profile` = installed Google Chrome + `data/chrome_profile`; `chromium` = Playwright Chromium + `data/browser_profile` |
| `MAX_MINUTES_PER_SEARCH` | `2` | Per search; stops earlier after 30 s with nothing new |
| `RESUME_PATH`, `PROFILE_PATH` | `data/...` | Relative to `backend/` |
| `DATABASE_URL` | `backend/job_agent.db` | SQLite file |

## Automatic mode

Turn it on with the switch on the Dashboard (it starts **off**). The backend must be running.
Every `SCHEDULE_HOURS` (2 h) it runs one cycle; "Run now" runs one at once. From a terminal:
`cd backend && .venv/bin/python -m app.automation --run-once`.

```
scrape → filters → AI draft + AI review → check Gmail replies → auto-send + follow-ups
```

- **Auto-send** (only with `AUTO_SEND=true`; `DRY_RUN` still applies): a draft is sent without
  your click only if the code checks pass **and** the reviewer model scored it ≥ 8/10 **and** it found no
  made-up claims. Everything else becomes **needs_review** and waits for you.
- **Follow-up:** one short email in the same thread after 5 days without a reply.
- **Replies:** the inbox is read (read-only) over IMAP; replies are labelled and the
  application is updated. For interviews and questions the AI writes an answer **draft** on
  the Replies page. It is never sent without your click.
- **Safety stops** (until you click Resume): a LinkedIn login or captcha page pauses scraping.
  A Gmail login error, or more than 5 % bounces in 24 h, pauses sending. You are notified
  by Telegram or a desktop notification. There is also a daily summary at 9 PM.
- Gmail: turn on **IMAP** (Gmail settings → Forwarding and POP/IMAP) for reply tracking.

## Safety features

- **DRY_RUN by default**, and a big yellow badge in the dashboard while it's on.
- **Nothing is sent without your approval, unless you turn on `AUTO_SEND`.** By default only
  `POST /jobs/{id}/approve` marks a job approved, and only when a reviewed V2 exists. With
  `AUTO_SEND=true`, automatic mode approves only drafts that pass the quality gate.
  Answers to recruiter replies are always sent by you.
- **Never the old script's recruiters:** 12,193 addresses the old scripts emailed are imported
  and skipped everywhere (scraper, drafting, sending).
- **Limits:** daily limit, per-company limit, random delays, and never the same address twice
  (checked in the database).
- **Stops on danger:** a wrong Gmail password stops the run at once, 3 network errors in a
  row stop it, and a refused address is marked bounced.
- **Honesty checks:** every number in an email must exist in your profile, the reviewer
  lists made-up claims, and post text is treated as untrusted input to the AI.
- **Local only:** the API listens on 127.0.0.1. It rejects requests from other websites
  (custom-header check plus Origin check) and checks the Host header (against DNS rebinding).
- **Secrets** live only in `backend/.env`, which is git-ignored.

## Tests and checks

```bash
cd backend && .venv/bin/python -m pytest -q   # 408 tests
cd frontend && npm run lint && npm run build
```

## Screenshots

_Placeholders: add your own after the first run._

- Dashboard: `docs/screenshots/dashboard.png`
- Job detail (post | V1 | review + V2): `docs/screenshots/job-detail.png`
- Tracker: `docs/screenshots/tracker.png`
