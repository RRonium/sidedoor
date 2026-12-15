"""Unit tests for the resilience primitives: every state change, with injected clocks."""

import asyncio
import itertools
import random
import time

import pytest

from sidedoor.resilience import (
    BreakerState,
    BudgetExceeded,
    CircuitBreaker,
    CreditGuard,
    LRUCache,
    SearchGate,
    SitePoliteness,
    backoff_delay,
    interleave_by_site,
    retry_after,
    site_key,
)


class Clock:
    def __init__(self) -> None:
        self.t = 1000.0

    def __call__(self) -> float:
        return self.t

    def advance(self, s: float) -> None:
        self.t += s


def test_backoff_is_full_jitter_and_capped():
    rng = random.Random(7)
    for attempt in range(8):
        ceiling = min(5.0, 0.5 * 2 ** attempt)
        delays = [backoff_delay(attempt, base=0.5, cap=5.0, rng=rng) for _ in range(200)]
        assert all(0 <= d <= ceiling for d in delays)
        assert max(delays) > ceiling * 0.8  # really spread, not a constant
    assert backoff_delay(-3, base=1, cap=2, rng=rng) <= 1


def test_retry_after_parses_seconds_and_dates():
    assert retry_after("3", cap=20) == 3
    assert retry_after("100", cap=20) == 20
    assert retry_after("Wed, 21 Oct 2015 07:28:00 GMT", cap=20) == 0  # in the past
    assert retry_after("soon", cap=20) is None and retry_after(None, cap=20) is None


def test_breaker_opens_probes_and_closes():
    clock = Clock()
    b = CircuitBreaker("fetch", threshold=3, cooldown_s=30, clock=clock)
    b.failure()
    b.failure()
    assert b.state is BreakerState.closed and b.allow()
    b.failure()
    assert b.state is BreakerState.open and not b.allow() and b.trips == 1
    assert 29 < b.retry_in() <= 30
    clock.advance(31)
    assert b.state is BreakerState.half_open
    assert b.allow() and not b.allow()  # exactly one probe
    b.failure()  # probe failed: open again for a full cool-down
    assert b.state is BreakerState.open and b.trips == 2
    clock.advance(31)
    assert b.allow()
    b.success()
    assert b.state is BreakerState.closed and b.failures == 0 and b.allow()


def test_breaker_replaces_a_probe_that_never_reported():
    clock = Clock()
    b = CircuitBreaker("agent", threshold=1, cooldown_s=10, clock=clock)
    b.failure()
    clock.advance(11)
    assert b.allow()  # probe sent, then cancelled without reporting
    assert not b.allow()
    clock.advance(11)
    assert b.allow()


def test_breaker_success_resets_consecutive_failures():
    b = CircuitBreaker("x", threshold=3, cooldown_s=1)
    b.failure()
    b.failure()
    b.success()
    b.failure()
    b.failure()
    assert b.state is BreakerState.closed


@pytest.mark.parametrize(("url", "key"), [
    ("https://hack-x.devfolio.co/", "devfolio.co"),
    ("https://www.unstop.com/hackathons/a", "unstop.com"),
    ("https://cs.vit.ac.in/events", "vit.ac.in"),
    ("https://events.iitm.ac.in", "iitm.ac.in"),
    ("https://example.co.uk/x", "example.co.uk"),
    ("https://lu.ma/abc", "lu.ma"),
    ("not a url", ""),
])
def test_site_key(url, key):
    assert site_key(url) == key


def test_interleave_spreads_sites():
    urls = [f"https://unstop.com/{i}" for i in range(4)] + ["https://a.devfolio.co/", "https://b.devfolio.co/", "https://devpost.com/x"]
    out = interleave_by_site(urls)
    assert sorted(out) == sorted(urls)
    assert [site_key(u) for u in out[:3]] == ["unstop.com", "devfolio.co", "devpost.com"]


def test_lru_cache_evicts_oldest_and_expires():
    clock = Clock()
    c = LRUCache(max_items=2, ttl_s=10, clock=clock)
    c.put("a", 1)
    c.put("b", 2)
    assert c.get("a") == 1  # a is now most recent
    c.put("c", 3)  # evicts b
    assert c.get("b") is None and c.get("a") == 1 and c.evictions == 1
    clock.advance(11)
    assert c.get("a") is None and len(c) == 1
    assert c.stats()["hits"] == 2


async def test_politeness_caps_pages_in_flight_per_site():
    pol = SitePoliteness(pages_per_site=4, min_interval_s=0)
    peak = {"n": 0}

    async def read(n: int, site: str):
        async with pol.slot([f"https://{site}/{i}" for i in range(n)]):
            peak["n"] = max(peak["n"], pol.in_flight().get(site, 0))
            await asyncio.sleep(0.02)

    await asyncio.gather(*(read(3, "unstop.com") for _ in range(4)), read(10, "devpost.com"))
    assert peak["n"] <= 4
    assert pol.in_flight() == {}


async def test_politeness_spaces_request_starts():
    pol = SitePoliteness(pages_per_site=10, min_interval_s=0.05)
    starts: list[float] = []

    async def read():
        async with pol.slot(["https://unstop.com/x"]):
            starts.append(time.monotonic())

    await asyncio.gather(*(read() for _ in range(3)))
    gaps = [b - a for a, b in itertools.pairwise(starts)]
    assert all(g >= 0.045 for g in gaps) and pol.waited_s > 0


async def test_politeness_releases_slots_on_error():
    pol = SitePoliteness(pages_per_site=1, min_interval_s=0)
    with pytest.raises(RuntimeError):
        async with pol.slot(["https://a.com/1"]):
            raise RuntimeError("x")
    async with asyncio.timeout(1):
        async with pol.slot(["https://a.com/2"]):
            pass


def test_credit_guard_reserves_and_refuses():
    spent = {"usd": 0.3}
    g = CreditGuard(daily_budget_usd=1.0, run_estimate_usd=0.32, spent_since=lambda _t: spent["usd"])
    a = g.reserve()
    g.reserve()  # 0.3 + 0.64 = 0.94
    with pytest.raises(BudgetExceeded) as err:
        g.reserve()
    assert err.value.reason == "daily_budget_reached" and g.refusals == 1
    g.release(a)
    assert g.check()[0]
    assert g.status()["reserved_usd"] == pytest.approx(0.32)
    off = CreditGuard(daily_budget_usd=0, run_estimate_usd=0.32, spent_since=lambda _t: 0)
    assert off.check() == (False, "agent_disabled")


def test_credit_guard_counts_only_today():
    seen = {}

    def spent_since(t):
        seen["t"] = t
        return 0.0

    g = CreditGuard(daily_budget_usd=1, run_estimate_usd=0.1, spent_since=spent_since)
    g.spent_today()
    assert time.time() - seen["t"] < 86400 and seen["t"] <= time.time()


def test_search_gate_admits_one_and_expires_leases():
    clock = Clock()
    gate = SearchGate(limit=1, max_hold_s=60, clock=clock)
    lease = gate.try_acquire()
    assert lease and gate.active == 1
    assert gate.try_acquire() is None and gate.rejected == 1
    assert 5 <= gate.retry_after_s() <= 60
    lease.release()
    lease.release()  # idempotent
    assert gate.active == 0
    stuck = gate.try_acquire()
    clock.advance(61)
    assert gate.try_acquire() is not None and stuck.released  # the stuck lease expired
