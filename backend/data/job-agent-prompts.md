# Job Agent: Prompts for Your Coding Agent

Build a new app: **FastAPI + Next.js + SQLite + 2 LLMs (Qwen and Grok) with reflection.**

## How to use this file

1. Do the **"Before you start"** checklist.
2. Paste **Prompt 0** first. It sets the rules for the whole project.
3. Then paste **one phase prompt at a time** (1 → 7).
4. After each phase, the agent stops. **You review**: run it, read `LEARN.md`, then paste the **Review prompt** at the end of this file.
5. Go to the next phase only when you can explain the current one in your own words.

---

## Before you start (5 minutes)

- [ ] **Groq API key** (for Qwen): console.groq.com → API Keys. Free, no card.
- [ ] **xAI API key** (for Grok): console.x.ai. New accounts get free credits, but it's credit-based, not unlimited.
- [ ] **New Gmail app password.** Revoke the old one that was inside `sendemailsupdated.py`.
- [ ] **Resume PDF**: `Shariq-Firdous-Resume.pdf`
- [ ] Python 3.11+ (`python3 --version`), Node 20+ (`node --version`)
- [ ] Know the full path of your OLD project folder. You'll give it to the agent as **read-only**.

---

## Prompt 0: Project rules (paste this FIRST)

```
You are helping me build a NEW project from scratch. Read these rules carefully and
follow them in every step until the project is finished.

## Who I am
- I know React, JavaScript and some Node.js very well. I am a BEGINNER in Python and FastAPI.
- I want to LEARN this code and explain it in job interviews. Write simple, readable
  code with short comments in simple English. No clever tricks.
- Use JavaScript (NOT TypeScript) for the frontend.

## SAFETY RULES – MOST IMPORTANT
1. Create the new project ONLY in: ~/Desktop/job-agent
2. My OLD project is at: [PASTE OLD FOLDER PATH HERE]
   - You may READ files from the old project to copy logic, ONLY when a phase asks you to.
   - NEVER edit, move, rename, delete or format any file in the old project.
   - NEVER run any old script. Especially NEVER run sendemailsupdated.py or main.py
     from the old project – they send real emails.
   - NEVER copy passwords or API keys from the old code. If you see one, tell me
     "found a secret in <file>" and do not print it.
3. Never send a real email unless I set DRY_RUN=false myself in .env.
   DRY_RUN=true is the default everywhere.
4. Secrets (API keys, Gmail app password) live ONLY in backend/.env.
   Create backend/.env.example with empty values. Add .env to .gitignore.
5. Do not install anything globally. Use a Python virtual environment (backend/.venv)
   and npm inside frontend/.

## Tech stack (do not change it)
- Backend: Python 3.11+, FastAPI, Uvicorn, SQLModel + SQLite, Pydantic, httpx,
  python-dotenv, Playwright (for scraping), the `openai` Python package (for BOTH LLMs,
  because Groq and xAI both offer OpenAI-compatible APIs), pytest for tests.
- Frontend: Next.js (App Router, JavaScript), plain fetch, Tailwind CSS.
- Two LLMs:
  - Qwen via Groq  → base_url https://api.groq.com/openai/v1, model from env QWEN_MODEL
  - Grok via xAI   → base_url https://api.x.ai/v1,           model from env GROK_MODEL
  Check the providers' docs for current model IDs; keep them in .env so I can change them.

## Final folder structure
job-agent/
  backend/
    app/
      main.py        # FastAPI app, CORS, includes routers
      config.py      # reads .env into one Settings object
      db.py          # SQLite engine + get_session
      models.py      # database tables
      schemas.py     # request/response shapes (Pydantic)
      filters.py     # all rule-based cleaning (no AI)
      scraper.py     # LinkedIn scraping with Playwright
      llm.py         # talks to Qwen and Grok
      agent.py       # classify -> write -> review (reflection)
      mailer.py      # Gmail sending with safety limits
      routes/        # jobs.py, scrape.py, drafts.py, send.py, stats.py
    data/            # my_profile.json, resume PDF, sqlite file, browser profile
    tests/
    .env.example
    requirements.txt
  frontend/          # Next.js app
  LEARN.md           # my study guide, you update it every phase
  README.md

## How you must work
- Work ONE PHASE at a time. Only do what the current phase asks.
- Keep files small. Prefer several small functions over one big one.
- After finishing a phase:
  1. Run the tests (pytest for backend, `npm run build` for frontend) and fix ALL errors.
  2. Start the app and check the new feature really works (show me the command + output).
  3. Add a section to LEARN.md for this phase, in simple English:
     - What each new file does (1–2 lines each)
     - How data flows (a small text diagram)
     - The 3 most important pieces of code, explained line by line
     - A JavaScript/React comparison where it helps
     - 5 interview questions about this phase, with short answers
  4. Tell me exactly how to run and test it myself.
  5. STOP and wait for me. Do not start the next phase.

Confirm you understood by repeating the safety rules in 5 short lines. Do not write code yet.
```

