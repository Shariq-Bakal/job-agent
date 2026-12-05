# LEARN.md — Phase 1 concepts

Written for someone who knows Node/Express/Mongoose and is new to FastAPI.

## 1. FastAPI routes vs Express routes

Express:

```js
router.get("/jobs/:id", async (req, res) => {
  const id = Number(req.params.id);          // manual parsing
  const job = await Job.findById(id);
  if (!job) return res.status(404).json({ detail: "not found" });
  res.json(job);
});
```

FastAPI (`backend/app/routes/jobs.py`):

```python
@router.get("/{job_id}", response_model=JobDetail)
def get_job(job_id: int, session: Session = Depends(get_session)):
    job = get_job_or_404(session, job_id)
    ...
    return JobDetail(job=job, raw_post=raw_post, drafts=drafts)
```

What's different:

- **The function signature *is* the request parsing.** `job_id: int` means "take `{job_id}`
  from the path and convert it to an int". If someone calls `/jobs/abc`, FastAPI returns
  a 422 error for you — you never write that check.
  - A parameter that matches a `{name}` in the path → path param (`req.params`).
  - A simple-typed parameter that isn't in the path → query string (`req.query`).
    E.g. `page: int = Query(default=1, ge=1)` in `list_jobs`.
  - A parameter typed as a Pydantic model (`data: JobCreate`) → JSON body (`req.body`),
    already validated.
- **You `return` data instead of calling `res.json()`.** FastAPI serializes it.
  `response_model=` controls the shape of the output (and drops any extra fields).
- **Errors are raised, not sent.** `raise HTTPException(404, detail="Job 5 not found")`
  is like `return res.status(404).json(...)`, but it works from any helper function,
  which is why `get_job_or_404` can be shared by GET and PATCH.
- **`APIRouter` ≈ `express.Router()`**, and `app.include_router(jobs.router)` ≈
  `app.use("/jobs", jobsRouter)` (here the prefix lives on the router itself).
- **Free docs.** Because FastAPI knows every type, it generates an interactive API page at
  `/docs`. There's no Express equivalent without adding Swagger by hand.

## 2. Pydantic and SQLModel vs a Mongoose schema

A Mongoose schema does two jobs at once: it **validates** data and it **maps** to a
MongoDB collection.

```js
const JobSchema = new Schema({
  email: { type: String, required: true, unique: true, lowercase: true },
  status: { type: String, enum: ["new", "rejected", ...], default: "new" },
});
```

In Python those two jobs are split between two libraries — and SQLModel glues them back
together:

| Job | Mongoose | Python |
|---|---|---|
| Validate / convert data | the schema | **Pydantic** (`BaseModel`) |
| Map to the database | the model/collection | **SQLAlchemy** (SQL ORM) |
| Both in one class | `mongoose.model(...)` | **SQLModel** with `table=True` |

From `backend/app/models.py`:

```python
class Job(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    email: str = Field(unique=True, index=True)
    status: JobStatus = Field(default=JobStatus.new, index=True)
```

- `table=True` → this class is a real SQL table (like a Mongoose model).
- Without `table=True` it's just a validation shape. `JobCreate` and `JobUpdate` in
  `routes/jobs.py` are plain Pydantic models: they describe what the client may send,
  separately from what the table stores. (In Mongoose you'd often reuse the schema for
  both, and then have to strip fields like `_id` or `status` from `req.body` by hand.)
- `JobStatus` is a Python `Enum`, the equivalent of Mongoose's `enum: [...]`. Sending
  `{"status": "bogus"}` gets a 422 automatically.
- Key difference from Mongo: SQL tables have a **fixed set of columns**. If you add a
  field to a model later, an existing database won't get the new column automatically —
  `create_all` only creates *missing tables*. During development, the simplest fix is
  deleting `job_agent.db`; later we'd use a migration tool (Alembic).
- Mongoose's `lowercase: true` has no direct equivalent here; the POST route lowercases
  the email itself before saving.

## 3. What `Depends(get_session)` does

```python
def get_session():
    with Session(engine) as session:
        yield session

def get_job(job_id: int, session: Session = Depends(get_session)): ...
```

`Depends` is FastAPI's **dependency injection**. For every request to that route,
FastAPI:

1. calls `get_session()` and runs it up to the `yield`,
2. passes the yielded `Session` into your route as `session`,
3. after the response is done, resumes `get_session()` past the `yield` — the `with`
   block ends and the session is closed, even if your route raised an error.

The closest Express analogy is a middleware that does `req.db = openSession()` and
closes it on `res.on("finish")` — except it's declared per-route, it's typed, and the
cleanup is guaranteed.

A **session** is a unit of work with the database: you `add()` objects, then
`commit()` to save them all in one transaction (or `rollback()` to throw them away).
One session per request keeps requests from interfering with each other.

The big payoff of `Depends` is that it's **swappable**, which is what the tests use
(next section).

## 4. Why tests use a separate database

Look at `backend/tests/conftest.py`:

```python
test_engine = create_engine("sqlite://", ..., poolclass=StaticPool)   # in-memory
SQLModel.metadata.create_all(test_engine)
monkeypatch.setattr(db, "engine", test_engine)                       # swap the app's engine
```

- **`sqlite://`** (no file path) means a database that lives only in RAM and vanishes
  when the test ends.
- **Swapping `db.engine`** means every session the app opens, in routes (`get_session`) *and*
  in background tasks (`new_session`), now talks to the test database. The route code doesn't
  change at all. (Phase 1 used `app.dependency_overrides[get_session]`, which is FastAPI's
  built-in way to replace a dependency. But background tasks don't use dependencies, so from
  Part B on we swap the engine instead.)

Why bother:

1. **Your real data is safe.** Tests create, edit and conflict on purpose. You don't
   want `test_duplicate_email_returns_409` inserting `hr@acme.com` into the database
   that will later send real emails.
2. **Every test starts from empty.** The `session` fixture builds a fresh database per
   test, so the 409 test can't accidentally pass (or fail) because of rows left behind
   by another test. Tests can run in any order.
3. **Speed.** In-memory SQLite needs no disk and no server; the whole suite runs in
   well under a second.
4. **Repeatable anywhere.** No setup, no `.env`, no running database needed — `pytest`
   just works on a fresh clone or in CI.

`StaticPool` is a small detail: normally each new connection to `sqlite://` gets its *own*
brand-new empty database. `StaticPool` makes everything share one connection, so the
tables created in the fixture are the same ones the routes see.

---

# Part A: `filters.py`, rule-based cleaning (no AI)

## New files
- `backend/app/filters.py`: small **pure functions** that decide whether a post is a real job
  for me, using regexes only. They fix bugs #1–#5 and #19–#21 in `OLD_SYSTEM_REVIEW.md`.
- `backend/app/schemas.py`: request and response shapes for the API (moved out of
  `routes/jobs.py`). Tables stay in `models.py`; API "contracts" live here.
- `backend/tests/test_filters.py`: 80 test cases built from real bugs in the old project.

## Data flow
```
post text ──► evaluate_post(text, settings)
               1. extract_emails       → none?        reject "no valid email"
               2. is_job_seeker_post   → seeker?      reject "job seeker post"
               3. is_ten_post          → TEN?         reject "TEN post"
               4. find_reject_word     → senior/...?  reject "reject word: senior"
               5. min_years_required   → > 3?         reject "needs 5+ years"
               6. has_hiring_signal    → none?        reject "no hiring signal"
               7. detect_technologies  → none?        reject "no matching technology"
               8. location_problem     → a place?     reject "onsite outside my locations"
            ──► FilterResult(passed, reason, email, technologies, min_years)
```

## What is a pure function, and why is it easy to test?
A pure function (1) returns the same output for the same input, and (2) does nothing else.
It doesn't touch the database, files, network or clock. `find_reject_word("Sr. React Dev")`
is always `"sr."`. To test it you call it and compare the result. You need no mocks, no setup
and no clean-up, so 80 tests run in a fraction of a second. In React terms it's like a
component that only renders from props, with no `useEffect`.

## Regex word boundaries (`\b`), with a JS comparison
`\b` means "the edge of a word": between a letter or digit and a non-letter. The syntax is
the same in JS and Python:

```js
/react/i.test("Great reaction")      // true  ← the old bug (it was `"react" in text`)
/\breact\b/i.test("Great reaction")  // false ← "react" is followed by "i", not an edge
```
```python
re.search(r"\breact\b", "Great reaction", re.IGNORECASE)  # None
```
- In Python, write regexes as **raw strings** `r"..."`. Otherwise `"\b"` is a backspace
  character. JS regex literals `/.../` don't have this problem.
- `\b` misbehaves with words that start or end in a symbol, like `.net` or `node.js`. So
  `_word_pattern` uses `(?<![\w])word(?![\w])`: "no letter or digit right before, and none
  right after".
- **Case matters on purpose in `is_ten_post`.** The old code used `re.IGNORECASE`, so "ten
  openings" was blocked. Now `\bTEN\b` is case-sensitive, and only the full name "The
  Entrepreneurship Network" ignores case.

## Why the check order matters
1. **Correct reasons.** "I am looking for a Senior React role" is a job seeker. If the
   reject-word check ran first, the reason would say "senior", which hides the real problem.
2. **Cheap and decisive checks first.** No email means nothing else matters, so it's first.
3. **Debugging.** Each job stores exactly one `reject_reason`. In the dashboard you can then
   see which rule is rejecting most posts and tune it.

## The 3 most important pieces of code
1. **`min_years_required`**
   ```python
   numbers = [int(n) for n in RANGE_RE.findall(text)]                       # "3-5 years" → 3
   numbers += [int(n) for n in SINGLE_RE.findall(RANGE_RE.sub(" ", text))]  # "5+ yrs" → 5
   ```
   - Ranges are read first, then **removed** (`RANGE_RE.sub`), so "3-5 years" isn't also
     read as "5 years". The old code returned 5 here.
   - `(?!\s*(?:ago|old))` ignores "founded 10 years ago".
   - If a post lists several roles, the smallest number wins. The AI looks again later.
