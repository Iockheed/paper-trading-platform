"""HTTP security controls: rate limiting, cross-site request protection and security headers.

* **Rate limiting**: token buckets per client IP, with a stricter bucket for state-changing
  requests.
* **CSRF / cross-origin protection**: state-changing ``/api`` requests must come from an
  allowed origin (or same origin) *and* carry the ``X-Requested-With`` header. Browsers
  cannot add that header cross-origin without a CORS preflight, which the restricted CORS
  policy refuses - so other websites cannot drive the local API from a visitor's browser.
* **Headers**: CSP, nosniff, frame denial, no-referrer and no-store for API responses.
"""

from __future__ import annotations

import threading
import time

from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.types import ASGIApp

from app.config import AppConfig

UNSAFE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
CSRF_HEADER = "x-requested-with"
CSRF_VALUE = "paper-trading-lab"
DOCS_PATHS = ("/api/docs", "/api/redoc", "/api/openapi.json")


class RateLimiter:
    """Token bucket: ``per_minute`` capacity, refilled continuously."""

    def __init__(self, per_minute: int) -> None:
        self.capacity = float(per_minute)
        self.rate = per_minute / 60.0
        self._buckets: dict[str, tuple[float, float]] = {}
        self._lock = threading.Lock()

    def allow(self, key: str) -> tuple[bool, float]:
        now = time.monotonic()
        with self._lock:
            tokens, last = self._buckets.get(key, (self.capacity, now))
            tokens = min(self.capacity, tokens + (now - last) * self.rate)
            if tokens >= 1.0:
                self._buckets[key] = (tokens - 1.0, now)
                allowed, retry = True, 0.0
            else:
                self._buckets[key] = (tokens, now)
                allowed, retry = False, (1.0 - tokens) / self.rate
            if len(self._buckets) > 10_000:
                self._buckets = {k: v for k, v in self._buckets.items() if now - v[1] < 120}
        return allowed, retry


def origin_allowed(origin: str, host_header: str | None, scheme: str, allowed: set[str]) -> bool:
    origin = origin.rstrip("/")
    if origin in allowed:
        return True
    return bool(host_header) and origin == f"{scheme}://{host_header}"


class SecurityMiddleware(BaseHTTPMiddleware):
    def __init__(self, app: ASGIApp, config: AppConfig) -> None:
        super().__init__(app)
        self.read_limiter = RateLimiter(config.rate_limit_per_minute)
        self.write_limiter = RateLimiter(config.rate_limit_write_per_minute)
        self.allowed_origins = set(config.cors_origin_list)

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        path = request.url.path
        if path.startswith("/api/"):
            client = request.client.host if request.client else "unknown"
            unsafe = request.method in UNSAFE_METHODS
            limiter = self.write_limiter if unsafe else self.read_limiter
            allowed, retry = limiter.allow(client)
            if not allowed:
                return JSONResponse(
                    {"detail": "Rate limit exceeded. Please slow down and retry shortly."},
                    status_code=429,
                    headers={"Retry-After": str(int(retry) + 1)},
                )
            if unsafe:
                origin = request.headers.get("origin")
                if origin and not origin_allowed(origin, request.headers.get("host"), request.url.scheme, self.allowed_origins):
                    return JSONResponse({"detail": "Cross-origin request blocked."}, status_code=403)
                if request.headers.get(CSRF_HEADER) != CSRF_VALUE:
                    return JSONResponse(
                        {"detail": f"Missing or invalid X-Requested-With header (expected '{CSRF_VALUE}')."},
                        status_code=403,
                    )

        response = await call_next(request)
        headers = response.headers
        headers.setdefault("X-Content-Type-Options", "nosniff")
        headers.setdefault("X-Frame-Options", "DENY")
        headers.setdefault("Referrer-Policy", "no-referrer")
        headers.setdefault("Cross-Origin-Opener-Policy", "same-origin")
        headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=(), payment=()")
        if path.startswith("/api/"):
            headers.setdefault("Cache-Control", "no-store")
        if not path.startswith(DOCS_PATHS):
            host = request.headers.get("host", "127.0.0.1")
            headers.setdefault(
                "Content-Security-Policy",
                "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; "
                f"font-src 'self' data:; connect-src 'self' ws://{host} wss://{host}; object-src 'none'; "
                "frame-ancestors 'none'; base-uri 'self'; form-action 'self'",
            )
        return response
