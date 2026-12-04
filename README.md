# Job Agent

Finds hiring posts on LinkedIn, filters out the wrong ones with plain rules, writes a
personal email for each job with two LLMs (Qwen writes, Grok reviews), lets **you** approve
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
   - `GROQ_API_KEY`, `QWEN_MODEL` from [console.groq.com](https://console.groq.com)
   - `XAI_API_KEY`, `GROK_MODEL` from [console.x.ai](https://console.x.ai)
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
4. Use it in DRY RUN mode first. When the emails look right, set `DRY_RUN=false` and restart
   the backend.

## How it works

```
 LinkedIn ──► scraper.py (Playwright, persistent login, gentle delays)
                 │ RawPost
                 ▼
             filters.py (no AI): email? job seeker? TEN? senior? years? hiring? tech? location?
                 │ Job: new | rejected(reason)
                 ▼
             agent.py: classify (Qwen) → write V1 (Qwen) → review → V2 (Grok, Qwen fallback)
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
| `backend/tests/` | 212 tests; LLMs, Gmail and LinkedIn are always mocked |
| `backend/scripts/` | performance seeding and benchmarks (Part F), `import_old_sent.py` + `reject_old_script_jobs.py` (one-time imports/fixes for the old scripts' sent lists) |
| `frontend/` | Dashboard, Jobs, Job detail, Tracker |

## `.env` settings

| Setting | Default | Meaning |
|---|---|---|
| `DRY_RUN` | `true` | Print emails instead of sending. Nothing connects to Gmail. |
| `DAILY_LIMIT` | `70` | Maximum emails per calendar day |
| `PER_DOMAIN_LIMIT` | `2` | Maximum per company domain per day (gmail/yahoo/outlook/hotmail excluded) |
| `MIN_DELAY_SECONDS` / `MAX_DELAY_SECONDS` | `45` / `120` | Random wait between emails |
| `FOLLOW_UP_DAYS` | `6` | `follow_up_on` = sent date + this |
| `MAX_YEARS_EXPERIENCE` | `3` | Jobs asking for more are rejected |
| `ALLOWED_LOCATIONS` | empty | Comma list, e.g. `remote,bangalore`. Empty = anywhere |
| `SCRAPE_SEARCHES` | 9 searches | Comma list of LinkedIn search terms |
| `BROWSER_MODE` | `chrome_profile` | `chrome_profile` = installed Google Chrome + `data/chrome_profile`; `chromium` = Playwright Chromium + `data/browser_profile` |
| `MAX_MINUTES_PER_SEARCH` | `2` | Per search; stops earlier after 30 s with nothing new |
| `RESUME_PATH`, `PROFILE_PATH` | `data/...` | Relative to `backend/` |
| `DATABASE_URL` | `backend/job_agent.db` | SQLite file |

## Safety features

- **DRY_RUN by default**, and a big yellow badge in the dashboard while it's on.
- **Nothing is sent without your approval.** Only `POST /jobs/{id}/approve` can mark a job
  approved, and only when a reviewed V2 exists.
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
cd backend && .venv/bin/python -m pytest -q   # 212 tests
cd frontend && npm run lint && npm run build
```

## Screenshots

_Placeholders: add your own after the first run._

- Dashboard: `docs/screenshots/dashboard.png`
- Job detail (post | V1 | review + V2): `docs/screenshots/job-detail.png`
- Tracker: `docs/screenshots/tracker.png`
