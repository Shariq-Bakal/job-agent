"""Measure every request: how long it took and how many SQL queries it ran.

Adds two response headers:
  X-Process-Time-ms   e.g. 3.41
  X-DB-Queries        e.g. 2   (many queries for one request = an N+1 problem)
"""

import logging
import time
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any

from sqlalchemy import event
from sqlalchemy.engine import Engine
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import Response

log = logging.getLogger("timing")

SLOW_REQUEST_MS = 500

# One small dict per request. Sync routes run in a worker thread, which gets a
# copy of this context, but the SAME dict object, so its counts add up.
_counter: ContextVar[dict[str, int] | None] = ContextVar("query_counter", default=None)


@event.listens_for(Engine, "before_cursor_execute")
def _count_query(*_args: Any) -> None:
    counter = _counter.get()
    if counter is not None:
        counter["queries"] += 1


class TimingMiddleware(BaseHTTPMiddleware):
    """Add X-Process-Time-ms and X-DB-Queries to every response; log slow requests."""

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        counter = {"queries": 0}
        token = _counter.set(counter)
        start = time.perf_counter()
        try:
            response = await call_next(request)
        finally:
            _counter.reset(token)
        ms = (time.perf_counter() - start) * 1000
        response.headers["X-Process-Time-ms"] = f"{ms:.2f}"
        response.headers["X-DB-Queries"] = str(counter["queries"])
        if ms > SLOW_REQUEST_MS:
            log.warning(
                "Slow request %s %s: %.0f ms, %d queries",
                request.method,
                request.url.path,
                ms,
                counter["queries"],
            )
        return response


@contextmanager
def count_queries() -> Iterator[dict[str, int]]:
    """For scripts/tests: `with count_queries() as c: ...; c["queries"]`."""
    counter = {"queries": 0}
    token = _counter.set(counter)
    try:
        yield counter
    finally:
        _counter.reset(token)