---

## Prompt 1: Backend skeleton + database

```
PHASE 1: Backend skeleton and database.

Build:
1. ~/Desktop/job-agent with backend/, frontend/ (empty for now), LEARN.md, README.md, .gitignore
2. backend/.venv and requirements.txt
3. app/config.py: a Settings class that reads .env (use pydantic-settings or python-dotenv).
   Settings: DATABASE_URL, GROQ_API_KEY, QWEN_MODEL, XAI_API_KEY, GROK_MODEL,
   GMAIL_ADDRESS, GMAIL_APP_PASSWORD, DRY_RUN (default true), DAILY_LIMIT (default 70),
   PER_DOMAIN_LIMIT (default 2), MIN_DELAY_SECONDS (45), MAX_DELAY_SECONDS (120),
   RESUME_PATH, MAX_YEARS_EXPERIENCE (default 3), ALLOWED_LOCATIONS (comma list, can be empty).
4. app/models.py with these SQLModel tables:
   - RawPost: id, author, headline, text, post_url, scraped_at, text_hash (unique)
   - Job: id, raw_post_id, email (unique, lowercase), email_domain, author_name,
     role, company, technology, min_years, location, status, reject_reason, created_at
     status is one of: new, rejected, drafted, approved, sent, replied, interview, bounced
   - EmailDraft: id, job_id, version (1 or 2), subject, body, reviewer_score,
     reviewer_feedback (text), model_used, created_at
   - Application: id, job_id, email, subject, sent_at, follow_up_on, status, notes
5. app/db.py: create the engine, create tables on startup, and a get_session dependency.
6. app/main.py: FastAPI app, CORS allowing http://localhost:3000, GET /health -> {"ok": true}
7. routes/jobs.py:
   - GET /jobs?status=&page=&limit=  (list, newest first)
   - GET /jobs/{id} (job + its raw post + drafts)
   - POST /jobs (add a job by hand: email, role, company, post_text) – useful for testing
   - PATCH /jobs/{id} (change status or notes)
   Return 404 with a clear message if a job is not found. Return 409 if the email already exists.
8. tests/: test health, create job, duplicate email -> 409, get missing job -> 404.
   Use a separate in-memory SQLite database for tests.

Explain in LEARN.md: what FastAPI routes are (compare to Express), what Pydantic/SQLModel do
(compare to a Mongoose schema), what Depends(get_session) does, and why tests use a
separate database.
```

---

## Prompt 2: Filters (all the fixes from my code review)

