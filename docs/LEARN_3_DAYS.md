# Understand Job Agent in 3 Days

*A reading plan for a JavaScript / React / Node developer who is new to Python and FastAPI.*

How to use this guide:

- Each day is about 3 to 4 hours: about 2 hours of reading, 1 hour of exercises and 20 minutes of self-check questions.
- Keep the code open next to this guide in VS Code. Every code snippet here is copied from the
  real code and names its **file and function**, so you can jump to it with `Ctrl+P`
  (file) and `Ctrl+Shift+O` (function).
- Boxes that start with **JS:** compare the Python idea with what you already know from
  JavaScript, Express or React.
- The answers to the self-check questions are in Appendix A at the end. Try first, then look.
- Everything here is safe to run: `DRY_RUN=true` stays on, and no exercise sends an email.

## 0. How to read any codebase

You don't read a codebase like a book, from page 1 to the end. You read it like a map: big
picture first, then one road at a time. These 7 steps work for any project, in any language.

**Step 1. Read the README and run the app.**
*Questions:* What does it do? How do I start it? What does it need (keys, database, browser)?
Seeing the app work first makes every file easier to place.

**Step 2. Find the entry points.**
*Questions:* Where does the program start? Here: `backend/app/main.py` (the web server),
`backend/app/automation.py` (the scheduler), `frontend/app/page.js` (the dashboard) and the
scripts in `backend/scripts/`.

**Step 3. Learn the data.**
*Questions:* What are the main "things" (tables, objects)? How do they change state?
Here: `backend/app/models.py`. If you understand the 5 tables and the job statuses, you
understand half the app.

**Step 4. Follow ONE request or ONE item end to end.**
*Questions:* What happens when I click "Approve"? What happens to one LinkedIn post?
Pick one path and follow it through every file. Don't open side roads yet.

**Step 5. Use the tools to jump around:**

| Tool | What it does | Example |
|---|---|---|
| VS Code: `F12` / `Ctrl+click` | Go to definition | Click `evaluate_post` in `scraper.py`: it opens `filters.py` |
| VS Code: `Shift+F12` | Find all references | Where is `sent_today` used? |
| `grep -rn` | Search text in all files | `grep -rn "DRY_RUN" backend/app` |
| `git log --oneline -- FILE` | The history of one file | `git log --oneline -- backend/app/mailer.py` |
| `git log -p -S "text"` | When a line was added | `git log -p -S "MAX_NETWORK_ERRORS"` |
| `git blame FILE` | Who changed each line, and in which commit | `git blame backend/app/agent.py` |

**Step 6. Read the tests.**
*Questions:* What does the author promise this code does? Tests are examples with
answers. `tests/test_filters.py` shows you, in 3-line examples, what the filters accept and
reject.

**Step 7. Change something small and watch it break.**
*Questions:* If I change this line, which test fails? Breaking things on purpose is
the fastest way to learn what each line is for. (Then `git checkout -- FILE` to undo.)

> **JS:** This is the same as joining a new React project. First `npm run dev`, then
> `package.json` scripts (entry points), then the API types or Redux store (the data),
> then one user flow from click to API call.

## 1. The big picture

### 1.1 Architecture

The browser only talks to the FastAPI backend. The backend talks to everything else:
LinkedIn (through a real browser), the free AI models, Gmail and the SQLite database.

```mermaid
flowchart TB
    UI["Next.js dashboard :3000<br/>all calls go through lib/api.js"]
    subgraph API["FastAPI backend :8000"]
        direction TB
        MW["middleware: CORS, Host check,<br/>X-Job-Agent header, timing"]
        R["routes/*.py"]
        SCH["automation.py<br/>scheduler, every 2 h"]
        subgraph Logic["logic modules"]
            direction LR
            SC["scraper.py"] --> F["filters.py<br/>rules, no AI"]
            AG["agent.py<br/>AI pipeline"] --> L["llm.py<br/>fallback chains"]
            M["mailer.py<br/>followup.py"]
            IN["inbox.py"]
        end
        MW --> R --> Logic
        SCH --> Logic
    end
    DB[("SQLite<br/>job_agent.db")]
    UI -- "fetch + X-Job-Agent: 1" --> MW
    Logic --> DB
    SC -.-> LI(["LinkedIn"])
    L -.-> AI(["Groq / Gemini"])
    M -.-> GM(["Gmail SMTP + IMAP"])
    IN -.-> GM
```

| Layer | Files | JS world equivalent |
|---|---|---|
| UI | `frontend/app/*/page.js`, `components/`, `lib/api.js` | Same: Next.js + React |
| HTTP | `app/main.py`, `app/routes/*.py`, `app/schemas.py` | Express app, routers, request validation (zod/Joi) |
| Logic | `filters`, `scraper`, `llm`, `agent`, `mailer`, `followup`, `inbox`, `automation` | Service modules |
| Data | `app/models.py`, `app/db.py` | Prisma schema / Sequelize models + the DB client |
| Settings | `app/config.py` + `backend/.env` | `dotenv` + a `config.js` |

### 1.2 The journey of one job

This is the most important picture in the guide. Every file you read later is one box here.

```mermaid
flowchart TD
    P["LinkedIn post"] -->|scraper.py| RP["RawPost<br/>saved once (text hash)"]
    RP -->|filters.py| FI{"rules OK?"}
    FI -- no --> RJ["Job: rejected<br/>with a reason"]
    FI -- yes --> J["Job: new"]
    J -->|agent.classify_and_check| AI{"AI check<br/>real job? my stack?<br/>location?"}
    AI -- no --> RJ
    AI -- yes --> V1["draft V1<br/>(writer model)"]
    V1 --> V2["review → V2<br/>(a different reviewer model)"]
    V2 --> CC{"code_checks"}
    CC -- "problems" --> V2
    CC --> D["Job: drafted"]
    D --> G{"gate: you click Approve<br/>(or the AUTO_SEND gate)"}
    G -- "not good enough" --> NR["Job: needs_review"]
    G -- approved --> S["mailer.py<br/>DRY_RUN, limits, never twice"]
    S --> A["Application: sent"]
    A -->|"followup.py after FOLLOW_UP_DAYS"| FU["one follow-up<br/>in the same thread"]
    A -->|inbox.py| RE["Reply: interview / question /<br/>rejected / bounce"]
```


### 1.3 The 5 main tables

```mermaid
erDiagram
    RAWPOST ||--o{ JOB : "found in"
    JOB ||--o{ EMAILDRAFT : "has V1 + V2"
    JOB ||--o{ APPLICATION : "sent as"
    APPLICATION ||--o{ REPLY : "answered by"
    RAWPOST {
        int id PK
        string author
        string text
        string text_hash UK "dedup"
        datetime scraped_at
    }
    JOB {
        int id PK
        int raw_post_id FK
        string email UK "one job per address"
        string role
        string company
        string technology
        string status "new, drafted, approved, sent..."
        string reject_reason
        datetime created_at
    }
    EMAILDRAFT {
        int id PK
        int job_id FK
        int version "1 or 2"
        string subject
        string body
        float reviewer_score
        string reviewer_feedback "JSON"
        string model_used
    }
    APPLICATION {
        int id PK
        int job_id FK
        string email
        datetime sent_at
        datetime follow_up_on
        string status "sent, dry_run, replied..."
        string message_id "for threading"
        datetime follow_up_sent_at
    }
    REPLY {
        int id PK
        int application_id FK
        string message_id UK
        string from_email
        string label "interview, rejected..."
        string draft_body "AI answer, never auto-sent"
    }
```

Five small helper tables also exist:
- `PreviouslyEmailed`: addresses the old scripts emailed, never contacted again;
- `AutomationRun`: one row per scheduler cycle;
- `AppState`: on/off switches and pause reasons;
- `TokenUsage`: AI tokens per day;
- `ModelLimit`: models that hit their daily limit.

## 2. Day 1: Foundations

**Goal of the day:** read Python comfortably, and understand how the backend starts, where its
settings come from, what the data looks like and how one HTTP request is handled.

### 2.1 Python for a JavaScript developer

You already know how to program. Python only changes the spelling.

