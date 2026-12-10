"""Pure-ASGI middleware (no framework dependency): request ids, security headers, body-size and rate limits."""
import json
import logging
import re
import time
import uuid
from typing import Any, Awaitable, Callable

from app.security.context import request_id_var
from app.security.rate_limit import DailyCap, SlidingWindowLimiter, client_ip

logger = logging.getLogger("app.http")
Scope, Receive, Send = dict[str, Any], Callable[[], Awaitable[dict]], Callable[[dict], Awaitable[None]]
_VALID_REQUEST_ID = re.compile(r"^[A-Za-z0-9._-]{8,64}$")


def get_header(scope: Scope, name: bytes) -> str | None:
    for key, value in scope.get("headers", []):
        if key == name:
            return value.decode("latin-1")
    return None


def with_headers(message: dict, additions: dict[str, str], *, keep_existing: bool = False) -> dict:
    """A copy of an http.response.start message with headers added (replacing same-named ones by default)."""
    names = {k.lower() for k in additions}
    headers = list(message.get("headers", []))
    if keep_existing:
        present = {k.decode("latin-1").lower() for k, _ in headers}
        additions = {k: v for k, v in additions.items() if k.lower() not in present}
    else:
        headers = [(k, v) for k, v in headers if k.decode("latin-1").lower() not in names]
    headers += [(k.lower().encode("latin-1"), v.encode("latin-1")) for k, v in additions.items()]
    return {**message, "headers": headers}


async def send_json(send: Send, status: int, body: dict, headers: dict[str, str] | None = None) -> None:
    data = json.dumps(body).encode()
    start = {"type": "http.response.start", "status": status,
             "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(data)).encode())]}
    await send(with_headers(start, headers or {}))
    await send({"type": "http.response.body", "body": data})


class RequestContextMiddleware:
    """Gives every request an id (returned as X-Request-ID), and logs one line per request: method, path, status, time.
    The query string is deliberately never logged."""

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        incoming = get_header(scope, b"x-request-id")
        request_id = incoming if incoming and _VALID_REQUEST_ID.match(incoming) else uuid.uuid4().hex
        token = request_id_var.set(request_id)
        started, status = time.perf_counter(), 500

        async def send_with_id(message: dict) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                message = with_headers(message, {"X-Request-ID": request_id})
            await send(message)

        try:
            await self.app(scope, receive, send_with_id)
        finally:
            logger.info("%s %s -> %s in %.0f ms", scope["method"], scope["path"], status,
                        (time.perf_counter() - started) * 1000)
            request_id_var.reset(token)


class SecurityHeadersMiddleware:
    def __init__(self, app, hsts_enabled: bool = False, embed_origins: list[str] | None = None) -> None:
        self.app = app
        ancestors = " ".join(["'self'", *(embed_origins or [])])
        self._ui_csp = ("default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
                        f"connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors {ancestors}")
        self._api_csp = "default-src 'none'; frame-ancestors 'none'"
        self._embeddable = bool(embed_origins)
        self._hsts = hsts_enabled

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        path = scope["path"]

        async def send_secure(message: dict) -> None:
            if message["type"] == "http.response.start":
                extra = {"X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer",
                         "Permissions-Policy": "camera=(), microphone=(), geolocation=()"}
                if path.startswith(("/docs", "/redoc", "/openapi.json")):
                    pass                                   # Swagger UI loads scripts from a CDN: development only
                elif path.startswith(("/api", "/health", "/ready")):
                    extra["Content-Security-Policy"] = self._api_csp
                else:
                    extra["Content-Security-Policy"] = self._ui_csp
                if not self._embeddable:
                    extra["X-Frame-Options"] = "SAMEORIGIN"
                if self._hsts:
                    extra["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
                message = with_headers(message, extra)
                if path.startswith("/api"):
                    message = with_headers(message, {"Cache-Control": "no-store"}, keep_existing=True)
            await send(message)

        await self.app(scope, receive, send_secure)


class _TooLarge(Exception):
    pass


class BodyLimitMiddleware:
    """Rejects oversized request bodies, whether or not the client declared a Content-Length."""

    def __init__(self, app, max_bytes: int) -> None:
        self.app = app
        self.max_bytes = max_bytes

    async def _reject(self, send: Send) -> None:
        await send_json(send, 413, {"detail": "Request body too large"})

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["method"] not in ("POST", "PUT", "PATCH"):
            return await self.app(scope, receive, send)
        declared = get_header(scope, b"content-length")
        if declared and declared.isdigit() and int(declared) > self.max_bytes:
            return await self._reject(send)

        received, started = 0, False

        async def limited_receive() -> dict:
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > self.max_bytes:
                    raise _TooLarge()
            return message

        async def tracking_send(message: dict) -> None:
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
            await send(message)

        try:
            await self.app(scope, limited_receive, tracking_send)
        except _TooLarge:
            if not started:
                await self._reject(send)


class RateLimitMiddleware:
    """Per-IP limit plus a global daily cap, applied to the chat endpoint only (the one that spends LLM quota)."""

    def __init__(self, app, limiter: SlidingWindowLimiter, daily_cap: DailyCap | None = None,
                 trusted_proxies: int = 0, path: str = "/api/chat") -> None:
        self.app, self._limiter, self._daily = app, limiter, daily_cap
        self._trusted, self._path = trusted_proxies, path

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["method"] != "POST" or scope["path"] != self._path:
            return await self.app(scope, receive, send)
        decision = self._limiter.check(client_ip(scope, self._trusted))
        if not decision.allowed:
            return await send_json(send, 429, {"detail": "Too many requests. Please slow down."},
                                   {"Retry-After": str(decision.retry_after)})
        if self._daily is not None and not self._daily.try_acquire():
            return await send_json(send, 503, {"detail": "The assistant has reached its daily limit."},
                                   {"Retry-After": "3600"})
        await self.app(scope, receive, send)