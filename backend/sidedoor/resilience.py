"""Resilience primitives used by the TinyFish client, the orchestrator and the API.

    backoff_delay      full-jitter exponential backoff (retries never synchronise)
    retry_after        honours a server's Retry-After header, capped
    CircuitBreaker     stops calling something that keeps failing, probes again after a cool-down
    BreakerBoard       one breaker per name (a TinyFish product, or a target site)
    site_key           groups hosts by site: hack-x.devfolio.co and devfolio.co are one site
    SitePoliteness     caps pages in flight per site and spaces out request starts
    LRUCache           bounded session cache with a time-to-live
    CreditGuard        daily spend cap for paid TinyFish calls, with reservations for runs in flight
    SearchGate         admits at most N heavy searches at once; leases expire so none can leak

Everything is plain asyncio with injectable clocks, so every behaviour is unit-tested."""

from __future__ import annotations

import asyncio
import contextlib
import random
import time
from collections import OrderedDict, deque
from collections.abc import AsyncIterator, Callable, Iterable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import datetime
from email.utils import parsedate_to_datetime
from enum import StrEnum
from typing import Any
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

Clock = Callable[[], float]
IST = ZoneInfo("Asia/Kolkata")


# --- retries ------------------------------------------------------------------------------
def backoff_delay(attempt: int, *, base: float, cap: float, rng: random.Random | None = None) -> float:
    """Full jitter: uniform(0, min(cap, base * 2**attempt)). Spreads retries from many callers."""
    ceiling = min(cap, base * (2 ** max(0, attempt)))
    return (rng or random).uniform(0, ceiling)


def retry_after(value: str | None, *, cap: float) -> float | None:
    """Seconds to wait from a Retry-After header (delta-seconds or HTTP date), capped."""
    if not value:
        return None
    value = value.strip()
    try:
        secs = float(value)
    except ValueError:
        try:
            when = parsedate_to_datetime(value)
        except (TypeError, ValueError):
            return None
        secs = when.timestamp() - time.time()
    return max(0.0, min(cap, secs))


# --- circuit breakers -----------------------------------------------------------------------
class BreakerState(StrEnum):
    closed = "closed"
    open = "open"
    half_open = "half_open"


class CircuitBreaker:
    """Closed: calls flow. After `threshold` consecutive failures it opens and refuses calls for
    `cooldown_s`. Then it lets exactly one probe through (half-open): success closes it, failure
    re-opens it for another cool-down."""

    def __init__(self, name: str, *, threshold: int = 5, cooldown_s: float = 30.0,
                 clock: Clock = time.monotonic) -> None:
        self.name, self.threshold, self.cooldown_s, self._clock = name, max(1, threshold), cooldown_s, clock
        self.failures = 0
        self.opened_at: float | None = None
        self.trips = 0
        self._probing = False
        self._probe_at = 0.0

    @property
    def state(self) -> BreakerState:
        if self.opened_at is None:
            return BreakerState.closed
        if self._clock() - self.opened_at >= self.cooldown_s:
            return BreakerState.half_open
        return BreakerState.open

    def retry_in(self) -> float:
        if self.opened_at is None:
            return 0.0
        return max(0.0, self.cooldown_s - (self._clock() - self.opened_at))

    def allow(self) -> bool:
        state = self.state
        if state is BreakerState.closed:
            return True
        # One probe at a time; a probe that never reported back (cancelled) is replaced after a cool-down.
        if state is BreakerState.half_open and (not self._probing or self._clock() - self._probe_at >= self.cooldown_s):
            self._probing, self._probe_at = True, self._clock()
            return True
        return False

    def success(self) -> None:
        self.failures, self.opened_at, self._probing = 0, None, False

    def failure(self) -> None:
        self.failures += 1
        if self.state is BreakerState.half_open or self._probing or self.failures >= self.threshold:
            if self.opened_at is None or self._probing:
                self.trips += 1
            self.opened_at, self._probing = self._clock(), False

    def snapshot(self) -> dict[str, Any]:
        return {"state": self.state.value, "failures": self.failures, "trips": self.trips,
                "retry_in_s": round(self.retry_in(), 1)}


class BreakerBoard:
    def __init__(self, *, threshold: int, cooldown_s: float, clock: Clock = time.monotonic) -> None:
        self.threshold, self.cooldown_s, self._clock = threshold, cooldown_s, clock
        self._items: dict[str, CircuitBreaker] = {}

    def get(self, name: str) -> CircuitBreaker:
        if name not in self._items:
            self._items[name] = CircuitBreaker(name, threshold=self.threshold, cooldown_s=self.cooldown_s,
                                               clock=self._clock)
        return self._items[name]

    def is_open(self, name: str) -> bool:
        b = self._items.get(name)
        return bool(b) and b.state is BreakerState.open

    def snapshot(self, *, only_unhealthy: bool = False) -> dict[str, dict]:
        return {n: b.snapshot() for n, b in sorted(self._items.items())
                if not only_unhealthy or b.failures or b.state is not BreakerState.closed}


