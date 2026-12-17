# Job Agent, Explained Simply

*The whole project in plain English, for a React / JavaScript developer who is new to Python and FastAPI.*

How to read this guide:

- Every code box is copied from the real code by a script. The grey line above it names the **file** and the **line numbers**, so you can open the same lines in VS Code.
- New words are explained the first time they appear, in **bold**.
- Diagrams use boxes and arrows: an arrow means "sends data to" or "calls".
- Where the guide is not sure about something, it says **"not sure"** instead of guessing.

## 1. What the project is

Job Agent is a personal job-search robot that runs on your own computer.

1. It **finds** hiring posts: LinkedIn posts, job boards, company career pages and job-alert emails.
2. It **filters** them: only developer jobs on your stack, your places, your years of experience, and no scams.
3. It **writes** a short application email with AI, and a second AI **reviews** it.
4. It **sends** the good emails from your Gmail, slowly and with strict limits, and sends one polite follow-up.
5. It **tracks** everything (sent, replied, interview) on a dashboard, and reads the replies for you.

The problem it solves: applying by hand to many jobs is slow and boring, and a fully automatic tool would spam people and send wrong facts. Job Agent does the boring part, but every email is checked by code and by a second AI, and nothing is sent unless it passes every safety rule (or you approve it).

### A real-life picture

Think of a small **restaurant**:

| Restaurant | Job Agent | What it does |
| --- | --- | --- |
| Waiter | **Frontend** (Next.js, in your browser) | Shows you the menu and takes your order (your clicks) |
| Kitchen | **Backend** (FastAPI, in Python) | Does the real work: scraping, filtering, writing, sending |
| Storeroom | **Database** (SQLite file `job_agent.db`) | Keeps every job, email and reply |
| Guest chef | **AI** (Groq and Gemini) | Writes and checks the emails |
| Post office | **Gmail** (SMTP to send, IMAP to read) | Delivers your emails and brings replies |
| Phone call | **Telegram** | Tells you when something important happens |

## 2. The big picture

This diagram shows every part and who talks to whom.

```mermaid
flowchart LR
  U([You]) --> FE["Frontend<br/>Next.js on port 3000<br/>(the waiter)"]
  FE -- "HTTP + JSON<br/>fetch()" --> BE["Backend<br/>FastAPI on port 8010<br/>(the kitchen)"]
  BE --> DB[("Database<br/>SQLite file<br/>(the storeroom)")]
  BE -- "write + review" --> AI["AI models<br/>Groq, Gemini"]
  BE -- "send (SMTP)<br/>read replies (IMAP)" --> GM["Gmail"]
  BE -- "warnings, summary" --> TG["Telegram"]
  BE -- "browser robot" --> LI["LinkedIn, Instahyre"]
  BE -- "HTTP" --> JB["Job boards,<br/>career pages"]
```

| Part | What it does |
| --- | --- |
| **Frontend** | The website you open at `http://localhost:3000`. It only shows data and sends your clicks to the backend. It does no real work itself. |
| **Backend** | The Python program on port 8010. It has the **API** (the list of URLs the frontend can call) and the **scheduler** (a clock that runs jobs every few hours). |
| **Database** | One SQLite file. **SQLite** is a database that lives in a single file, with no separate server. |
| **AI (Groq)** | Groq and Google Gemini run large language models. The backend sends them a prompt and gets back JSON. Groq is the main one; Gemini is a backup. |
| **Gmail** | **SMTP** is the protocol for sending email; **IMAP** is the protocol for reading a mailbox. The app uses a Gmail **app password** (a special password only for apps). |
| **Telegram** | A bot sends you short messages: "sending stopped", "a recruiter replied", the daily summary. If Telegram is not set up, it shows a desktop pop-up instead. |

## 3. How the backend works

### FastAPI basics

- An **API** (Application Programming Interface) is a list of URLs that a program can call to ask for data or to do something.
- An **endpoint** (also called a **route**) is one of those URLs plus a method, for example `GET /jobs` ("give me the jobs") or `POST /jobs/5/approve` ("approve job 5").
- **FastAPI** is a Python library for building APIs. It is like **Express** in Node.js: you write a function and put a **decorator** on it (a line starting with `@`) that says which URL runs it.
- **JSON** is the text format both sides use, the same as in JavaScript.
- A **Pydantic model** (or SQLModel) is a Python class that describes the shape of data. FastAPI uses it to check incoming data and to turn Python objects into JSON.

A small real route, the "cover note" for a job:

{{code backend/app/routes/jobs.py get_cover_note}}

Line by line:

- `@router.get("/{job_id}/cover-note", response_model=CoverNote)`: when the browser calls `GET /jobs/12/cover-note`, run this function. `{job_id}` is a **path parameter** (like `:id` in Express). `response_model` says what the JSON answer looks like.
- `def get_cover_note(job_id: int, session: Session = Depends(get_session))`: `job_id: int` makes FastAPI turn "12" into the number 12 (and answer with an error if it is not a number). `Depends(get_session)` is **dependency injection**: FastAPI opens a database session for this request and gives it to the function.
- `job = get_job_or_404(session, job_id)`: load the job, or answer "404 Not Found".
- The `try / except` reads your profile file; if it is broken, the API answers with error 503 and a clear message.
- `return CoverNote(text=cover_note(job, profile))`: the returned object becomes JSON: `{"text": "..."}`.