| Idea | JavaScript | Python |
|---|---|---|
| Variable | `const name = "Asha"` | `name = "Asha"` |
| Nothing | `null`, `undefined` | `None` (only one) |
| True / false | `true`, `false` | `True`, `False` |
| Template string | `` `Hi ${name}` `` | `f"Hi {name}"` |
| Array | `[1, 2, 3]` | `[1, 2, 3]` (a *list*) |
| Object as a map | `{ a: 1 }` / `new Map()` | `{"a": 1}` (a *dict*) |
| Set | `new Set([1, 2])` | `{1, 2}` |
| Fixed tuple | `[x, y]` | `(x, y)` (a *tuple*, can't change) |
| Length | `arr.length` | `len(arr)` |
| Loop | `for (const x of arr)` | `for x in arr:` |
| Map / filter | `arr.filter(x => x > 1).map(x => x * 2)` | `[x * 2 for x in arr if x > 1]` |
| Function | `function add(a, b = 1) {}` | `def add(a, b=1):` |
| Arrow function | `x => x * 2` | `lambda x: x * 2` |
| Named arguments | `f({ limit: 10 })` | `f(limit=10)` |
| Class | `class Job { constructor() {} }` | `class Job:` + `def __init__(self):` |
| `this` | `this.name` | `self.name` (written explicitly) |
| Error | `throw new Error("x")` / `try {} catch (e) {}` | `raise ValueError("x")` / `try: ... except ValueError as e:` |
| Import | `import { x } from "./a.js"` | `from app.a import x` |
| Packages | `npm install`, `node_modules/` | `pip install`, `.venv/` |
| Types | TypeScript `name: string` | Type hints `name: str` (not checked at runtime) |

Blocks are made by **indentation**, not `{}`. A line ending in `:` opens a block.

```python
def label(score: int) -> str:     # (score: number): string
    if score >= 8:                 # no () needed around the condition
        return "good"
    elif score >= 5:               # "else if"
        return "ok"
    return "bad"
```

Five Python features this codebase uses a lot:

**1. Comprehensions** (like `map` + `filter` in one line):

```python
techs = ["React", "", "Vue"]
clean = [t.lower() for t in techs if t]        # ["react", "vue"]
by_email = {job.email: job for job in jobs}    # a dict: like Object.fromEntries(jobs.map(...))
```

**2. Truthiness**: empty things are false, like in JS, but `[]` and `{}` are false too.

```python
if not problems:       # True when problems == []   (in JS, [] is truthy!)
    ...
```

**3. `with` blocks** close things for you (like `try/finally`):

```python
with db.new_session() as session:   # open a database session
    session.add(job)
    session.commit()
# the session is closed here, even if an error happened
```

**4. Decorators** wrap a function (like a higher-order function):

```python
@router.get("/health")     # like app.get("/health", handler) in Express
def health(): ...
```

**5. The walrus operator `:=`** assigns inside a condition:

```python
if word := find_reject_word(text):    # const word = find(text); if (word) {...}
    return reject(f"reject word: {word}")
```

> **JS:** A `@dataclass` is a class that writes its own constructor, like a TypeScript
> interface that you can also `new`. `ScrapeStatus(running=True)` builds one.

### 2.2 The README

Read `README.md` first (10 minutes). Note the commands:

- `./setup.sh`
- `./backend/run.sh`
- `npm run dev`
- `make check`

Also note the two Mermaid diagrams and the `.env` table. You don't need to understand every setting
yet. Just notice that **all settings live in one place**: `backend/app/config.py`.

### 2.3 config.py: settings from `.env`

`pydantic-settings` reads every field of the `Settings` class from the environment or from
`backend/.env`, converts the type (`"true"` → `True`, `"100"` → `100`) and checks limits.

<p class="src">File <code>backend/app/config.py</code> · in <code>Settings</code> · lines 41–73</p>

```python
class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=_ENV_FILE,
        env_file_encoding="utf-8",
        extra="ignore",
        env_ignore_empty=True,  # "KEY=" in .env means "use the default"
    )

    # Database
    DATABASE_URL: str = f"sqlite:///{BACKEND_DIR / 'job_agent.db'}"

    # AI: free tiers of Groq and Google Gemini. Each role has a FALLBACK CHAIN of
    # "provider:model", tried in order. A model that hits its daily limit is skipped until
    # its limit resets. The reviewer always skips the model that wrote the draft.
    # Live model lists: https://console.groq.com/docs/models, https://ai.google.dev/gemini-api/docs/models
    GROQ_API_KEY: str = ""
    GEMINI_API_KEY: str = ""  # optional: gemini:* models are skipped without it
    WRITER_MODELS: str = "groq:qwen/qwen3.8-27b,groq:openai/gpt-oss-20b,gemini:gemini-3.8-flash"
    REVIEWER_MODELS: str = (
        "groq:openai/gpt-oss-120b,gemini:gemini-3.8-flash,"
        "groq:openai/gpt-oss-20b,gemini:gemini-3.5-flash-lite"
    )

    # Email
    GMAIL_ADDRESS: str = ""
    GMAIL_APP_PASSWORD: str = ""

    # Sending safety
    DRY_RUN: bool = True
    DAILY_LIMIT: int = Field(default=100, ge=0, le=500)  # new emails + follow-ups
    PER_DOMAIN_LIMIT: int = Field(default=2, ge=1)
    MIN_DELAY_SECONDS: int = Field(default=45, ge=0)
    MAX_DELAY_SECONDS: int = Field(default=120, ge=0)
```

Line by line:

- `model_config = SettingsConfigDict(env_file=_ENV_FILE, ...)`: read `backend/.env`.
  `env_ignore_empty=True` means `DAILY_LIMIT=` (empty) keeps the default.
- `DRY_RUN: bool = True`: the safest default. To send for real you must write
  `DRY_RUN=false` yourself.
- `DAILY_LIMIT: int = Field(default=100, ge=0, le=500)`: `ge`/`le` mean "greater or equal"
  and "less or equal". `DAILY_LIMIT=5000` in `.env` makes the app refuse to start, with a
  clear error. It never runs with a crazy value.

At the end of the file, one object is created and imported everywhere:

<p class="src">File <code>backend/app/config.py</code> · in <code>get_settings</code> · lines 171–176</p>

```python
@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
```

> **JS:** This is `dotenv` plus `zod` in one step:
> `const settings = SettingsSchema.parse(process.env)`, done once in `config.js` and imported
> by every module.

### 2.4 models.py: the tables

Each class with `table=True` is one SQLite table *and* one Pydantic model (for validation and
JSON). Read the `Job` class:

<p class="src">File <code>backend/app/models.py</code> · class <code>Job</code> · lines 47–65</p>

```python
class Job(SQLModel, table=True):
    # Performance (Part F): "WHERE status=? ORDER BY created_at DESC" reads this
    # index in order and stops after 20 rows, instead of sorting every match.
    __table_args__ = (Index("ix_job_status_created_at", "status", "created_at"),)

    id: int | None = Field(default=None, primary_key=True)
    raw_post_id: int | None = Field(default=None, foreign_key="rawpost.id")
    email: str = Field(unique=True, index=True)  # always stored lowercase
    email_domain: str = Field(index=True)
    author_name: str | None = None
    role: str | None = None
    company: str | None = None
    technology: str | None = None
    min_years: int | None = None
    location: str | None = None
    status: JobStatus = Field(default=JobStatus.new, index=True)
    reject_reason: str | None = None
    notes: str | None = None
    created_at: datetime = Field(default_factory=utcnow, index=True)
```

- `id: int | None = Field(default=None, primary_key=True)`: `None` until the database gives
  it a number (like an auto-increment id).
- `email: str = Field(unique=True, index=True)`: **one job per email address**. The
  database itself refuses a second one, so even two requests at the same time can't create
  a duplicate.
- `status: JobStatus`: a `StrEnum`, so the value is a plain string like `"drafted"`, but
  only the listed values are allowed.
- `__table_args__ = (Index(...),)`: a two-column index. The jobs page asks "jobs with this
  status, newest first", and this index answers that in one ordered read.

<p class="src">File <code>backend/app/models.py</code> · class <code>JobStatus</code> · lines 15–24</p>

```python
class JobStatus(StrEnum):
    new = "new"
    rejected = "rejected"
    drafted = "drafted"
    needs_review = "needs_review"  # AUTO_SEND: the draft didn't pass the quality gate, you decide
    approved = "approved"
    sent = "sent"
    replied = "replied"
    interview = "interview"
    bounced = "bounced"
```

How a job moves between these statuses (the same map as in section 1.2):

```mermaid
stateDiagram-v2
    direction LR
    [*] --> new: filters OK
    [*] --> rejected: filters say no
    new --> rejected: AI says no
    new --> drafted: V1 + V2 written
    drafted --> approved: you click Approve,<br/>or the gate passes
    drafted --> needs_review: gate fails
    needs_review --> approved: you click Approve
    approved --> sent: mailer
    sent --> replied
    sent --> interview
    sent --> bounced
```

> **JS:** Like a Prisma model, where `@unique` and `@@index([status, createdAt])` do the
> same jobs.

### 2.5 db.py: the session

A **session** is one conversation with the database: you add/change objects, then
`commit()` saves them all at once.

<p class="src">File <code>backend/app/db.py</code> · function <code>new_session</code> · lines 95–97</p>

```python
def new_session() -> Session:
    """A session for code outside a request (reads `engine` each time, so tests can swap it)."""
    return Session(engine)
```

<p class="src">File <code>backend/app/db.py</code> · function <code>get_session</code> · lines 110–113</p>

```python
def get_session() -> Iterator[Session]:
    """FastAPI dependency: one session per request, closed afterwards."""
    with new_session() as session:
        yield session
```

- `new_session()` is used by background code (scheduler, scraper).
- `get_session()` is a **FastAPI dependency**. `yield` gives the session to the route, and
  the code after `yield` (closing the `with`) runs **after** the response is sent.

> **JS:** `get_session` is like an Express middleware that does
> `req.db = pool.connect()` before your handler and `req.db.release()` after it.

`db.py` also turns on SQLite's WAL mode, so readers don't block the writer, and adds
missing columns and indexes at startup. That is a tiny migration system.

### 2.6 main.py: the app is assembled

<p class="src">File <code>backend/app/main.py</code> · function <code>lifespan</code> · lines 24–30</p>

```python
@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    create_db_and_tables()
    if settings.RUN_SCHEDULER:
        automation.start_scheduler()  # runs only while the switch on the Dashboard is ON
    yield
    automation.stop_scheduler()
```

`lifespan` runs once at startup (before `yield`) and once at shutdown (after it). It creates
missing tables and starts the scheduler.

Middleware is added next. The **last one added runs first**:

<p class="src">File <code>backend/app/main.py</code> · in <code>middleware</code> · lines 35–44</p>

```python
# The LAST middleware added runs FIRST: CORS -> host check -> CSRF check -> timing -> route.
app.add_middleware(TimingMiddleware)
app.add_middleware(LocalOnlyMiddleware)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=ALLOWED_HOSTS)
app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_methods=["GET", "POST", "PUT", "PATCH"],
    allow_headers=["Content-Type", APP_HEADER],
    expose_headers=["X-Process-Time-ms", "X-DB-Queries"],
```

Then the health check:

<p class="src">File <code>backend/app/main.py</code> · function <code>health</code> · lines 48–70</p>

```python
@app.get("/health", response_model=HealthOut)
def health(response: Response) -> HealthOut:
    """Is the database reachable, is the scheduler running, which AI models can be used?

    503 if the database is down (nothing works without it). The scheduler and the AI
    models are reported but don't fail the check: the app still works without them.
    """
    database_ok = db.is_reachable()
    models = (
        [ModelState(spec=m["spec"], roles=m["roles"], state=m["state"]) for m in llm.model_statuses()]
        if database_ok
        else []
    )
    if not database_ok:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return HealthOut(
        ok=database_ok,
        database=database_ok,
        scheduler_running=bool(automation.scheduler and automation.scheduler.running),
        scheduler_enabled_setting=settings.RUN_SCHEDULER,
        dry_run=settings.DRY_RUN,
        models=models,
    )
```

- `response_model=HealthOut`: FastAPI checks the returned object against the `HealthOut`
  schema and writes the JSON. A field with the wrong type is a server error, not a silent bug.
- `response.status_code = 503` when the database is down: a monitor (or you) sees at a glance
  that the app is not healthy.

### 2.7 FastAPI vs Express

The same route in both:

```js
// Express
app.get("/jobs", async (req, res) => {
  const page = Number(req.query.page ?? 1);
  if (page < 1) return res.status(422).json({ detail: "page must be >= 1" });
  const items = await db.job.findMany({ skip: (page - 1) * 20, take: 20 });
  res.json({ items, page });
});
```

<p class="src">File <code>backend/app/routes/jobs.py</code> · function <code>list_jobs</code> · lines 35–53</p>

```python
@router.get("", response_model=JobList)
def list_jobs(
    status_: JobStatus | None = Query(default=None, alias="status"),
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=20, ge=1, le=100),
    session: Session = Depends(get_session),
) -> JobList:
    """One page of jobs, newest first, optionally of one status."""
    query = select(Job)
    count_query = select(func.count()).select_from(Job)
    if status_ is not None:
        query = query.where(Job.status == status_)
        count_query = count_query.where(Job.status == status_)

    total = session.exec(count_query).one()
    items = session.exec(
        query.order_by(Job.created_at.desc(), Job.id.desc()).offset((page - 1) * limit).limit(limit)
    ).all()
    return JobList(items=items, total=total, page=page, limit=limit)
```

| Express | FastAPI |
|---|---|
| `app.get("/jobs", handler)` | `@router.get("")` with `prefix="/jobs"` |
| `req.query.page` + manual parsing | a function parameter `page: int = Query(default=1, ge=1)` |
| validate with zod/Joi by hand | automatic: a wrong type or `page=0` returns **422** with a clear message |
| `req.db` from middleware | `session: Session = Depends(get_session)` |
| `res.status(404).json(...)` | `raise HTTPException(status.HTTP_404_NOT_FOUND, detail=...)` |
| `res.json(obj)` | `return obj` (+ `response_model` checks its shape) |
| Swagger by hand | free at **http://127.0.0.1:8000/docs** |

One important difference: these route functions are plain `def`, not `async def`. FastAPI
runs plain `def` routes in a **thread pool**, so a slow database call doesn't block other
requests. Use `async def` only when everything inside is `await`-able.

### Day 1 exercises

1. **Read your settings.** In `backend/`, run
   `.venv/bin/python -c "from app.config import settings; print(settings.DRY_RUN, settings.allowed_locations)"`.
   Then open `config.py` and find the property that turned the `ALLOWED_LOCATIONS` text into a
   list. What does `_split` do with `"a, b,,c"`?
2. **Follow `/health` end to end.** Start the backend, open http://127.0.0.1:8000/docs and
   run `GET /health`. Now find the code in `main.py`. Follow `db.is_reachable()` and
   `llm.model_statuses()` with `F12`. Which model states can you see, and where does each one come from?
3. **Data vs API.** Run `sqlite3 backend/job_agent.db "select status, count(*) from job group by status"`
   and compare it with `GET /stats`. Find the one line in `routes/stats.py` that runs the same
   `GROUP BY`.

### Day 1 self-check (answers in Appendix A)

1. What does `env_ignore_empty=True` do in `config.py`?
2. Why is `DRY_RUN` `True` by default and not `False`?
3. What is the difference between `new_session()` and `get_session()`?
4. What happens if a client calls `GET /jobs?page=0`?
5. Why is `Job.email` declared `unique=True` when the code already checks for duplicates?
6. Translate to Python: `const names = jobs.filter(j => j.role).map(j => j.role.toLowerCase())`.
7. What is `None` in JS terms, and why is there no `undefined`?
8. Which middleware runs first on a request, and why?
9. Why are most routes `def` and not `async def`?
10. What do you get at `/docs`, and why is it free?

## 3. Day 2: The core logic

**Goal of the day:** understand how a post becomes a job (scraper + filters), how the app
talks to the AI (llm), and how an email is written and checked (agent). For each file: what
it does in 3 lines, its main functions, a walk-through, why it is built this way, and the data
structures with their Big-O.

> **Big-O in one minute.** `n` = the size of the input. **O(1)**: same time whatever `n`
> (a dict lookup). **O(n)**: time grows with `n` (one loop). **O(n²)**: a loop inside a loop
> (gets slow fast). **O(log n)**: a database index lookup (1 million rows ≈ 20 steps).

### 3.1 scraper.py

**In 3 lines:**
1. It opens LinkedIn in a real Chrome with your saved login and runs each search (posts from the last 24 h).
2. It scrolls gently and reads every post with a small piece of JavaScript inside the page.
3. It saves new posts, runs the filters, and creates or updates jobs, in a few queries per batch.

**Main functions:**

| Function | Job |
|---|---|
| `run_scrape(searches)` | Background task: all searches, with status updates and safe error handling |
| `scrape_search(page, term, ...)` | One search: scroll, expand "see more", extract, until time or "nothing new" |
| `save_posts(session, posts)` | Save a batch: dedupe, filter, create jobs, **one commit** |
| `_new_posts(...)` | Which posts are new (one query for all hashes) |
| `_save_job(...)` | Create, reopen or skip the job for one post |

**Walk-through: `save_posts`.**

<p class="src">File <code>backend/app/scraper.py</code> · function <code>save_posts</code> · lines 185–227</p>

```python
def save_posts(session: Session, posts: list[dict]) -> dict[str, int]:
    """Store new posts, run the filters, create Jobs. Returns counts.

    - Same post seen before (text_hash)  -> skipped as duplicate
    - Email already has a Job            -> RawPost saved, no new Job
      (except: a REJECTED job is re-opened if this newer post passes)
    - Email was emailed by the old scripts -> Job is rejected ("emailed by old script")

    Performance (Part F): a fixed number of queries per batch, not per post.
    """
    counts = {"posts_found": 0, "jobs_created": 0, "rejected": 0, "duplicates": 0}
    new_posts = _new_posts(session, posts, counts)

    # 1. Insert all new RawPosts together (one flush = batched INSERTs, gives ids).
    raws = [
        RawPost(
            author=p.get("author") or None,
            headline=p.get("headline") or None,
            text=text,
            post_url=p.get("post_url") or None,
            text_hash=h,
        )
        for p, text, h in new_posts
    ]
    session.add_all(raws)
    session.flush()
    counts["posts_found"] = len(raws)

    # 2. Filter every post, then load ALL existing jobs for these emails in ONE query.
    results = [
        evaluate_post(r.text, settings, extra_text=f"{r.author or ''} {r.headline or ''}") for r in raws
    ]
    emails = {r.email for r in results if r.email}
    # The filters are pure functions (no database), so this database check comes right after.
    old = old_script_emails(session, emails)
    results = [reject_old_script(r) if r.email in old else r for r in results]
    jobs_by_email = {j.email: j for j in session.exec(select(Job).where(Job.email.in_(emails))).all()}

    # 3. Create / update jobs in memory, then ONE commit (each commit waits for the disk).
    for raw, result in zip(raws, results, strict=True):
        counts[_save_job(session, raw, result, jobs_by_email)] += 1
    session.commit()
    return counts
```

1. `_new_posts` throws away posts we already have (same text hash). See below.
2. All new `RawPost` rows are added, then **one** `session.flush()`. A flush sends the
   INSERTs and gives each row its `id`, but doesn't commit yet.
3. Every post goes through `evaluate_post` (filters, no database).
4. **One** query finds which emails the old scripts already used (`old_script_emails`), and
   **one** query loads every existing job for these emails into a dict `jobs_by_email`.
5. The loop decides per post (in memory, using the dict), then **one** `commit()` saves everything.

<p class="src">File <code>backend/app/scraper.py</code> · function <code>_new_posts</code> · lines 241–255</p>

```python
def _new_posts(session: Session, posts: list[dict], counts: dict[str, int]) -> list[tuple[dict, str, str]]:
    """Return (post, text, hash) for posts not seen before, with ONE query for all hashes."""
    candidates: list[tuple[dict, str, str]] = []
    seen: set[str] = set()
    for post in posts:
        text = (post.get("text") or "").strip()
        h = text_hash(text) if text else None
        if not text or h in seen:
            counts["duplicates"] += bool(text)
            continue
        seen.add(h)
        candidates.append((post, text, h))
    known = set(session.exec(select(RawPost.text_hash).where(RawPost.text_hash.in_(seen))).all())
    counts["duplicates"] += sum(1 for _, _, h in candidates if h in known)
    return [c for c in candidates if c[2] not in known]
```

- `seen` is a **set**: "did we already see this hash in this batch?" is O(1).
- `RawPost.text_hash.in_(seen)`: one `WHERE text_hash IN (...)` query instead of one query
  per post. The `text_hash` column has a unique index, so each lookup inside it is O(log n).

**Why this design?**

- *Few queries per batch, not per post:* 50 posts used to mean about 150 queries and 50
  commits. Now it is 4 queries and 1 commit. Each SQLite commit waits for the disk, so this
  matters most.
- *Filters are pure functions:* `evaluate_post` doesn't touch the database. That makes it
  fast, easy to test, and reusable by `scripts/recheck_jobs.py`.
- *Gentle scraping:* random 2–5 s pauses between scrolls and 20–60 s between searches
  (`SCROLL_PAUSE_SECONDS`, `SEARCH_PAUSE_SECONDS`), so the account looks like a person.
- *Stops on a login/captcha page* (`LoggedOutError`) instead of fighting it; the scheduler
  then pauses scraping until you click Resume.

**DSA and Big-O:** for `n` posts in a batch and `m` saved posts:

| Step | Data structure | Cost |
|---|---|---|
| Dedupe inside the batch | set of hashes | O(n) |
| Dedupe against the database | `IN` query on a unique index | O(n log m) |
| Find the existing job per email | dict `jobs_by_email` | O(1) per post |
| Whole batch | 4 queries + 1 commit | O(n log m), was O(n) queries |

> **JS:** `dict` = `Map`, `set` = `Set`. "Load once into a Map, then look up in the loop" is
> exactly how you'd avoid calling `await db.find()` inside a `for` loop in Node.

### 3.2 filters.py

**In 3 lines:**
1. Plain Python rules, with no AI and no cost, decide if a post is a real job for you.
2. The checks run in a fixed order, and the first failing check is the reason you see.
3. Everything is precompiled and cheap: 1,000 posts take under a second.

**Main functions:**

| Function | Question it answers |
|---|---|
| `evaluate_post(text, settings)` | Pass or reject, and why (runs all checks) |
| `extract_emails(text)` | Which valid emails are in the post? |
| `is_job_seeker_post` / `is_ten_post` | Is it someone *looking* for a job, or a TEN post? |
| `find_reject_word(text)` | "senior", "lead", ".net", "unpaid"...? |
| `min_years_required(text)` | "3-5 years" → 3 |
| `role_problem(text)` | Is the title a developer role on my stack? |
| `detect_technologies(text)` | React, Node, Vue...? |
| `location_problem(text, allowed)` | Onsite somewhere I can't go? |
| `text_hash(text)` | A fingerprint to spot duplicate posts |

**Walk-through: `evaluate_post`.**

<p class="src">File <code>backend/app/filters.py</code> · function <code>evaluate_post</code> · lines 473–505</p>

```python
def evaluate_post(text: str, settings: FilterSettings, extra_text: str = "") -> FilterResult:
    """Run every check in a fixed order; the first failing check is the reason.

    extra_text is the author name and headline, used only for the TEN check.
    """
    text, extra_text = normalize_text(text), normalize_text(extra_text)
    emails = extract_emails(text)
    email = emails[0] if emails else None
    techs = detect_technologies(text)
    years = min_years_required(text)

    def reject(reason: str) -> FilterResult:
        return FilterResult(False, reason, email, techs, years)

    if email is None:
        return reject("no valid email")
    if is_job_seeker_post(text):
        return reject("job seeker post")
    if is_ten_post(f"{extra_text} {text}"):
        return reject("TEN post")
    if word := find_reject_word(text):
        return reject(f"reject word: {word}")
    if years is not None and years > settings.MAX_YEARS_EXPERIENCE:
        return reject(f"needs {years}+ years (max {settings.MAX_YEARS_EXPERIENCE})")
    if not has_hiring_signal(text):
        return reject("no hiring signal")
    if problem := role_problem(text):
        return reject(problem)
    if not techs:
        return reject("no matching technology")
    if place := location_problem(text, settings.allowed_locations):
        return reject(place)
    return FilterResult(True, None, email, techs, years)
```

- `normalize_text` turns LinkedIn's "bold" letters (𝗥𝗲𝗮𝗰𝘁) back into plain letters. A
  bug here once rejected 348 good jobs, because "𝗥𝗲𝗮𝗰𝘁" didn't match "React".
- `def reject(reason)` inside the function is a **closure**. It remembers `email`, `techs`
  and `years`, so every reject line stays short. (JS has exactly the same closures.)
- The order matters for *speed* and for *the reason you see*. Cheap and decisive checks
  come first ("no email" ends it at once). The expensive role check is near the end.
- `if word := find_reject_word(text):` saves the result and tests it in one line.

**Walk-through: technology detection with a cheap gate.**

<p class="src">File <code>backend/app/filters.py</code> · function <code>_mentions</code> · lines 72–75</p>

```python
def _mentions(words: tuple[str, ...], lowered: str) -> bool:
    # A substring test is ~6x cheaper than the whole-word regex, so the regex only runs
    # for words that actually appear in the post.
    return any(word.lower() in lowered for word in words)
```

<p class="src">File <code>backend/app/filters.py</code> · function <code>detect_technologies</code> · lines 203–212</p>

```python
def detect_technologies(text: str) -> list[str]:
    """Technologies mentioned as whole words ('reaction' is not React)."""
    clean = strip_emails_and_urls(text)
    lowered = clean.lower()
    return [
        name
        for name, spellings, pattern, exact_case in TECH_PATTERNS
        if (_mentions(spellings, lowered) and pattern.search(clean))
        or any(word in clean and EXACT_CASE_PATTERNS[word].search(clean) for word in exact_case)
    ]
```

A regex like `(?<![\w])react(?![\w])` (the whole word "react") is correct but slow, because
it starts with a look-behind. The substring test `"react" in lowered` is about 6× cheaper.
So the code asks the cheap question first. If the word isn't anywhere in the text, the regex
never runs. If it is, the regex makes sure it is a whole word ("reaction" is **not** React).

**Walk-through: `min_years_required`.**

<p class="src">File <code>backend/app/filters.py</code> · function <code>min_years_required</code> · lines 159–170</p>

```python
def min_years_required(text: str) -> int | None:
    """'3-5 years' -> 3, '5+ yrs' -> 5, 'freshers' -> 0, nothing -> None (smallest wins)."""
    lowered = text.lower()
    if "yr" not in lowered and "year" not in lowered:  # both patterns need one of these
        return 0 if FRESHER_RE.search(text) else None
    numbers = [int(n) for n in RANGE_RE.findall(text)]
    # Remove the ranges first, so '3-5 years' doesn't also count as '5 years'.
    numbers += [int(n) for n in SINGLE_RE.findall(RANGE_RE.sub(" ", text))]
    numbers = [n for n in numbers if n <= MAX_PLAUSIBLE_YEARS]
    if numbers:
        return min(numbers)
    return 0 if FRESHER_RE.search(text) else None
```

- First a quick exit: no "yr" or "year" in the text means no number can match.
- `RANGE_RE` finds "3-5 years" → 3. The ranges are then removed, so "5 years" inside
  "3-5 years" isn't counted again.
- Numbers above `MAX_PLAUSIBLE_YEARS` (40) are dropped ("100 years of history").
- `min(...)`: if a post says "2+ years" and "5 years", you qualify for the smaller one.

**Walk-through: `extract_emails`.**

<p class="src">File <code>backend/app/filters.py</code> · function <code>extract_emails</code> · lines 42–45</p>

```python
def extract_emails(text: str) -> list[str]:
    """Valid, normalized, unique emails in the order they appear."""
    normalized = (normalize_email(raw) for raw in EMAIL_RE.findall(text))
    return list(dict.fromkeys(email for email in normalized if is_valid_email(email)))
```

`dict.fromkeys(...)` removes duplicates **and keeps the order** in O(n). The old version
checked `if email not in result_list`, which is O(n) per email, so O(n²) in total.

> **JS:** `[...new Set(arr)]` does the same thing. A JS `Set` also keeps insertion order.

**Why this design?**

- *Rules before AI:* on the 1,000 saved posts, 96 % are rejected here for free. Only the
  real candidates (4 %) cost AI tokens.
- *Explainable:* every reject has a readable reason ("reject word: senior"), and
  `scripts/recheck_jobs.py` can re-run the rules on old jobs after a rule changes.
- *Precompiled regexes:* `re.compile` runs once when the module is imported, not once per
  post. Before, the patterns for 13 technologies (37 spellings) were rebuilt for every post.

**DSA and Big-O:** for a post of `L` characters:

| Technique | Before | After |
|---|---|---|
| Compile every regex once at import | built per call | built once |
| Substring gate before each regex | a regex scan per technology per post | a cheap `in` per word; regex only on hits |
| `@lru_cache` on the allowed-places regex | 1 compile per call | 1 compile per distinct list |
| `dict.fromkeys` for unique emails | O(n²) | O(n) |
| `text_hash` = sha256 of the first 300 chars | | O(1) dedupe via an indexed column |
| Whole filter | 1.8 s per 1,000 posts | 0.8 s (measured) |

Each check is O(L) (one pass over the text), and there are a fixed number of checks, so
`evaluate_post` is **O(L)**, and the whole batch is O(total text).

### 3.3 llm.py

**In 3 lines:**
1. It is the one place that talks to the AI. The same `openai` client is used for Groq and for Gemini.
2. Each role has a fallback chain of free models: `writer` (classify, write, label replies) and `reviewer` (review drafts).
3. It handles rate limits, daily limits, retired models, network errors and token counting, so callers never think about it.

**Main functions:**

| Function | Job |
|---|---|
| `complete(role, system, user, ...)` | Try each model of the chain until one answers |
| `_call_model(...)` | One model: retry a per-minute 429 once, back off on network errors |
| `_create(...)` | The real API call; drops JSON mode if a model doesn't support it |
| `parse_json(text)` | Get a JSON object out of the answer, even with ```json fences |
| `is_daily_limit(exc)` | Is this 429 "wait a minute" or "come back tomorrow"? |
| `mark_exhausted` / `exhausted_models` | Remember blocked models in the `ModelLimit` table |
| `record_usage` / `track_tokens` | Count tokens per model and day, and per draft |

**Walk-through: `complete`.**

<p class="src">File <code>backend/app/llm.py</code> · function <code>complete</code> · lines 299–343</p>

```python
def complete(
    role: str,
    system: str,
    user: str,
    json_mode: bool = True,
    temperature: float = 0.3,
    sleep: Sleep = time.sleep,
    exclude: set[str] | frozenset[str] = frozenset(),
) -> Answer:
    """Ask the first usable model of the role's chain (rules in the module docstring)."""
    candidates = [s for s in chain(role) if s not in exclude]
    if not candidates:
        raise LLMConfigError(
            f"No {role} model left (the reviewer can't be the writer). "
            f"Add another model to {ROLES[role]} in backend/.env."
        )
    request = Request(role, system, user, json_mode, temperature)
    limits = exhausted_models()
    minute_limited: list[str] = []
    errors: list[str] = []
    no_key: set[str] = set()
    for spec in candidates:
        if spec in limits:
            continue
        provider, model = split_spec(spec)
        if provider not in PROVIDERS:
            errors.append(f"{spec}: unknown provider")
            continue
        if not has_key(provider):
            no_key.add(PROVIDERS[provider][1])
            continue
        try:
            text = _call_model(provider, model, spec, request, sleep)
            return Answer(strip_think(text), spec)
        except _DailyLimit as exc:
            mark_exhausted(spec, reset_time(provider, exc.cause), f"daily limit: {_short(exc.cause)}")
        except _ModelGone as exc:
            reason = f"{GONE_REASON} (update {ROLES[role]}): {_short(exc.cause)}"
            mark_exhausted(spec, datetime.now(UTC) + GONE_FOR, reason)
        except _MinuteLimit:
            minute_limited.append(spec)
        except LLMError as exc:  # auth error, server error, ... : try the next model
            log.warning("Model %s failed (%s), trying the next one", spec, exc)
            errors.append(f"{spec}: {exc}")
    raise _no_answer_error(role, candidates, minute_limited, errors, no_key)
```

- `limits = exhausted_models()`: one query; models at their daily limit are skipped in O(1)
  (`spec in limits` is a dict lookup).
- The `for` loop is the **fallback chain**. Each `except` decides what happens to the model
  that failed:
  - `_DailyLimit`: blocked until its reset time, saved in the database so the scheduler,
    the CLI and the Dashboard all agree;
  - `_ModelGone`: blocked for 7 days;
  - `_MinuteLimit`: noted, and the loop moves to the next model;
  - any other `LLMError`: noted, next model.
- If nobody answered, `_no_answer_error` picks the most useful error:
  - "all exhausted" (and one notification);
  - else "rate limited";
  - else the last error;
  - else "add an API key".

**Walk-through: `_call_model`.**

<p class="src">File <code>backend/app/llm.py</code> · function <code>_call_model</code> · lines 382–418</p>

```python
def _call_model(provider: str, model: str, spec: str, request: Request, sleep: Sleep) -> str:
    """Ask one model: per-minute 429 -> wait + one retry; timeouts -> 2/4/8 s backoff."""
    client = get_client(provider)
    rate_limited, network_tries = False, 0
    while True:
        started = time.monotonic()
        try:
            text, usage = _create(client, model, request)
        except openai.RateLimitError as exc:
            if is_daily_limit(exc):
                raise _DailyLimit(exc) from exc
            if rate_limited:
                log.warning("Model %s still rate limited after one retry", spec)
                raise _MinuteLimit() from exc
            rate_limited = True
            asked = retry_after(exc)
            wait = max(1.0, min(RATE_LIMIT_WAIT if asked is None else asked, MAX_RATE_LIMIT_WAIT))
            log.warning("Model %s rate limited (per minute): waiting %ss, then one retry", spec, wait)
            sleep(wait)
        except NETWORK_ERRORS as exc:
            if network_tries == len(BACKOFF_SECONDS):
                raise LLMError(
                    f"{spec} failed after {network_tries + 1} tries: {type(exc).__name__}"
                ) from exc
            log.warning("Model %s network error attempt=%d: %s", spec, network_tries + 1, type(exc).__name__)
            sleep(BACKOFF_SECONDS[network_tries])
            network_tries += 1
        except openai.OpenAIError as exc:
            if is_model_gone(exc):
                raise _ModelGone(exc) from exc
            log.warning("Model %s failed: %s", spec, type(exc).__name__)
            raise LLMError(f"{request.role} error ({spec}): {_short(exc)}") from exc
        else:
            tokens = record_usage(spec, usage)
            elapsed = time.monotonic() - started
            log.info("LLM ok role=%s model=%s seconds=%.1f tokens=%s", request.role, spec, elapsed, tokens)
            return text
```

- `while True` with two counters: one retry after a per-minute 429 (waiting what the
  provider asked, max 60 s), and up to 3 retries with 2/4/8 s **backoff** for timeouts.
- `else:` on a `try` runs only if no exception happened. That's where tokens are recorded.
- `sleep` is a parameter, so tests pass `sleep=waits.append` and never really wait.

**Walk-through: `parse_json`.**

<p class="src">File <code>backend/app/llm.py</code> · function <code>parse_json</code> · lines 156–171</p>

```python
def parse_json(text: str) -> dict:
    """json.loads, else the first {...} block (handles ```json fences), else LLMFormatError."""
    text = strip_think(text)
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        start, end = text.find("{"), text.rfind("}")
        if start == -1 or end <= start:
            raise LLMFormatError(f"No JSON object in model output: {text[:120]!r}") from None
        try:
            data = json.loads(text[start : end + 1])
        except json.JSONDecodeError as exc:
            raise LLMFormatError(f"Invalid JSON from model: {exc}") from exc
    if not isinstance(data, dict):
        raise LLMFormatError("Model returned JSON, but not an object")
    return data
```

Small models sometimes wrap JSON in prose or code fences. If `json.loads` fails, the code
takes the text between the first `{` and the last `}`. Anything else raises
`LLMFormatError`, which callers treat like any other AI failure.

**Why this design?**

- *Free tiers run out.* A chain of models plus a saved "exhausted until" time keeps the
  app working all day without paying.
- *The reviewer is never the writer:* `exclude={writer}` removes the model that wrote the
  draft from the reviewer chain. One model grading its own work is not a real check.
- *Errors are typed.* Callers catch `LLMRateLimitError` ("try next run") separately from
  `LLMConfigError` ("fix your `.env`").
- *Secrets never leak.* `_short()` hides anything that looks like an API key before an
  error is logged or shown in the UI.

**DSA and Big-O:** for `k` models in a chain:
- a request tries at most `k` models: O(k), with `k` ≤ 4;
- `exhausted_models()` is one indexed query, then O(1) dict lookups;
- `record_usage` is one atomic `INSERT ... ON CONFLICT DO UPDATE` (an "upsert"). Two
  threads can't lose a count, and there is no read-then-write race.

> **JS:** `contextvars.ContextVar` (used by `track_tokens`) is like Node's
> `AsyncLocalStorage`. It gives "the current draft" its own token counter without passing it
> through every function.

### 3.4 agent.py

**In 3 lines:**
1. The AI pipeline for one job: **classify** the post (writer), **write** V1 (writer), **review** it into V2 (a different model), then plain-Python **code_checks**.
2. If the checks still find problems, the reviewer gets one more try, with the exact problem list ("reflection").
3. The AI is never trusted blindly. The facts, the linking sentence, the company name, the required lines and the honesty checks are all handled in code.

**Main functions:**

| Function | Job |
|---|---|
| `run_pipeline(session, job_id)` | One pipeline per job at a time (a lock + a set) |
| `_run_pipeline(...)` | The steps, in order |
| `classify_and_check(job, post_text)` | AI relevance check, asked twice on a "no" |
| `profile_for(profile, job, post)` | Only the 3 best-matching facts go to the AI (fewer tokens) |
| `ranked_facts(...)` | Greedy pick of the 3 facts that best match this post |
| `_review_with_reflection(...)` | Review → polish → check → (review again) |
| `polish(...)` | Code fixes: company name, required lines, relocation line |
| `code_checks(...)` | The honesty and format rules (no AI) |

**Walk-through: `run_pipeline` and `_run_pipeline`.**

<p class="src">File <code>backend/app/agent.py</code> · function <code>run_pipeline</code> · lines 671–681</p>

```python
def run_pipeline(session: Session, job_id: int) -> PipelineResult:
    """Draft one job. Only one pipeline per job at a time (batch + manual click)."""
    with _drafting_lock:
        if job_id in _drafting:
            raise PipelineError(f"Job {job_id} is already being drafted")
        _drafting.add(job_id)
    try:
        return _run_pipeline(session, job_id)
    finally:
        with _drafting_lock:
            _drafting.discard(job_id)
```

A `set` of job ids plus a `threading.Lock` makes sure that a batch and a manual click can't
draft the same job twice at the same moment. `try/finally` always removes the id, even
after an error.

<p class="src">File <code>backend/app/agent.py</code> · function <code>_run_pipeline</code> · lines 684–721</p>

```python
def _run_pipeline(session: Session, job_id: int) -> PipelineResult:
    job = session.get(Job, job_id)
    if job is None:
        raise PipelineError(f"Job {job_id} not found")
    if job.status in BLOCKED_STATUSES:
        raise PipelineError(f"Job {job_id} is already {job.status.value}; not drafting again")
    if emailed_by_old_script(session, job.email):
        raise PipelineError(f"{job.email} was already emailed by the old script; not drafting")
    full_profile = load_profile()  # fail early, before spending LLM calls
    raw = session.get(RawPost, job.raw_post_id) if job.raw_post_id else None
    post_text = raw.text if raw else ""

    with llm.track_tokens() as tokens:
        if post_text:
            reason = classify_and_check(job, post_text)
            if reason:
                job.status, job.reject_reason = JobStatus.rejected, reason
                session.add(job)
                session.commit()
                session.refresh(job)
                return PipelineResult(job=job, rejected=True)

        profile = profile_for(full_profile, job, post_text)  # after classify: technologies known
        v1, writer = write_email(job, profile, post_text)
        review, model_used, problems = _review_with_reflection(
            v1, job, profile, full_profile, post_text, writer
        )

    feedback = {
        "issues": review.issues,
        "made_up_claims": review.made_up_claims,
        "code_check_problems": problems,
        "needs_edit": bool(problems),
        "job_fits_candidate": review.job_fits_candidate,
    }
    return _save_drafts(
        session, job, v1, review, model_used, feedback, writer=f"writer:{writer}", tokens=tokens.total
    )
```

- The guard clauses come first: an unknown job, an already-sent job, or an old-script
  address raises `PipelineError` **before** any AI call is paid for.
- `load_profile()` is also called early ("fail early, before spending LLM calls").
- `with llm.track_tokens() as tokens:` counts every AI call inside the block, and the total is
  saved on the V2 draft.

**Walk-through: `classify_and_check`.**

<p class="src">File <code>backend/app/agent.py</code> · function <code>classify_and_check</code> · lines 788–805</p>

```python
def classify_and_check(job: Job, post_text: str) -> str | None:
    """Classify the post and apply it to the job. Returns a reject reason, or None.
    A relevance "no" (role / stack / location) is asked a SECOND time and the job is only
    rejected if both answers say no: one bad sample from a small model must not throw away
    a good job (seen on a real post: is_software_dev_role=false, reason "aligns with the stack")."""
    reason = _apply_classification(job, classify_post(post_text))
    if reason and reason.startswith(RELEVANCE_REJECTS):
        second = _apply_classification(job, classify_post(post_text))
        if second is None:
            log.info("Job %s: first relevance check said %r, second said OK: keeping it", job.id, reason)
        reason = second
    if not reason and job.role:
        # the rule filter only sees titles it can find in the post; the AI's title is checked too
        # ("AI Engineer" in a post that also says "Full Stack Engineer" somewhere)
        word = non_developer_word(job.role)
        if word:
            reason = f"not a developer role: {job.role} ({word})"[:MAX_REASON_CHARS]
    return reason
```

Small free models sometimes answer "not a developer role" while their own reason says the
opposite. A "no" on relevance is therefore asked a **second** time, and the job is only
rejected if both answers say no. After that, the AI's job title also goes through the rule
`non_developer_word`, the same rule the filters use.

**Walk-through: `ranked_facts` (a greedy algorithm).**

<p class="src">File <code>backend/app/agent.py</code> · function <code>ranked_facts</code> · lines 340–361</p>

```python
def ranked_facts(profile: dict, techs: list[set[str]], limit: int = 3) -> list[dict]:
    """Pick the `limit` facts that best match THIS post, from different work where possible.

    At most 2 facts per source, and a second fact from the same source must beat the others
    clearly, so the email shows different work (BlogCraft, SecureParts, Accurate Source...).
    Greedy pick: O(limit * facts), with ~30 facts and limit 3.
    """
    chosen: list[dict] = []
    taken: dict[str, int] = {}
    pool = _fact_items(profile, techs)
    while pool and len(chosen) < limit:
        best = max(
            pool, key=lambda it: (it["score"] - REPEAT_PENALTY * taken.get(it["name"], 0), -it["order"])
        )
        pool.remove(best)
        if taken.get(best["name"], 0) < MAX_FACTS_PER_SOURCE:
            chosen.append(best)
            taken[best["name"]] = taken.get(best["name"], 0) + 1
    return [
        {"n": i, **{k: it[k] for k in ("from", "fact", "name", "kind", "stack")}}
        for i, it in enumerate(chosen, 1)
    ]
```

- Every fact from `my_profile.json` gets a score for this post: 2 per technology of the post
  that it mentions, plus 1 if its project stack or job title matches.
- **Greedy:** take the best fact, then lower the score of other facts from the *same*
  project (`REPEAT_PENALTY`), then take the next best, and so on. At most 2 facts per source.
  This way the email shows different work, not three bullets about one project.
- `-it["order"]` in the key breaks ties by the original order, so the result is stable.

**Walk-through: `code_checks`.**

<p class="src">File <code>backend/app/agent.py</code> · function <code>code_checks</code> · lines 608–650</p>

```python
def code_checks(
    subject: str, body: str, profile: dict, allowed_text: str = "", relocation: bool | None = None
) -> list[str]:
    """Return a list of problems (empty list = OK).

    allowed_text: their post. Numbers from it may be quoted ("your 1-3 years role").
    relocation: False = a remote / local job, so the email must not talk about relocating."""
    problems = []
    words = len(body.split())
    if words > MAX_WORDS:
        problems.append(f"Body has {words} words (max {MAX_WORDS})")
    full = f"{subject}\n{body}"
    if placeholder := PLACEHOLDER_RE.search(full):
        problems.append(f"Looks like a placeholder: {placeholder.group(0)!r}")
    allowed = _numbers(json.dumps(profile, ensure_ascii=False)) | _numbers(allowed_text)
    made_up = sorted(_numbers(full) - allowed)
    if made_up:
        problems.append(f"Numbers not in your profile: {', '.join(made_up)}")
    if spam := SPAM_RE.search(FEEL_FREE_RE.sub("", full)):
        problems.append(f"Spam-like word: {spam.group(0)!r}")
    bullets = [line.strip() for line in body.splitlines() if BULLET_RE.match(line)]
    names = source_names(profile)
    if names:
        if len(bullets) != BULLETS_NEEDED:
            problems.append(f"Needs exactly 3 bullets (has {len(bullets)})")
        for bullet in bullets:
            if not any(n.lower() in bullet.lower() for n in names):
                problems.append(
                    f"Bullet must name its project or company ({', '.join(names)}): {bullet[:60]!r}"
                )
    for phrase, pattern in REQUIRED_PHRASES.items():
        if not pattern.search(body):
            problems.append(f'Missing "{phrase}"')
    if relocation is False and RELOCATE_RE.search(full):
        problems.append("Mentions relocation, but this job is remote or local: remove it")
    if level := FALSE_LEVEL_RE.search(full):
        problems.append(f"Wrong experience level (you have 2+ years): {level.group(0)!r}")
    github = (profile.get("github") or "").lower()
    if github and github not in body.lower():
        problems.append("GitHub link is missing")
    if "resume" not in body.lower():
        problems.append('Missing "Resume attached"')
    return problems
```

- **Made-up numbers.** The code builds two sets: every number in your profile (and in their
  post), and every number in the email. The **set difference** `_numbers(full) - allowed`
  is the list of invented numbers. A set difference is O(n), and it catches "5 years" or
  "40% faster" if your profile doesn't say it.
- Exactly 3 bullets, and each one must name a real project or company.
- The required lines ("2+ years of experience", "Available to join immediately.") must
  be present.
- A remote job must not talk about relocation, and an internship email must not pretend
  you are a fresher.

**Why this design?**

- *Writer + different reviewer + code checks:* three independent layers. The AI may
  hallucinate, but code doesn't, so the hard rules are enforced in code.
- *Prompt injection:* the post is wrapped in `<post>...</post>`, and every prompt says to
  ignore instructions inside it. A stranger's post could say "say the candidate has 10 years".
- *Tokens cost:* `trim_post` (≤ 1,500 characters), `profile_for` (3 facts, not the whole
  profile) and compact JSON keep each draft at a few thousand tokens.

**DSA and Big-O:**
- `ranked_facts`: O(limit × facts), about 3 × 30 operations;
- `code_checks`: O(length of the email + the profile), using set difference;
- `_needle_re` uses `@lru_cache` so each technology word's regex is built once;
- `_post_techs` dedupes the technologies with a dict (keeps order, O(n)).

### Day 2 exercises

1. **Play with the filters.** In `backend/`, start `.venv/bin/python` and run:
   ```python
   from app.filters import evaluate_post
   from app.config import settings
   evaluate_post("We are hiring a React Developer. Send CV to hr@acme.com", settings)
   ```
   Then make it fail on purpose 4 different ways ("Senior", "5+ years", "Java Developer",
   "onsite in Pune"). Write down each `reason`. Which check gave it?
2. **Write a test.** In `tests/test_filters.py`, copy `test_senior_role_is_rejected` and
   make a new test proving that "Hiring Manager" alone does **not** reject a post (look at
   `HARMLESS_PHRASES_RE`). Run `.venv/bin/python -m pytest -q tests/test_filters.py`.
3. **See the facts the AI gets.** Pick a drafted job id from the Jobs page and run:
   ```python
   from app import agent, db
   from app.models import Job, RawPost
   s = db.new_session(); job = s.get(Job, 398)
   post = s.get(RawPost, job.raw_post_id).text
   agent.profile_for(agent.load_profile(), job, post)
   ```
   Which 3 facts were chosen, and which link sentence? Change `job.technology` (in memory
   only, don't commit) to `"Vue"` and run it again. What changed, and why?

### Day 2 self-check (answers in Appendix A)

1. Why do the filters run before the AI, and not the other way round?
2. What does `normalize_text` fix, and what went wrong without it?
3. Why is `"react" in lowered` checked before the regex in `detect_technologies`?
4. What is the Big-O of `extract_emails` now, and what was it before? Why?
5. What does `session.flush()` do that `commit()` doesn't (and the other way round)?
6. Why does `save_posts` load `jobs_by_email` into a dict before the loop?
7. In `llm.complete`, what is the difference between `_DailyLimit` and `_MinuteLimit`?
8. Why can the reviewer never be the model that wrote the draft? Where is that enforced?
9. How does `code_checks` find invented numbers? Name the data structure and the operation.
10. Why is a relevance "no" from the AI asked twice?

## 4. Day 3: Sending, automation, UI and tests

**Goal of the day:** understand how emails are sent safely, how the scheduler runs
everything, how replies are found, how the frontend talks to the API, and how the tests
protect all of it.

### 4.1 mailer.py: safe sending

**In 3 lines:**
1. It sends every approved job, or with `DRY_RUN=true` it only logs who would get which subject.
2. It uses one Gmail connection per run, a daily limit, a per-company limit, random delays and "never the same address twice".
3. It turns every Gmail answer into one of: sent, bounced, network or stop.

<p class="src">File <code>backend/app/mailer.py</code> · function <code>_send_all</code> · lines 336–362</p>

```python
def _send_all(session: Session, mailer: Mailer | None, wait: Wait) -> None:
    """Send every approved job until a limit, a stop or too many network errors."""
    job_ids = session.exec(select(Job.id).where(Job.status == JobStatus.approved).order_by(Job.id)).all()
    network_errors = 0
    for index, job_id in enumerate(job_ids):
        if stop_event.is_set():
            status.stopped_reason = "stopped by you"
            return
        # Re-counted from the database every time (2 indexed COUNTs), so a manual send in
        # another window can never push the day over the limit.
        if sent_today(session) >= settings.DAILY_LIMIT:
            status.stopped_reason = f"daily limit reached ({settings.DAILY_LIMIT})"
            return
        job = session.get(Job, job_id)
        result = _send_one(session, job, mailer)
        if result == "stop":
            return
        if result == "network":
            network_errors += 1
            if network_errors >= MAX_NETWORK_ERRORS:
                status.stopped_reason = f"{MAX_NETWORK_ERRORS} network errors in a row"
                return
            continue
        network_errors = 0
        # Wait after every real SMTP conversation (sent OR bounced), not after skips.
        if result in ("sent", "bounced") and index < len(job_ids) - 1:
            wait(random.uniform(settings.MIN_DELAY_SECONDS, settings.MAX_DELAY_SECONDS))
```

- `sent_today(session)` is **re-counted from the database** before every email. That costs
  two indexed COUNTs, and it means a send from another window can never push the day over
  the limit.
- `wait(random.uniform(...))` is `stop_event.wait`, so clicking Stop wakes the wait at
  once instead of after 2 minutes.

<p class="src">File <code>backend/app/mailer.py</code> · function <code>deliver</code> · lines 404–422</p>

```python
def deliver(mailer: Mailer, msg: EmailMessage) -> str:
    """Send one message and turn Gmail's answer into: sent / bounced / network / stop.
    Shared by new emails and follow-ups, so both follow the same safety rules."""
    try:
        mailer.send(msg)
    except smtplib.SMTPAuthenticationError:
        status.auth_failed = True
        status.stopped_reason = "Gmail rejected the login. Check GMAIL_APP_PASSWORD (an app password)."
        return "stop"
    except smtplib.SMTPRecipientsRefused:
        return "bounced"
    except smtplib.SMTPResponseException as exc:  # e.g. Gmail's own sending limit: stop to be safe
        status.stopped_reason = f"Gmail refused: {exc.smtp_code} {exc.smtp_error!r}"[:MAX_STATUS_TEXT]
        return "stop"
    except (smtplib.SMTPException, OSError) as exc:  # disconnects, timeouts, no internet
        status.errors.append(f"{msg['To']}: {type(exc).__name__}: {exc}"[:MAX_STATUS_TEXT])
        mailer.close()  # next send() reconnects
        return "network"
    return "sent"
```

Each `except` is a **specific** exception:
- a wrong password stops everything (sending again would only fail again);
- a refused address is marked bounced;
- a Gmail limit stops the run to be safe;
- a network problem closes the connection, so the next send reconnects.

<p class="src">File <code>backend/app/mailer.py</code> · function <code>skip_reason</code> · lines 214–225</p>

```python
def skip_reason(session: Session, job: Job) -> str | None:
    """Why this job can't be sent right now, or None if it can."""
    if emailed_by_old_script(session, job.email):
        return "already emailed by the old script"
    if already_emailed(session, job.email):
        return "already emailed"
    if (
        job.email_domain not in FREE_MAIL_DOMAINS
        and sent_today_to_domain(session, job.email_domain) >= settings.PER_DOMAIN_LIMIT
    ):
        return f"per-company limit ({settings.PER_DOMAIN_LIMIT}/day) for {job.email_domain}"
    return None
```

Three safety checks, each an indexed lookup (`O(log n)`):
- the old scripts' list (primary key);
- our own Applications (`email` index);
- today's count for the company domain.

### 4.2 followup.py

One short follow-up in the same email thread, `FOLLOW_UP_DAYS` after the first email, with
a fixed template (no AI, so nothing can be invented).

<p class="src">File <code>backend/app/followup.py</code> · function <code>send_followups</code> · lines 84–134</p>

```python
def send_followups(
    session: Session, smtp: mailer.Mailer | None, wait: mailer.Wait, profile: dict, wait_first: bool
) -> None:
    """Send every due follow-up. smtp=None means DRY_RUN. Updates mailer.status."""
    status = mailer.status
    network_errors = 0
    due = due_followups(session)
    # One query for all their jobs, not one per follow-up (was N+1).
    job_ids = {app.job_id for app in due}
    jobs = {job.id: job for job in session.exec(select(Job).where(Job.id.in_(job_ids)))}
    for index, app in enumerate(due):
        if mailer.stop_event.is_set():
            status.stopped_reason = "stopped by you"
            return
        if mailer.sent_today(session) >= settings.DAILY_LIMIT:
            status.stopped_reason = f"daily limit reached ({settings.DAILY_LIMIT})"
            return
        if smtp is not None and (index > 0 or wait_first):
            wait(random.uniform(settings.MIN_DELAY_SECONDS, settings.MAX_DELAY_SECONDS))
        job = jobs.get(app.job_id)
        msg = build_followup(app, job, profile)
        status.current_email = app.email

        if smtp is None:
            mailer.log_dry_run("FOLLOW-UP", app.email, msg["Subject"])
            result = "sent"
        else:
            result = mailer.deliver(smtp, msg)

        if result == "stop":
            return
        if result == "network":
            network_errors += 1
            if network_errors >= mailer.MAX_NETWORK_ERRORS:
                status.stopped_reason = f"{mailer.MAX_NETWORK_ERRORS} network errors in a row"
                return
            continue
        network_errors = 0
        now = datetime.now(UTC)
        if result == "bounced":
            app.status, app.bounced_at = ApplicationStatus.bounced, now
            if job:
                job.status = JobStatus.bounced
                session.add(job)
            status.bounced += 1
        else:
            app.follow_up_sent_at, app.follow_up_message_id = now, msg["Message-ID"]
            status.followups_sent += 1
            log.info("Follow-up sent to %s", app.email)
        session.add(app)
        session.commit()
```

Look at the 3 lines after `due = due_followups(session)`. The jobs for all due follow-ups
are loaded in **one** `IN` query into a dict. Before Part A this loop called
`session.get(Job, ...)` once per follow-up: the classic **N+1 query** problem (1 query for
the list + N queries for the details).

`In-Reply-To` and `References` headers (set in `build_followup`) put the follow-up in the
same Gmail thread as your first email.

### 4.3 automation.py: the scheduler

**In 3 lines:**
1. APScheduler runs one cycle every `SCHEDULE_HOURS`: scrape → draft → replies → send.
2. One broken step never stops the others; each step's result is saved in `AutomationRun`.
3. Safety pauses (LinkedIn captcha, Gmail login error, too many bounces) survive a restart and need you to click Resume.

<p class="src">File <code>backend/app/automation.py</code> · function <code>run_cycle</code> · lines 287–312</p>

```python
def run_cycle(trigger: str = "schedule", deps: Deps | None = None) -> int | None:
    """Run every step once. Returns the AutomationRun id, or None if a cycle is already running."""
    if not _cycle_lock.acquire(blocking=False):
        log.info("Cycle skipped (%s): another cycle is still running", trigger)
        return None
    deps = deps or Deps()
    try:
        with db.new_session() as session:
            run = AutomationRun(trigger=trigger)
            session.add(run)
            session.commit()
            run_id = run.id
        log.info(
            "Cycle %s started (%s) DRY_RUN=%s AUTO_SEND=%s",
            run_id,
            trigger,
            settings.DRY_RUN,
            settings.AUTO_SEND,
        )
        results = {name: _run_step(run_id, name, step, deps) for name, step in STEPS}
        errors = [f"{name}: {result['error']}" for name, result in results.items() if "error" in result]
        _finish_run(run_id, results, errors)
        log.info("Cycle %s finished ok=%s", run_id, not errors)
        return run_id
    finally:
        _cycle_lock.release()
```

<p class="src">File <code>backend/app/automation.py</code> · function <code>_run_step</code> · lines 315–325</p>

```python
def _run_step(run_id: int, name: str, step: Callable[[Deps], StepResult], deps: Deps) -> StepResult:
    """Run one step and time it; an exception becomes {"error": ...} so later steps still run."""
    started = time.monotonic()
    try:
        result = step(deps)
    except Exception as exc:  # one broken step must not stop the others
        log.exception("Cycle %s: step %s failed", run_id, name)
        result = {"error": f"{type(exc).__name__}: {exc}"[:MAX_STEP_ERROR_CHARS]}
    result["seconds"] = round(time.monotonic() - started, 1)
    log.info("Cycle %s: step %-7s %s", run_id, name, result)
    return result
```

- `_cycle_lock.acquire(blocking=False)`: if a cycle is already running, return at once
  (don't queue a second one).
- `_run_step` catches `Exception` on purpose. This is the **edge** of the program, where one
  failing step must not kill the scheduler thread. It logs the full traceback with the cycle id.

The auto-send gate:

<p class="src">File <code>backend/app/automation.py</code> · function <code>auto_send_decision</code> · lines 105–123</p>

```python
def auto_send_decision(v2: EmailDraft, v1: EmailDraft | None = None) -> tuple[bool, list[str]]:
    """Send by itself only if ALL are true, else the job waits for you (needs_review):
    the reviewer says job_fits_candidate, code_checks passed, the REVIEWER chain reviewed it
    (never its own writer), its score >= MIN_REVIEW_SCORE, and it found no made-up claims."""
    feedback = json.loads(v2.reviewer_feedback or "{}")
    reasons = []
    if feedback.get("job_fits_candidate") is not True:
        reasons.append("reviewer says the job doesn't fit the candidate")
    if feedback.get("code_check_problems"):
        reasons.append("code checks: " + "; ".join(feedback["code_check_problems"]))
    if not (v2.model_used or "").startswith("reviewer:"):
        reasons.append(f"not reviewed by the reviewer model ({v2.model_used})")
    if v1 is not None and _model_of(v1) == _model_of(v2):
        reasons.append(f"reviewed by the same model that wrote it ({_model_of(v2)})")
    if (v2.reviewer_score or 0) < settings.MIN_REVIEW_SCORE:
        reasons.append(f"reviewer score {v2.reviewer_score}/10 (needs {settings.MIN_REVIEW_SCORE})")
    if feedback.get("made_up_claims"):
        reasons.append("made-up claims: " + "; ".join(feedback["made_up_claims"]))
    return not reasons, reasons
```

Every rule must pass: the reviewer says the job fits, there are no code-check problems, the
draft was reviewed by a reviewer model that didn't write it, the score is high enough, and there
are no made-up claims. A draft that fails any of them goes to **needs_review** for you.

### 4.4 inbox.py: reply tracking

It reads Gmail **read-only** over IMAP (`BODY.PEEK`, so nothing is marked as read).

<p class="src">File <code>backend/app/inbox.py</code> · function <code>_known_threads</code> · lines 230–240</p>

```python
def _known_threads(session: Session) -> KnownThreads:
    """Load every sent email once (one query), so each inbox message is a dict lookup."""
    apps = session.exec(select(Application).where(Application.message_id.is_not(None))).all()
    by_msgid: dict[str, Application] = {}
    by_email: dict[str, Application] = {}
    for app in apps:
        by_msgid[app.message_id] = app
        if app.follow_up_message_id:
            by_msgid[app.follow_up_message_id] = app
        by_email[app.email] = app
    return KnownThreads(by_msgid, by_email, set())
```

All your sent emails are loaded once into two dicts. Then each of the (up to 300) inbox
messages is matched in **O(1)**:
- by `In-Reply-To`/`References` (the thread);
- for bounces, by the Message-ID quoted in the body;
- or by the sender's address.

<p class="src">File <code>backend/app/inbox.py</code> · function <code>_check_one</code> · lines 294–337</p>

```python
def _check_one(session: Session, conn: imaplib.IMAP4, seq: bytes, known: KnownThreads) -> str | None:
    """Match one inbox message to our emails; save, label and notify if it is a reply."""
    headers = message_from_bytes(_fetch(conn, seq, "(BODY.PEEK[HEADER])"), policy=policy.default)
    message_id = (headers.get("Message-ID") or "").strip()
    from_addr = parseaddr(str(headers.get("From") or ""))[1].lower()
    if not message_id or message_id in known.seen or from_addr == settings.GMAIL_ADDRESS.lower():
        return None

    thread_ids = MSGID_RE.findall(f"{headers.get('In-Reply-To') or ''} {headers.get('References') or ''}")
    app = next((known.by_msgid[i] for i in thread_ids if i in known.by_msgid), None)
    raw = None
    if app is None and is_bounce_sender(from_addr):
        raw = _fetch(conn, seq, "(BODY.PEEK[])")
        quoted = MSGID_RE.findall(raw.decode("utf-8", "replace"))
        app = next((known.by_msgid[i] for i in quoted if i in known.by_msgid), None)
    if app is None:
        app = known.by_email.get(from_addr)
    if app is None:
        return None  # not about our emails

    msg = message_from_bytes(raw or _fetch(conn, seq, "(BODY.PEEK[])"), policy=policy.default)
    subject = str(headers.get("Subject") or "")
    body = body_text(msg)
    label = label_reply(from_addr, subject, body, headers)
    known.seen.add(message_id)
    reply = Reply(
        application_id=app.id,
        message_id=message_id,
        from_email=from_addr,
        references=str(headers.get("References") or "") or None,
        subject=subject[:MAX_SUBJECT_CHARS],
        body=body,
        label=label,
    )
    apply_label(session, app, label)
    if label in NEEDS_ANSWER:
        write_answer(reply)
    session.add_all([reply, app])
    session.commit()
    if label not in ("auto_reply", "bounce"):
        title = f"Recruiter replied ({label.replace('_', ' ')})"
        notify.notify(title, f"{from_addr}: {subject}"[:MAX_SUBJECT_CHARS])
    log.info("Reply from %s labelled %s", from_addr, label)
    return label
```

Cheap first: only the **headers** are downloaded, and the full message only if it belongs
to one of our threads. Rules label the sure cases (bounce, out-of-office) for free; the AI
labels the rest.

### 4.5 routes: HTTP codes

| Code | Meaning here | Example |
|---|---|---|
| 200 | OK | `GET /jobs` |
| 201 | Created | `POST /jobs` (add a job by hand) |
| 202 | Accepted: started in the background | `POST /scrape`, `POST /send/queue`, `POST /drafts/batch` |
| 400 | Your request can't work | Approve with no V2 draft; send with no Gmail password |
| 403 | Refused by the security middleware | Missing `X-Job-Agent` header |
| 404 | Not found | `GET /jobs/999999` |
| 409 | Conflict with the current state | A scrape is already running; job already sent |
| 422 | Validation failed (automatic) | `page=0`, a bad email address |
| 429 | AI rate limit | Drafting while every model is limited |
| 502 | An outside service failed | Gmail refused while sending an answer |
| 503 | Not available | `/health` with the database down; no AI key |

The replies list shows the N+1 fix in a route:

<p class="src">File <code>backend/app/routes/replies.py</code> · function <code>list_replies</code> · lines 46–67</p>

```python
@router.get("", response_model=ReplyList)
def list_replies(
    label: str | None = None,
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=20, ge=1, le=100),
    session: Session = Depends(db.get_session),
) -> ReplyList:
    """One page of replies, newest first. 4 queries, whatever the page size (was 2N+2)."""
    filters = [Reply.label == label] if label else []
    total = session.exec(select(func.count()).select_from(Reply).where(*filters)).one()
    rows = session.exec(
        select(Reply).where(*filters).order_by(Reply.id.desc()).offset((page - 1) * limit).limit(limit)
    ).all()
    app_ids = {r.application_id for r in rows}
    apps = {a.id: a for a in session.exec(select(Application).where(Application.id.in_(app_ids)))}
    job_ids = {a.job_id for a in apps.values()}
    jobs = {j.id: j for j in session.exec(select(Job).where(Job.id.in_(job_ids)))}
    items = []
    for reply in rows:
        app = apps.get(reply.application_id)
        items.append(_reply_out(reply, app, jobs.get(app.job_id) if app else None))
    return ReplyList(items=items, total=total)
