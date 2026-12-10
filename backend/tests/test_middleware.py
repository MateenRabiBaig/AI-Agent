import logging

import pytest

from app.security.context import request_id_var
from app.security.middleware import (BodyLimitMiddleware, RateLimitMiddleware, RequestContextMiddleware,
                                     SecurityHeadersMiddleware)
from app.security.rate_limit import DailyCap, SlidingWindowLimiter
from tests.asgi_harness import RecordingApp, call, j
from tests.test_rate_limit import Clock


# ---------------- request id + logging ----------------
@pytest.mark.asyncio
async def test_request_id_is_generated_and_returned():
    _, headers, _ = await call(RequestContextMiddleware(RecordingApp()))
    assert len(headers["x-request-id"]) == 32


@pytest.mark.asyncio
async def test_a_valid_incoming_request_id_is_kept_and_visible_inside_the_app():
    seen = []

    async def app(scope, receive, send):
        seen.append(request_id_var.get())
        await RecordingApp()(scope, receive, send)

    _, headers, _ = await call(RequestContextMiddleware(app), headers={"X-Request-ID": "abc-12345_X"})
    assert headers["x-request-id"] == "abc-12345_X" and seen == ["abc-12345_X"]
    assert request_id_var.get() == "-"                           # reset once the request is over


@pytest.mark.asyncio
@pytest.mark.parametrize("hostile", ["short", "x" * 200, "has space in it", "inject\r\nSet-Cookie: a=b", "<script>alert(1)</script>"])
async def test_hostile_request_ids_are_replaced_not_echoed(hostile):
    _, headers, _ = await call(RequestContextMiddleware(RecordingApp()), headers={"X-Request-ID": hostile.replace("\r\n", " ")})
    assert headers["x-request-id"] != hostile and len(headers["x-request-id"]) == 32


@pytest.mark.asyncio
async def test_one_log_line_per_request_without_the_query_string():
    records = []

    class H(logging.Handler):
        def emit(self, r): records.append(r.getMessage())

    log = logging.getLogger("app.http"); h = H(); log.addHandler(h); log.setLevel(logging.INFO)
    try:
        scope_path = "/api/chat"
        app = RequestContextMiddleware(RecordingApp())
        # the harness gives query_string=b"" so craft one directly to prove it is never logged
        async def run():
            scope = {"type": "http", "method": "POST", "path": scope_path, "query_string": b"email=secret@x.com",
                     "client": ("1.1.1.1", 1), "headers": []}
            async def receive(): return {"type": "http.request", "body": b"", "more_body": False}
            async def send(m): pass
            await app(scope, receive, send)
        await run()
    finally:
        log.removeHandler(h)
    assert len(records) == 1 and "POST /api/chat -> 200" in records[0] and "secret" not in records[0]


# ---------------- security headers ----------------
@pytest.mark.asyncio
async def test_ui_and_api_get_different_content_security_policies():
    app = SecurityHeadersMiddleware(RecordingApp())
    _, ui, _ = await call(app, path="/")
    _, api, _ = await call(app, path="/api/chat", method="POST")
    assert "script-src 'self'" in ui["content-security-policy"] and "frame-ancestors 'self'" in ui["content-security-policy"]
    assert api["content-security-policy"] == "default-src 'none'; frame-ancestors 'none'"
    for h in (ui, api):
        assert h["x-content-type-options"] == "nosniff" and h["referrer-policy"] == "no-referrer"
        assert h["x-frame-options"] == "SAMEORIGIN" and "camera=()" in h["permissions-policy"]


@pytest.mark.asyncio
async def test_api_responses_are_never_cached_but_an_explicit_header_wins():
    plain = await call(SecurityHeadersMiddleware(RecordingApp()), path="/api/chat", method="POST")
    custom = await call(SecurityHeadersMiddleware(RecordingApp(headers=[(b"cache-control", b"max-age=5")])), path="/api/x")
    assert plain[1]["cache-control"] == "no-store" and custom[1]["cache-control"] == "max-age=5"


