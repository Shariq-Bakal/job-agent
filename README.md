# Job Agent

Finds hiring posts, drafts outreach emails with an LLM, and tracks applications.

```
job-agent/
├── backend/      FastAPI + SQLModel API
│   ├── app/
│   │   ├── config.py     settings from .env
│   │   ├── db.py         engine, table creation, get_session
│   │   ├── models.py     RawPost, Job, EmailDraft, Application
│   │   ├── main.py       app, CORS, /health
│   │   └── routes/jobs.py
│   └── tests/
├── frontend/     (Phase 2+)
└── LEARN.md      concepts explained
```

## Setup

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env      # then fill in values
```

## Run

```bash
cd backend
source .venv/bin/activate
uvicorn app.main:app --reload
```

- API: http://localhost:8000
- Interactive docs: http://localhost:8000/docs

The SQLite file `backend/job_agent.db` is created on first start (unless `DATABASE_URL` points elsewhere).

## Test

```bash
cd backend
source .venv/bin/activate
pytest -q
```

## API (Phase 1)

| Method | Path | Notes |
|---|---|---|
| GET | `/health` | `{"ok": true}` |
| GET | `/jobs?status=&page=1&limit=20` | newest first; returns `{items, total, page, limit}` |
| GET | `/jobs/{id}` | `{job, raw_post, drafts}`; 404 if missing |
| POST | `/jobs` | body `{email, role?, company?, post_text?}`; 201, or 409 if email exists |
| PATCH | `/jobs/{id}` | body `{status?, notes?, reject_reason?}`; 404 if missing |

Job statuses: `new, rejected, drafted, approved, sent, replied, interview, bounced`.

`DRY_RUN` defaults to `true`: nothing will actually be emailed until you set it to `false`.