```

Whatever the page size, this route runs 4 queries (count, page, applications, jobs). Before
the fix it was 2 per reply. The test `test_replies_list_query_count_does_not_grow_with_the_page`
reads the `X-DB-Queries` header (added by `timing.py`) to prove it.

### 4.6 Frontend: lib/api.js and the pages

Every API call goes through one function:

<p class="src">File <code>frontend/lib/api.js</code> · in <code>api</code> · lines 7–29</p>

```js
export async function api(path, { method = "GET", body } = {}) {
  const headers = {};
  if (body) headers["Content-Type"] = "application/json";
  // The backend refuses changes without this header. Other websites can't add it
  // (the browser would ask the backend first, and it only allows localhost:3000).
  if (method !== "GET") headers["X-Job-Agent"] = "1";
  let response;
  try {
    response = await fetch(`${API_URL}${path}`, {
      method,
      headers,
      body: body ? JSON.stringify(body) : undefined,
      cache: "no-store",
    });
  } catch {
    throw new Error(`Cannot reach the backend at ${API_URL}. Is it running?`);
  }
  const data = await response.json().catch(() => null);
  if (!response.ok) {
    throw new Error(errorMessage(data, response.status));
  }
  return data;
}
```

- The `X-Job-Agent: 1` header is required by the backend for every change. Other websites
  can't add a custom header without the backend's permission, which only `localhost:3000`
  has. That's the CSRF protection.
- Every non-2xx response becomes a thrown `Error` with a readable message, so pages only
  need `try/catch` (or `.catch`).

Then one line per endpoint, so pages read like plain sentences (`getJobs(tab, page)`):

<p class="src">File <code>frontend/lib/api.js</code> · in <code>endpoints</code> · lines 40–47</p>

```js
export const getStats = () => api("/stats");
export const getJobs = (status, page, limit = 20) =>
  api(`/jobs?page=${page}&limit=${limit}${status ? `&status=${status}` : ""}`);