@pytest.mark.asyncio
async def test_hsts_only_when_enabled():
    off = await call(SecurityHeadersMiddleware(RecordingApp()))
    on = await call(SecurityHeadersMiddleware(RecordingApp(), hsts_enabled=True))
    assert "strict-transport-security" not in off[1] and "max-age=31536000" in on[1]["strict-transport-security"]


@pytest.mark.asyncio
async def test_embedding_is_allowed_only_for_listed_origins():
    app = SecurityHeadersMiddleware(RecordingApp(), embed_origins=["https://www.shellsorttechnologies.com"])
    _, h, _ = await call(app, path="/")
    assert "frame-ancestors 'self' https://www.shellsorttechnologies.com" in h["content-security-policy"]
    assert "x-frame-options" not in h                            # it cannot express a list; CSP covers modern browsers


@pytest.mark.asyncio
async def test_swagger_docs_are_exempt_from_the_strict_policy():
    _, h, _ = await call(SecurityHeadersMiddleware(RecordingApp()), path="/docs")
    assert "content-security-policy" not in h and h["x-content-type-options"] == "nosniff"


@pytest.mark.asyncio
async def test_the_app_cannot_accidentally_weaken_a_security_header():
    app = SecurityHeadersMiddleware(RecordingApp(headers=[(b"x-content-type-options", b"sniff")]))
    _, h, _ = await call(app)
    assert h["x-content-type-options"] == "nosniff"


# ---------------- body size ----------------
@pytest.mark.asyncio
async def test_declared_oversize_body_is_rejected_without_calling_the_app():
    inner = RecordingApp()
    status, _, body = await call(BodyLimitMiddleware(inner, 100), "POST", "/x", {"Content-Length": "5000"}, [b"x" * 10])
    assert status == 413 and inner.calls == 0 and "too large" in j(body)["detail"]


@pytest.mark.asyncio
async def test_chunked_oversize_body_without_content_length_is_still_stopped():
    inner = RecordingApp()
    status, _, _ = await call(BodyLimitMiddleware(inner, 100), "POST", "/x", {}, [b"x" * 60, b"x" * 60, b"x" * 60])
    assert status == 413


@pytest.mark.asyncio
async def test_a_lying_content_length_cannot_smuggle_a_big_body():
    status, _, _ = await call(BodyLimitMiddleware(RecordingApp(), 100), "POST", "/x", {"Content-Length": "5"}, [b"x" * 500])
    assert status == 413


@pytest.mark.asyncio
async def test_bodies_within_the_limit_pass_through_intact():
    status, _, body = await call(BodyLimitMiddleware(RecordingApp(), 100), "POST", "/x", {"Content-Length": "90"}, [b"a" * 45, b"b" * 45])
    assert status == 200 and body == b"a" * 45 + b"b" * 45


@pytest.mark.asyncio
async def test_get_requests_and_other_scopes_are_not_limited():
    assert (await call(BodyLimitMiddleware(RecordingApp(), 1), "GET", "/", {"Content-Length": "9999"}))[0] == 200
    ran = []

    async def app(scope, receive, send): ran.append(scope["type"])
    await BodyLimitMiddleware(app, 1)({"type": "lifespan"}, None, None)
    assert ran == ["lifespan"]


# ---------------- rate limiting ----------------
def limited(limit=2, daily=None, trusted=0, clock=None):
    inner = RecordingApp()
    mw = RateLimitMiddleware(inner, SlidingWindowLimiter(limit, 60, clock or Clock()), daily, trusted)
    return inner, mw


@pytest.mark.asyncio
async def test_chat_is_limited_per_ip_with_retry_after_and_a_json_body():
    inner, mw = limited(2)
    codes = [(await call(mw, "POST", "/api/chat"))[0] for _ in range(3)]
    assert codes == [200, 200, 429] and inner.calls == 2
    status, headers, body = await call(mw, "POST", "/api/chat")
    assert status == 429 and int(headers["retry-after"]) >= 1 and "detail" in j(body)