# --- per-site politeness ----------------------------------------------------------------------
_SECOND_LEVEL = {"co", "ac", "edu", "gov", "org", "net", "res", "nic", "com"}


def site_key(url: str) -> str:
    """Registrable site of a URL. `hack-x.devfolio.co` -> devfolio.co, `cs.vit.ac.in` -> vit.ac.in."""
    host = (urlparse(url).hostname or "").lower().removeprefix("www.")
    parts = [p for p in host.split(".") if p]
    if len(parts) >= 3 and len(parts[-1]) == 2 and parts[-2] in _SECOND_LEVEL:
        return ".".join(parts[-3:])
    return ".".join(parts[-2:]) if len(parts) >= 2 else host


def interleave_by_site(urls: Iterable[str]) -> list[str]:
    """Round-robin URLs across sites so each batch touches each site lightly."""
    groups: OrderedDict[str, list[str]] = OrderedDict()
    for u in urls:
        groups.setdefault(site_key(u), []).append(u)
    out: list[str] = []
    while groups:
        for k in list(groups):
            out.append(groups[k].pop(0))
            if not groups[k]:
                del groups[k]
    return out


class _WeightedSlots:
    """A semaphore where one acquire can take several units (pages) at once.

    First come, first served, so a batch of ten is never starved by a stream of single pages.
    `release` is synchronous: it cannot be interrupted by a cancellation, so units never leak."""

    def __init__(self, capacity: int) -> None:
        self.capacity, self.used = capacity, 0
        self._waiters: deque[tuple[int, asyncio.Future[None]]] = deque()

    async def acquire(self, n: int) -> int:
        n = max(1, min(n, self.capacity))
        if not self._waiters and self.used + n <= self.capacity:
            self.used += n
            return n
        fut: asyncio.Future[None] = asyncio.get_running_loop().create_future()
        entry = (n, fut)
        self._waiters.append(entry)
        try:
            await fut
        except asyncio.CancelledError:
            if fut.done() and not fut.cancelled():  # granted in the same tick we were cancelled
                self.release(n)
            else:
                with contextlib.suppress(ValueError):
                    self._waiters.remove(entry)
                self._wake()  # whoever is behind us may fit now
            raise
        return n

    def release(self, n: int) -> None:
        self.used = max(0, self.used - n)
        self._wake()

    def _wake(self) -> None:
        while self._waiters:
            n, fut = self._waiters[0]
            if fut.done():  # a waiter that was cancelled
                self._waiters.popleft()
                continue
            if self.used + n > self.capacity:
                return
            self._waiters.popleft()
            self.used += n
            fut.set_result(None)


class SitePoliteness:
    """At most `pages_per_site` pages in flight for one site, and request starts for a site at
    least `min_interval_s` apart. TinyFish does the reading, but the target site still feels it."""

    def __init__(self, *, pages_per_site: int = 12, min_interval_s: float = 0.25,
                 clock: Clock = time.monotonic, sleep: Callable[[float], Any] = asyncio.sleep) -> None:
        self.pages_per_site, self.min_interval_s = max(1, pages_per_site), max(0.0, min_interval_s)
        self._clock, self._sleep = clock, sleep
        self._slots: dict[str, _WeightedSlots] = {}
        self._next_start: dict[str, float] = {}
        self._locks: dict[str, asyncio.Lock] = {}
        self.waited_s = 0.0

    def in_flight(self) -> dict[str, int]:
        return {k: s.used for k, s in self._slots.items() if s.used}

    @asynccontextmanager
    async def slot(self, urls: Iterable[str]) -> AsyncIterator[None]:
        counts: dict[str, int] = {}
        for u in urls:
            k = site_key(u)
            counts[k] = counts.get(k, 0) + 1
        held: list[tuple[str, int]] = []
        try:
            for k in sorted(counts):  # fixed order: no deadlock between batches
                slots = self._slots.setdefault(k, _WeightedSlots(self.pages_per_site))
                held.append((k, await slots.acquire(counts[k])))
                lock = self._locks.setdefault(k, asyncio.Lock())
                async with lock:
                    wait = self._next_start.get(k, 0.0) - self._clock()
                    if wait > 0:
                        self.waited_s += wait
                        await self._sleep(wait)
                    self._next_start[k] = self._clock() + self.min_interval_s
            yield
        finally:
            for k, n in held:
                self._slots[k].release(n)


# --- bounded cache -----------------------------------------------------------------------------
class LRUCache:
    def __init__(self, *, max_items: int = 1024, ttl_s: float = 900.0, clock: Clock = time.monotonic) -> None:
        self.max_items, self.ttl_s, self._clock = max(1, max_items), ttl_s, clock
        self._items: OrderedDict[str, tuple[float, Any]] = OrderedDict()
        self.hits = self.misses = self.evictions = 0

    def get(self, key: str) -> Any | None:
        item = self._items.get(key)
        if item is None or self._clock() - item[0] >= self.ttl_s:
            if item is not None:
                del self._items[key]
            self.misses += 1
            return None
        self._items.move_to_end(key)
        self.hits += 1
        return item[1]

    def put(self, key: str, value: Any) -> None:
        self._items[key] = (self._clock(), value)
        self._items.move_to_end(key)
        while len(self._items) > self.max_items:
            self._items.popitem(last=False)
            self.evictions += 1

    def __len__(self) -> int:
        return len(self._items)

    def clear(self) -> None:
        self._items.clear()

    def stats(self) -> dict[str, int]:
        return {"items": len(self._items), "hits": self.hits, "misses": self.misses, "evictions": self.evictions}