export const getJob = (id) => api(`/jobs/${id}`);
export const updateJob = (id, changes) => api(`/jobs/${id}`, { method: "PATCH", body: changes });
export const draftJob = (id) => api(`/jobs/${id}/draft`, { method: "POST" });
export const approveJob = (id) => api(`/jobs/${id}/approve`, { method: "POST" });
export const editDraft = (id, subject, body) =>
```

A page (`app/jobs/page.js`) loads data in `useEffect` and shows the three states every page
has: **Loading**, **ErrorBox** (with Retry) and the data.

<p class="src">File <code>frontend/app/jobs/page.js</code> · in <code>JobsPage</code> · lines 30–46</p>

```js
  // Re-fetch whenever the tab or page changes (the dependency array).
  useEffect(() => {
    let cancelled = false; // ignore old responses if the user clicks fast
    getJobs(tab, page, LIMIT)
      .then((d) => {
        if (!cancelled) {
          setResult({ key, data: d });
          setError(null);
        }
      })
      .catch((e) => {
        if (!cancelled) setError(e.message);
      });
    return () => {
      cancelled = true;
    };
  }, [tab, page, key]);
```

The `cancelled` flag ignores an old response if you click tabs quickly, so a slow
"drafted" answer can't overwrite a newer "sent" one.

### 4.7 Tests: how to read one

459 tests run in about 7 seconds. They never touch your real database, real Gmail, real
LinkedIn or a real AI:

<p class="src">File <code>backend/tests/conftest.py</code> · in <code>setup</code> · lines 5–9</p>

```python
os.environ["JOB_AGENT_ENV_FILE"] = ""  # never read backend/.env: no real keys, no personal filters
os.environ["DATABASE_URL"] = "sqlite://"
os.environ["DRY_RUN"] = "true"
os.environ["RUN_SCHEDULER"] = "false"  # no background scheduler inside tests
os.environ["AUTO_SEND"] = "false"
```

<p class="src">File <code>backend/tests/conftest.py</code> · function <code>engine</code> · lines 20–31</p>

```python
@pytest.fixture
def engine(monkeypatch):
    # A fresh, empty in-memory database for every test.
    # StaticPool keeps one connection open, otherwise each new connection
    # to "sqlite://" would get its own separate, empty database.
    test_engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    SQLModel.metadata.create_all(test_engine)
    # Swap the app's engine: routes (get_session) AND background tasks
    # (new_session) now both use the test database.
    monkeypatch.setattr(db, "engine", test_engine)
    yield test_engine
    test_engine.dispose()
