from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.db import create_db_and_tables
from app.timing import TimingMiddleware
from app.routes import applications, drafts, jobs, scrape, send, stats


@asynccontextmanager
async def lifespan(app: FastAPI):
    create_db_and_tables()
    yield


app = FastAPI(title="Job Agent", lifespan=lifespan)

app.add_middleware(TimingMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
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
