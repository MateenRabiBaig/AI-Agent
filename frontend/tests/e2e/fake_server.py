"""Serves the frontend and a canned /api/chat so the UI can be tested in a real browser.

This is a test double for the BACKEND. It says nothing about the agent: replies are scripted by
keywords in the visitor's message so the UI's behaviour (errors, retries, hostile content) can be driven.
"""
import json
import sys
import threading
import time
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

# Use the backend's CSP so browser tests catch UI violations.
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "backend"))
from app.security.middleware import SecurityHeadersMiddleware  # noqa: E402

UI_CSP = SecurityHeadersMiddleware(None, embed_origins=["https://www.shellsorttechnologies.com"])._ui_csp

FRONTEND = Path(__file__).resolve().parents[2] / "public"


class State:
    def __init__(self):
        self.requests: list[dict] = []
        self.flaky_seen: set[str] = set()
        self.sessions = 0
        self.lock = threading.Lock()


def make_handler(state: State):
    class Handler(SimpleHTTPRequestHandler):
        def __init__(self, *a, **kw):
            super().__init__(*a, directory=str(FRONTEND), **kw)

        def log_message(self, *args):
            pass

        def end_headers(self):
            if not self.path.startswith("/api"):
                self.send_header("Content-Security-Policy", UI_CSP)
                self.send_header("X-Content-Type-Options", "nosniff")
            super().end_headers()

        def _json(self, code, body):
            data = json.dumps(body).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            if self.path == "/_debug/requests":
                return self._json(200, state.requests)
            return super().do_GET()

        def do_POST(self):
            if self.path != "/api/chat":
                return self._json(404, {})
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            msg, sid = body["message"], body.get("session_id")
            with state.lock:
                state.requests.append({"session_id": sid, "message": msg})
                if not sid:
                    state.sessions += 1
                    sid = f"sess-{state.sessions}"
            low = msg.lower()
            if "busy" in low:
                return self._json(503, {"detail": "busy"})
            if "limit" in low:
                return self._json(429, {"detail": "slow down"})
            if "garbage" in low:
                self.send_response(200); self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", "9"); self.end_headers(); self.wfile.write(b"not json!"); return
            if "flaky" in low and msg not in state.flaky_seen:
                state.flaky_seen.add(msg)
                return self._json(503, {"detail": "busy"})
            if "slow" in low:
                time.sleep(0.8)
            reply, tools = f"You said: {msg}", ["search_knowledge"]
            if "estimate" in low:
                reply, tools = "Sample estimate: INR 3,20,000 to INR 8,40,000. This is not a quotation.", ["estimate_scope"]
            elif "lead" in low:
                reply, tools = "Recorded for the team to review.", ["capture_lead"]
            elif "xss" in low:
                reply = '<img src=x onerror="window.__xss=1"> <script>window.__xss=2</script> <b>bold</b> &lt;i&gt;'
            elif "links" in low:
                reply = ("Email contact@shellsorttechnologies.com or visit https://shellsorttechnologies.com/. "
                         "Never click javascript:alert(1) or <a href=\"javascript:alert(1)\">this</a>.")
            elif "long" in low:
                reply = "\n".join(f"Line {i}" for i in range(1, 60))
            actions = [{"tool": t, "ok": True} for t in tools]
            if "declined" in low:
                reply, tools = "Understood, nothing was saved.", ["capture_lead"]
                actions = [{"tool": "capture_lead", "ok": False}]
            self._json(200, {"session_id": sid, "reply": reply, "tools_used": tools, "actions": actions})

    return Handler


def start(port: int = 0):
    state = State()
    server = ThreadingHTTPServer(("127.0.0.1", port), make_handler(state))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, state, f"http://127.0.0.1:{server.server_address[1]}"