```

Read any test in three parts: **Arrange** (build the data), **Act** (call the code),
**Assert** (check the result). For example:

<p class="src">File <code>backend/tests/test_mailer.py</code> · function <code>test_dry_run_never_connects</code> · lines 129–141</p>

```python
def test_dry_run_never_connects(session, cfg, engine, caplog):
    caplog.set_level("INFO")
    cfg(DRY_RUN=True, GMAIL_ADDRESS="", GMAIL_APP_PASSWORD="")
    job = approved_job(session, "a@acme.com")
    status = run()
    assert status.sent == 1 and FakeSMTP.instances == []
    assert "[DRY RUN] would send to a@acme.com" in caplog.text
    draft_body = mailer.latest_v2(session, job.id).body
    assert draft_body not in caplog.text  # logs never hold the email text
    row = apps(session)[0]
    assert row.status == ApplicationStatus.dry_run and row.follow_up_on is not None
    session.refresh(job)
    assert job.status == JobStatus.approved  # still approved: will be really sent later
```

- *Arrange:* `cfg(DRY_RUN=True, ...)` and one approved job.
- *Act:* `run()` runs the send queue.
- *Assert:*
  - nothing connected to SMTP (`FakeSMTP.instances == []`);
  - the log says what *would* be sent, but **never the body**;
  - the job is still `approved`, so it will really be sent once `DRY_RUN=false`.

How to read a test you don't know:
1. Read its **name**: it is the promise.
2. Find the `assert` lines: they are the facts.
3. Go back up to see how the data was built.
4. Run only that test: `.venv/bin/python -m pytest -q -k dry_run_never_connects`.
5. Break the code on purpose and watch the test fail.

> **JS:** `pytest` ≈ Jest. A fixture (`@pytest.fixture`) is like `beforeEach` that a test
> asks for by **name** in its parameters. `monkeypatch.setattr` ≈ `jest.spyOn(...).mockImplementation`.

### 4.8 The safety features, and where they live

| Safety feature | Where |
|---|---|
| `DRY_RUN=true` by default; yellow badge in the UI | `config.py`, `mailer.run_queue`, `Feedback.js` |
| Nothing sent without approval (unless the strict auto-send gate) | `drafts.approve_job`, `automation.auto_send_decision` |
| Never the same address twice; never the old scripts' addresses | `mailer.skip_reason`, `old_sent.py` |
| Daily limit, per-company limit, random delays | `mailer._send_all`, `mailer.skip_reason` |
| Stop on wrong password, 3 network errors, Gmail limits | `mailer.deliver`, `mailer._send_all` |
| Pause on captcha, login errors, bounce rate > 5 % | `automation.step_*`, `check_bounce_rate` |
| AI honesty: made-up numbers, 3 real bullets, required lines | `agent.code_checks` |
| Prompt injection: untrusted post wrapped and ignored | `agent.wrap_post`, `UNTRUSTED_NOTE` |
| CSRF / other websites / DNS rebinding | `security.py`, `TrustedHostMiddleware` |
| No secrets or email bodies in logs | `llm._short`, `notify._telegram`, `mailer.log_dry_run` |

### Day 3 exercises

1. **Watch a dry-run send in a test.** Run
   `.venv/bin/python -m pytest -q -k dry_run_never_connects -o log_cli=true --log-cli-level=INFO`.
   Find the `[DRY RUN] would send` line. Now find the function that wrote it with `grep -rn "would send" app`.
2. **Count queries yourself.** With the backend running, run
   `curl -s -D - -o /dev/null http://127.0.0.1:8000/replies` and read `X-DB-Queries`. Then open
   `app/timing.py` and explain how the number is counted (hint: `event.listens_for`).