# --- credit guard ---------------------------------------------------------------------------------
class BudgetExceeded(RuntimeError):
    def __init__(self, reason: str, message: str) -> None:
        super().__init__(message)
        self.reason = reason


class CreditGuard:
    """Caps paid TinyFish spend per calendar day (IST). A run reserves its estimated cost before it
    starts, so two runs in flight cannot both slip under the cap. Search and Fetch are free on this
    plan and are never blocked."""

    def __init__(self, *, daily_budget_usd: float, run_estimate_usd: float,
                 spent_since: Callable[[float], float], now: Callable[[], datetime] | None = None) -> None:
        self.daily_budget_usd = max(0.0, daily_budget_usd)
        self.run_estimate_usd = max(0.0, run_estimate_usd)
        self._spent_since = spent_since
        self._now = now or (lambda: datetime.now(IST))
        self.reserved_usd = 0.0
        self._recovered: tuple[float, float] = (0.0, 0.0)  # (day, spend on it that the ledger does not hold)
        self.refusals = 0

    def day_start(self) -> float:
        return self._now().replace(hour=0, minute=0, second=0, microsecond=0).timestamp()

    def spent_today(self) -> float:
        day = self.day_start()
        return round(self._spent_since(day) + (self._recovered[1] if self._recovered[0] == day else 0.0), 4)

    def recover(self, day: float, amount: float) -> None:
        """Counts spend of that day which the ledger has lost."""
        self._recovered = (day, amount)

    def check(self, amount: float | None = None) -> tuple[bool, str | None]:
        amount = self.run_estimate_usd if amount is None else amount
        if self.daily_budget_usd <= 0:
            return False, "agent_disabled"
        if self.spent_today() + self.reserved_usd + amount > self.daily_budget_usd:
            return False, "daily_budget_reached"
        return True, None

    def reserve(self, amount: float | None = None) -> float:
        amount = self.run_estimate_usd if amount is None else amount
        ok, reason = self.check(amount)
        if not ok:
            self.refusals += 1
            msg = ("Paid TinyFish calls are switched off (DAILY_BUDGET_USD=0)." if reason == "agent_disabled" else
                   f"Today's TinyFish budget of ${self.daily_budget_usd:.2f} is used up; free tiers still run.")
            raise BudgetExceeded(reason or "daily_budget_reached", msg)
        self.reserved_usd += amount
        return amount

    def release(self, amount: float) -> None:
        self.reserved_usd = max(0.0, round(self.reserved_usd - amount, 6))

    def status(self) -> dict[str, Any]:
        ok, reason = self.check()
        return {"daily_budget_usd": self.daily_budget_usd, "spent_today_usd": self.spent_today(),
                "reserved_usd": round(self.reserved_usd, 4), "run_estimate_usd": self.run_estimate_usd,
                "agent_allowed": ok, "reason": reason, "refusals": self.refusals}


# --- one heavy search at a time ------------------------------------------------------------------
@dataclass
class Lease:
    gate: SearchGate
    id: int
    taken_at: float
    released: bool = False

    def release(self) -> None:
        if not self.released:
            self.released = True
            self.gate._leases.pop(self.id, None)


class SearchGate:
    """Admits at most `limit` searches at once. A lease that is never released (a client that
    vanished before streaming began) expires after `max_hold_s`, so the gate cannot jam."""

    def __init__(self, *, limit: int = 1, max_hold_s: float = 600.0, clock: Clock = time.monotonic) -> None:
        self.limit, self.max_hold_s, self._clock = max(1, limit), max_hold_s, clock
        self._leases: dict[int, Lease] = {}
        self._seq = 0
        self.rejected = 0

    def _expire(self) -> None:
        now = self._clock()
        for lid, lease in list(self._leases.items()):
            if now - lease.taken_at > self.max_hold_s:
                lease.released = True
                del self._leases[lid]

    @property
    def active(self) -> int:
        self._expire()
        return len(self._leases)

    def try_acquire(self) -> Lease | None:
        self._expire()
        if len(self._leases) >= self.limit:
            self.rejected += 1
            return None
        self._seq += 1
        lease = Lease(self, self._seq, self._clock())
        self._leases[lease.id] = lease
        return lease

    def retry_after_s(self) -> int:
        if not self._leases:
            return 0
        oldest = min(lease.taken_at for lease in self._leases.values())
        return max(5, min(60, int(120 - (self._clock() - oldest))))
