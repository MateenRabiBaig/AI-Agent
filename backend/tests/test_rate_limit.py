from datetime import datetime, timedelta

import pytest

from app.security.rate_limit import DailyCap, SlidingWindowLimiter, client_ip


class Clock:
    def __init__(self): self.t = 1000.0
    def __call__(self): return self.t
    def advance(self, s): self.t += s


def test_allows_up_to_the_limit_then_blocks_with_a_retry_hint():
    clock = Clock()
    lim = SlidingWindowLimiter(3, 60, clock)
    assert [lim.check("a").allowed for _ in range(3)] == [True, True, True]
    blocked = lim.check("a")
    assert blocked.allowed is False and 1 <= blocked.retry_after <= 60


def test_retry_after_counts_down_and_the_window_recovers():
    clock = Clock()
    lim = SlidingWindowLimiter(2, 60, clock)
    lim.check("a"); clock.advance(10); lim.check("a")
    assert lim.check("a").retry_after == 50                      # oldest hit leaves the window in 50 s
    clock.advance(50)
    assert lim.check("a").allowed is True                        # the first hit has now expired


def test_a_rejected_request_does_not_extend_the_block():
    clock = Clock()
    lim = SlidingWindowLimiter(1, 60, clock)
    lim.check("a")
    for _ in range(20):
        clock.advance(1)
        assert lim.check("a").allowed is False                   # hammering while blocked
    clock.advance(41)                                            # 61 s after the one allowed hit
    assert lim.check("a").allowed is True


def test_keys_are_independent():
    lim = SlidingWindowLimiter(1, 60, Clock())
    assert lim.check("a").allowed and lim.check("b").allowed
    assert not lim.check("a").allowed


def test_zero_limit_means_unlimited():
    lim = SlidingWindowLimiter(0, 60, Clock())
    assert all(lim.check("a").allowed for _ in range(1000))


def test_memory_is_bounded_when_an_attacker_rotates_addresses():
    clock = Clock()
    lim = SlidingWindowLimiter(5, 60, clock, max_keys=100)
    for i in range(5000):
        lim.check(f"10.0.{i // 250}.{i % 250}")
    assert len(lim) <= 100


def test_expired_keys_are_reclaimed_before_live_ones_are_evicted():
    clock = Clock()
    lim = SlidingWindowLimiter(1, 60, clock, max_keys=3)
    lim.check("old1"); lim.check("old2"); clock.advance(120)
    lim.check("live"); lim.check("new")                          # makes room by dropping the expired ones
    assert not lim.check("live").allowed                         # "live" kept its history


def test_daily_cap_counts_and_resets_on_a_new_day():
    now = [datetime(2026, 12, 8, 23, 0)]
    cap = DailyCap(2, lambda: now[0])
    assert cap.try_acquire() and cap.try_acquire() and not cap.try_acquire()
    now[0] += timedelta(hours=2)                                 # past midnight
    assert cap.try_acquire()


def test_daily_cap_zero_means_unlimited():
    cap = DailyCap(0, lambda: datetime(2026, 1, 1))
    assert all(cap.try_acquire() for _ in range(100))


def scope(peer="9.9.9.9", xff=None):
    headers = [(b"x-forwarded-for", xff.encode())] if xff is not None else []
    return {"client": (peer, 1), "headers": headers}


@pytest.mark.parametrize("trusted, xff, expected", [
    (0, "6.6.6.6", "9.9.9.9"),                       # not behind a proxy: a forged header is ignored
    (0, None, "9.9.9.9"),
    (1, "5.5.5.5", "5.5.5.5"),                       # one proxy appended the real client
    (1, "6.6.6.6, 5.5.5.5", "5.5.5.5"),              # client-forged prefix is ignored
    (2, "6.6.6.6, 5.5.5.5, 4.4.4.4", "5.5.5.5"),     # two proxies
    (2, "5.5.5.5", "9.9.9.9"),                       # fewer hops than expected: do not trust it
    (1, "", "9.9.9.9"),
    (1, None, "9.9.9.9"),
])
def test_client_ip_only_trusts_forwarded_hops_added_by_our_own_proxies(trusted, xff, expected):
    assert client_ip(scope(xff=xff), trusted) == expected


def test_client_ip_without_a_peer_is_unknown_not_a_crash():
    assert client_ip({"headers": []}, 0) == "unknown"