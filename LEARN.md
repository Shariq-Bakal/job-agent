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
engine = create_engine("sqlite://", ..., poolclass=StaticPool)   # in-memory
SQLModel.metadata.create_all(engine)
...
app.dependency_overrides[get_session] = lambda: session
```

- **`sqlite://`** (no file path) means a database that lives only in RAM and vanishes
  when the test ends.
- **`dependency_overrides`** tells FastAPI: "wherever a route asks for `get_session`,
  give it this test session instead." The route code doesn't change at all.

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