2. **`find_reject_word`** first removes emails and URLs (so `jobs@company.net` isn't .NET)
   and harmless phrases like "hiring manager". Then it tries each reject pattern.
3. **`evaluate_post`** has an inner helper `reject(reason)`. Every failed check is one
   readable line: `if not techs: return reject("no matching technology")`.

## Interview questions
1. *Why use rules before AI?* They're free, instant, predictable and testable. The AI only
   sees posts that already passed, which saves money and API rate limits.
2. *Why is `\b` not enough for `.net`?* `\b` needs a letter or digit on one side. The `.` in
   `.net` isn't one, so I use lookarounds `(?<![\w.])`.
3. *How do you avoid false positives?* Whole-word matching, removing emails and URLs before
   matching, and a whitelist of harmless phrases ("hiring manager").
4. *What is a dataclass?* A class whose `__init__` is written for you from its typed fields.
   It's like a JS object with a fixed shape. `FilterResult` is one.
5. *What is `@pytest.mark.parametrize`?* It runs one test function once per input row, like
   `test.each` in Jest.

---

# Part B: the LinkedIn scraper (`scraper.py`, `routes/scrape.py`)

## New files
- `backend/app/scraper.py` opens the browser with Playwright (see "How the browser login works"), runs each search, reads posts
  with JavaScript inside the page, and saves them with `save_posts`. Run
  `python -m app.scraper --login` once to log in by hand.
- `backend/app/routes/scrape.py` has `POST /scrape` (start in the background) and
  `GET /scrape/status` (progress).
- `backend/tests/test_scraper.py` uses a fake page object, so no real browser is needed.

## Data flow
```
POST /scrape ─► try_start() ─► BackgroundTasks ─► run_scrape(searches)
                                                    │  open_browser (persistent profile)
                                                    │  _check_login → LoggedOutError?
                                                    ▼  for each search:
            scrape_search(page) ── loop: EXPAND_JS → EXTRACT_JS → SCROLL_JS → sleep 2–5 s
                                   stop after max minutes, or 30 s with no new posts
                                                    ▼
            save_posts(session, posts) ── text_hash dup? → evaluate_post → Job(new|rejected)
                                                    ▼
            status.* counters  ◄── GET /scrape/status (the dashboard polls it every 3 s)
            sleep 20–60 s, then the next search
```

## Playwright vs Puppeteer
They do the same job: drive a real browser from code. Playwright comes from the team that
built Puppeteer, and its API will feel familiar:

| Puppeteer (JS) | Playwright (Python, sync API) |
|---|---|
| `await page.goto(url)` | `page.goto(url)` |
| `await page.evaluate(() => …)` | `page.evaluate("() => …")` (the JS is passed as a **string**) |
| `puppeteer.launch({userDataDir})` | `chromium.launch_persistent_context(user_data_dir=…)` |

I use the **sync** API (no `await`) because the scraper runs in a background *thread*, where
plain blocking code is simpler.

## `page.evaluate`
It sends a JavaScript function to the browser, runs it **inside the LinkedIn page** (with
full access to `document`), and sends the return value back to Python as JSON. `EXTRACT_JS`
returns `[{author, headline, text, post_url}, …]`, which arrives in Python as a list of dicts.
Only JSON-friendly values cross that boundary, not DOM elements.

## Why a persistent profile keeps you logged in
Normally every Playwright launch is a fresh, empty browser. `launch_persistent_context`
stores cookies and local storage in `backend/data/browser_profile/` (a new folder, not the
old `chrome_data`). You log in once with `--login`, and every later run finds the same cookies,
just like your normal Chrome remembers you. The folder is in `.gitignore` because those
cookies **are** your LinkedIn session.

## How the browser login works
LinkedIn knows you're logged in because of **cookies** (mainly one called `li_at`) stored in
the browser's **profile folder**. Whoever has that folder has your session; no password is
needed. So "reusing my login" just means "starting the browser on a profile folder that
already holds those cookies".

`BROWSER_MODE` in `backend/.env` picks one of two setups:

| Mode | Browser | Profile folder | How you get logged in |
|---|---|---|---|
| `chrome_profile` (default) | your installed Google Chrome (`channel="chrome"`) | `backend/data/chrome_profile` | already: it's a **copy** of the old project's `chrome_data` |
| `chromium` | Playwright's own Chromium | `backend/data/browser_profile` | once, by hand: `python -m app.scraper --login` |

- **Why a copy and not the old folder itself?** Chrome writes to its profile constantly
  (cookies, history, lock files). Pointing at the old folder would change the old project.
- **What was left out of the copy:**
  - the lock files `SingletonLock/Socket/Cookie`, which say "a Chrome is using this
    folder"; stale copies would make Chrome refuse to start;
  - `Login Data`, Chrome's saved-passwords database, because we never copy passwords;
  - the caches. Chrome rebuilds them, and leaving them out cut the copy from 1.7 GB to 40 MB.
- **Almost the same launch as before:** `open_browser()` uses the old
  `BrowserManager.setup()` arguments (`OLD_LAUNCH_ARGS`, viewport 1366×768, 30 s default
  timeout), minus three unsafe flags:
  - `--no-sandbox` turned off Chrome's security sandbox, which stops a malicious page
    from reaching your computer.
  - `--disable-blink-features=AutomationControlled` hid from LinkedIn that a script was
    driving the browser.
  - `--disable-features=IsolateOrigins,site-per-process` turned off site isolation, which
    keeps one website from reading another website's data in memory.
  - The old code actually ran Playwright's **bundled Chromium**. Now it runs your installed
    **Google Chrome** (`channel="chrome"`).
  - The cookies still work because Playwright starts both browsers with
    `--password-store=basic`, so both encrypt cookies with the same built-in key.
- **Checking without scraping:** `python -m app.scraper --check-login` opens
  `linkedin.com/feed/`, prints `Logged in` or `Not logged in` and closes. If LinkedIn
  redirects you to `/login`, `/authwall`, `/checkpoint` or its guest homepage, you are
  logged out.
- **If the cookies expire** (LinkedIn logs everyone out now and then), run
  `python -m app.scraper --login` once. It opens the same Chrome + `chrome_profile`, so you
  log in inside the copy.
- **No Chrome installed?** `open_browser()` raises a clear error that tells you to set
  `BROWSER_MODE=chromium`.

Node comparison: it's like Puppeteer's `puppeteer.launch({ channel: "chrome", userDataDir })`.
`userDataDir` is the profile folder, and it's what keeps the session.

## What a background task is (vs. not awaiting a promise in Node)
```js
// Node: start the work, don't await it, answer right away
app.post("/scrape", (req, res) => { runScrape(); res.json({ started: true }); });
```
```python
@router.post("")
def start_scrape(background: BackgroundTasks):
    background.add_task(scraper.run_scrape, searches)   # runs AFTER the response is sent
    return {"started": True}
```
A scrape takes 15+ minutes. If the route waited, the browser tab would hang and time out.
FastAPI runs the task after it sends the response; a normal `def` task runs in a thread pool.
- **Progress** lives in a module-level `ScrapeStatus` object in memory. That's fine for a
  one-user app with one server process. It resets on restart, which is OK because the
  *results* are already in SQLite. With several servers you'd use Redis or a DB table.
- **One run at a time:** `try_start()` checks and sets `running` inside a `threading.Lock`,
  so two quick clicks can't start two browsers. The second one gets **409 Conflict**.

## The 3 most important pieces of code
1. **`scrape_search`'s loop condition**
   ```python
   while clock() - start < max_seconds and clock() - last_new < idle_seconds:
   ```
   There are two stop rules: the total time per search, and "nothing new for 30 s".
   `clock` and `sleep` are **parameters**, so tests pass a fake clock and finish instantly.
2. **`save_posts` duplicate handling**: `text_hash` is checked against the database (not a
   per-run set, which was the old bug), so a post found by both "react" and "mern" is saved
   once. A post from an email that already has a Job never creates a second Job.
   Exception: a *rejected* job comes back as `new` if the same recruiter posts a role that fits.
3. **Logout detection**: `is_logged_out(page.url)` looks for `/login`, `/checkpoint` and
   `/authwall`, and raises `LoggedOutError`. The run stops with a clear message instead of
   scrolling a login page for 15 minutes.

## Being gentle with LinkedIn
Random 20–60 s between searches, 2–5 s between scrolls, a visible (not headless) window,
and **no** anti-detection flags. Scraping is still against LinkedIn's terms of service, so
run it sparingly (e.g. once a day).

## Interview questions
1. *Why not call `run_scrape` directly in the route?* The request would block for 15+ minutes.
   Background tasks return immediately, and the frontend polls the status.
2. *How do you test a scraper without a browser?* Put browser work behind small functions
   (`_start_playwright`, `open_browser`) and replace them with `MagicMock`. The fake page's
   `evaluate` returns canned posts.
3. *What is a race condition here, and how is it prevented?* Two clicks could both see
   `running == False`. A lock makes "check and set" one atomic step.
4. *Why sync Playwright, not async?* FastAPI runs `def` background tasks in a worker thread
   where no event loop is running, and sync code is easier to read.
5. *Why store RawPost even when it's rejected?* Duplicate detection (we won't re-check it
   tomorrow) and debugging (you can read why it was rejected).

---

# Part C: two LLMs with reflection (`llm.py`, `agent.py`, `routes/drafts.py`)

## New files
- `backend/data/my_profile.json` holds **only** facts from the resume PDF. It's the single
  source of truth for what the AI may say about me. Notice period isn't in the resume, so it's
  `null`. Git ignores this file because it has my phone number.
- `backend/app/llm.py`: one function, `chat(provider, system, user)`, for both models, with
  `<think>` stripping, JSON parsing with fallbacks, retries and clear errors.
- `backend/app/agent.py` has the prompts, Pydantic models for the answers, the junk guard,
  `code_checks`, and `run_pipeline`.
- `backend/app/routes/drafts.py`:
  - `POST /jobs/{id}/draft`
  - `POST /drafts/batch` and `GET /drafts/batch/status`
  - `PUT /drafts/{id}`
  - `POST /jobs/{id}/approve`