### main.py: where the backend starts

`backend/app/main.py` creates the app, adds security **middleware** (code that runs before every route, like Express middleware) and plugs in all the route files.

{{excerpt backend/app/main.py lifespan | @asynccontextmanager | automation.stop_scheduler()}}

- `lifespan` runs once when the server starts (everything before `yield`) and once when it stops (after `yield`).
- `create_db_and_tables()` creates the database tables if they don't exist yet.
- `mark_interrupted_runs()` cleans up runs that were stopped in the middle (for example by a crash).
- `start_scheduler()` starts the clock that runs the automatic jobs.
- `stop_scheduler()` stops it cleanly when the server stops.

The server itself is started by **uvicorn** (a program that runs a FastAPI app, like `node server.js`). `backend/run.sh` starts it.

### The routes folder

Each file in `backend/app/routes/` is one group of endpoints, like one Express `Router`.

| File | Main endpoints | What for |
| --- | --- | --- |
| `jobs.py` | `GET /jobs`, `GET /jobs/{id}`, `PATCH /jobs/{id}`, `GET /jobs/{id}/cover-note` | List, open and change jobs |
| `drafts.py` | `POST /jobs/{id}/draft`, `POST /drafts/batch`, `PUT /drafts/{id}`, `POST /jobs/{id}/approve` | AI drafting, editing, approving |
| `send.py` | `POST /send/queue`, `GET /send/status`, `POST /send/stop` | Send approved emails |
| `scrape.py` | `POST /scrape`, `GET /scrape/status` | Start a LinkedIn scrape |
| `applications.py` | `GET /applications`, `PATCH /applications/{id}` | The Tracker |
| `replies.py` | `GET /replies`, send an answer | Replies from recruiters |
| `stats.py` | `GET /stats`, `GET /usage`, `GET /sources/last-runs` | Numbers for the Dashboard |
| `automation.py` | `GET /automation`, on/off, run now, resume | Automatic mode |
| `instahyre.py` | `GET /instahyre`, on/off, dry run | The optional Instahyre clicker |

### config.py and .env: the settings

- `.env` is a text file with secrets and settings (`GROQ_API_KEY=...`, `DRY_RUN=...`). It is never committed to git.
- `backend/app/config.py` reads `.env` with **pydantic-settings** into one `settings` object. Every value has a type and a safe default, so a typo in `.env` stops the app at start instead of causing strange bugs later.

{{excerpt backend/app/config.py sending settings | DRY_RUN: bool = True | MAX_DELAY_SECONDS: int}}

- `DRY_RUN: bool = True`: by default nothing is really sent (see chapter 7).
- `DAILY_LIMIT`: at most 100 emails a day (new emails plus follow-ups). `ge=0, le=500` means "must be between 0 and 500", or the app refuses to start.
- `PER_DOMAIN_LIMIT`: at most 2 emails a day to the same company domain.
- `MIN_DELAY_SECONDS`, `MAX_DELAY_SECONDS`: a random wait of 45 to 120 seconds between two emails.

### db.py and models.py: the storeroom

- **SQLModel** is a library that lets one Python class be both a table in the database and a Pydantic model for the API. It is built on **SQLAlchemy** (the most used database library in Python, a bit like Prisma or Sequelize).
- A **session** is one conversation with the database: you read, change, then `commit()` (save).

{{code backend/app/db.py get_session}}

- `get_session` is the `Depends(...)` you saw in the routes: one session per request, closed automatically afterwards (`with` closes it, like `try/finally`).
- `yield` hands the session to the route, then continues (closes it) when the route is done.

One table, written as a class:

{{excerpt backend/app/models.py EmailDraft | class EmailDraft(SQLModel, table=True): | created_at: datetime = Field(default_factory=utcnow)}}

- `table=True` makes this class a real table named `emaildraft`.
- `Field(foreign_key="job.id")` links each draft to one job.
- `version: int = Field(ge=1, le=2)`: version 1 is the first AI draft, version 2 is the reviewed and improved one.
- `str | None = None` means "text, or empty".

Every table and its important fields:

| Table | One row is... | Important fields |
| --- | --- | --- |
| `RawPost` | one LinkedIn post, as scraped | `text`, `author`, `post_url`, `text_hash` (to skip duplicates) |
| `Job` | one job (from any source) | `role`, `company`, `email`, `status`, `source`, `match_score`, `tags`, `reject_reason`, `apply_url`, `country`, `gulf_tier` |
| `EmailDraft` | one email draft | `job_id`, `version` (1 or 2), `subject`, `body`, `reviewer_score`, `reviewer_feedback`, `model_used` |
| `Application` | one sent email | `email`, `sent_at`, `status`, `follow_up_on`, `follow_up_sent_at`, `replied_at`, `bounced_at`, `message_id` |
| `Reply` | one reply from a recruiter | `from_email`, `body`, `label` (interview, rejected...), `draft_body` (a suggested answer) |
| `PreviouslyEmailed` | an address your old scripts already emailed | `email` (never emailed again) |
| `AutomationRun` | one automatic run | `started_at`, `ok`, `results` (JSON) |
| `AppState` | one saved setting | `key`, `value` (switches, pauses, counters) |
| `SeenAlertEmail` | one job-alert email already read | `message_id`, `source` |
| `TokenUsage` | AI use per day and model | `day`, `model`, `total_tokens` |
| `ModelLimit` | an AI model that hit its daily limit | `spec`, `until` |

A job moves through **statuses** (the `status` field): `new` → `drafted` or `needs_review` → `approved` → `sent` → `replied` / `interview`. Other statuses: `rejected` (filtered out), `bounced` (bad address), and for website jobs `apply_manually` → `applied` or `skipped`.

### The scheduler (APScheduler)

**APScheduler** is a Python library that runs functions at set times, like `cron` or `setInterval` in Node. It runs inside the backend process.

{{excerpt backend/app/automation.py start_scheduler | scheduler = BackgroundScheduler( | id=PLAN_JOB)}}

- `BackgroundScheduler(...)`: the clock runs in a background thread, so the API keeps answering.
- `coalesce: True` and `max_instances: 1`: if a run was missed, run it once, never two copies at the same time.
- The **cycle** runs every `SCHEDULE_HOURS` (2 hours): draft, check replies, send.
- The **daily summary** runs at a fixed hour (`DAILY_SUMMARY_HOUR`, 21:00).
- The **planner** runs every night at 00:05 and picks today's random LinkedIn scrape times.
- The scheduled jobs only run while the **Automatic mode** switch on the Dashboard is ON.

### The services: who does what

The routes are thin. The real work is in these Python files ("services"):

| File | Job in the kitchen |
| --- | --- |
| `scraper.py` | Opens Chrome with **Playwright** (a library that controls a real browser), searches LinkedIn posts, saves them |
| `sources/` | Reads job boards, company career pages (`boards.py`, `remote.py`) and job-alert emails (`alerts.py`) |
| `filters.py` | Plain rules (no AI): is it a hiring post, my stack, my place, my years? |
| `scam.py`, `gulf.py` | Scam rules (fees, visit visas...) and Gulf-country rules |
| `llm.py` | Talks to the AI models, with a fallback list when one is busy or out of free quota |
| `agent.py` | The AI pipeline: classify the post, pick your real facts, write, review, check |
| `mailer.py` | Sends email through Gmail SMTP with all limits |
| `followup.py` | Sends one follow-up after 5 days without a reply |
| `inbox.py` | Reads replies from Gmail (IMAP) and labels them |
| `automation.py` | The scheduler and the safety pauses |
| `notify.py` | Telegram or desktop messages |

How `llm.py` asks the AI, trying models one by one:

{{excerpt backend/app/llm.py complete | for spec in candidates: | return Answer(strip_think(text), spec)}}

- `candidates` is the list of models for this **role** (`writer` or `reviewer`), from `.env`.
- `if spec in limits: continue`: skip a model that already used its free daily quota.
- `if not has_key(provider)`: skip a provider with no API key (for example Gemini, if you have no key).
- `_call_model(...)` sends the prompt. If it works, return the answer at once.
- If it fails (daily limit, model removed, per-minute limit, other error), the loop simply tries the next model. Only if all fail does it raise an error.

## 4. One job's full journey

This is what happens to one LinkedIn post, from the first click to the recruiter's reply.

```mermaid
flowchart TD
  A["1. Scrape<br/>scraper.run_scrape"] --> B["2. Filter<br/>filters.evaluate_post"]
  B -- rejected --> R[("status: rejected<br/>+ reason")]
  B -- passed --> C["3. Save<br/>scraper._fill_job<br/>status: new"]
  C --> D["4. AI writes V1<br/>agent.write_email"]
  D --> E["5. Second AI reviews -> V2<br/>agent.review_email"]
  E --> F["6. Quality gate<br/>automation.apply_gate"]
  F -- "not sure" --> NR[("needs_review<br/>(you decide)")]
  F -- "all checks OK" --> G["7. Send<br/>mailer.run_queue"]
  NR -- "you click Approve" --> G
  G --> H["8. Track<br/>mailer.record -> Application"]
  H --> I["9. Follow-up after 5 days<br/>followup.send_followups"]
  H --> J["10. Reply<br/>inbox.check_inbox"]
```

### Step 1. Scrape: `scraper.py`, `run_scrape`

At two random times a day, Playwright opens Chrome with your saved LinkedIn login, searches for posts like "react hiring", scrolls slowly and reads each post's text. Other sources (`sources/`) read job boards and alert emails in a similar way, without a browser.