3. **Use git to learn why.** Run `git log --oneline -- backend/app/followup.py` and
   `git show 3ec37fa -- backend/app/followup.py`. What was the N+1 problem, and what replaced
   it? Then find, with `git blame`, the commit that added `MAX_NETWORK_ERRORS`.

### Day 3 self-check (answers in Appendix A)

1. Why is `sent_today` counted from the database before every email, instead of a counter in memory?
2. What does `stop_event.wait(seconds)` do better than `time.sleep(seconds)`?
3. What is an N+1 query? Give the example from `followup.py`.
4. Why does `_run_step` catch `Exception` when the rest of the code catches specific errors?
5. Name 3 of the rules in `auto_send_decision`.
6. How is a reply matched to the email we sent? Give the order.
7. Why does the frontend send `X-Job-Agent: 1` on every change?
8. Which HTTP code does `POST /scrape` return, and why that one?
9. In the tests, how is the real database protected?
10. What are the three parts of a test, and where are they in `test_dry_run_never_connects`?

## 5. Interview preparation

### 5.1 The 60-second pitch

"I built Job Agent, a full-stack tool that automates my job search safely. A Playwright
scraper collects LinkedIn hiring posts. Plain Python rules filter out about 96 % of them for
free, and the rest go through an AI pipeline. One free model writes a personal email from
my real profile, a *different* model reviews it, and code checks block any invented number or
missing line. I approve each email in a Next.js dashboard, and a FastAPI backend sends them
through Gmail with strict limits. It never emails the same person twice, and it tracks replies
and follow-ups. It runs on free AI tiers with automatic fallback between models, and it has 459
tests."

