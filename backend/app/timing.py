"""Measure every request: how long it took and how many SQL queries it ran.

Adds two response headers:
  X-Process-Time-ms   e.g. 3.41
  X-DB-Queries        e.g. 2   (many queries for one request = an N+1 problem)
"""

import logging
import time
from contextvars import ContextVar

from sqlalchemy import event
from sqlalchemy.engine import Engine
from starlette.middleware.base import BaseHTTPMiddleware

log = logging.getLogger("timing")

# One small dict per request. Sync routes run in a worker thread, which gets a
# copy of this context, but the SAME dict object, so its counts add up.
_counter: ContextVar[dict | None] = ContextVar("query_counter", default=None)


@event.listens_for(Engine, "before_cursor_execute")
def _count_query(conn, cursor, statement, parameters, context, executemany):
    counter = _counter.get()
    if counter is not None:
        counter["queries"] += 1


class TimingMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request, call_next):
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
        if ms > 500:
            log.warning(
                "Slow request %s %s: %.0f ms, %d queries",
                request.method,
                request.url.path,
                ms,
                counter["queries"],
            )
        return response


def count_queries():
    """For scripts/tests: `with count_queries() as c: ...; c["queries"]`."""

    class _Ctx:
        def __enter__(self):
            self.counter = {"queries": 0}
            self.token = _counter.set(self.counter)
            return self.counter

        def __exit__(self, *exc):
            _counter.reset(self.token)

    return _Ctx()
