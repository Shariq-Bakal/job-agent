"""The FastAPI app: middleware, routers, startup/shutdown and GET /health."""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Response, status
from fastapi.middleware.cors import CORSMiddleware
from starlette.middleware.trustedhost import TrustedHostMiddleware

from app import automation, db, llm
from app.config import settings
from app.db import create_db_and_tables
from app.routes import applications, drafts, jobs, replies, scrape, send, stats
from app.routes import automation as automation_routes
from app.routes import instahyre as instahyre_routes
from app.schemas import HealthOut, ModelState
from app.security import ALLOWED_HOSTS, ALLOWED_ORIGINS, APP_HEADER, LocalOnlyMiddleware
from app.timing import TimingMiddleware

# Show our own log lines (LLM calls, sends, scrape progress) next to uvicorn's.
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    create_db_and_tables()
    automation.mark_interrupted_runs()  # before the scheduler can start a new one
    if settings.RUN_SCHEDULER:
        automation.start_scheduler()  # runs only while the switch on the Dashboard is ON
    yield
    automation.stop_scheduler()


app = FastAPI(title="Job Agent", lifespan=lifespan)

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
)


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


app.include_router(jobs.router)
app.include_router(scrape.router)
app.include_router(drafts.router)
app.include_router(send.router)
app.include_router(applications.router)
app.include_router(stats.router)
app.include_router(automation_routes.router)
app.include_router(instahyre_routes.router)
app.include_router(replies.router)