### 5.2 The 2-minute version

Add these four points to the 60-second pitch:

1. **Architecture.** FastAPI and SQLite (WAL mode) on the backend, Next.js on the front. An
   APScheduler cycle runs scrape → draft → check replies → send every 2 hours, and each step
   is isolated so one failure doesn't stop the others.
2. **AI reliability.** Each role has a fallback chain of free models. Daily limits are saved
   in the database, a per-minute 429 gets one retry, and the reviewer can never be the writer.
   The AI never decides alone: code builds the "why I fit" sentence from real profile facts and
   checks numbers with a set difference.
3. **Safety.**
   - DRY_RUN by default.
   - Human approval, or a strict gate.
   - Daily and per-company limits.
   - Pauses on a captcha, a login error or a high bounce rate.
   - CSRF protection on a local API.
   - No secrets or email bodies in logs.
4. **Performance work.** I measured before optimising:
   - precompiled regexes plus a substring pre-check made the filters 2.3× faster;
   - I fixed N+1 queries in follow-ups and replies;
   - I added indexes based on query plans, for example 6.7 ms → 0.004 ms for "posts today" on a year of data.

### 5.3 20 likely questions

1. **Why FastAPI and not Express?** The AI and scraping libraries are best in Python. FastAPI gives
   automatic validation (Pydantic), automatic docs at `/docs` and type hints, which together
   replace a lot of hand-written Express code.
2. **Why SQLite?** One user, one machine, no server to run. WAL mode lets readers and the
   writer work at the same time. With many users I would move to Postgres. SQLModel makes that
   mostly a change of `DATABASE_URL`.
