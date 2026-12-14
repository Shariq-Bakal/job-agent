# Job Agent

Finds hiring posts on LinkedIn and filters out the wrong ones with plain rules. For each
remaining job, two free AI models write a personal email: one writes it, a different one
reviews it. **You** approve every email (or let a strict quality gate do it). It then sends
the email through Gmail with your PDF resume, and tracks replies and follow-ups.

It replaces an older script set. [OLD_SYSTEM_REVIEW.md](OLD_SYSTEM_REVIEW.md) lists the 26
problems it fixes. [LEARN.md](LEARN.md) explains every part, and
[docs/LEARN_3_DAYS.md](docs/LEARN_3_DAYS.md) is a 3-day plan for reading the codebase.

## Setup (once)

Needs Python 3.12+, Node 20+ and (for scraping) Google Chrome.

```bash
./setup.sh      # Python venv + packages, npm install, creates backend/.env from .env.example
```

Then:

1. **Fill in `backend/.env`** (all keys are in the table below):
   - `GROQ_API_KEY` from [console.groq.com](https://console.groq.com) (free). Optionally
     `GEMINI_API_KEY` from [aistudio.google.com](https://aistudio.google.com) (free) for more
     fallback models.
   - `GMAIL_ADDRESS` and `GMAIL_APP_PASSWORD` (a Gmail *app password*, not your login password).
2. **Put your resume** at `backend/data/Shariq-Firdous-Resume.pdf` and check
   `backend/data/my_profile.json`. These are the only facts the AI may claim.
3. **LinkedIn login (scraping only).** By default the scraper uses your installed Google Chrome
   with `backend/data/chrome_profile`. Check it:
   ```bash
   cd backend && .venv/bin/python -m app.scraper --check-login   # "Logged in" / "Not logged in"
   ```
   If it says "Not logged in", run `.venv/bin/python -m app.scraper --login` once. Without
   Chrome, set `BROWSER_MODE=chromium` and run `.venv/bin/playwright install chromium` first.
4. **Gmail IMAP** (for reply tracking): Gmail settings → Forwarding and POP/IMAP → enable IMAP.

## Run

```bash
./backend/run.sh                # terminal 1: API on http://127.0.0.1:8000
cd frontend && npm run dev      # terminal 2: dashboard on http://localhost:3000
```

Port 8000 taken? `PORT=8010 ./backend/run.sh` and put
`NEXT_PUBLIC_API_URL=http://localhost:8010` in `frontend/.env.local`.

- `GET /health` reports whether the database is reachable, whether the scheduler is running,
  and each AI model's state. It returns 503 if the database is down.
- The app starts even with empty API keys: a feature that needs one shows which setting is missing.
- **Start with `DRY_RUN=true`** (the default). To see exactly what a recruiter gets, send ONE
  real test email (a real draft + your resume) to yourself. It never goes to a recruiter and
  saves nothing:
  ```bash
  cd backend && .venv/bin/python -m scripts.send_test_email --to you@example.com [--job 398]
  ```
  When the emails look right, set `DRY_RUN=false` and restart the backend.

## Architecture

```mermaid
flowchart LR
    subgraph Browser
        UI["Next.js dashboard<br/>:3000<br/>lib/api.js"]
    end
    subgraph Backend["FastAPI backend :8000"]
        MW["middleware<br/>CORS · Host check · X-Job-Agent header · timing"]
        R["routes/*"]
        SCH["automation.py<br/>APScheduler, every SCHEDULE_HOURS"]
        SC["scraper.py<br/>Playwright"]
        F["filters.py<br/>rules, no AI"]
        AG["agent.py<br/>classify · write · review · code_checks"]
        L["llm.py<br/>fallback chains"]
        M["mailer.py + followup.py<br/>SMTP, limits"]
        IN["inbox.py<br/>IMAP, read-only"]
        N["notify.py"]
    end
    DB[("SQLite<br/>job_agent.db")]
    LI(["LinkedIn"])
    AI(["Groq / Gemini<br/>free tiers"])
    GM(["Gmail<br/>SMTP + IMAP"])
    TG(["Telegram /<br/>desktop"])

    UI -- "fetch + X-Job-Agent: 1" --> MW --> R
    R --> SC & AG & M & DB
    SCH --> SC & AG & IN & M
    SC --> LI
    SC --> F --> DB
    AG --> L --> AI
    AG --> DB
    M --> GM
    IN --> GM
    IN --> L
    M & IN --> DB
    SCH & IN --> N --> TG
```

The life of one job:

```mermaid
flowchart TD
    P["LinkedIn post"] --> RP["RawPost<br/>(deduplicated by text hash)"]
    RP --> FI{"filters.py<br/>email? seeker? senior? years?<br/>developer title? stack? location?"}
    FI -- no --> RJ["Job: rejected (reason)"]
    FI -- yes --> J["Job: new"]
    J --> CL{"AI classify<br/>real job? my stack? location?<br/>(a 'no' is asked twice)"}
    CL -- no --> RJ
    CL -- yes --> V1["write V1 (writer chain)"]
    V1 --> V2["review → V2 (reviewer chain,<br/>never the writer model)"]
    V2 --> CC{"code_checks<br/>numbers, bullets, required lines"}
    CC -- problems --> V2
    CC --> D["Job: drafted"]
    D --> G{"you approve<br/>(or AUTO_SEND gate)"}
    G -- gate fails --> NR["Job: needs_review"]
    G -- approved --> S["mailer: DRY_RUN? limits? never twice?"]
    S --> A["Application: sent"]
    A --> FU["one follow-up after FOLLOW_UP_DAYS"]
    A --> RE["inbox: reply → replied / interview / rejected / bounced"]
```

| Folder | What's inside |
|---|---|
| `backend/app/` | `config`, `db`, `models`, `schemas`, `filters`, `scraper`, `llm`, `agent`, `mailer`, `followup`, `inbox`, `automation`, `notify`, `security`, `timing`, `routes/` |
| `backend/tests/` | 459 tests. The AI, Gmail and LinkedIn are always faked. |
| `backend/scripts/` | `send_test_email`, `recheck_jobs`, `measure_hotspots`, `measure_tokens`, benchmarks, one-time imports of the old scripts' sent lists |
| `frontend/` | Dashboard (with Automatic mode), Jobs, Job detail, Tracker, Replies |
| `docs/` | `LEARN_3_DAYS.md` and its PDF |

## `.env` settings

Every setting lives in `backend/app/config.py` and can be overridden in `backend/.env`.
An empty value (`KEY=`) means "use the default". Relative paths are relative to `backend/`.

| Setting | Default | Meaning |
|---|---|---|
| **AI** | | |
| `GROQ_API_KEY` | empty | Groq key (free). Without it `groq:*` models are skipped. |
| `GEMINI_API_KEY` | empty | Optional Google AI Studio key (free). Without it `gemini:*` models are skipped. |
| `WRITER_MODELS` | `groq:qwen/qwen3.8-27b,groq:openai/gpt-oss-20b,gemini:gemini-3.8-flash` | Writer fallback chain (classify, write, label replies), tried in order |
| `REVIEWER_MODELS` | `groq:openai/gpt-oss-120b,gemini:gemini-3.8-flash,groq:openai/gpt-oss-20b,gemini:gemini-3.5-flash-lite` | Reviewer chain; never the model that wrote the draft |
| **Gmail** | | |
| `GMAIL_ADDRESS` | empty | Your Gmail address (sending and reply tracking) |
| `GMAIL_APP_PASSWORD` | empty | A Gmail app password |
| `SENDER_NAME` | empty | Name in the From header; empty = the name in `my_profile.json` |
| `IMAP_HOST` | `imap.gmail.com` | Inbox server for reply tracking |
| `REPLY_LOOKBACK_DAYS` | `14` | How far back the inbox check looks |
| **Sending safety** | | |
| `DRY_RUN` | `true` | Log who would get which subject instead of sending. Nothing connects to Gmail. |
| `DAILY_LIMIT` | `100` | Maximum emails per calendar day (new emails + follow-ups) |
| `PER_DOMAIN_LIMIT` | `2` | Maximum per company domain per day (gmail/yahoo/outlook/hotmail excluded) |
| `MIN_DELAY_SECONDS` / `MAX_DELAY_SECONDS` | `45` / `120` | Random wait between emails |
| `FOLLOW_UP_DAYS` | `5` | One follow-up this many days after the first email, if no reply |
| **Filtering** | | |
| `RESUME_PATH` | `data/Shariq-Firdous-Resume.pdf` | The PDF attached to every email |
| `PROFILE_PATH` | `data/my_profile.json` | The only facts the AI may use |
| `MAX_YEARS_EXPERIENCE` | `4` | Jobs asking for more are rejected ("3-5 years" counts as 3) |
| `ALLOWED_LOCATIONS` | `remote,work from home,wfh,srinagar,jammu,kashmir,j&k,bangalore,bengaluru,blr,hyderabad,hyd,secunderabad` | A post naming one of these is OK. A post naming another city without one of these is rejected. Empty = allow all. |
| `MY_STACK` | `MERN, React, Node.js, Full Stack, Frontend, Backend, Python, Django, Vue, JavaScript` | Told to the AI relevance check |
| `GULF_MODE` | `true` | Also onsite computer jobs in the UAE, Saudi Arabia and Qatar (see [Gulf mode](#gulf-mode)) |
| **Scraping** | | |
| `SCRAPE_SEARCHES` | 13 searches | react, node.js, mern, full stack, frontend, django, javascript, python developer, vue, and for Gulf mode "developer hiring dubai", "it support hiring dubai", "hiring riyadh it", "hiring doha it" (comma-separated; one run does at most 10, a longer list is rotated so 2 runs cover all) |
| `MAX_MINUTES_PER_SEARCH` | `2` | Scrolling per search; stops earlier after 30 s with nothing new, or once it reaches posts the last run already read. A frozen page never holds a search longer than 4 min, and 3 timeouts in one run stop that run with a warning |
| `BROWSER_MODE` | `chrome_profile` | `chrome_profile` = installed Chrome + `CHROME_PROFILE_DIR`; `chromium` = Playwright Chromium + `BROWSER_PROFILE_DIR` |
| `CHROME_PROFILE_DIR` | `data/chrome_profile` | Chrome profile (keeps the LinkedIn login) |
| `BROWSER_PROFILE_DIR` | `data/browser_profile` | Chromium profile |
| **Automatic mode** | | |
| `RUN_SCHEDULER` | `true` | Start the scheduler with the backend (it still waits for the Dashboard switch) |
| `AUTO_SEND` | `false` | Let automatic mode send drafts that pass every check |
| `SCHEDULE_HOURS` | `2` | How often a cycle runs (draft, check replies, send) |
| `LINKEDIN_SCRAPES_PER_DAY` | `2` | LinkedIn scrapes a day at most (2 is also the upper limit) |
| `LINKEDIN_START_HOUR`, `LINKEDIN_END_HOUR` | `9`, `21` | The random scrape times fall between these hours |
| `LINKEDIN_MIN_GAP_HOURS` | `4` | At least this long between the two scrapes |
| `UNUSUAL_TRAFFIC_PAUSE_HOURS` | `48` | LinkedIn says "unusual traffic" → no LinkedIn for this long |
| `MAX_DRAFTS_PER_RUN` | `20` | AI drafts per cycle (caps AI cost) |
| `MIN_REVIEW_SCORE` | `8` | Reviewer score needed to auto-send |
| `MAX_BOUNCE_RATE` | `0.05` | Above 5 % bounces in 24 h, sending pauses |
| `DAILY_SUMMARY_HOUR` | `21` | Daily summary at 9 PM, local time |
| **Notifications** | | |
| `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID` | empty | Telegram notifications if both are set |
| `DESKTOP_NOTIFICATIONS` | `true` | Otherwise a desktop notification (notify-send) |
| **Database** | | |
| `DATABASE_URL` | `sqlite:///backend/job_agent.db` | SQLite file (WAL mode) |

## Automatic mode

Turn it on with the switch on the Dashboard (it starts **off**). Every `SCHEDULE_HOURS` it runs
one cycle (draft, replies, send). "Run now" runs everything at once, scraping included.

**LinkedIn safety.** LinkedIn has its own **LinkedIn scraping ON/OFF** switch on the Dashboard,
separate from Automatic mode (OFF = LinkedIn is never opened, not by the schedule, "Run now" or
the Start scraping button). At most 2 scrapes a day, at random times planned each night
(between 9:00 and 21:00, at least 4 h apart), at most 10 searches a run (`SCRAPE_SEARCHES`, rotated), with 1.5-4 minute pauses between
searches. If LinkedIn says "unusual traffic", scraping stops at once, pauses for 48 hours and
you get a Telegram warning. Chrome always runs with its security sandbox on (no `--no-sandbox`). From a terminal:
`cd backend && .venv/bin/python -m app.automation --run-once`.

```
scrape → filters → AI draft + AI review → check Gmail replies → auto-send + follow-ups
```

- **Auto-send** (only with `AUTO_SEND=true`; `DRY_RUN` still applies): a draft is sent without
  your click only if:
  - the reviewer says the job fits you;
  - the code checks pass;
  - a reviewer model (not its writer) scored it ≥ `MIN_REVIEW_SCORE`;
  - it found no made-up claims.

  Everything else becomes **needs_review** and waits for you.
- **Replies** are labelled; for interviews and questions the AI writes an answer **draft**
  that is only sent when you click Send.
- **Safety stops** stay until you click Resume:
  - a LinkedIn login or captcha page pauses scraping;
  - a Gmail login error, or too many bounces, pauses sending.

## Gulf mode

With `GULF_MODE=true` (the default) the agent also keeps **onsite** jobs in the UAE (Dubai,
Abu Dhabi, Sharjah, Ajman), Saudi Arabia (Riyadh, Jeddah, Dammam, Khobar) and Qatar (Doha).
India and remote jobs keep their own rules. Rules are in `backend/app/gulf.py` and
`backend/app/scam.py` (no AI).

- **Role tiers (Gulf only).** Tier 1 developer (React, Node, MERN, full stack, frontend,
  backend, web, Python, Django); Tier 2 IT (IT support, helpdesk, desktop / system / network
  support, QA / tester, web designer, WordPress, Shopify); Tier 3 office computer work (data
  entry, computer operator, MIS, document controller, office / admin assistant with computer
  skills). Non-computer jobs (driver, sales, nurse, labour, security, cook...) are rejected.
  The tier is saved on the job, and the Gulf list shows Tier 1 first.
- **Sources.** The Gulf LinkedIn searches above, and Naukrigulf, Bayt and GulfTalent alert
  emails (read-only Gmail, like the other alerts).
- **Scam detector (Gulf and India).** Rejected: any fee / deposit / "registration charges" /
  "visa charges", visit or tourist visa jobs, "pay after selection", guaranteed visas.
  Tagged "check carefully": WhatsApp-only contact, a free email address for a big company,
  no company name. The reason shows on the job.
- **UAE salary.** A monthly salary of at least AED 4,000 (or AED 3,000 + accommodation) is
  tagged "family visa OK", a lower one "below family-visa salary".
- **Emails.** Same honesty rules and footer, plus "I am available to relocate immediately and
  my passport is ready." Tier 2/3 emails lead with the IT / automation facts from
  `my_profile.json` (Python/Selenium automation, debugging, Linux); a code check rejects any
  certification (CCNA, CompTIA, ITIL...) that is not in the profile.
- **Dashboard.** A "Gulf jobs" row with a count per country; Jobs and Apply manually have a
  "Where" filter (India & remote, Gulf, one country).

## Instahyre clicker (optional)

Clicks **Interested** (or **Apply**) on Instahyre for you. It is **OFF** by default and in
**DRY-RUN** by default (it only logs what it would click). Code: `backend/app/instahyre.py`.
Using automation on Instahyre can get your account limited; you turn it on at your own risk.

- **Which jobs.** Only Instahyre jobs already in the database (from Instahyre alert emails)
  that passed every filter and the scam detector, with a match score of 70 or more, no
  "check carefully" tag, and an `instahyre.com/job-...` link.
- **What it does.** Opens the job in its own Chrome profile (`backend/data/instahyre_profile`,
  git-ignored), clicks the one button whose whole text is "Interested" / "Apply" / "Apply now",
  checks that the page confirms it, and marks the job **applied (Instahyre)** (Tracker,
  "Applied on job websites"). It never types anything: no messages, no forms, no invites, no
  profile or settings changes.
- **Limits.** At most 10 clicks a day, a random 2-5 minute gap between jobs, only 10:00-20:00
  local time, one run a day at a random time (planned each night; the run needs the switch ON).
- **Stop rules.** A CAPTCHA, a login page, an "unusual activity" message or any page it does
  not recognise (two buttons, a question pop-up, no confirmation...) stops the run at once and
  pauses the clicker for 7 days, with a Telegram warning and a screenshot path
  (`backend/data/instahyre_screenshots/`). It never solves CAPTCHAs or hides that it is a
  browser run by a program. A crash (browser closed, no network) stops the run without a pause.

```bash
cd backend
.venv/bin/python -m app.instahyre --login        # log in yourself once, then close the window
.venv/bin/python -m app.instahyre --dry-run-now  # one dry run (10:00-20:00, once a day)
```

## Safety features

- **DRY_RUN by default**, with a big yellow badge on the Dashboard while it's on.
- **Nothing is sent without your approval** unless you turn on `AUTO_SEND`. Answers to
  recruiter replies are always sent by you.
- **Never the old scripts' recruiters:** the addresses they emailed are imported and skipped
  everywhere (scraper, drafting, sending).
- **Limits:**
  - a daily limit and a per-company limit;
  - random delays between emails;
  - never the same address twice (checked in the database).
- **Stops on danger:**
  - a wrong Gmail password stops the run;
  - 3 network errors in a row stop it;
  - a refused address is marked bounced.
- **Honesty checks:**
  - every number in an email must exist in your profile;
  - the reviewer lists made-up claims;
  - LinkedIn posts are treated as untrusted input.
- **Local only:**
  - the API listens on 127.0.0.1;
  - it rejects other websites (custom header + Origin check);
  - it checks the Host header.
- **Secrets** live only in `backend/.env` (git-ignored). Logs never contain keys, passwords or
  email bodies.

## Checks

```bash
make check     # ruff + prettier/eslint + all backend tests (run before every commit)
make format    # fix formatting in backend and frontend
cd backend && .venv/bin/python -m scripts.measure_hotspots after   # time the 3 slowest parts
```