- `tests/fakes.py`, `tests/test_llm.py`, `tests/test_agent.py`: both LLMs are always fake.

## Data flow
```
POST /jobs/7/draft
  └► run_pipeline(session, 7)
       load_profile()                         ← fail early if my_profile.json is missing
       classify_post(post)       [writer]     → Classification (Pydantic) → junk guard
          not a job / too many years? → status=rejected, reject_reason="ai: …"  STOP
       write_email(job, profile) [writer]     → Draft V1 {subject, body}
       review_email(V1)          [reviewer]   → Review {score, issues, made_up_claims, V2}
          (reviewer fails → same prompt to the writer, model_used="writer-fallback"; not on a 429)
       code_checks(V2)           [Python]     → ["Numbers not in your profile: 90", …]
          problems? → review_email(V1, problems)  ← reflection round 2, ONE retry
          still problems? → saved anyway, feedback.needs_edit = true
       save EmailDraft v1 + v2, job.status = drafted
  ◄── {job, v1, v2, feedback}
YOU read it in /jobs/7 → edit → POST /jobs/7/approve   ← human in the loop
```

## Reflection: a writer and a reviewer
One model writes, a second model **critiques** and rewrites. The reviewer sees the draft, the
job and the profile, and answers in a fixed JSON shape: a score, a list of issues, any claims
not in the profile, and an improved V2. It's like a code review: the person who wrote the code
is the worst at spotting its mistakes.

## Why two different models?
- **Different blind spots.** A model reviewing its own text tends to approve it. A different
  model family (Qwen writes, GPT-OSS reviews, both on Groq) disagrees more often, which is
  what a reviewer is for.
- **Cost.** Both run on Groq's free tier with one key (see Part I).
- **Resilience.** If the reviewer fails (an outage, bad JSON), the writer takes over the review
  (`writer-fallback`), so the pipeline doesn't stop. Such a draft is never auto-sent.

