"""In-memory rate limiting. Correct for ONE server process; with several processes each keeps its own counts
(use a shared store such as Redis at that point). Counts reset when the process restarts."""
import time
from collections import OrderedDict, deque
from dataclasses import dataclass
from datetime import datetime
from math import ceil
from typing import Callable


@dataclass(frozen=True)
class Decision:
    allowed: bool
    retry_after: int = 0          # whole seconds the caller should wait


class SlidingWindowLimiter:
    """At most `limit` hits per `window_s` seconds for each key (e.g. a client IP)."""

    def __init__(self, limit: int, window_s: float = 60.0, clock: Callable[[], float] = time.monotonic,
                 max_keys: int = 10_000) -> None:
        self._limit = limit
        self._window = window_s
        self._clock = clock
        self._max_keys = max_keys
        self._hits: "OrderedDict[str, deque[float]]" = OrderedDict()

    def check(self, key: str) -> Decision:
        """Records the hit if allowed. A rejected request is NOT recorded, so retrying later can succeed."""
        if self._limit <= 0:
            return Decision(True)
        now = self._clock()
        hits = self._hits.get(key)
        if hits is None:
            self._make_room(now)
            hits = self._hits[key] = deque()
        else:
            self._hits.move_to_end(key)
        while hits and now - hits[0] >= self._window:
            hits.popleft()
        if len(hits) >= self._limit:
            return Decision(False, max(1, ceil(self._window - (now - hits[0]))))
        hits.append(now)
        return Decision(True)

    def _make_room(self, now: float) -> None:
        """Bound memory: an attacker rotating through many addresses must not grow this forever."""
        if len(self._hits) < self._max_keys:
            return
        for key in [k for k, h in self._hits.items() if not h or now - h[-1] >= self._window]:
            del self._hits[key]
        while len(self._hits) >= self._max_keys:
            self._hits.popitem(last=False)                    # drop the least recently used key

    def __len__(self) -> int:
        return len(self._hits)


class DailyCap:
    """A global ceiling on requests per calendar day: protects the LLM quota/bill from a flood."""

    def __init__(self, limit: int, clock: Callable[[], datetime]) -> None:
        self._limit = limit
        self._clock = clock
        self._day = None
        self._count = 0

    def try_acquire(self) -> bool:
        if self._limit <= 0:
            return True
        today = self._clock().date()
        if today != self._day:
            self._day, self._count = today, 0
        if self._count >= self._limit:
            return False
        self._count += 1
        return True


def client_ip(scope: dict, trusted_proxies: int = 0) -> str:
    """The caller's address. X-Forwarded-For is client-controlled, so it is only believed for the hops that
    our own `trusted_proxies` proxies appended: the real client is the entry just before those."""
    peer = scope["client"][0] if scope.get("client") else "unknown"
    if trusted_proxies <= 0:
        return peer
    forwarded = ""
    for name, value in scope.get("headers", []):
        if name == b"x-forwarded-for":
            forwarded = value.decode("latin-1")
            break
    parts = [p.strip() for p in forwarded.split(",") if p.strip()]
    return parts[-trusted_proxies] if len(parts) >= trusted_proxies else peer