### Step 2. Filter: `filters.py`, `evaluate_post`

Plain Python rules, in a fixed order. The first rule that fails is saved as the reason.

{{excerpt backend/app/filters.py evaluate_post | if email is None: | return reject("no hiring signal")}}

- No email in the post? Rejected ("no valid email"), because the app applies by email.
- A person looking for a job, not a company hiring? Rejected.
- `is_ten_post`: posts from "The Entrepreneurship Network" are rejected.
- `scam.reject_reason`: asks for a fee, visit visa, "pay after selection"... rejected (chapter 7).
- Reject words like "senior" or "lead", or too many years of experience: rejected.
- No hiring words at all: rejected.
- After this (not shown), it checks the location and your stack.

### Step 3. Save: `scraper.py`, `_fill_job`

{{code backend/app/scraper.py _fill_job}}

- It copies the filter's result onto the `Job` row: technologies, years, tags, country.
- `job.status = JobStatus.new if result.passed else JobStatus.rejected`: a good job waits as `new`; a bad one is kept as `rejected` with its reason (so you can see why).

### Steps 4 and 5. AI writes, a second AI reviews: `agent.py`, `_run_pipeline`

First the AI **classifies** the post (is it a real developer job on my stack?). Then:

{{excerpt backend/app/agent.py _run_pipeline | profile = profile_for(full_profile, job, post_text) | if is_internship(job.role) and _too_long(problems):}}

- `profile_for(...)`: code (not AI) picks the 3 facts from `my_profile.json` that best match this job. The AI may only use these facts, so it can't invent experience.
- `greeting_name(...)`: "Hi Asha," if the recruiter's name is known.
- `write_email(...)`: the **writer** model writes version 1 (V1).
- `_review_with_reflection(...)`: the **reviewer** model (always a different model) scores V1, lists problems and rewrites it as V2. Then plain Python **code checks** run (word count, exact footer, no numbers or technologies that are not in your profile). If they fail, the reviewer gets the list of problems and tries once more. This "check your own work again" loop is called **reflection**.
- The last line starts one extra try with shorter bullets when an internship email is too long (the rest is not shown).

### Step 6. The quality gate: `automation.py`, `auto_send_decision` and `apply_gate`

With `AUTO_SEND=true`, a draft is sent by itself only if every rule below is OK:

{{excerpt backend/app/automation.py auto_send_decision | if feedback.get("job_fits_candidate") is not True: | reasons.append("made-up claims: "}}

- The reviewer must say the job fits you.
- No code-check problems.
- It must be reviewed by the reviewer chain, and never by the same model that wrote it.
- Reviewer score at least `MIN_REVIEW_SCORE` (8 out of 10).
- No made-up claims.

If any reason exists, `apply_gate` puts the job in `needs_review` with the reasons, and you decide. Otherwise the job becomes `approved`.

### Step 7. Send: `mailer.py`, `run_queue`, `_send_all`, `_send_one`

{{excerpt backend/app/mailer.py _send_all | job = session.get(Job, job_id) | wait(random.uniform(settings.MIN_DELAY_SECONDS}}

- `_send_one` sends one job (after more checks: limits, the address's mail server exists, no unknown technologies).
- `"stop"`: Gmail refused (wrong password or Gmail's own limit): stop everything.
- `"network"`: no internet for a moment. After `MAX_NETWORK_ERRORS` in a row, stop.
- `wait(random.uniform(...))`: a random pause between two emails, so it looks like a person, not a spam machine.

### Step 8. Track: `mailer.py`, `record`

{{excerpt backend/app/mailer.py record | app = Application( | # dry_run: the job stays}}

- Every sent email becomes one `Application` row (the Tracker shows these).
- `follow_up_on` = today + `FOLLOW_UP_DAYS` (5 days).
- A bounced email (bad address) is marked `bounced`, which counts for the bounce pause.

### Step 9. Follow-up: `followup.py`, `due_followups` and `send_followups`

{{code backend/app/followup.py due_followups}}

A follow-up is due only if: still waiting, no follow-up yet, no reply, we know the email thread (`message_id`, so the follow-up lands in the same conversation), and the 5 days have passed. So each person gets **at most one** follow-up.

### Step 10. Reply: `inbox.py`, `check_inbox`, `label_reply`, `apply_label`

Every cycle the app reads new emails in Gmail (read-only) and matches them to your sent emails. `label_reply` decides what each reply is: a bounce or an auto-reply by plain rules, everything else by the AI (interview, question, rejection...).

{{code backend/app/inbox.py apply_label}}

- Any real reply sets `replied_at`, which stops the follow-up.
- The label changes the statuses, for example `interview` makes the job "interview" on the Dashboard.
- The app may suggest an answer, but it is sent only when **you** click Send.

## 5. How the frontend works

### Next.js basics

- **Next.js** is a React framework. You already know React components; Next.js adds **routing by folders**: a file `app/jobs/page.js` becomes the page `/jobs`.
- `app/layout.js` is the frame around every page (the menu at the top, the main area).
- `"use client"` at the top of a file means the component runs in the browser and may use `useState`, `useEffect` and clicks.
- Styling is **Tailwind CSS**: small class names like `rounded-xl p-4 text-sm`.
- This project uses Next.js 16 and React 19, in plain JavaScript (no TypeScript).

### The folder structure

| Folder / file | What is in it |
| --- | --- |
| `frontend/app/page.js` | The Dashboard (`/`) |
| `frontend/app/jobs/page.js` | All jobs with status tabs (`/jobs`) |
| `frontend/app/jobs/[id]/page.js` | One job: post on the left, email on the right (`/jobs/12`) |
| `frontend/app/apply/page.js` | Apply manually: website jobs without a recruiter email |
| `frontend/app/tracker/page.js` | Every sent email and follow-up dates |
| `frontend/app/replies/page.js` | Replies from recruiters, with suggested answers |
| `frontend/app/stats/page.js` | Numbers and AI usage |
| `frontend/components/` | Reusable pieces: `Nav`, `Button`, `JobTable`, `JobDetail`, `AutomationPanel`, `ui.js` (Card, Badge, Metric...) |
| `frontend/lib/api.js` | Every call to the backend, in one place |
| `frontend/lib/status.js`, `dates.js`, `sources.js` | Small helpers: status colours and names, date formats, source names |

### lib/api.js: how the frontend calls the backend

{{js frontend/lib/api.js api | export async function api | cache: "no-store",}}

- `API_URL` is the backend address (`http://localhost:8010` in your setup).
- For changes (`POST`, `PATCH`...) it adds the header `X-Job-Agent: 1`. The backend refuses changes without it. Other websites can't add it, so a bad website can't press your buttons. This is a **CSRF** protection (Cross-Site Request Forgery: another site making your browser do something).
- `fetch(...)` is the normal browser `fetch` you know from JavaScript.
- After this (not shown): if the backend is not running you get the clear message "Cannot reach the backend", and FastAPI error JSON (`{"detail": "..."}`) becomes a readable error message.

Then each endpoint is one short line, so pages read like plain sentences:

{{js frontend/lib/api.js endpoints | export const getJob = | export const editDraft =}}

### How data shows on the Dashboard

`app/page.js` loads everything once, then refreshes quietly every 30 seconds (every 3 seconds while something is running), with the hook `lib/useAutoRefresh.js`. The numbers at the top are `Metric` cards:

{{js frontend/app/page.js dashboard metric | <Metric | href="/jobs?status=needs_review"}}

- `value={toReview}`: drafts plus needs-review jobs, from `GET /stats`.
- `tone="amber"`: amber means "needs you" (green = sent / OK, red = paused / error, grey = old).
- `href`: clicking the card opens the Jobs page on that tab.

### What each page and button does

| Where | Button / part | What happens |
| --- | --- | --- |
| Dashboard | **Start scraping** (card 1) | `POST /scrape`: one LinkedIn scrape now (same daily limits) |
| Dashboard | **Draft 10 new jobs** (card 2) | `POST /drafts/batch`: AI drafts the next 10 new jobs |
| Dashboard | **Send approved** / **Stop** (card 3) | `POST /send/queue` / `POST /send/stop` |
| Dashboard | **Automatic mode** switch, **Run now** | Turn the scheduler on/off; run one full cycle now |
| Dashboard | **LinkedIn scraping** switch | OFF = LinkedIn is never opened |
| Dashboard | **Resume** (red alert) | Clear a safety pause after you checked the problem |
| Dashboard | Gulf jobs, Instahyre clicker cards | Gulf counts per country; the optional clicker (OFF by default) |
| Jobs | Status tabs, Where filter | Show jobs by status, or India / Gulf |
| Job page | **Approve**, **Save edit**, **Re-run AI** | Approve the email, save your edit, run the AI again |
| Apply manually | **Open job**, **Copy cover note**, **I applied**, **Skip** | Apply on the website yourself, then mark it |
| Tracker | status menu, notes | Change an application's status, write notes |
| Replies | edit and **Send** an answer | Answers are only sent when you click |

## 6. How frontend and backend talk: one full example

You open a job and click **Approve**. Here is every step.

```mermaid
---
config:
  sequence:
    mirrorActors: false
    messageFontSize: 20
    actorFontSize: 20
    width: 110
    actorMargin: 20
    messageMargin: 28
---
sequenceDiagram
  participant You
  participant React as JobDetail.js
  participant API as api.js
  participant Fast as drafts.py
  participant DB as SQLite
  You->>React: click "Approve"
  React->>React: show "approved"<br/>at once
  React->>API: approveJob(12)
  API->>Fast: POST /jobs/12/approve<br/>+ X-Job-Agent header
  Fast->>DB: read job 12<br/>and its V2 draft
  Fast->>DB: status = approved,<br/>commit
  Fast-->>API: 200 + job<br/>as JSON
  API-->>React: data
  React->>API: load() =<br/>GET /jobs/12
  React-->>You: green "approved"<br/>badge + message
```

**1. The button** (`frontend/components/JobDetail.js`):

{{js frontend/components/JobDetail.js Approve button | busy={busy === "approve"} | {dirty ? "Save & Approve"}}

- `disabled=...`: you can't click when there is no V2 draft, the email was already sent, or another action is running.
- `onClick` calls `changeStatus("approve", "approved", action, message)`.
- `if (dirty) await editDraft(...)`: if you changed the text, save it first.
- `await approveJob(id)`: the call to the backend.

**2. changeStatus** (same file) shows the new status **at once** (an **optimistic update**), then calls the backend. If the call fails, it puts the old state back and shows the error:

{{js frontend/components/JobDetail.js changeStatus | async function changeStatus | setBusy(null);}}

**3. lib/api.js** turns `approveJob(12)` into `fetch("http://localhost:8010/jobs/12/approve", { method: "POST", headers: { "X-Job-Agent": "1" } })`.

**4. The Python route** (`backend/app/routes/drafts.py`):

{{code backend/app/routes/drafts.py approve_job}}

- `@router.post("/jobs/{job_id}/approve", response_model=Job)`: this function handles the URL.
- `get_job_or_404`: no such job → answer `404`.
- Only a `drafted`, `needs_review` or `approved` job can be approved, otherwise `409 Conflict` with a clear message.
- It looks for the V2 draft (`select(...)` is a database query, like `SELECT * FROM emaildraft WHERE ...`). No V2 → `400`.
- `job.status = JobStatus.approved`, `session.add(job)`, `session.commit()`: the change is saved in the database.
- `return job`: FastAPI turns the job into JSON, for example `{"id": 12, "role": "React Developer", "status": "approved", ...}`.

**5. Back in React**: `setNotice(message)` shows "Approved. It will be sent with the next 'Send approved'...", and `load()` reads the job again, so the page shows exactly what is in the database.

## 7. Safety features

Sending emails from your own Gmail is risky: too many, too fast, or to bad addresses, and Gmail can block your account. Each rule below exists for a reason.

| Safety rule | Where in the code | Why it exists |
| --- | --- | --- |
| **DRY_RUN** (on by default) | `config.py`, `mailer.run_queue` | Test everything without sending: emails are only logged and recorded as `dry_run` |
| **Daily limit** (100) | `mailer._send_all`, `followup.send_followups` | Gmail limits and spam rules; counted again from the database before every email |
| **Per-company limit** (2 a day) | `mailer.skip_reason` | Don't flood one company (free domains like gmail.com are not counted) |
| **Never the same address twice** | `mailer.already_emailed`, `PreviouslyEmailed` | One email per recruiter, also people your old scripts already emailed |
| **Random gaps** (45-120 s) | `mailer._send_all` | Look like a person, not a spam robot |
| **Bounce pause** | `automation.check_bounce_rate` | Many bad addresses hurt your Gmail reputation |
| **LinkedIn pause** | `automation.linkedin_block_reason` | Max 2 scrapes a day; "unusual traffic" → no LinkedIn for 48 hours |
| **Scam detector** | `scam.reject_reason`, `scam.warnings` | Never apply to jobs that ask for money |
| **Quality gate** | `automation.auto_send_decision` | Only send emails a second AI and the code checks agree on |
| **Honesty checks** | `agent.code_checks`, `mailer.unknown_tech_reason` | Never claim numbers, technologies or certifications you don't have |
| **Local only** | `security.py` | The API only answers your own computer (localhost) |

The per-company and "never twice" rules:

{{code backend/app/mailer.py skip_reason}}

The bounce pause needs **both** conditions, so one unlucky bounce does not stop everything:

{{code backend/app/automation.py bounce_pause_reason}}

The LinkedIn rules (switch, timed pause, daily limit):

{{excerpt backend/app/automation.py linkedin_block_reason | states = get_states(session, [LINKEDIN_ON | return f"scraping is paused: {states[SCRAPE_PAUSED]}"}}

The scam detector: each rule is a **regular expression** (a text pattern, like a RegExp in JavaScript) with a reason:

{{excerpt backend/app/scam.py RULES | RULES = ( | (VISIT_VISA_RE, "scam: visit / tourist visa job"),}}

{{code backend/app/scam.py reject_reason}}

- `_counts` skips a match that is negated, so "we never ask for any fee" is **not** a scam.
- Jobs with softer warning signs (WhatsApp-only contact, a free email address for a big company, no company name) are not rejected but tagged "check carefully", so you can look yourself.

## 8. How to run it, and how the tests work

### Running

- **`start.sh`** (your own file, not in git) starts both parts in one terminal: the backend with `PORT=8010 ./backend/run.sh` and the frontend with `npm run dev`. Ctrl+C stops both.
- **`scripts/service.sh`** runs the app as two **systemd user services**: Linux starts them when you log in and restarts them if they crash. Commands: `install`, `start`, `stop`, `restart`, `status`, `logs`. After changing backend code or `.env`, run `scripts/service.sh restart`.

{{excerpt scripts/service.sh service.sh install | install() { | echo "Installed.}}

- `sed -e "s|@APP_DIR@|..."`: fills the project folder and the Node folder into the service files from `deploy/systemd/`.
- `systemctl --user enable --now`: start them now and at every login.
- Then the Dashboard is at `http://localhost:3000` and the API at `http://localhost:8010`.

### Testing

| Tool | Tests what | Where |
| --- | --- | --- |
| **pytest** | The Python backend: filters, AI pipeline (with fake AI answers), sending (with a fake Gmail), routes | `backend/tests/` |
| **Hypothesis** | "Property tests": it invents hundreds of random inputs to find edge cases | `backend/tests/test_properties.py` |
| **Vitest** + Testing Library | React components and helpers, in a fake browser (jsdom) | `frontend/tests/unit/` |
| **Playwright** | The real pages in real Chrome, at laptop and phone size, against a test backend | `frontend/tests/e2e/` |
| **ruff**, **eslint**, **prettier** | Code style and common mistakes | all |

Two important ideas:

- **No test uses the internet.** LinkedIn, the AI, Gmail, DNS and Telegram are replaced by fakes with saved sample answers. A guard fails any test that tries to connect.
- Browser tests use a **temporary database** and `DRY_RUN`, never your real data.

A real test (pytest finds every function whose name starts with `test_`; `assert` is like `expect(...)` in Jest). It checks that the Instahyre clicker's dry run clicks nothing, using a saved sample page in a fake browser:

{{code backend/tests/test_instahyre.py test_dry_run_only_logs_what_it_would_click}}

- `clicker` and `session` are **fixtures**: pytest prepares them before the test runs (like `beforeEach` in Jest), for example a fresh test database.
- `FakeBrowser({JOB_URL: ("job_interested.html", None)})` serves a saved HTML file instead of the real website.
- `assert browser.clicked == []`: nothing was clicked, and the job stays in "Apply manually".

**`make check`** runs everything before a commit: lint, the pytest tests with a **coverage** report (the share of code lines the tests run; it fails below 94 %), Vitest, then Playwright.

{{excerpt Makefile make check | check: lint test e2e | --cov-fail-under=94}}

## 9. Interview section

### The 30-second version

"Job Agent is my personal job-search assistant. It finds hiring posts on LinkedIn, job boards and alert emails, filters them with plain rules, and uses two AI models to write and review a short application email that only uses facts from my real profile. It sends from my Gmail with strict safety limits, follows up once, reads the replies and shows everything on a dashboard. The backend is Python with FastAPI and SQLite, the frontend is Next.js."

### The 2-minute version

"I built Job Agent to apply to developer jobs without spamming anyone or sending wrong facts.

The **frontend** is a Next.js dashboard. It only shows data and sends my clicks to the backend through one small `fetch` wrapper.

The **backend** is FastAPI. Routes are thin; the work is in services. A Playwright scraper reads LinkedIn posts, and other sources read job boards and alert emails. Every post goes through plain-Python filters first: hiring signal, my stack, my locations, years of experience, and a scam detector. That is cheap, fast and predictable, and it keeps the AI cost low.

For a good job, the **AI pipeline** runs: code picks the three most relevant facts from my profile, a writer model writes the email, and a different reviewer model scores and rewrites it. Then code checks things AI is bad at: word count, the exact footer, and no numbers or technologies I don't have. If the checks fail, the reviewer gets the problems and tries again.

A **quality gate** decides if an email may be sent by itself; otherwise it waits for me. Sending has many safety rules: DRY_RUN, a daily limit, a per-company limit, random gaps, and a pause when too many emails bounce. An APScheduler job runs the whole cycle every two hours, checks replies over IMAP and sends one follow-up after five days.

Everything is stored in SQLite with SQLModel, and the project has about 900 backend tests plus frontend unit and browser tests, all without internet."

### 15 likely questions, with simple answers

**1. Why FastAPI?** It is fast to write, it checks request data with type hints automatically, and it gives free API docs. It feels like Express, but with built-in validation.

**2. Why SQLite and not PostgreSQL?** It is one user on one computer. SQLite is one file, needs no server, and is fast enough. WAL mode lets the API read while the scheduler writes. With many users I would move to PostgreSQL; SQLModel makes that mostly a connection-string change.

**3. How does the frontend talk to the backend?** Every call goes through `api()` in `lib/api.js`: `fetch` with JSON, a base URL, and a special header for changes. Errors become readable messages.

**4. How do you stop the AI from inventing things?** The AI only gets three real facts chosen by code. A second model reviews. Then code checks numbers, technologies and certifications against the profile, and the sender checks technologies one more time before sending.

**5. Why two different AI models?** A model is bad at finding its own mistakes. The gate even refuses a draft reviewed by the same model that wrote it.

**6. What happens when the AI's free limit runs out?** `llm.py` tries the next model in the chain. A model that hit its daily limit is skipped until it resets (saved in the `ModelLimit` table). If all are used up, the job just waits for the next run, and I get one notification.

**7. Why filter with rules before the AI?** Rules cost nothing, are fast and always give the same answer. The AI only sees posts that already look right, which saves quota.

**8. How do you avoid being marked as spam?** DRY_RUN by default, a daily limit, at most 2 emails per company a day, never the same address twice, random gaps, a check that the domain has a mail server, and an automatic pause when bounces go up.

**9. How do background jobs work?** APScheduler runs inside the FastAPI process: a cycle every 2 hours, LinkedIn scrapes at random times, and a daily summary. A lock makes sure two cycles never run at once.

**10. What is dependency injection in FastAPI?** `Depends(get_session)` tells FastAPI to create a database session for each request and pass it to the route. Tests can swap it for a test database.

**11. How did you test it without sending real emails?** Every outside service is faked with saved sample answers, a guard blocks the internet in tests, and browser tests run against a test backend with a temporary database. `make check` must pass before each commit, with at least 94 % coverage.

**12. What was the hardest bug?** Not sure which one you would pick; choose one you remember well from the git history (for example the follow-up threading or the LinkedIn timeouts) and explain: what happened, how you found it, how a test now prevents it.

**13. How is it secured?** It only listens on localhost, checks the Host header, allows CORS only for the local dashboard, and needs the `X-Job-Agent` header for any change. Secrets are only in `.env`, which is never committed.

**14. How do you handle a website that is slow or broken?** Timeouts everywhere, errors are caught per source so one broken site doesn't stop the others, and the scraper stops after too many timeouts and warns me.

**15. What would you improve next?** Not sure what you prefer; good honest answers are: PostgreSQL and a task queue if it had many users, better reply handling, or a metrics page that shows which kind of email gets the most replies.

## 10. Cheat sheet: every important file in one line

<style>table:last-of-type th, table:last-of-type td { padding: 1.5px 6px; font-size: 9.5pt; line-height: 1.3; }</style>

| File | What it does |
| --- | --- |
| `backend/app/main.py` | Creates the FastAPI app, security middleware, routes; starts the scheduler |
| `backend/app/config.py` | Reads `.env` into a typed `settings` object with safe defaults |
| `backend/app/db.py` | Database engine, sessions, small table upgrades at start |
| `backend/app/models.py` | All tables (Job, EmailDraft, Application, Reply...) and statuses |
| `backend/app/schemas.py` | Shapes of request and response JSON |
| `backend/app/security.py` | Localhost-only and the `X-Job-Agent` header check |
| `backend/app/routes/*.py` | The API endpoints, grouped by topic |
| `backend/app/scraper.py` | LinkedIn post scraper (Playwright, gentle, with pauses) |
| `backend/app/sources/` | Job boards, career pages and job-alert emails |
| `backend/app/filters.py` | Plain rules: hiring post, stack, place, years |
| `backend/app/scam.py` | Scam rules and "check carefully" tags |
| `backend/app/gulf.py` | Gulf mode: countries, role tiers, UAE salary tag |
| `backend/app/dedupe.py` | Finds the same job from two sources |
| `backend/app/scoring.py` | 0-100 match score for each job |
| `backend/app/llm.py` | Talks to Groq / Gemini with a fallback chain and limits |
| `backend/app/agent.py` | AI pipeline: classify, pick facts, write, review, code checks |
| `backend/app/cover_note.py` | Cover note for website forms, from your profile |
| `backend/app/mailer.py` | Sends email via Gmail SMTP with every limit |
| `backend/app/followup.py` | One follow-up after 5 days |
| `backend/app/inbox.py` | Reads and labels replies (IMAP, read-only) |
| `backend/app/automation.py` | Scheduler, the quality gate, safety pauses |
| `backend/app/notify.py` | Telegram or desktop notifications |
| `backend/app/instahyre.py` | Optional Instahyre "Interested" clicker (OFF by default) |
| `backend/app/old_sent.py` | Addresses your old scripts already emailed |
| `backend/app/timing.py` | Adds response time and query count headers |
| `frontend/app/layout.js` | The frame around every page (menu, main area) |
| `frontend/app/page.js` | The Dashboard |
| `frontend/app/jobs/`, `apply/`, `tracker/`, `replies/`, `stats/` | The other pages |
| `frontend/components/` | Reusable React pieces (JobDetail, Button, Nav, ui.js...) |
| `frontend/lib/api.js` | Every backend call, through one `fetch` wrapper |
| `frontend/lib/useAutoRefresh.js` | Quiet refresh every few seconds while the tab is visible |
| `backend/tests/`, `frontend/tests/` | pytest, Vitest and Playwright tests |
| `Makefile` | `make check` (all tests), `make format`, `make docs` |
| `scripts/service.sh` | Run, restart and watch the app as systemd services |
| `backend/.env` | Your keys and settings (never committed) |
