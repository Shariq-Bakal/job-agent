import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from starlette.middleware.trustedhost import TrustedHostMiddleware

from app import automation
from app.config import settings
from app.db import create_db_and_tables
from app.routes import applications, drafts, jobs, replies, scrape, send, stats
from app.routes import automation as automation_routes
from app.security import ALLOWED_HOSTS, ALLOWED_ORIGINS, APP_HEADER, LocalOnlyMiddleware
from app.timing import TimingMiddleware

# Show our own log lines (LLM calls, sends, scrape progress) next to uvicorn's.
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")


@asynccontextmanager
async def lifespan(app: FastAPI):
    create_db_and_tables()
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


@app.get("/health")
def health() -> dict:
    return {"ok": True}


app.include_router(jobs.router)
app.include_router(scrape.router)
app.include_router(drafts.router)
app.include_router(send.router)
app.include_router(applications.router)
app.include_router(stats.router)
app.include_router(automation_routes.router)
app.include_router(replies.router)