```
PHASE 2: app/filters.py – rule-based cleaning, no AI. These fix the bugs in my old project.

Write small pure functions (input -> output, no database inside), each with a docstring:

1. normalize_email(email) -> lowercase, stripped, trailing dots removed.
2. extract_emails(text) -> list of valid emails. Reject:
   - image/file endings (.png .jpg .jpeg .gif .svg .webp)
   - placeholders/system addresses containing: example., domain.com, yourname, your.email,
     email.com, test@, noreply, no-reply, sentry, wixpress
3. is_job_seeker_post(text) -> True if the post is written BY someone looking for a job.
   Phrases: "open to work", "#opentowork", "i am looking for", "i'm looking for",
   "seeking new", "looking for new opportunities", "my resume", "hire me".
4. find_reject_word(text) -> the first word that makes the job wrong for me, or None.
   Words: senior, sr., lead, principal, architect, manager, unpaid, sales, c2c, w2, h1b,
   usc/gc, angular, .net. Match whole words/phrases only (use regex word boundaries).
5. min_years_required(text) -> int or None. "3-5 years" -> 3, "5+ yrs" -> 5,
   "2 to 4 years" -> 2, nothing -> None.
6. has_hiring_signal(text) -> needs a real hiring phrase: hiring, we are hiring,
   we are looking, vacancy, opening, send your cv, send your resume, apply.
   Do NOT count "looking for" or "opportunity" alone (job seekers use them).
7. detect_technologies(text, keywords) -> list of matched techs, WHOLE WORDS only
   ("react" must not match "reaction"). Keywords: react, next.js, node, node.js,
   express, mongodb, mern, javascript, django, python, full stack, frontend, backend.
8. is_ten_post(text) -> blocks "The Entrepreneurship Network". Match "TEN" CASE-SENSITIVE
   and "The Entrepreneurship Network" case-insensitive. "ten openings" must NOT be blocked.
9. matches_location(text, allowed) -> True if allowed is empty, or text contains one of them.
10. evaluate_post(text, settings) -> a small result object:
    {passed: bool, reason: str|None, email, technologies, min_years}
    Order of checks: no email -> seeker -> TEN -> reject word -> too many years ->
    no hiring signal -> no tech -> location. The reason must say which check failed.
11. text_hash(text) -> sha256 of the normalized first 300 characters (for duplicate posts).

Tests (tests/test_filters.py) – use these REAL cases from my old data:
- "I'm looking for new opportunities as a MERN Stack Developer, reach me at x@gmail.com" -> rejected, seeker
- "We are hiring a React developer (1-3 years). Send your CV to HR@Company.com" -> passes, email hr@company.com
- "Hiring Senior Front End Developer 3+ years, mail jobs@abc.com" -> rejected (senior)
- "We are hiring Applied AI Engineer 6-9 years jobs@x.io" -> rejected (years)
- "We have ten openings for React developers, apply at a@b.com" -> NOT rejected for TEN
- "Great reaction from the team! hiring at a@b.com" -> no tech found
- "contact your.email@example.com" -> no valid email
- "HR@X.com" and "hr@x.com" -> same normalized email
Add any other edge cases you think are important. All tests must pass.

Explain in LEARN.md: what a "pure function" is and why it's easy to test, regex word
boundaries (\b) with JS comparison, and why the check order matters.
```

---

## Prompt 3: LinkedIn scraper

```
PHASE 3: app/scraper.py + routes/scrape.py

First, READ (do not modify) my old file:
[OLD FOLDER PATH]/all_jobs_linkedin_job_extractor.py
Reuse its working ideas: the LinkedIn search URLs, the JavaScript it runs inside the page
to read posts (page.evaluate), expanding "see more", and scrolling. Rewrite them cleanly.
Do NOT copy its parsing regexes for role/company – those were buggy; AI handles that later.

Build:
1. Playwright with a persistent browser profile in backend/data/browser_profile
   (NEW folder, do not reuse the old chrome_data folder). Headless = false.
2. A command `python -m app.scraper --login` that opens LinkedIn so I can log in by hand once.
3. scrape(searches, max_minutes_per_search=2) -> list of raw posts
   {author, headline, text, post_url}. Searches come from a list in config, default:
   react hiring, node.js hiring, mern hiring, full stack developer hiring,
   frontend developer hiring, django hiring, javascript developer hiring.
   Filter: posts from the last 24 hours, newest first.
4. Be gentle with LinkedIn: random wait 20–60 s between searches, random 2–5 s between
   scrolls, stop a search after 30 s with no new posts. Detect if logged out and stop with
   a clear error instead of continuing.
5. save_posts(posts): skip duplicates by text_hash, save RawPost, run evaluate_post from
   filters.py, then create a Job with status "new" (passed) or "rejected" + reject_reason.
   Skip emails that already exist in Job.
6. Run scraping as a FastAPI BackgroundTask so the API doesn't freeze:
   - POST /scrape -> starts it, returns {"started": true}. If one is already running, 409.
   - GET /scrape/status -> {running, current_search, posts_found, jobs_created,
     rejected, error, started_at, finished_at}
   Keep status in a simple in-memory object (explain why that's fine for one user).
7. Tests: test save_posts with fake posts (no real browser). Mock Playwright.

Explain in LEARN.md: what Playwright does (compare to Puppeteer), page.evaluate,
why a persistent profile keeps me logged in, and what a background task is
(compare to not awaiting a promise in Node).
```

---

## Prompt 4: Two LLMs + reflection agent