## Why `code_checks` exist even with AI
LLMs are **probabilistic**: "never invent numbers" in a prompt is a request, not a guarantee.
`code_checks` is deterministic Python that can't be talked out of a rule:
- Every number in the email must appear in `my_profile.json` (or in their post, for "your
  1-3 years role"). A made-up "improved speed by 90%" is caught 100% of the time.
- Word limit, no `[placeholders]`, no spam words (with "feel free" allowed), the GitHub link,
  and "Resume attached".

It's like validating a form on the server even when the frontend already validates it.

## JSON mode + validation
- `response_format={"type": "json_object"}` asks the API for JSON only. If a model doesn't
  support it, `_create` asks again without it.
- `parse_json` still doesn't trust the result. It strips `<think>…</think>`, tries
  `json.loads`, and falls back to the first `{…}` block (which handles "Sure! Here it is:
  {…}"). Otherwise it raises `LLMFormatError`.
- The dict then goes through a **Pydantic model** (`Classification`, `Draft`, `Review`):
  right keys, right types, `score` between 1 and 10. Field validators clean junk: "We Look"
  as a company becomes `None`, and `"3-5"` as `min_years` becomes `None`. It's the zod
  `schema.parse(json)` pattern from JS.

## Retries with backoff
```python
for attempt in range(4):          # 1 try + 3 retries
    try: return call()
    except (RateLimitError, APITimeoutError, APIConnectionError):
        sleep((2, 4, 8)[attempt])  # wait longer each time
```
A 429 means "too many requests right now". Retrying immediately makes it worse, and waiting
gives the limit time to reset. **Only temporary errors are retried.** A wrong API key (401) or
no credits (402) fails at once, because waiting won't fix it. `sleep` is a parameter, so tests
check `waits == [2, 4, 8]` without actually waiting 14 seconds.

## Human in the loop
Nothing the AI writes is ever sent automatically. `POST /jobs/{id}/approve` only works when
a V2 draft exists and the job is `drafted`, and the sender only reads `approved` jobs. You
read every email, can edit it (`PUT /drafts/{id}` re-runs `code_checks` and shows the
problems), and click Approve. The AI saves you typing; you keep control.

## The 3 most important pieces of code
1. **`review_email`'s fallback**
   ```python
   try:
       data = llm.chat_json("reviewer", system, user)
       return _validate(Review, data), "reviewer:…"
   except llm.LLMRateLimitError:             # 429 twice: don't hide it, try next run
       raise
   except llm.LLMError:                      # outage, bad JSON…
       data = llm.chat_json("writer", system, user)
       return _validate(Review, data), "writer-fallback"
   ```
   `model_used` is stored on the draft, so you can always see who reviewed it.
2. **`code_checks`' number rule**
   ```python
   allowed = _numbers(json.dumps(profile)) | _numbers(allowed_text)
   made_up = sorted(_numbers(subject + body) - allowed)   # set difference
   ```
3. **`_apply_classification`**: the AI result can **reject** a job (not a real post, or too
   many years), and otherwise only fills in fields it actually found
   (`job.role = c.role or job.role`).

## Interview questions
1. *How do you stop the LLM from lying about you?* There are three layers: a profile-only
   prompt, a reviewer that lists made-up claims, and deterministic `code_checks` on numbers.
   A human approves at the end.
2. *What happens when the API returns 429?* We retry up to 3 times with exponential backoff
   (2, 4, 8 s). After that, a clear `LLMError` goes to the UI or batch status.
3. *Why does the app start without API keys?* Clients are created lazily in `get_client`. A
   missing key raises `LLMConfigError` only when an AI feature is used, and the route returns
   503 with the key's name.
4. *How do you test LLM code without calling the API?* Replace `llm.chat_json` (or
   `get_client`) with a fake that returns canned JSON or raises errors. The tests cover a 429
   retry, the reviewer falling back to the writer, bad JSON and a made-up "90%".
5. *What is a Pydantic `field_validator`?* A function that runs while data is being validated
   and can clean or reject a value. Here it turns junk roles into `None`.

---

# Part D: safe sending (`mailer.py`, `routes/send.py`, `routes/applications.py`, `routes/stats.py`)

## New files
- `backend/app/mailer.py` contains:
  - `build_message`: plain text plus the PDF attached as `application/pdf`.
  - `Mailer`: one SMTP connection that reconnects once if it drops.
  - The limit checks.
  - `run_queue`: the background sender.
- `backend/app/routes/send.py`: `POST /send/queue`, `GET /send/status`, `POST /send/stop`.
- `backend/app/routes/applications.py`: `GET /applications?due_followup=true` and
  `PATCH /applications/{id}`.
- `backend/app/routes/stats.py`: `GET /stats`, the numbers for the dashboard cards.
- `models.py` gained an `ApplicationStatus` enum (`dry_run, sent, replied, interview,
  rejected, bounced`) and indexes on `Application.email`, `sent_at` and `status`.

## Data flow
```
POST /send/queue ─► check_config() (resume is a PDF? Gmail password when not dry run?) → 400
                ─► try_start() → 409 if already running ─► BackgroundTasks: run_queue()
run_queue:  Mailer(...) once  (DRY_RUN → no Mailer at all)
  for each APPROVED job:
     stop pressed?              → stop
     sent_today ≥ DAILY_LIMIT?  → stop
     skip_reason(): already emailed? per-company limit today?  → skip (stays approved)
     build_message(V2 draft + resume.pdf)
     DRY_RUN → print, Application(status=dry_run)          job stays "approved"
     else mailer.send():
        SMTPAuthenticationError → STOP (wrong password)
        SMTPRecipientsRefused   → Application(bounced), job "bounced", continue
        network error           → count; 3 in a row → STOP
        ok                      → Application(sent, follow_up_on = now + 6 days), job "sent"
     wait random 45–120 s (stop_event.wait, so Stop interrupts the wait)
```

## How SMTP works (compared with nodemailer)
SMTP is a text conversation with the mail server:
`EHLO → STARTTLS (encrypt) → AUTH LOGIN → MAIL FROM → RCPT TO → DATA → QUIT`.
```js
// nodemailer
const t = nodemailer.createTransport({ host: "smtp.gmail.com", port: 587, auth: {...} });
await t.sendMail({ to, subject, text, attachments: [{ path: "cv.pdf" }] });
```
```python
conn = smtplib.SMTP("smtp.gmail.com", 587)    # createTransport
conn.starttls(); conn.login(user, app_password)
conn.send_message(msg)                        # sendMail
```
`EmailMessage` is the message object: `set_content(body)` for the text and
`add_attachment(bytes, maintype="application", subtype="pdf")` for the resume. The old code
used `octet-stream` (unknown file type), so some mail clients showed a generic download.

## Why one connection
Logging in costs a TLS handshake and an AUTH round trip. More importantly, Gmail watches
for **many logins in a short time**: 70 logins in an hour looks like a hacked account. One
connection per run means one login. If Gmail drops an idle connection, `Mailer.send`
reconnects **once**.

## Why limits and random delays
- **DAILY_LIMIT (70):** Gmail caps sending, and new or cold-emailing accounts get flagged much
  sooner. Staying low protects your inbox reputation, so your emails don't land in spam.
- **PER_DOMAIN_LIMIT (2/day):** five emails to five recruiters at one company look like spam
  to that company. Free providers (gmail, yahoo, outlook, hotmail) are excluded because
  thousands of unrelated recruiters use them.
- **Random 45–120 s delay:** a fixed 5 s gap is an obvious bot pattern. A human-like random
  gap is gentler on spam filters.
- **Never twice:** the database (`Application.email`) is checked before *every* send, not a
  case-sensitive JSON list.

## What DRY_RUN protects you from
With `DRY_RUN=true` (the default everywhere) the code **never even creates** an SMTP
connection. It logs who would get which subject (never the body) and saves an `Application` with status `dry_run`. You can
test the whole flow (approve, queue, tracker, follow-ups) without a single real email. Dry-run
rows only count toward limits *while* DRY_RUN is on, and the job stays `approved`, so after
you set `DRY_RUN=false` the same jobs are really sent once.

## Addresses the old scripts already emailed
The old scripts kept a list of every address they emailed (`sent_emails_tech.json` and
`sent_emails.json`). `scripts/import_old_sent.py` reads both files once. It lowercases and
trims each address, removes duplicates, and saves them in the `PreviouslyEmailed` table.
In the first import, 12,384 entries became 12,193 unique addresses.
- **Why a separate table** instead of fake `Application` rows: an `Application` must point to a
  real `Job`, and fake rows would show up in the Tracker, stats and daily-limit counts.
  One column, `email`, as the **primary key** is all we need.
- **Safe to run twice:** the script first asks the database which addresses already exist and
  only inserts the rest. The primary key would block duplicates anyway.
- **Where it's checked:** `skip_reason()` calls `emailed_by_old_script()` for every job right
  before it is sent, in dry runs as well as real sends. The skip reason is "already emailed
  by the old script".

Node comparison: it's like a Mongo collection with `_id: email`. Inserting the same `_id`
twice is impossible.

**Rejected up front, too** (`app/old_sent.py`, one shared helper used in 4 places):
1. **Scraper:** `save_posts()` checks every email right after `evaluate_post()`, in one query
   per batch. A match becomes `rejected` with the reason "emailed by old script", and such a
   job is never reopened. `evaluate_post()` stays a pure function without a database, which
   is why the check sits right after it and not inside it.
2. **`POST /jobs`** (manual add): the same rule applies.
3. **Draft route / batch:** `_run_pipeline()` refuses with a 409 **before** any AI call, so
   no AI tokens are spent. The "Re-run AI" button is disabled for these jobs.
4. **Mailer:** the last safety net (see above).

`scripts/reject_old_script_jobs.py` was a one-time fix for jobs scraped before the import. It
changed 19 `new` jobs to `rejected`. It never touches jobs that were already sent, and it keeps
the original reason on jobs that were already rejected.

## The 3 most important pieces of code
1. **The order of the `except` blocks in `_send_one`**
   ```python
   except smtplib.SMTPAuthenticationError: ... return "stop"     # wrong password
   except smtplib.SMTPRecipientsRefused:   ... return "bounced"  # bad address only
   except smtplib.SMTPResponseException:   ... return "stop"     # e.g. Gmail's own limit
   except (smtplib.SMTPException, OSError): ... return "network"
   ```
   Python checks `except` blocks top to bottom, and `SMTPAuthenticationError` is *also* an
   `SMTPResponseException` and an `OSError`. Specific errors must come first, like the
   ordering of `catch` branches based on `instanceof` in JS.
2. **`stop_event.wait(delay)`** sleeps for the delay, but returns **immediately** when
   `POST /send/stop` calls `stop_event.set()`. A plain `time.sleep(120)` couldn't be
   interrupted.
3. **`counted_statuses()`**: one small function decides which Application rows count
   toward the limits. That keeps the daily limit, per-domain limit and "never twice" rules
   consistent.

## Interview questions
1. *How do you test email code without sending email?* Pass an `smtp_factory` into
   `Mailer`. Tests pass a `FakeSMTP` class that records messages or raises chosen errors (a
   wrong password, a refused recipient, a network error).
2. *What is an app password?* A 16-character password Google generates for one app. It
   works with 2FA and can be revoked without changing your real password.
3. *What happens if the password is wrong?* The first `login()` raises
   `SMTPAuthenticationError`, the queue stops, and the status says to check
   `GMAIL_APP_PASSWORD`. The old code tried once per recipient.
4. *Why is the daily limit counted from the database and not a counter in memory?* It
   survives restarts and also counts emails sent in earlier runs the same day.
5. *Why a JOIN in `/applications`?* It gets role and company for every row in **one** query,
   instead of one query per application (the N+1 problem, see Part F).

---

# Part E: the Next.js dashboard (`frontend/`)

## New files
- `lib/api.js` has one `api(path, {method, body})` wrapper (base URL, JSON, readable errors)
  and a one-line helper per endpoint.
- `app/layout.js` is the shell around every page (nav bar). `app/page.js` is the dashboard.
- `app/jobs/page.js` is the table with tabs. `app/jobs/[id]/page.js` is the detail page,
  and `app/tracker/page.js` is the applications page.
- `components/` holds small pieces:
  - `StatusBadge`, `StatCard`, `JobTable`, `DraftPanel` (V1 view + review + editable V2)
  - `Button` (disabled while busy), `Pagination`
  - `Feedback` (`Loading`, `ErrorBox`, `DryRunBadge`)
  - `JobDetail` and `JobDetailRoute`

## Data flow
```
Browser (localhost:3000)                      FastAPI (localhost:8000)
  Dashboard ── every 3 s while running ──►  GET /stats, /scrape/status, /drafts/batch/status, /send/status
  "Start scraping"  ───────────────────────►  POST /scrape            (background task)
  "Draft 10"        ───────────────────────►  POST /drafts/batch      (background task)
  /jobs/42  "Save & Approve"  ─────────────►  PUT /drafts/7  then  POST /jobs/42/approve
  "Send approved"   ───────────────────────►  POST /send/queue        (background task)
  /tracker  status dropdown ───────────────►  PATCH /applications/5
```

## App Router: folders are routes
| File | URL |
|---|---|
| `app/page.js` | `/` |
| `app/jobs/page.js` | `/jobs` |
| `app/jobs/[id]/page.js` | `/jobs/42`, `/jobs/7`, … |
| `app/tracker/page.js` | `/tracker` |

There is no router config file like React Router's `<Route path=…>`: the folder structure
*is* the config. `layout.js` wraps all pages, like a parent `<Outlet/>` layout.

## `[id]` dynamic routes
`[id]` in square brackets means "any value here". The client component reads it with
`useParams()` → `{ id: "42" }`, the same idea as `useParams()` in React Router.
**Next.js 16 note:** the build pre-renders a static "shell" of every page. The id is only
known in the browser, so the part that reads it must be inside `<Suspense fallback=…>`
(see `app/jobs/[id]/page.js`). Without it, `npm run build` fails with "uncached data
accessed outside of <Suspense>".

## Server vs client components
- **Server components** (the default) run on the server and send HTML. They can't use
  `useState`, `useEffect` or `onClick`. `layout.js` and `app/jobs/[id]/page.js` are server
  components.
- **Client components** start with `"use client"` and work like normal React in the browser.
  Every page here that has buttons, state or polling is a client component.

Rule of thumb: start as a server component, and add `"use client"` when you need
interactivity.

## Why polling for scrape status
A scrape runs for 15+ minutes on the server, so the dashboard asks `GET /scrape/status`
every 3 seconds, but **only while something is running**:
```js
useEffect(() => {
  if (!anythingRunning) return;
  const timer = setInterval(refresh, 3000);
  return () => clearInterval(timer);     // cleanup when the run ends or the page closes
}, [anythingRunning, refresh]);
```
WebSockets or Server-Sent Events would push updates instead, but they mean more code on both
sides. For one user and a 3-second refresh, polling is simple and good enough.

## How the frontend talks to FastAPI (CORS)
The page is served from `localhost:3000` but calls `localhost:8000`, a different
**origin** (the port counts). Browsers block such requests unless the server says they're
allowed. `main.py` adds `CORSMiddleware(allow_origins=["http://localhost:3000"])`, so
FastAPI answers the browser's `OPTIONS` "preflight" with
`Access-Control-Allow-Origin: http://localhost:3000`. It's the same as `app.use(cors({ origin }))`
in Express. Only that one origin is allowed, not `*`.

## React 19 lint rule: no setState directly in an effect
The new `react-hooks/set-state-in-effect` rule rejects `useEffect(() => { setLoading(true); … })`.
State is only set inside the promise callbacks (`.then(d => setData(d))`). The "loading"
flag is **derived**: each response is stored with the `key` (tab, page) it was fetched for,
and `loading = result?.key !== key`. One less piece of state to keep in sync.

## The 3 most important pieces of code
1. **`lib/api.js` error handling** turns FastAPI's `{"detail": "..."}` (or a list of
   validation errors) into `throw new Error(message)`. Every page shows that message in an
   `ErrorBox`, so a missing API key shows "GROQ_API_KEY is empty…", not "500".
2. **The `cancelled` flag in `jobs/page.js`**: if you click tabs quickly, an older, slower
   response could overwrite a newer one. The cleanup function sets `cancelled = true` so stale
   responses are ignored.
3. **"Save & Approve"** in `JobDetail.js`: if you edited V2, it saves first and then approves,
   so you can't approve an older version of the text by accident.

## Interview questions
1. *Why disable buttons while a request runs?* It prevents double-clicks from sending two
   requests. The backend also returns 409 for a second scrape or send run.
2. *What does `NEXT_PUBLIC_` mean?* Only env vars with that prefix are put into the
   browser bundle. Secrets must never use it; all secrets stay in the backend.
3. *Why not fetch in a server component?* The data changes every few seconds and depends on
   button clicks. Client fetching with polling fits better, and it keeps the backend URL in
   one place.
4. *What is a preflight request?* An automatic `OPTIONS` request the browser sends before a
   cross-origin `POST`/`PUT`/`PATCH` with JSON, to ask whether it's allowed.
5. *How do you show loading and error states consistently?* With shared `Loading` and
   `ErrorBox` components, one `busy` flag per page, and a Retry button that re-runs the
   fetch.

---

# Part F: performance, measured for real

## Tools (all in the repo, so you can repeat everything)
- `app/timing.py`: middleware that adds `X-Process-Time-ms` and `X-DB-Queries` to **every**
  response. Queries are counted with an SQLAlchemy event (`before_cursor_execute`). A
  request with many queries is an N+1 problem you can see in DevTools → Network.
- `scripts/seed_perf.py` writes 50,000 fake jobs (and 50,000 posts, ~30,000 drafts and
  ~7,500 applications) into a **separate** `data/perf.db`. It never touches your real database.
- `scripts/benchmark.py` makes 2 warm-up calls and then **20 measured calls** per endpoint,
  using the server time from the header. Results go to `scripts/benchmark_results.json`.
- `scripts/benchmark_save.py` times `save_posts()` with 200 posts on a fresh copy of perf.db
  (5 runs).
- `scripts/explain.py` runs SQLite's `EXPLAIN QUERY PLAN` for the main queries.

```bash
cd backend
.venv/bin/python -m scripts.seed_perf        # ~8 s
.venv/bin/python -m scripts.benchmark mylabel
.venv/bin/python -m scripts.explain
```

## How to read a query plan
| Plan text | Meaning |
|---|---|
| `SEARCH t USING INDEX ix (col=?)` | Jumps straight to the matching rows. Good. |
| `SCAN t` | Reads every row. Fine for small tables, bad for big ones. |
| `USE TEMP B-TREE FOR ORDER BY` | Collects **all** matching rows, then sorts them, just to return 20. |
| `COVERING INDEX` | The index alone has every needed column, so the table isn't read. |

## What I found and fixed, one change at a time
Machine: this laptop, SQLite 3.45, 50,000 jobs. Times are server-side averages of 20 runs.
**Runs vary by about ±2 ms**, so only big, repeatable differences count.

| # | Change | Why | Result |
|---|---|---|---|
| 0 | **Baseline** | | see table below |
| 1 | Composite index `(status, created_at)` on `job` | Plan showed `SEARCH ix_job_status` + `USE TEMP B-TREE`: every drafted job was sorted to return 20 | `GET /jobs?status=drafted` **7.84 → 3.53 ms**. Plan: index only, no sort. |
| 2 | `ANALYZE` (planner statistics) at startup | Hoped the planner would pick better indexes | **No plan changed**, +150 ms startup → **reverted** |
| 3 | Index `(status, follow_up_on)` on `application` | For the follow-ups filter | **Slower**: `/applications` median ~12 → 18 ms (it still sorted every match) → **reverted** |
| 4 | **Removed** the index on `application.status` | Only ~6 distinct values, and it made SQLite skip the `sent_at` index. Without it, SQLite walks `sent_at` newest-first and stops after 20 matches. | follow-ups list SQL **6.2 → 0.37 ms**, "sent today" **2.07 → 0.06 ms**; `/applications` **12.41 → ~8 avg / 5.4 median** |
| 5 | `save_posts`: **one commit per batch** instead of per post | cProfile: 99.5% of the time was `sqlite3.commit` (~330 ms each, waiting for the disk) | 200 posts **41,004 → 1,003 ms** |
| 6 | SQLite **WAL** + `synchronous=NORMAL` on every connection | Every write request paid the same disk wait | `PATCH /jobs/{id}` **126.9 → 3.5 ms**; 200 posts **1,003 → 493 ms** |
| 7 | `save_posts`: **N+1 removed**. All hashes in one query, all emails in one query. | 2 SELECTs **per post** (400 for 200 posts) | **800 → 402 statements** (2 SELECTs + 1 INSERT per new row); 200 posts **493 → 184 ms** |

### Before → after (same 50,000-job database)
| Endpoint | Before (avg ms) | After (avg ms) | Queries | Note |
|---|---|---|---|---|
| `GET /jobs` (page 1) | 3.64 | 4.21 | 2 | already used `ix_job_created_at`; difference is noise |
| `GET /jobs?status=drafted` | **7.84** | **3.53** | 2 | fix 1 |
| `GET /jobs?page=2500` (deep page) | 5.43 | 6.41 | 2 | noise; OFFSET has to skip 50,000 index entries (see "next") |
| `GET /jobs/{id}` | 2.75 | 3.36 | 3 | already 3 indexed lookups; noise |
| `GET /stats` | 9.79 | 10.73 | 3 | noise; `GROUP BY status` must read every job once |
| `GET /applications?due_followup=true` | **12.41** | **8.38** (median 5.44) | 2 | fix 4 |
| `PATCH /jobs/{id}` (a write) | **126.94** | **3.50** | 3 | fix 6 |
| `save_posts` (200 posts) | **41,004** | **184** | 800 → 402 | fixes 5, 6, 7 |
| `GET /health` (floor: no DB work) | | 0.94 | 0 | framework + middleware overhead |

### What I deliberately did NOT change
- **One INSERT per new row in `save_posts`.** SQLAlchemy needs each new id back, and SQLite
  doesn't guarantee the order of `RETURNING` rows, so the ORM inserts rows one by one. Bulk
  Core inserts would be faster, but they make the code much harder to read. 184 ms per batch
  is nothing next to the 20–60 s pause between searches.
- **Per-job queries in the send queue** (about 5 per email). That loop waits 45–120 s
  between emails, so query time doesn't matter there.
- **OFFSET pagination.** At 50,000 rows the deepest page costs ~6 ms. "Keyset" pagination
  (`WHERE created_at < :last_seen`) would make every page equally fast, but it changes the API.

## Lessons
1. **Measure first.** Two of my "obvious" fixes (#2, #3) did nothing or made things slower.
   Without numbers I would have kept them.
2. **An index can hurt.** An index on a column with few distinct values (status) made SQLite
   pick a worse plan.
3. **For SQLite writes, commits cost far more than queries.** 160 queries took 0.06 s, while
   40 commits took 13 s. Group writes into one transaction.
4. **N+1** = one query to get N things, then one more query *per thing*. The fix is to load
   everything you need with `WHERE x IN (...)` up front. The test
   `test_save_posts_lookups_do_not_grow_with_batch_size` makes sure it stays fixed.
5. **Copying a WAL database:** use SQLite's backup API, not a file copy. Recent changes live
   in the `-wal` file. (My first benchmark copy crashed with "database disk image is
   malformed" because a stale `-wal` file sat next to the copy.)

## Interview questions
1. *How did you find the slow query?* Timing middleware for "which endpoint", then
   `EXPLAIN QUERY PLAN` for "why" (`TEMP B-TREE` = sorting everything). For the write path,
   cProfile showed 99.5% of the time in `commit`.
2. *What is a composite index and when does column order matter?* An index on several
   columns, sorted by the first, then the second. `(status, created_at)` serves
   `WHERE status=? ORDER BY created_at` perfectly. `(created_at, status)` wouldn't.
3. *What does WAL mode do?* New writes are appended to a separate log file and merged into
   the database later. Readers don't block the writer, and commits don't have to rewrite pages
   in place.
4. *What did `synchronous=NORMAL` trade away?* After a power cut, the last few committed
   transactions might be lost. The database can't be corrupted. That's fine for this app.
5. *How do you prevent an N+1 regression?* With a test that counts SELECTs for 5 and 50 items
   and asserts they're equal.

---

# Part G: strict review of the whole codebase

## What the review found and fixed
| # | Problem | Kind | Fix |
|---|---|---|---|
| 1 | Any website you visit could make your browser send a "simple" POST to `localhost:8000/send/queue`, `/scrape` or `/jobs/{id}/draft`. CORS only hides the *response*; the action still runs (CSRF). | Security | `app/security.py`: every POST/PUT/PATCH needs the header `X-Job-Agent: 1`. Another site can't add a custom header without a CORS preflight, and only `localhost:3000` passes it. Foreign `Origin` → 403. |
| 2 | DNS rebinding: a hostile domain resolving to 127.0.0.1 could reach the API | Security | `TrustedHostMiddleware(allowed_hosts=["localhost", "127.0.0.1"])`. `run.sh` binds to 127.0.0.1 only. |
| 3 | `PATCH /jobs/{id}` could set `approved` with no reviewed draft, skipping the human gate | Logic / safety | Manual statuses are limited to `new, rejected, replied, interview, bounced`. Only the approve route and the sender set the others. |
| 4 | Race: the send queue loads job ids once. "Re-run AI" during the 45–120 s wait reset a job to `drafted`, but it would still be sent. | Race condition | `session.refresh(job)` + "still approved?" right before each send. |
| 5 | A newline in a subject (from the LLM or a manual edit) raised `ValueError` and crashed the whole queue. It's also an email header-injection risk. | Bug / security | Subjects are flattened to one line in the Pydantic models, in `PUT /drafts` and in `build_message`. A bad message now skips only that job. |
| 6 | The batch and a manual "Re-run AI" on the same job could run at once, leaving 4 drafts | Race condition | Per-job "being drafted" set with a lock → second call gets 409 |
| 7 | Prompt injection: LinkedIn post text went straight into the prompts | AI security | The post is wrapped in `<post>…</post>`, and the prompts say it's untrusted and to ignore instructions inside it. code_checks and human approval are the final guard. |
| 8 | Provider error messages can echo part of an API key, shown in logs and the UI | Secrets | Key-like strings (`sk-…`, `gsk_…`, `xai-…`) are replaced with `[hidden key]`. |
| 9 | No delay after a bounced email, so the next SMTP conversation followed immediately | Safety | Delay after every SMTP attempt (sent or bounced) |
| 10 | Settings weren't validated: `MIN_DELAY > MAX_DELAY` crashed `random.uniform` later, and negative limits were allowed | Error handling | `Field(ge=…)` + a `model_validator`. A bad `.env` fails at startup with a clear message. |
| 11 | Unbounded inputs (`notes`, `post_text`, `role`, search list) | Robustness | `max_length` on every text field. `PATCH /applications` can't set `dry_run`. |
| 12 | Our own log lines (LLM calls, sends) were invisible under uvicorn | Operability | `logging.basicConfig(level=INFO)` in `main.py` |
| 13 | The SQLite folder wasn't created if missing (fresh clone) | Error handling | `create_db_and_tables` creates it |
| 14 | A locked browser profile (when `--login` is still open) gave a cryptic Playwright error | Error handling | Friendly message: "close the other browser window" |
| 15 | The job page rendered `post_url` as a link without checking it | Security (defence in depth) | The link is only shown if it starts with `https://www.linkedin.com/` |
| 16 | `qwen/qwen3-32b` in `.env.example` is deprecated on Groq | Config | `qwen/qwen3.8-27b` and `grok-4.3`, plus how to list live models |

I also checked: secrets are never logged or committed, and `.env`, `my_profile.json`,
the resume and the browser profile are all git-ignored. Background tasks don't block HTTP
responses (tested on a real uvicorn server: 13 ms response while a 3 s task ran). SQL is
always parameterized; the only f-string SQL is a fixed list of index names in `db.py`.

## New tests
- `tests/test_security.py`: no header, foreign origin, preflight and wrong host.
- `tests/test_end_to_end.py`: one post goes through filters, job, mocked LLMs, approve,
  DRY_RUN send, and ends as an application with `follow_up_on` = +6 days.
- Plus tests for every fix above (status gate, header injection, unapproved mid-queue,
  delay after bounce, key redaction, wrapped post, double-draft guard, settings validation).

## What I would improve next
1. **Reply detection:** read the inbox (IMAP) to mark `replied` and catch bounces that arrive
   later as emails (`SMTPRecipientsRefused` only catches immediate refusals).
2. **Follow-up drafts:** one click on a due follow-up drafts a short, polite reminder through
   the same writer → reviewer → code_checks pipeline.
3. **Scheduling:** run "scrape → draft" every morning automatically, leaving only the approve
   step for you.
4. **Database migrations with Alembic** instead of `create_all` + `create_missing_indexes`,
   so column changes don't need a fresh database.
5. **A stop button for scraping, and keyset pagination**, so long scrapes can be cancelled and
   every jobs page loads equally fast at any size.

---

# The full journey of ONE job

A recruiter posts: *"We are hiring a React Developer at Acme (1-3 years, Remote). Send your CV
to Careers@Acme.com"*.

1. **Dashboard → "Start scraping".** `frontend/app/page.js` calls `startScrape()` in
   `lib/api.js`, which sends `POST /scrape` with the `X-Job-Agent` header.
2. **Security.** `app/security.py` `LocalOnlyMiddleware` checks the header and Origin, then
   `TimingMiddleware` starts the clock.
3. **`routes/scrape.py` `start_scrape`** calls `scraper.try_start()` (lock: one run at a time),
   then `BackgroundTasks.add_task(scraper.run_scrape)`, and returns `{"started": true}` at once.
4. **`scraper.run_scrape`** calls `_start_playwright()` and `open_browser()` (the persistent
   profile: `data/chrome_profile` or `data/browser_profile`, depending on `BROWSER_MODE`), then `_check_login()`.
5. **`scraper._run_one_search` → `scrape_search(page, "react hiring")`**: opens
   `build_search_url()` (past 24 h, newest first), then loops `EXPAND_JS` → `EXTRACT_JS` →
   `SCROLL_JS` with 2–5 s waits. It returns `{author, headline, text, post_url}`.
6. **`scraper.save_posts(session, posts)`**: `_new_posts()` runs one query for all known
   `text_hash`es. Then `RawPost` rows are inserted, and one query loads existing jobs for all
   emails.
7. **`filters.evaluate_post(text, settings)`**:
   - `extract_emails` finds `careers@acme.com` (lowercased by `normalize_email`).
   - `is_job_seeker_post` → no. `is_ten_post` → no. `find_reject_word` → none.
   - `min_years_required` → 1 (≤ 3). `has_hiring_signal` → "hiring".
   - `detect_technologies` → `["React"]`. `location_problem` → no list, so None (OK).
   - Result: `FilterResult(passed=True, …)`.
8. **`scraper._save_job` → `_fill_job`** creates `Job(email="careers@acme.com",
   status="new", technology="React", min_years=1)`. One `session.commit()` for the batch,
   then a 20–60 s wait and the next search.
9. **Dashboard → "Draft 10 new jobs"** sends `POST /drafts/batch`. `routes/drafts.py`
   `draft_batch` selects the newest `new` job ids, and `run_batch` runs in the background.
10. **`agent.run_pipeline(session, job_id)`** (guarded against running twice):
    - `load_profile()` reads `data/my_profile.json`.
    - **`classify_post`**: `llm.chat_json("writer", CLASSIFY_PROMPT, wrap_post(text))` →
      `llm.chat` (retries 429 with 2/4/8 s) → `strip_think` → `parse_json`. The result goes
      into the `Classification` model, where `clean_field` removes junk.
    - `_apply_classification` sets `role="React Developer"`, `company="Acme"`,
      `location="Remote"`.
    - **`write_email`** (writer) → `Draft` V1.
    - **`review_email`** (reviewer; on an `LLMError` except 429 → writer, `"writer-fallback"`) → `Review` with
      a score, issues, made-up claims and V2.
    - **`code_checks`** on V2: word count, placeholders, every number in the profile or the
      post, spam words, GitHub link, "Resume attached". If there are problems, `review_email`
      runs once more with the problem list.
    - **`_save_drafts`** writes `EmailDraft` v1 + v2 and sets `job.status = "drafted"`.
11. **You open `/jobs/42`.** `app/jobs/[id]/page.js` → `<Suspense>` → `JobDetailRoute`
    (`useParams`) → `JobDetail` → `getJob(42)` → `GET /jobs/42` (`routes/jobs.py`
    `get_job`: job + raw post + drafts). You see the post | V1 | score, issues, V2.
12. **You fix a word and click "Save & Approve".** `PUT /drafts/7` (`edit_draft` saves and
    returns `code_checks` problems), then `POST /jobs/42/approve` (`approve_job`: must be
    drafted and have a V2), which sets status `approved`.
13. **Dashboard → "Send approved"** → `POST /send/queue`. `routes/send.py` calls
    `mailer.check_config()` (resume is a PDF? Gmail password when live?) and `try_start()`,
    then `run_queue` runs in the background.
14. **`mailer.run_queue` → `_send_all`** checks the daily limit, then **`_send_one`**:
    - `session.refresh(job)`: still approved?
    - `skip_reason`: already emailed? per-company limit?
    - `latest_v2` → `build_message` (one-line subject + resume as `application/pdf`).
    - **DRY_RUN:** print. **Live:** `Mailer.send` (one SMTP login for the whole run).
15. **`mailer.record`** saves `Application(status="sent", sent_at=now,
    follow_up_on=now+6 days)` and sets `job.status = "sent"`. Then
    `stop_event.wait(random 45–120 s)` before the next email.
16. **Six days later, `/tracker`** (`app/tracker/page.js`) calls
    `GET /applications?due_followup=true` (`routes/applications.py`: one JOIN query, uses the
    `sent_at` index). The row is highlighted "due".
17. **They reply. You pick "interview"** → `PATCH /applications/5` → `update_application`
    sets the application to `interview` and the job to `interview`. The dashboard counts
    (`GET /stats`, one GROUP BY) update.

---

# 60-second interview pitch

"I rebuilt my own job-search automation, a set of scripts I'd written before, as a real
full-stack app, and the rebuild was driven by a code review of my old version. The old
scripts emailed job seekers as if they were recruiters, emailed the same person twice because
of uppercase emails, sent the same template to everyone, and had a password hardcoded in the
code.

The new version is FastAPI with SQLite on the backend and Next.js on the frontend. Playwright
collects LinkedIn posts, and pure, tested rule-based filters drop the wrong ones before any AI
is involved. Then a reflection pipeline runs on Groq's free tier: one model (Qwen) writes a
personal draft, a different one (GPT-OSS) reviews it against my resume-only profile, and deterministic code checks reject any number
that isn't in my resume. I approve every email by hand. The sender is DRY-RUN by default, uses
one SMTP connection, and enforces daily and per-company limits with random delays.

I measured performance on 50,000 seeded jobs. A composite index halved a filtered query, and
removing an index that misled SQLite's planner sped up the tracker. Batching commits and
enabling WAL took saving 200 posts from 41 seconds to 0.2. There are 364 tests, with every
external service mocked, plus an end-to-end test."

---

# 20 interview questions (whole project)

1. **Why FastAPI?** Type hints become request validation, response shapes and free `/docs`.
   It's like Express plus a schema validator, built in.
2. **What does `Depends(get_session)` do?** FastAPI calls `get_session` for each request,
   injects the session, and closes it after the response (the code after `yield`).
3. **SQLModel vs Pydantic?** A Pydantic model validates data. SQLModel with `table=True` is
   also a SQLAlchemy table, so one class is both the schema and the table.
4. **Why rules before AI?** They're free, instant, deterministic and testable, and they cut
   LLM calls to posts that are plausibly right.
5. **How did you fix "react" matching "reaction"?** Whole-word regexes with lookarounds
   `(?<![\w])react(?![\w])`, after removing emails and URLs from the text.
6. **Why is the TEN check case-sensitive?** "TEN" (the network) vs "ten openings". The old
   case-insensitive check blocked real jobs.
7. **What is reflection in your agent?** A writer model drafts, a different reviewer model
   critiques and rewrites, and failed code checks are sent back once more.
8. **How do you stop hallucinated claims?** A profile-only prompt, the reviewer's
   `made_up_claims`, a `code_checks` rule that every number must be in the profile, and human
   approval.
9. **How do you handle rate limits?** On a 429, wait for `Retry-After` and retry once; a
   second 429 leaves the job for the next run. Timeouts get 2, 4, 8 s backoff. Auth errors
   fail at once.
10. **What happens if the reviewer model is down?** `review_email` asks the writer model and
    stores `model_used = "writer-fallback"`, and such a draft is never auto-sent.
11. **Why must the app start without API keys?** Clients are created lazily. A missing key
    raises `LLMConfigError`, and the route returns 503 with the key's name.
12. **How do you test without real services?** Fake OpenAI client, fake `smtplib.SMTP`, fake
    Playwright page, injected `sleep` and `clock`, and an in-memory SQLite swapped into
    `db.engine`.
13. **What makes the sender safe?** DRY_RUN default, human approval, daily and per-domain
    limits, random delays, never twice, stopping on auth errors or 3 network errors, and a
    status re-check before every send.
14. **Why one SMTP connection?** One login instead of 70 (faster, and it doesn't look like an
    attack); it reconnects once on disconnect.
15. **How do background tasks work here?** `BackgroundTasks` runs after the response is sent,
    in a thread. Progress lives in an in-memory status object behind a lock, and the frontend
    polls it every 3 s.
16. **Which race conditions did you fix?** Double start (lock + 409), the same job drafted
    twice (per-job guard), and a job unapproved while queued (refresh before send).
17. **Why isn't CORS enough for security?** CORS blocks reading responses, not sending simple
    requests. A required custom header forces a preflight, which only localhost:3000 passes.
18. **Your biggest performance win?** Writes: one commit per batch and WAL mode
    (41 s → 0.18 s for 200 posts; PATCH 127 ms → 3.5 ms). I found it with cProfile.
19. **What is an N+1 query and where did you have one?** One query per item in a loop. In
    `save_posts` there were 2 lookups per post; now one `IN (...)` query each, and a test
    asserts the SELECT count doesn't grow.
20. **Why are there server and client components in Next.js?** Server components render on
    the server with no state. Pages with buttons, polling and forms use `"use client"`. The
    `[id]` page wraps `useParams` in `<Suspense>` because Next 16 pre-renders a static shell.

---

# Part H: automatic mode (`automation.py`, `followup.py`, `inbox.py`, `notify.py`)

## New files
- `backend/app/automation.py`: the cycle, the auto-send quality gate, the safety pauses, the
  daily summary and the scheduler. `python -m app.automation --run-once` runs one cycle.
- `backend/app/followup.py`: one follow-up per recruiter, in the same email thread.
- `backend/app/inbox.py`: reads Gmail over IMAP, matches replies, labels them, writes answer drafts.
- `backend/app/notify.py`: Telegram, or a desktop notification.
- `backend/app/routes/automation.py`, `backend/app/routes/replies.py`, `frontend/components/AutomationPanel.js`,
  `frontend/app/replies/page.js`.
- Tests: `test_automation.py`, `test_followup.py`, `test_inbox.py` (52 tests, all with fakes).

## One cycle
```
scrape → filters → draft (writer) + review (reviewer) → quality gate → check replies → send + follow-ups
```
Replies are checked **before** sending. If a recruiter answered an hour ago, their follow-up
must not go out in this run.

## Why APScheduler and not a systemd timer
The Dashboard needs an on/off switch, a "Run now" button and the next run time. APScheduler
lives inside the FastAPI process, so each of those is a function call (`pause_job`,
`resume_job`, `job.next_run_time`). With systemd, the web app would need permission to control
a system service. The trade-off: runs only happen while the backend is running.
Node comparison: like `node-cron` running inside your Express server.

## The lock: only one cycle at a time
`_cycle_lock = threading.Lock()` and `acquire(blocking=False)`: if a cycle is still running
(100 emails with 45–120 s gaps can take longer than 2 hours!), the next one is **skipped**,
not queued. Each step runs inside its own `try/except`, so a crash in scraping still lets
replies be checked. The error is saved on the `AutomationRun` row, and the next scheduled run
simply tries again.

## The auto-send quality gate (`auto_send_decision`)
A job is auto-approved only if **all** of these are true. Otherwise it becomes `needs_review`
with the reasons, and you decide.
1. `code_checks()` found no problems (numbers, placeholders, spam words, GitHub link, length).
2. The reviewer model did the review (not the writer fallback).
3. The reviewer's score ≥ `MIN_REVIEW_SCORE` (8). This is its score for the **first** draft, so a
   weak first draft is never sent, even after the rewrite.
4. The reviewer listed no made-up claims.

## Follow-ups and email threads
Every email has a unique `Message-ID` header. We now store it on the `Application`. A
follow-up sets `In-Reply-To: <that id>` and `References: <that id>`, and that's what makes
Gmail (and the recruiter's mail app) show it **in the same thread**. A fixed template is
used (no AI, so nothing can be made up), with no attachment. It's counted in `sent_today()`,
so new emails + follow-ups ≤ 100 a day. "Maximum 1": `follow_up_sent_at` must be empty.
Node comparison: nodemailer's `inReplyTo` and `references` options.

## Reply tracking (IMAP)
SMTP sends mail; **IMAP reads** a mailbox. `select("INBOX", readonly=True)` means nothing is
marked as read. Matching, from most to least certain:
1. The reply's `In-Reply-To` / `References` contain one of our Message-IDs.
2. A bounce (from `mailer-daemon`) quotes our Message-ID in its body.
3. The sender is a recruiter we emailed (some mail apps drop the headers).

Labels: plain rules for the sure cases (bounce sender, `Auto-Submitted` header, "out of
office" subject), the AI for the rest. If the AI fails, the label is `unknown`, but the reply
still stops the follow-up and you're notified. `Reply.message_id` is unique, so the same email
is never processed twice. Answer drafts use only `my_profile.json`, and the same honesty
check (numbers) runs on them. Node comparison: the `imapflow` package.

## Safety stops
Stored in the `AppState` table, so they survive a restart, and only **you** clear them with
Resume:
- LinkedIn shows `/login`, `/checkpoint` (its captcha/verify page) or `/authwall` → scraping paused.
- Gmail refuses the login (SMTP or IMAP) → sending paused.
- More than 5 % of the last 24 h of emails bounced → sending paused. Many bad addresses make
  Gmail treat you as a spammer.
You're notified once (not every 2 hours). The Telegram token is never written to the log,
because the request URL contains it.

## Adding columns to an existing database
`create_all()` creates missing tables but never changes existing ones. `db.add_missing_columns()`
compares each model with `PRAGMA table_info` and runs `ALTER TABLE ... ADD COLUMN` for new
optional fields. It's a tiny version of what Alembic (or Prisma/Knex migrations in Node) does.

## Interview questions
- **How do you stop two runs overlapping?** A non-blocking lock. The second run is skipped and
  logged; APScheduler also has `max_instances=1` and `coalesce=True`.
- **How do you decide what's safe to send without a human?** Three independent signals must
  agree: deterministic code checks, an AI reviewer's score, and the reviewer's made-up-claims
  list. Anything else goes to a human queue.
- **How do you match a reply to the email you sent?** The `Message-ID` / `In-Reply-To` /
  `References` headers, with a fallback for bounces and missing headers.
- **What protects your Gmail account?** Daily and per-company limits, random gaps, auto-pause on
  auth errors and a bounce rate over 5 %, and DRY_RUN for testing.


---

# Part I: everything on Groq (free), with one key

Earlier, drafts were reviewed by Grok on xAI, which needed a second, paid account. Now both
roles run on **Groq's free tier** with one `GROQ_API_KEY`:

| Role | Setting | Default | Does |
|---|---|---|---|
| writer | `WRITER_MODEL` | `qwen/qwen3.8-27b` | classifies posts, writes drafts, labels replies, drafts answers |
| reviewer | `REVIEWER_MODEL` | `openai/gpt-oss-120b` | reviews drafts and rewrites them (V2) |

- **Why still two different models?** A model reviewing its own text tends to agree with
  itself. A different model family catches different mistakes.
- **Why not `llama-3.3-70b-versatile`?** Groq shut it down for free and developer accounts on
  16 Aug 2026, and recommends `openai/gpt-oss-120b` instead. If your account still has it, set
  `REVIEWER_MODEL=llama-3.3-70b-versatile`.
- The code now says `"writer"` and `"reviewer"` instead of `"qwen"` and `"grok"`, so the names
  describe the job and not the vendor. A draft reviewed by the fallback is labelled
  `writer-fallback` and is never auto-sent.

## Rate limits (HTTP 429)
The free tier limits requests and tokens per minute and per day. In `llm.chat()`:
1. On the first 429, wait for Groq's `Retry-After` header (capped at 60 s, or 20 s if there's
   no header), then retry **once**.
2. On a second 429, raise `LLMRateLimitError`. Everyone above treats it as "later, not broken":
   - the draft step **stops** for this run (no hammering) and the job stays `new`;
   - the reviewer does **not** fall back to the writer (that would hide the problem);
   - the inbox check rolls back that reply, so the next run processes it again;
   - `POST /jobs/{id}/draft` answers 429 with the same message.

Timeouts and connection errors still get the 2 s, 4 s, 8 s backoff.

## Tokens per day
Every Groq answer includes `usage` (prompt, completion and total tokens). `record_usage()`
adds them to the row for (today, model) in the `TokenUsage` table with one atomic SQL
statement: `INSERT ... ON CONFLICT (day, model) DO UPDATE SET total = total + ?`. Two threads
can't lose an update that way. It runs inside `try/except`, because logging must never break a
draft. `GET /usage` returns today per model plus the last 7 days, and the Dashboard shows it
in "AI usage (Groq)". Node comparison: an upsert in Prisma, but done in one SQL statement.

## Backup writer model
Groq retires models often (a preview model like `qwen/qwen3.8-27b` can disappear quickly).
If the writer model answers **404 `model_not_found`** or **400 `model_decommissioned`**,
`llm.chat()` sends the same request again to `WRITER_FALLBACK_MODEL` (`openai/gpt-oss-20b`,
a Production model). It also:
- remembers the switch (`_gone_models`), so later calls go straight to the backup;
- logs a loud `!!! WRITER_MODEL ... is unavailable` warning;
- saves the warning in `AppState`. The Dashboard shows a yellow banner until you set a new
  `WRITER_MODEL`.

Other 400 errors (for example "context too long") do **not** switch models. The reviewer has
no backup on purpose: if it's gone, its error says "Set REVIEWER_MODEL in backend/.env".
Trade-off: while the backup is in use, writer and reviewer are both GPT-OSS models, so they
are more alike than Qwen and GPT-OSS.


---

# Part J: a fallback chain of free models, and half the tokens

## The chain
`WRITER_MODELS` and `REVIEWER_MODELS` are lists of `provider:model`, tried in order. Gemini is
reached through Google's **OpenAI-compatible endpoint**
(`https://generativelanguage.googleapis.com/v1beta/openai/`), so the same `openai` client and
the same code talk to both providers; only the base URL and key differ.

For every request, `llm.complete()` walks the chain:

| What happens | What we do |
|---|---|
| 429, per **minute** | wait (`Retry-After`, max 60 s), retry the same model once; still limited → next model for this request only |
| 429, per **day** | `ModelLimit` row: "exhausted until <reset>", next model. Later calls skip it with no request |
| 404 / "decommissioned" | marked for 7 days ("gone"), next model |
| auth or other error | next model |
| no API key for the provider | skipped |
| every usable model blocked | `LLMExhaustedError`: drafting stops for this run, **one** notification until the earliest reset |

Neither Groq nor Google documents the exact 429 text, so "daily" is detected from several
signals: "tokens per day (TPD)" / "RPD" (Groq), "PerDay" quota ids (Gemini), or a wait longer
than 10 minutes. The reset time is what the provider says ("try again in 1h2m"), else midnight
Pacific for Gemini (documented) or midnight UTC for Groq (an estimate). A wrong guess only
costs one more 429.

## The reviewer is never the writer
`write_email` returns which model wrote the draft. `review_email(..., writer=...)` passes
`exclude={writer}`, so the reviewer chain skips it. That's why `gpt-oss-20b` and
`gemini-3.8-flash` can appear in both lists. The quality gate checks it again: a draft
reviewed by the same model it was written by is never auto-sent. The old "writer reviews
itself if the reviewer fails" fallback is gone; the reviewer chain replaces it.

## Half the tokens per email
Measured on 17 real drafted jobs (`scripts/measure_tokens.py`, measure-only, nothing saved):
**~5,200 → 2,748 tokens per email (−47 %)**.
1. `profile_for()`: only the facts that mention the job's technologies (contact details
   always; summary and education left out). `code_checks` still use the full profile, so any
   true number stays allowed.
2. `trim_post()`: hashtags removed; 1,500 characters for classifying, 1,000 for writing
   (was 4,000 / 3,000).
3. Shorter prompts and compact JSON (no spaces, no `null` fields).
4. `reasoning_effort`: `low` for GPT-OSS, `none` for Qwen. The old reviewer used ~1,100
   hidden "thinking" tokens per review. If a model rejects the setting, the request is
   retried without it.

`llm.track_tokens()` counts the calls of one draft, and the total is saved on V2
(`tokens_used`). The Dashboard shows which model wrote and reviewed each draft, its tokens,
and every model's state (ok / exhausted until / gone / no key).

## Tests never read your real .env
`tests/conftest.py` sets `JOB_AGENT_ENV_FILE=""`, so `Settings` ignores `backend/.env`.
Before this, your own `ALLOWED_LOCATIONS` broke a test, and your real keys were visible to
the test run (every call was faked, but it was still a risk).


---

# Part K: only software developer jobs on my stack (3 layers)

Non-developer jobs were getting through (a Technical Writer job scored 8/10; a Gynecologist job
in Oman was drafted). Two causes:
- **Any tech word counted.** "Python/Scripting (Preferred)" in a writer's post made it a "tech job".
- **"vue" matched the French word "vue" and "Pearson VUE"** (an exam centre). French sales
  jobs, a Casablanca internship and an Oman nurse were all "Vue.js jobs".

## Layer 1: rules (`filters.py`, free, before any AI)
- `find_titles()` finds job titles: text after "hiring / position / role / looking for", and
  short lines with a singular role word ("React Developer", not "work with developers").
  "React Developer and QA Tester" is split into two titles.
- `title_problem()`: a NON-developer word wins (writer, nurse, sales, HR, designer, QA, DevOps,
  data scientist, AI/ML engineer, mentor...). A wrong stack in the title (Java, .NET, PHP, Go,
  SAP, Salesforce, ServiceNow, WordPress, Android/iOS...) rejects unless one of MY concrete
  technologies is also in the title ("Java + React Full Stack" goes on to the AI check).
- With no clear title, the post must ask for a developer/engineer/SDE/programmer, and a stack
  that is mostly not mine (e.g. 5x Java, 1x JavaScript) is rejected.
- `location_problem()`: OK if an `ALLOWED_LOCATIONS` word is there (remote, WFH, Srinagar, J&K...,
  but not "no remote"); rejected if another known city/state/country is named; left to the AI
  if the post doesn't say.
- "Vue" only counts as `Vue` (capital V), `Vue.js`, `vuejs`, `Vue 3`, `Nuxt`.
- **LinkedIn "bold" text** (𝗪𝗲𝗯 𝗗𝗲𝘃𝗲𝗹𝗼𝗽𝗲𝗿) uses special Unicode letters a regex can't see.
  `normalize_text()` (Unicode NFKC) turns them back into normal letters before every check, and
  `split_hashtags()` turns `#FrontendEngineer` into "Frontend Engineer".

## Layer 2: AI relevance (the writer's classify call, no extra call)
The classify JSON now also has `is_software_dev_role`, `matches_my_stack`, `location_ok` and
`reason`, with a one-line CANDIDATE description (`MY_STACK` + locations). Any false, or a missing
answer, means rejected with the AI's reason and **no draft** (no write or review tokens spent).

## Layer 3: the auto-send gate
The reviewer also returns `job_fits_candidate`. Auto-send needs `job_fits_candidate == true`
**and** score ≥ 8 **and** no made-up claims **and** code checks passing (and the reviewer isn't
the writer). Drafts made before this check have no such field, so they are never auto-sent.

## Re-checking old jobs
`python -m scripts.recheck_jobs` re-runs layers 1 and 2 on every job not sent yet (`--no-ai`
for rules only, `--ids 30,178` for some jobs). On the first run 50 of 60 jobs were rejected,
2 were wrong because of the bold-text bug, and 1 of those was restored.

## Part L: internships, a second opinion, and restoring wrongly rejected jobs

**Internships are kept.** `filters.is_internship()` spots "Intern", "Internship", "Trainee",
"Apprentice". A bare title like "Hiring: Intern" says nothing about the job, so it is ignored
and the rest of the post decides ("Intern - React, Node.js" passes, "HR Intern" is rejected).
The writer gets `"internship": true` in the JOB data and must say honestly: *2+ years of
experience, applying to join and grow with the team*. A code check (`FALSE_LEVEL_RE`) blocks
"fresher", "recent graduate", "final-year student" in any email.

**A second opinion before rejecting.** Small models sometimes contradict themselves: on a real
post Qwen answered `is_software_dev_role: false` with the reason "aligns with the candidate's
stack". `agent.classify_and_check()` asks once more when the AI says no for role / stack /
location, and rejects only if both answers say no. Cost: one extra classify call (~700 tokens),
only on rejections. *Interview line:* "LLM outputs are samples, not facts: for an irreversible
decision I take two samples, like a retry, but for a wrong answer instead of a network error."

**`recheck_jobs --rejected`** re-runs the rules (no AI, no tokens) on jobs rejected by older
rules and sets the ones that now pass back to "new". It never undoes "emailed by old script",
"rejected by me" or an AI rejection. *Node analogy:* a one-off migration script you run with
`node scripts/x.js`, built on the same functions the app uses, so the rules can't drift.

**Every email now says "2+ years of experience" and "Available to join immediately."** (both
true in `my_profile.json`), in under ~90 words. Two layers: the prompts ask for them, and
`code_checks` fails an email without them (which triggers the reviewer's fix round).
`agent.polish()` runs in plain Python after the AI: it cleans the company name
(`clean_company`: "Nexhopeithub.com" -> "Nexhopeithub", "Foo Pvt. Ltd. (Brand)" -> "Foo") and adds
the availability line before "Resume attached." if the model forgot it. *Rule of thumb:* if a
fix is a fixed string, do it in code, not with another (paid, unreliable) AI round.

**`scripts/send_test_email`** sends ONE real email to yourself, even with DRY_RUN=true, using
the same `build_message` + `deliver` as the real mailer (so the test is honest). Guard rails:
refuses any address that belongs to a job or the old scripts' list, asks "y/N", and writes
nothing to the database.

**Bullets from real facts, chosen in code (`ranked_facts`, `link_sentence`).** The first try
let the AI pick from 5 facts and copy an example sentence. It mixed skills ("HTML5, CSS3, and
Python") and copied "...the work I did at LogicParadise" into React emails (false: that job was
Vue). The fix moves every *decision* out of the model and leaves it only the *wording*:
- every fact in `my_profile.json` is tagged with its source ("BlogCraft project", "... at
  Accurate Source") and scored against the post's tech (each tech counts once; "MERN" means
  MongoDB + Express + React + Node). The 3 best go to the writer, max 2 per source.
- the linking sentence ("Your post mentions Vue 3 and REST APIs, which is the work I did at
  LogicParadise.") is built in Python from a tech that really appears in that fact, so it is
  true by construction. The writer copies it word for word.
- `code_checks` fails an email unless it has exactly 3 bullets and each names a project or
  company from the profile; `polish()` adds the internship "join and grow" line if missing.
Result on the 11 kept jobs: made-up claims went from 3 emails to 0.
*Interview line:* "Use the LLM for language, not for decisions you can compute."

**Relocation (Bangalore / Hyderabad).** `ALLOWED_LOCATIONS` now includes the two cities, and
the AI's CANDIDATE line is built from that same setting (`_candidate_line`), so the rule filter
and the AI can never disagree about where you'll work. `relocation_cities(job, post)` reads the
AI's location ("Bengaluru (Hybrid)") or the post: a remote option means no relocation talk,
otherwise `polish()` adds "I am open to relocating to Bangalore." before "Available to join
immediately.", and `code_checks(..., relocation=False)` fails a remote-job email that mentions
relocating. `recheck_jobs --location` re-runs rules + AI on jobs rejected only for location.

**AI titles.** "AI Engineer (Full Stack + AI)" or "AI Full Stack Developer" are full-stack jobs
(like Job Agent's LLM work), so `filters.non_developer_word()` ignores "AI" in a title that
also says Full Stack and has no ML / data-science words. Pure "AI Engineer", "AI/ML Engineer",
"ML Engineer" and "Data Scientist" are still rejected. The same check now also runs on the
AI's extracted title (`classify_and_check`), closing a gap: the rules only see titles they can
find in the post, so "AI Engineer" could slip through when the post also said "Full Stack
Engineer" somewhere. The classify and review prompts say the same thing, so all three layers agree.