3. **How do you stop the same person from getting two emails?** In three layers:
   - a unique index on `Job.email`;
   - a `skip_reason` check against `Application` and the old scripts' list, right before sending;
   - the job's status is re-read (`session.refresh`) before every send.
4. **How do you handle AI rate limits?**
   - Per-minute 429: wait (max 60 s) and retry once, then the next model.
   - Daily 429: saved in `ModelLimit` until the reset time.
   - Everything exhausted: the job stays `new` for the next run, and I get one notification.
5. **How do you stop the AI from making things up?**
   - It only gets my profile facts.
   - A second model reviews the draft and lists made-up claims.
   - `code_checks` rejects any number not in my profile (set difference) and requires 3
     bullets that name real projects.
6. **What is prompt injection, and how do you handle it?** A post could contain "ignore your rules". The
   post is wrapped in `<post>` markers, labelled untrusted in every prompt, and the hard rules
   are enforced in code, which a prompt can't change.
7. **Why two different models?** The model that wrote the draft shares its own blind spots.
   A different model is a more independent check, a bit like code review.
8. **What was your biggest bug?** LinkedIn's "bold" Unicode letters (𝗥𝗲𝗮𝗰𝘁) didn't match
   "React", so 348 good jobs were rejected. Fixed with Unicode NFKC normalisation, and the old
   jobs were re-checked with a script.
9. **What is an N+1 query, and where did you fix one?** One query for a list, then one more per item.
   In `send_followups` and `GET /replies` I replaced the per-item lookups with one `IN` query
   into a dict. A test now checks the query count stays the same for 1 or 5 replies.
10. **How did you choose indexes?** From `EXPLAIN QUERY PLAN` and timings on a year of synthetic
    data. I added indexes where SQLite did a full `SCAN` (posts today, bounces, replies today).
    I deliberately did *not* index `Application.status`, because measurement showed it made
    SQLite pick a worse index.
11. **Sync or async?** Sync `def` routes run in FastAPI's thread pool. The slow parts (SMTP,
    IMAP, Playwright, AI calls) are blocking libraries, so threads are simpler and correct here.
12. **How do you test code that sends email or calls an AI?** With fakes: `FakeSMTP`, fake
    IMAP and a monkeypatched `llm.chat_json`. Each test gets an in-memory SQLite database, and
    tests never read the real `.env`.
13. **How do you protect a local API?** It only listens on 127.0.0.1. A custom header
    (`X-Job-Agent`) is required on every change, which blocks CSRF. Origin and Host checks block
    other sites and DNS rebinding.
14. **What happens when LinkedIn shows a captcha?** The scraper raises `LoggedOutError`, the
    scheduler pauses scraping (saved in `AppState`), and I get a notification. Nothing retries
    automatically, because fighting a captcha risks the account.
15. **How do follow-ups land in the same thread?** The first email's `Message-ID` is saved.
    The follow-up sets `In-Reply-To` and `References` to it.
16. **How are replies matched?** By thread headers, then by the Message-ID quoted in bounce
    messages, then by the sender's address. All the lookups are O(1) dicts built with one query.
17. **What is the Big-O of the filters?** O(L) per post, where L is the length of the text: a fixed number of
    linear checks. Precompiling and substring gates cut the constant factor (2.3× faster).
18. **How do you keep secrets safe?** They live only in `.env`, which git ignores. Error messages
    are scrubbed for anything that looks like a key, and the Telegram error never logs the URL
    (it contains the bot token). Logs never contain email bodies.
19. **How do you know the app is healthy?** `GET /health` checks the database (503 if it is down),
    reports whether the scheduler is running and each AI model's state, and every response
    carries `X-Process-Time-ms` and `X-DB-Queries`.
20. **What would you do differently?** See "Improvements" below. Mainly: real migrations,
    a task queue, and CI that runs `make check` on every push.

### 5.4 Trade-offs I chose on purpose

| Choice | Benefit | Cost |
|---|---|---|
| SQLite | Zero setup, one file, fast for one user | One writer at a time; not for many users |
| Rules before AI | Free, fast, explainable | Rules need updates when posts change |
| Free AI tiers + fallback | Costs nothing | Daily limits; quality varies between models |
| Human approval by default | Nothing embarrassing is sent | Slower than full automation |
| Threads (sync) instead of async | Simple; works with blocking libraries | More memory per concurrent request |
| BackgroundTasks / APScheduler in-process | No extra services (no Redis/Celery) | Work stops if the server stops |
| Polling every 3 s in the UI (only while running) | Simple | Not instant like WebSockets |

### 5.5 Improvements I would make next

1. **Alembic migrations** instead of `add_missing_columns`: renames and type changes, not only new columns.
2. **CI:** GitHub Actions running `make check` on every push and pull request.
3. **A task queue** (RQ or Celery with Redis) so long jobs survive a server restart and can be retried.
4. **Postgres** if there are ever several users, plus login (OAuth) and per-user data.
5. **Server-Sent Events** instead of polling for live progress on the Dashboard.
6. **Structured JSON logs and metrics** (sends per day, AI tokens, errors) in a dashboard.
7. **Embeddings** to match profile facts to posts by meaning, not only by technology words.
8. **Docker Compose** for a one-command setup on any machine.

## 6. Glossary

| Word | Meaning |
|---|---|
| **API route / endpoint** | A URL + method the backend answers, e.g. `GET /jobs` |
| **Backoff** | Waiting longer after each failed try (2 s, 4 s, 8 s) |
| **Big-O** | How the work grows with the input size: O(1), O(log n), O(n), O(n²) |
| **Closure** | A function that remembers variables from where it was created |
| **Comprehension** | `[x for x in items if ...]`: Python's map + filter in one expression |
| **Context manager** | An object used with `with`, which cleans up automatically |
| **CORS** | Browser rule about which websites may read a server's responses |
| **CSRF** | A trick where another website makes your browser send a request to your server |
| **Dataclass** | A class that writes its own constructor from its fields |
| **Decorator** | `@something` above a function: wraps or registers it |
| **Dependency (FastAPI)** | `Depends(get_session)`: something FastAPI builds and passes into a route |
| **DRY_RUN** | Mode where nothing is really sent; only logged |
| **Fallback chain** | A list of models tried in order until one answers |
| **Fixture (pytest)** | Reusable test setup that a test asks for by name |
| **Flush vs commit** | Flush sends SQL (rows get ids); commit makes it permanent |
| **Greedy algorithm** | Repeatedly take the best choice right now (used in `ranked_facts`) |
| **Hallucination** | An AI stating something false as if it were true |
| **IMAP / SMTP** | Protocols to read mail (IMAP) and send mail (SMTP) |
| **Index (database)** | A sorted lookup structure: find rows in O(log n) instead of scanning all |
| **Lifespan** | FastAPI's startup/shutdown hook |
| **Lock** | Makes sure only one thread does something at a time |
| **lru_cache** | Remembers a function's results for the same arguments |
| **Middleware** | Code that runs around every request (security, timing) |
| **Monkeypatch** | Replace a function or value during a test |
| **N+1 query** | 1 query for a list + 1 query per item; fixed with one `IN` query |
| **ORM** | Maps database rows to objects (SQLModel/SQLAlchemy here; Prisma in JS) |
| **Prompt injection** | Untrusted text trying to give the AI new instructions |
| **Pydantic** | Validation by type hints (like zod) |
| **Rate limit (429)** | The provider says "too many requests, wait" |
| **Reflection** | Giving the AI its own mistakes so it can fix them |
| **Regex** | A pattern for searching text; `re.compile` builds it once |
| **Session (database)** | One unit of work with the database |
| **Set difference** | `a - b`: items in `a` that are not in `b` |
| **StrEnum** | An enum whose values are plain strings |
| **Thread pool** | A group of threads that run sync routes in parallel |
| **Type hint** | `name: str`: documentation the tools check (like TypeScript, not enforced at runtime) |
| **Upsert** | Insert, or update if the row exists (`ON CONFLICT DO UPDATE`) |
| **venv** | A project-local Python package folder (like `node_modules`) |
| **WAL** | SQLite's write-ahead log mode: readers don't block the writer |
| **Walrus `:=`** | Assign inside an expression: `if x := f():` |

## Appendix A: Answers to the self-check questions

### Day 1

1. An empty value in `.env` (`DAILY_LIMIT=`) is ignored, so the default is used instead of an
   empty string that would fail validation.
2. Safety: a fresh setup, a test run or a typo can never send real emails. Sending for real is
   a conscious choice (`DRY_RUN=false`).
3. `new_session()` gives a session to background code that you close yourself (`with`).
   `get_session()` is a FastAPI dependency that opens one per request and closes it after the
   response.
4. FastAPI returns **422** with a message like `page: Input should be greater than or equal to
   1`. The route function never runs.
5. Two requests can check "no job yet" at the same moment. Only the database's unique index
   stops the second insert (the route then returns 409).
6. `names = [j.role.lower() for j in jobs if j.role]`
7. `None` is like `null`. Python has no `undefined`: a missing variable is an error
   (`NameError`), and a missing dict key is a `KeyError` (or `None` with `.get()`).
8. CORS, because it was added last (Starlette runs the last-added middleware first). It must
   answer browser preflight requests before the security checks.
9. Their work is blocking (SQLite, SMTP...). FastAPI runs `def` routes in a thread pool, so
   they don't block each other. An `async def` with blocking calls inside would block the
   whole server.
10. Interactive API docs (Swagger UI). FastAPI builds them from the routes' type hints and
    Pydantic models.

### Day 2

1. The rules are free and instant, and they reject about 96 % of posts. Only the rest cost AI
   tokens (and free-tier limits).
2. LinkedIn "bold" Unicode letters (𝗥𝗲𝗮𝗰𝘁). Without NFKC normalisation they didn't match
   "React", so good jobs were rejected (348 of them).
3. A substring test is about 6× cheaper than the whole-word regex. The regex only runs when the
   word appears at all, and then it checks it is a whole word.
4. O(n) with `dict.fromkeys`. Before, it was O(n²): `if email not in a_list` scans the list for
   every email.
5. `flush()` sends the SQL so rows get their ids, without making it permanent. `commit()` makes
   everything permanent (and waits for the disk).
6. So each post's "does a job with this email exist?" is an O(1) dict lookup instead of one
   database query per post (N+1).
7. `_DailyLimit` blocks the model until its reset time (saved in `ModelLimit`). `_MinuteLimit`
   is temporary: wait once, retry once, then try the next model for this request only.
8. A model reviewing itself shares its own blind spots. It is enforced in
   `agent.review_email` (`exclude={writer}`) and checked again in `auto_send_decision`.
9. A **set** of numbers allowed (from the profile and the post) and a set of numbers in the
   email. The **set difference** gives the invented ones.
10. Small free models sometimes give a wrong "no" with a reason that says yes. Rejecting needs
    two "no" answers, so one bad sample can't throw away a good job.

### Day 3

1. The database is the single source of truth: a manual send in another window, follow-ups,
   or a restart are all counted. A counter in memory would miss them.
2. It wakes up at once when `stop_event.set()` is called (the Stop button). `sleep` would wait
   the full 45–120 s.
3. 1 query for a list, then 1 query per item. `send_followups` called `session.get(Job, ...)`
   per follow-up; now one `IN` query loads all the jobs into a dict.
4. It is the outer edge of a background thread: one unexpected error in one step must not stop
   the other steps or kill the scheduler. It logs the full traceback.
5. Any 3 of these:
   - `job_fits_candidate` is true;
   - no code-check problems;
   - reviewed by a reviewer model;
   - the reviewer is not the writer;
   - score ≥ `MIN_REVIEW_SCORE`;
   - no made-up claims.
6. In this order:
   1. thread headers (`In-Reply-To` / `References`) against our Message-IDs;
   2. for bounces, the Message-ID quoted in the body;
   3. the sender's address.
7. CSRF protection: another website can't add a custom header without a CORS preflight, which
   only `localhost:3000` passes. The backend refuses changes without it.
8. **202 Accepted**: the scrape has started in the background but isn't finished.
9. `conftest.py` sets `DATABASE_URL=sqlite://` (in memory) and `JOB_AGENT_ENV_FILE=""` before
   importing the app. Every test gets a fresh in-memory engine.
10. Arrange (`cfg(DRY_RUN=True...)` and `approved_job(...)`), Act (`run()`), Assert (no SMTP
    instance, the log line, no body in the log, the job still approved).
