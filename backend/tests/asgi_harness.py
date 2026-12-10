"""A tiny way to drive an ASGI app in tests, with no web framework."""
import json


async def call(app, method="GET", path="/", headers=None, body_chunks=(b"",), client=("1.2.3.4", 5000)):
    scope = {"type": "http", "method": method, "path": path, "query_string": b"", "client": client,
             "headers": [(k.lower().encode(), v.encode("latin-1")) for k, v in (headers or {}).items()]}
    chunks = list(body_chunks)

    async def receive():
        if chunks:
            body = chunks.pop(0)
            return {"type": "http.request", "body": body, "more_body": bool(chunks)}
        return {"type": "http.disconnect"}

    sent = []

    async def send(message):
        sent.append(message)

    await app(scope, receive, send)
    start = next((m for m in sent if m["type"] == "http.response.start"), None)
    body = b"".join(m.get("body", b"") for m in sent if m["type"] == "http.response.body")
    hdrs = {}
    for k, v in (start or {}).get("headers", []):
        hdrs[k.decode().lower()] = v.decode("latin-1")
    return (start["status"] if start else None), hdrs, body


class RecordingApp:
    """Echoes the request body it managed to read; counts how often it was invoked."""

    def __init__(self, status=200, headers=None):
        self.calls, self.status, self.extra = 0, status, headers or []

    async def __call__(self, scope, receive, send):
        self.calls += 1
        body = b""
        while True:
            message = await receive()
            body += message.get("body", b"")
            if not message.get("more_body"):
                break
        await send({"type": "http.response.start", "status": self.status,
                    "headers": [(b"content-type", b"text/plain"), *self.extra]})
        await send({"type": "http.response.body", "body": body})


def j(body: bytes):
    return json.loads(body.decode())