@pytest.mark.asyncio
async def test_only_the_chat_endpoint_is_limited():
    _, mw = limited(1)
    await call(mw, "POST", "/api/chat")
    assert (await call(mw, "POST", "/api/chat"))[0] == 429
    assert (await call(mw, "GET", "/"))[0] == 200
    assert (await call(mw, "GET", "/api/chat"))[0] == 200        # wrong method: not the quota-spending call
    assert (await call(mw, "POST", "/api/other"))[0] == 200


@pytest.mark.asyncio
async def test_different_clients_have_separate_allowances():
    _, mw = limited(1)
    assert (await call(mw, "POST", "/api/chat", client=("1.1.1.1", 1)))[0] == 200
    assert (await call(mw, "POST", "/api/chat", client=("2.2.2.2", 1)))[0] == 200
    assert (await call(mw, "POST", "/api/chat", client=("1.1.1.1", 2)))[0] == 429


@pytest.mark.asyncio
async def test_a_forged_forwarded_header_cannot_dodge_the_limit():
    _, mw = limited(1, trusted=0)
    for i in range(3):
        status, _, _ = await call(mw, "POST", "/api/chat", {"X-Forwarded-For": f"10.0.0.{i}"})
    assert status == 429                                         # rotating the forged header changed nothing


@pytest.mark.asyncio
async def test_behind_a_trusted_proxy_the_real_client_is_what_is_limited():
    _, mw = limited(1, trusted=1)
    assert (await call(mw, "POST", "/api/chat", {"X-Forwarded-For": "7.7.7.7"}, client=("10.0.0.1", 1)))[0] == 200
    assert (await call(mw, "POST", "/api/chat", {"X-Forwarded-For": "8.8.8.8"}, client=("10.0.0.1", 1)))[0] == 200
    assert (await call(mw, "POST", "/api/chat", {"X-Forwarded-For": "7.7.7.7"}, client=("10.0.0.1", 1)))[0] == 429


@pytest.mark.asyncio
async def test_the_allowance_returns_after_the_window():
    clock = Clock()
    _, mw = limited(1, clock=clock)
    await call(mw, "POST", "/api/chat")
    assert (await call(mw, "POST", "/api/chat"))[0] == 429
    clock.advance(61)
    assert (await call(mw, "POST", "/api/chat"))[0] == 200


@pytest.mark.asyncio
async def test_global_daily_cap_returns_503_and_is_not_charged_to_blocked_requests():
    from datetime import datetime
    _, mw = limited(100, daily=DailyCap(2, lambda: datetime(2026, 1, 1)))
    codes = [(await call(mw, "POST", "/api/chat", client=(f"1.1.1.{i}", 1)))[0] for i in range(4)]
    assert codes == [200, 200, 503, 503]
    assert int((await call(mw, "POST", "/api/chat"))[1]["retry-after"]) > 0


@pytest.mark.asyncio
async def test_requests_rejected_by_the_ip_limit_do_not_use_up_the_daily_cap():
    from datetime import datetime
    cap = DailyCap(3, lambda: datetime(2026, 1, 1))
    _, mw = limited(1, daily=cap)
    await call(mw, "POST", "/api/chat", client=("1.1.1.1", 1))                  # uses 1 of 3
    for _ in range(10):
        assert (await call(mw, "POST", "/api/chat", client=("1.1.1.1", 1)))[0] == 429
    assert cap.try_acquire() and cap.try_acquire() and not cap.try_acquire()     # 2 left, as expected


# ---------------- stacked together, as the app wires them ----------------
@pytest.mark.asyncio
async def test_a_blocked_request_still_gets_security_headers_and_a_request_id():
    inner = RecordingApp()
    stack = RequestContextMiddleware(SecurityHeadersMiddleware(
        RateLimitMiddleware(BodyLimitMiddleware(inner, 100), SlidingWindowLimiter(1, 60, Clock()))))
    await call(stack, "POST", "/api/chat")
    status, headers, _ = await call(stack, "POST", "/api/chat")
    assert status == 429 and headers["x-content-type-options"] == "nosniff" and len(headers["x-request-id"]) == 32
    assert headers["cache-control"] == "no-store" and inner.calls == 1