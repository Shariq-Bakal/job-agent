"""Protection for a local-only app that can send real emails.

CORS alone is NOT enough: it only stops other websites from READING our
responses. A page on any site you visit could still send a "simple" POST to
http://localhost:8000/send/queue and the server would run it (CSRF).

Rules:
  1. Every request that changes something (POST/PUT/PATCH/DELETE) must carry the
     header X-Job-Agent: 1. Browsers only let another site add a custom header
     after a CORS preflight, which only http://localhost:3000 passes.
  2. If an Origin header is present, it must be one of ours.
  3. The Host header must be localhost (blocks "DNS rebinding" tricks), via
     TrustedHostMiddleware in main.py.
"""

from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

ALLOWED_ORIGINS = ["http://localhost:3000", "http://127.0.0.1:3000"]
ALLOWED_HOSTS = ["localhost", "127.0.0.1"]
APP_HEADER = "X-Job-Agent"
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


class LocalOnlyMiddleware(BaseHTTPMiddleware):
    """Reject foreign origins, and writes without the X-Job-Agent header (CSRF)."""

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        origin = request.headers.get("origin")
        if origin and origin not in ALLOWED_ORIGINS:
            return JSONResponse({"detail": f"Origin {origin} is not allowed"}, status_code=403)
        if request.method not in SAFE_METHODS and request.headers.get(APP_HEADER) != "1":
            return JSONResponse({"detail": f"Missing {APP_HEADER} header"}, status_code=403)
        return await call_next(request)