```
PHASE 4: app/llm.py + app/agent.py + routes/drafts.py – the AI part.

1. backend/data/my_profile.json – fill it from my resume (I'll give you the text) with:
   name, phone, email, linkedin, github, location, open_to_relocation, years_experience,
   skills (list), experience (list of facts), projects (list with links), notice_period.
   These are the ONLY facts the AI may claim about me.
   My resume text: [PASTE RESUME TEXT HERE]

2. llm.py
   - One `openai.OpenAI` client for Groq (Qwen) and one for xAI (Grok), created from Settings.
   - chat(provider, system, user, json_mode=True, temperature=0.3) -> str
   - Remove any <think>...</think> block from Qwen output before using it.
   - parse_json(text) -> dict: try json.loads; if it fails, find the first {...} block;
     if still failing, raise LLMFormatError.
   - On HTTP 429 (rate limit) or a timeout: wait and retry up to 3 times (backoff 2s, 4s, 8s).
   - If Grok fails completely (no credits, error), fall back to Qwen for the review step
     and record model_used="qwen-fallback".
   - Log every call: provider, model, time taken, success/fail (no API keys in logs).

3. agent.py – three steps, each with its own clear prompt saved as a constant:
   a) classify_post(post_text) – QWEN. Returns validated JSON (use a Pydantic model):
      {is_real_job_post, is_recruiter_or_company, role, company, min_years, location,
       technologies, short_reason}. If the AI says it's not a real job post, set job
       status "rejected" with reject_reason "ai: <short_reason>".
      Never trust the AI blindly: if role or company looks like junk (longer than 60 chars,
      or contains words like "looking", "opportunit", "join"), store null.
   b) write_email(job, profile) – QWEN writes draft V1:
      subject + body, under 130 words, mentions their post and the role in the first line,
      3 short bullet highlights picked from my profile that match the job's technologies,
      GitHub link, "Resume attached", sign-off with name, phone and LinkedIn.
      Rule in the prompt: use ONLY facts from the profile JSON. No made-up numbers.
   c) review_email(draft, job, profile) – GROK is the reviewer. Returns JSON:
      {score 1-10, issues: [..], made_up_claims: [..], improved_subject, improved_body}
      It checks: personalization, length, clarity, spam-like words, and that every claim
      exists in the profile.
   d) code_checks(body, profile) – plain Python, no AI:
      word count <= 150; no placeholders like "[" or "{"; every number in the email
      (e.g. 75%, 10+) must appear somewhere in the profile JSON; no spam words
      (guarantee, urgent, free, 100%). Returns a list of problems.
      If V2 fails code_checks, ask Grok ONE more time with the problems listed.
      If it still fails, save it anyway but mark the job "needs_edit" in reviewer_feedback.
   e) run_pipeline(job_id): classify -> write V1 -> review -> V2 -> save both EmailDraft rows
      -> job.status = "drafted".

4. Routes:
   - POST /jobs/{id}/draft -> runs the pipeline for one job, returns V1, feedback, V2
   - POST /drafts/batch {limit: 10} -> drafts the newest N "new" jobs in the background
   - PUT /drafts/{id} -> I edit subject/body by hand
   - POST /jobs/{id}/approve -> status "approved" (only if a V2 draft exists)

5. Tests: mock both LLMs (never call real APIs in tests). Test bad JSON, a <think> block,
   429 retry, Grok fallback to Qwen, code_checks catching a made-up "90%".

Explain in LEARN.md: reflection (writer + reviewer, like the chart lab), why two
different models, why code_checks exist even with AI, JSON mode + validation,
retries with backoff, and the "human in the loop" approve step.
```

---

## Prompt 5: Safe email sender

```
PHASE 5: app/mailer.py + routes/send.py + tracking.

1. mailer.py
   - build_message(to, subject, body, resume_path) -> EmailMessage with the PDF attached
     as application/pdf. Plain text body.
   - A Mailer class that opens ONE SMTP connection (smtp.gmail.com:587, starttls, login)
     and reuses it. Reconnect once if disconnected.
   - DRY_RUN=true: do NOT connect to Gmail; print the email to the log and still record it,
     with Application.status = "dry_run".
   - Stop the whole run immediately on SMTPAuthenticationError (wrong password).
   - On SMTPRecipientsRefused: mark the job "bounced" and continue.
   - Stop after 3 network errors in a row.

2. Safety limits (all from Settings):
   - DAILY_LIMIT per calendar day (count Application rows sent today, including dry runs
     only if DRY_RUN is on).
   - PER_DOMAIN_LIMIT per company domain (skip gmail.com, yahoo.com, outlook.com,
     hotmail.com – many different recruiters use those).
   - Random delay between MIN_DELAY_SECONDS and MAX_DELAY_SECONDS.
   - Never email an address that already has an Application row.

3. Routes:
   - POST /send/queue -> sends all "approved" jobs in a background task, respecting limits
   - GET /send/status -> {running, sent_today, remaining_today, skipped, errors, dry_run}
   - POST /send/stop -> stops the queue after the current email
   - GET /applications?due_followup=true -> sent ones where follow_up_on <= today
   - PATCH /applications/{id} -> update status (replied, interview, rejected, bounced) + notes

4. After a successful send: Application row with follow_up_on = today + 6 days,
   job.status = "sent".

5. Tests: mock smtplib. Test dry run, daily limit, domain limit, duplicate address,
   auth error stops, recipient refused marks bounced.

Explain in LEARN.md: how SMTP works (compare to nodemailer), why one connection,
why limits and random delays, and what DRY_RUN protects me from.
```

---

## Prompt 6: Next.js dashboard

```
PHASE 6: frontend/ – Next.js (App Router, JavaScript, Tailwind). Simple and clean.

1. lib/api.js: one small fetch wrapper using NEXT_PUBLIC_API_URL
   (default http://localhost:8000). Throws a readable error on non-200.
2. Pages:
   - / (Dashboard): cards for jobs new / drafted / approved / sent today / follow-ups due,
     buttons "Start scraping" (shows live status by polling GET /scrape/status every 3 s),
     "Draft 10 new jobs", "Send approved". Show a big yellow "DRY RUN" badge when dry_run is on.
   - /jobs: table (email, role, company, tech, years, status, reject reason) with status tabs
     and pagination. Click a row -> job detail.
   - /jobs/[id]: left = original LinkedIn post; middle = V1 draft; right = reviewer score,
     issues and V2. V2 is editable (subject input + body textarea) with Save, Approve,
     Reject, and "Re-run AI" buttons.
   - /tracker: applications table, filter "follow-up due", dropdown to set status
     (replied, interview, rejected, bounced), notes field.
3. Use useState/useEffect in client components ("use client"). Show loading and error
   states on every page. Disable buttons while a request is running.
4. Keep components small: components/StatusBadge.js, JobTable.js, DraftPanel.js, StatCard.js.
5. `npm run build` must pass with zero errors.

Explain in LEARN.md: App Router folders = routes, [id] dynamic routes, server vs client
components, why polling for scrape status, and how the frontend talks to FastAPI (CORS).
```

---

## Prompt 7: Final check, bug hunt, docs

```
PHASE 7: Make it solid and interview-ready.

1. Act as a strict senior reviewer. Read the WHOLE codebase and list every bug, missing
   error handling, security issue (secrets, CORS, injection), and race condition.
   Fix them all. Show me the list of what you fixed.
2. Write tests/test_end_to_end.py: fake post -> filters -> job -> pipeline (mocked LLMs)
   -> approve -> send (DRY_RUN) -> application exists with follow_up_on.
3. Run all tests and `npm run build`. Everything must pass.
4. Add scripts: backend/run.sh (uvicorn) and a root README section "Run it in 3 commands".
5. README.md: what the app does, architecture diagram (text), setup steps, .env explanation,
   safety features, screenshots placeholders.
6. Finish LEARN.md with:
   - The full journey of ONE job, step by step, naming each file and function it passes through
   - A 60-second interview pitch
   - 20 interview questions across the whole project, with short answers
   - "What I would improve next" (5 ideas)
7. Confirm in one line that nothing in my old project folder was changed.
```

---

## Review prompt (paste after EVERY phase)

```
Before we continue, teach me this phase:
1. Explain it to me like I'm a React developer new to Python, in simple English.
2. Walk me through ONE real request from start to end (which file, which function, what data).
3. Ask me 5 questions to check that I understood. Wait for my answers, then correct me.
4. Tell me 2 small changes I could make myself to practise (and don't make them for me).
```

## If something breaks

```
This error happened: [paste the full error]
1. Explain in simple words what it means and why it happened.
2. Fix it with the smallest possible change.
3. Add a test so it can't happen again.
4. Run all tests and show me they pass.
```
