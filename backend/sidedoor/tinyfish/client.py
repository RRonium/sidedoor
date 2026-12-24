"""Async client for the TinyFish REST APIs: Search, Fetch, Agent (SSE), Runs, Browser, Monitor.

It owns every rule about how SideDoor touches the network:
  * timeouts on every call, bounded concurrency (2 agent runs, N fetches)
  * retries for transient failures only (429, 5xx, transport), full-jitter backoff, Retry-After
  * a circuit breaker per TinyFish product, and one per target site
  * politeness per target site: pages in flight capped, request starts spaced out
  * single-flight: identical reads in flight at the same moment share one call
  * a bounded session cache, and an estimated-cost ledger for every call
  * a daily budget for paid calls; an agent run that is abandoned is cancelled on TinyFish
It never retries a block, never solves CAPTCHAs, never logs in."""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import logging
import re
import time
from collections import Counter
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

import httpx

from ..config import Settings
from ..resilience import (
    BreakerBoard,
    BudgetExceeded,
    CreditGuard,
    LRUCache,
    SitePoliteness,
    backoff_delay,
    retry_after,
    site_key,
)
from ..store import Store

log = logging.getLogger("sidedoor.tinyfish")

BLOCK_MARKERS = (
    "are you a robot", "access denied", "verify you are human", "unusual traffic",
    "cf-chl", "attention required",
)
# "blocked" and "captcha" are also ordinary words ("Unblocked", a hackathon about CAPTCHAs), so they
# count only in the wording a refusal actually uses.
_BLOCK_PHRASE = re.compile(
    r"\b(?:you(?:'ve| have| are| were)?(?: been)?|(?:access|request|ip(?: address)?|connection|traffic|page)"
    r"(?: has been| is| was)?) blocked\b"
    r"|(?<![-\w])blocked (?:by|due to|because|for security)\b"
    r"|\b(?:complete|solve|enter|pass|encountered|hit|shows?|showed)\b[^.\n]{0,30}\b(?:the|this) (?:re|h)?captcha\b"
    r"|\bcaptcha (?:challenge|verification|required|appeared|detected|wall|page|shown|to continue|to proceed)\b"
    r"|\b(?:re|h)?captcha\b[^.\n]{0,30}\bto (?:continue|proceed)\b"
    r"|^[\W\d]*(?:blocked|(?:re|h)?captcha)\W*$", re.M)
TRANSIENT_STATUS = {429, 500, 502, 503, 504}
# Fetch errors that say the site (not the page) is struggling or refusing us.
_SITE_FAILURE = re.compile(r"block|captcha|timeout|timed.?out|unavailable|unreachable|connect|dns|reset|"
                           r"refused|ssl|tls|\b5\d\d\b", re.I)

Emit = Callable[[str, dict], Awaitable[None]]


class TinyFishError(RuntimeError):
    def __init__(self, product: str, code: str, message: str = "", status: int | None = None):
        super().__init__(f"{product}: {code} {message}".strip())
        self.product, self.code, self.message, self.status = product, code, message, status


class _OwnerCancelled(Exception):
    """The caller that owned a shared request was cancelled before it answered."""


class NotConfigured(TinyFishError):
    def __init__(self) -> None:
        super().__init__("config", "missing_api_key", "TINYFISH_API_KEY is not set")


def is_block(error: str | None) -> bool:
    """True for a Fetch or Agent error code that says the site refused us."""
    return re.search(r"block|captcha|bot_check", error or "", re.I) is not None


def looks_blocked(text: str | None) -> bool:
    """Heuristic from TinyFish's docs: COMPLETED does not mean the goal succeeded."""
    if not text:
        return False
    head = text[:4000].lower()
    return len(head) < 3500 and (any(m in head for m in BLOCK_MARKERS) or bool(_BLOCK_PHRASE.search(head)))


@dataclass
class AgentOutcome:
    run_id: str | None
    status: str
    result: Any
    error: str | None = None
    streaming_url: str | None = None
    steps: int = 0
    progress: list[str] = field(default_factory=list)
    duration_s: float = 0.0

    @property
    def ok(self) -> bool:
        if self.status != "COMPLETED" or self.result is None:
            return False
        blob = json.dumps(self.result)[:4000].lower() if not isinstance(self.result, str) else self.result
        return not (isinstance(self.result, dict) and self.result.get("blocked")) and not (
            looks_blocked(blob) and len(blob) < 600
        )


class TinyFishClient:
    def __init__(self, settings: Settings, store: Store, *, transport: httpx.AsyncBaseTransport | None = None):
        self.s = settings
        self.store = store
        self._http = httpx.AsyncClient(
            transport=transport,
            headers={"X-API-Key": settings.tinyfish_api_key, "User-Agent": "SideDoor/0.8"},
            timeout=httpx.Timeout(settings.fetch_timeout_s, connect=20.0),
            limits=httpx.Limits(max_connections=40, max_keepalive_connections=20),
        )
        self._agent_sem = asyncio.Semaphore(max(1, settings.agent_concurrency))
        self._fetch_sem = asyncio.Semaphore(max(1, settings.fetch_concurrency))
        self.cache = LRUCache(max_items=settings.cache_max_items, ttl_s=settings.cache_ttl_s)
        self.breakers = BreakerBoard(threshold=settings.breaker_threshold, cooldown_s=settings.breaker_cooldown_s)
        self.site_breakers = BreakerBoard(threshold=settings.site_breaker_threshold,
                                          cooldown_s=settings.site_breaker_cooldown_s)
        self.politeness = SitePoliteness(pages_per_site=settings.pages_per_site,
                                         min_interval_s=settings.site_min_interval_s)
        self.guard = CreditGuard(daily_budget_usd=settings.daily_budget_usd,
                                 run_estimate_usd=settings.agent_run_estimate_usd,
                                 spent_since=store.spend_since)
        self.counters: Counter[str] = Counter()
        self._inflight: dict[str, asyncio.Future] = {}
        self._browser_holds: dict[str, float] = {}  # session id -> budget held while it is open
        self._background: set[asyncio.Task] = set()
        self.key_rejected = False  # TinyFish's last answer was a 401
        self._recovered_day: float | None = None  # the day whose earlier spend has been read back
        self._recover_lock = asyncio.Lock()

    async def aclose(self) -> None:
        for _ in range(5):  # searches cancelled a moment ago still have to ask for their runs to be cancelled
            await asyncio.sleep(0)
        if self._background:  # let run cancellations reach TinyFish before the pool closes
            await asyncio.wait(self._background, timeout=5)
        await self._http.aclose()

    def stats(self) -> dict[str, Any]:
        return {
            "counters": dict(sorted(self.counters.items())), "cache": self.cache.stats(),
            "breakers": self.breakers.snapshot(), "sites_unhealthy": self.site_breakers.snapshot(only_unhealthy=True),
            "pages_in_flight": self.politeness.in_flight(), "politeness_wait_s": round(self.politeness.waited_s, 2),
            "agent_slots_free": self._agent_sem._value, "budget": self.guard.status(),
        }

    # --- helpers -------------------------------------------------------------------
    def _require_key(self) -> None:
        if not self.s.has_tinyfish:
            raise NotConfigured()

    def _spawn(self, coro) -> None:
        task = asyncio.create_task(coro)
        self._background.add(task)
        task.add_done_callback(self._background.discard)

    @staticmethod
    def _key(*parts: Any) -> str:
        return hashlib.sha256(json.dumps(parts, sort_keys=True, default=str).encode()).hexdigest()

    def _log(self, ctx_search: str | None, product: str, source: str | None, units: float,
             ok: bool, note: str | None = None) -> None:
        rate = {
            "agent": self.s.rate_agent_step, "browser": self.s.rate_browser_minute,
            "monitor": self.s.rate_monitor_run, "search": self.s.rate_search,
            "fetch": self.s.rate_fetch,
        }.get(product, 0.0)
        self.store.log(search_id=ctx_search, product=product, source=source, units=units,
                       cost_usd=round(units * rate, 5), ok=ok, note=note)

    def _reserve(self, product: str, amount: float | None = None) -> float:
        try:
            return self.guard.reserve(amount)
        except BudgetExceeded as exc:
            self.counters["budget_refusals"] += 1
            raise TinyFishError(product, exc.reason, str(exc), 402) from exc

    async def _backoff(self, product: str, attempt: int, header: str | None, why: str) -> None:
        delay = retry_after(header, cap=self.s.retry_after_cap_s)
        if delay is None:
            delay = backoff_delay(attempt, base=self.s.retry_base_s, cap=self.s.retry_cap_s)
        self.counters[f"retries_{product}"] += 1
        log.info("retrying %s in %.2fs (%s)", product, delay, why, extra={"attempt": attempt + 1})
        await asyncio.sleep(delay)

    async def _request(self, product: str, method: str, url: str, *, timeout: float,
                       attempts: int | None = None, want_json: bool = True, **kw) -> httpx.Response:
        """Transient failures (429, 5xx, timeouts, dropped connections) are retried with jittered
        backoff; anything else is an answer and is raised at once. A product that keeps failing
        trips its breaker, so a search stops hammering a service that is down. Calls that create
        something (a browser session, a monitor) pass attempts=1: retrying could create it twice."""
        breaker = self.breakers.get(product)
        if not breaker.allow():
            self.counters["breaker_rejections"] += 1
            raise TinyFishError(product, "circuit_open", f"TinyFish {product} paused after repeated failures; "
                                f"retrying in {breaker.retry_in():.0f}s", 503)
        attempts = max(1, attempts if attempts is not None else self.s.retry_attempts)
        for attempt in range(attempts):
            last_try = attempt == attempts - 1
            try:
                resp = await self._http.request(method, url, timeout=timeout, **kw)
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                if last_try:
                    breaker.failure()
                    code = "timeout" if isinstance(exc, httpx.TimeoutException) else "transport_error"
                    raise TinyFishError(product, code, str(exc) or type(exc).__name__) from exc
                await self._backoff(product, attempt, None, type(exc).__name__)
                continue
            if resp.status_code in TRANSIENT_STATUS and not last_try:
                await self._backoff(product, attempt, resp.headers.get("retry-after"), f"HTTP {resp.status_code}")
                continue
            if want_json and resp.status_code < 400 and not _is_json_object(resp):
                breaker.failure()  # a gateway page with a 200 is the service failing, not an answer
                raise TinyFishError(product, "bad_response", "TinyFish answered with something that is not JSON",
                                    502)
            if resp.status_code >= 500:
                breaker.failure()
            elif resp.status_code != 429:
                breaker.success()  # a 2xx or a 4xx is an answer: the service is up
            if resp.status_code == 401 or resp.status_code < 400:
                self.key_rejected = resp.status_code == 401
            if resp.status_code >= 400:
                code, message = "http_error", resp.text[:300]
                try:
                    err = resp.json().get("error", {})
                    if isinstance(err, dict):
                        code, message = err.get("code", code), err.get("message", message)
                except ValueError:
                    pass
                raise TinyFishError(product, str(code), message, resp.status_code)
            return resp
        raise TinyFishError(product, "retries_exhausted", url)  # unreachable; keeps type checkers honest

    async def _single_flight(self, flight: str, call: Callable[[], Awaitable[Any]]) -> tuple[Any, bool]:
        """Identical calls in flight at the same moment share one request. Returns (answer, shared).
        If the caller that owns the request is cancelled, a waiter makes the request itself
        instead of failing with it."""
        while (running := self._inflight.get(flight)) is not None:
            try:
                return await asyncio.shield(running), True
            except _OwnerCancelled:
                continue
        fut: asyncio.Future = asyncio.get_running_loop().create_future()
        fut.add_done_callback(lambda f: f.cancelled() or f.exception())  # never "exception never retrieved"
        self._inflight[flight] = fut
        try:
            answer = await call()
        except BaseException as exc:
            if not fut.done():
                fut.set_exception(exc if isinstance(exc, Exception) else _OwnerCancelled())
            raise
        else:
            fut.set_result(answer)
            return answer, False
        finally:
            if self._inflight.get(flight) is fut:
                del self._inflight[flight]

    # --- TinySearch ----------------------------------------------------------------
    async def search(self, query: str, *, search_id: str | None = None, source: str | None = None,
                     **params: Any) -> list[dict]:
        self._require_key()
        params = {k: v for k, v in params.items() if v is not None}
        key = self._key("search", query, params)
        if (hit := self.cache.get(key)) is not None:
            self._log(search_id, "cache", source, 1, True, "search")
            return hit
        q = {"query": query, **params}

        async def call() -> list[dict]:
            resp = await self._request("search", "GET", self.s.tinyfish_search_url, params=q,
                                       timeout=self.s.search_timeout_s)
            body = resp.json()
            rows = body.get("results") if isinstance(body, dict) else None
            return [r for r in rows or [] if isinstance(r, dict)]

        try:
            results, shared = await self._single_flight(f"search:{key}", call)
        except TinyFishError:
            self._log(search_id, "search", source, 1, False)  # never the query: it holds the student's interests
            raise
        if shared:
            self.counters["coalesced"] += 1
            self._log(search_id, "cache", source, 1, True, "coalesced")
        else:
            self._log(search_id, "search", source, 1, True)
            self.cache.put(key, results)
        return results

    # --- TinyFetch -----------------------------------------------------------------
    async def fetch(self, urls: list[str], *, search_id: str | None = None, source: str | None = None,
                    fmt: str = "markdown", ttl: int | None = None, purpose: str | None = None,
                    links: bool = False, include_selectors: list[str] | None = None,
                    per_url_timeout_ms: int = 90000) -> dict:
        """Returns {"results": [...], "errors": [...]}. More than 10 URLs are sent as several requests.

        URLs on a site whose breaker is open are not sent; they come back as `site_paused` errors.
        ttl=0 forces a live read and bypasses the cache (identical live reads in flight still share)."""
        self._require_key()
        urls = list(dict.fromkeys(urls))
        if len(urls) > 10:
            return await self._fetch_in_batches(
                urls, search_id=search_id, source=source, fmt=fmt, ttl=ttl, purpose=purpose, links=links,
                include_selectors=include_selectors, per_url_timeout_ms=per_url_timeout_ms)
        skipped = [u for u in urls if self.site_breakers.is_open(site_key(u))]
        live = [u for u in urls if u not in skipped]
        paused = [{"url": u, "error": "site_paused"} for u in skipped]
        if skipped:
            self.counters["site_skips"] += len(skipped)
        if not live:
            return {"results": [], "errors": paused}
        key = self._key("fetch", sorted(live), fmt, links, include_selectors)
        if ttl != 0 and (hit := self.cache.get(key)) is not None:
            self._log(search_id, "cache", source, len(live), True, "fetch")
            return {"results": hit["results"], "errors": hit["errors"] + paused}
        flight = f"{key}:{'live' if ttl == 0 else 'cached'}"
        data, shared = await self._single_flight(flight, lambda: self._fetch_live(
            live, search_id=search_id, source=source, fmt=fmt, ttl=ttl, purpose=purpose, links=links,
            include_selectors=include_selectors, per_url_timeout_ms=per_url_timeout_ms))
        if shared:
            self.counters["coalesced"] += 1
            self._log(search_id, "cache", source, len(live), True, "coalesced")
        elif not data["errors"] and not any(looks_blocked(r.get("text")) for r in data["results"]):
            self.cache.put(key, data)  # a partial or blocked answer is never served again from cache
        return {"results": data["results"], "errors": data["errors"] + paused}

    async def _fetch_in_batches(self, urls: list[str], **kw) -> dict:
        """One failed batch is reported URL by URL; only if every batch fails does the call raise."""
        chunks = [urls[i:i + 10] for i in range(0, len(urls), 10)]
        answers = await asyncio.gather(*(self.fetch(c, **kw) for c in chunks), return_exceptions=True)
        out: dict[str, list] = {"results": [], "errors": []}
        for chunk, data in zip(chunks, answers, strict=True):
            if isinstance(data, TinyFishError):
                out["errors"] += [{"url": u, "error": data.code} for u in chunk]
            elif isinstance(data, BaseException):
                raise data
            else:
                out["results"] += data["results"]
                out["errors"] += data["errors"]
        if all(isinstance(a, BaseException) for a in answers):
            raise answers[0]
        return out

    async def _fetch_live(self, urls: list[str], *, search_id, source, fmt, ttl, purpose, links,
                          include_selectors, per_url_timeout_ms) -> dict:
        body: dict[str, Any] = {"urls": urls, "format": fmt, "per_url_timeout_ms": per_url_timeout_ms}
        if ttl is not None:
            body["ttl"] = ttl
        if purpose:
            body["purpose"] = purpose[:2000]
        if links:
            body["links"] = True
        if include_selectors:
            body["include_selectors"] = include_selectors
        async with self._fetch_sem, self.politeness.slot(urls):
            try:
                resp = await self._request("fetch", "POST", self.s.tinyfish_fetch_url, json=body,
                                           timeout=self.s.fetch_timeout_s)
            except TinyFishError:
                self._log(search_id, "fetch", source, len(urls), False, site_key(urls[0]))
                raise
        data = resp.json()
        data.setdefault("results", [])
        data.setdefault("errors", [])
        _align_urls(urls, data)
        self._record_sites(data)
        self._log(search_id, "fetch", source, len(urls), not data["errors"], site_key(urls[0]))  # the site only: an address can hold a tag
        return data

    def _record_sites(self, data: dict) -> None:
        """Per-site health from one Fetch answer: a block or timeout counts against the site."""
        for r in data["results"]:
            b = self.site_breakers.get(site_key(r.get("url") or ""))
            (b.failure() if looks_blocked(r.get("text")) else b.success())
        for e in data["errors"]:
            if _SITE_FAILURE.search(str(e.get("error") or "")):
                b = self.site_breakers.get(site_key(e.get("url") or ""))
                b.failure()
                if b.state.value == "open":
                    log.warning("pausing reads from %s for %.0fs", b.name, b.retry_in(),
                                extra={"error": e.get("error")})

    # --- TinyAgent (SSE) -------------------------------------------------------------
    async def agent(self, url: str, goal: str, *, search_id: str | None = None, source: str | None = None,
                    output_schema: dict | None = None, stealth: bool = False, proxy: bool = False,
                    emit: Emit | None = None, label: str | None = None) -> AgentOutcome:
        """Runs one goal with run-sse, forwarding STREAMING_URL and PROGRESS to `emit`.
        Bounded by the account's concurrency limit. On disconnect, polls the run."""
        self._require_key()
        body: dict[str, Any] = {
            "url": url, "goal": goal, "browser_profile": "stealth" if stealth else "lite",
            "agent_config": {"max_duration_seconds": max(300, self.s.agent_max_duration_s)},
            "api_integration": "sidedoor",
        }
        if output_schema:
            body["output_schema"] = output_schema
        if proxy:
            body["proxy_config"] = {"enabled": True, "country_code": self.s.proxy_country}
        out = AgentOutcome(run_id=None, status="PENDING", result=None)
        breaker = self.breakers.get("agent")
        if not breaker.allow():
            self.counters["breaker_rejections"] += 1
            raise TinyFishError("agent", "circuit_open", "TinyAgent paused after repeated failures", 503)
        await self._recover_spend(goal)
        reserved = self._reserve("agent")
        started = time.time()
        try:
            async with self._agent_sem:
                if emit:
                    await emit("agent_started", {"source": source, "label": label or source, "url": url,
                                                 "stealth": stealth})
                try:
                    await self._stream_run(body, out, emit, source, label, breaker)
                except asyncio.CancelledError:
                    if out.run_id:  # we stopped waiting; stop the run (and its billing) too
                        log.warning("agent run %s abandoned; cancelling it on TinyFish", out.run_id)
                        self._spawn(self.cancel_run(out.run_id))
                    self._log(search_id, "agent", source, max(out.steps, 1), False, "abandoned")
                    raise
        finally:
            self.guard.release(reserved)
        out.duration_s = round(time.time() - started, 1)
        if out.run_id and out.status in ("COMPLETED", "FAILED") and not out.steps:
            await self._fill_steps(out)
        self._log(search_id, "agent", source, max(out.steps, 1), out.ok, out.error or out.status)
        if emit:
            await emit("agent_done", {"source": source, "label": label or source, "status": out.status,
                                      "ok": out.ok, "error": out.error, "steps": out.steps,
                                      "duration_s": out.duration_s})
        return out

    async def _stream_run(self, body: dict, out: AgentOutcome, emit: Emit | None, source: str | None,
                          label: str | None, breaker) -> None:
        """Opens run-sse. A refusal before the run starts (429/5xx) is retried once; a dropped stream
        after the run started is never re-posted (that would bill twice): the run is polled instead."""
        for attempt in range(2):
            try:
                async with self._http.stream(
                    "POST", f"{self.s.tinyfish_agent_base}/v1/automation/run-sse", json=body,
                    timeout=httpx.Timeout(self.s.agent_timeout_s, connect=30.0),
                ) as resp:
                    if resp.status_code in TRANSIENT_STATUS and attempt == 0:
                        await self._backoff("agent", attempt, resp.headers.get("retry-after"),
                                            f"HTTP {resp.status_code}")
                        continue
                    if resp.status_code >= 400:
                        text = (await resp.aread()).decode(errors="replace")[:300]
                        if resp.status_code >= 500:
                            breaker.failure()
                        self.key_rejected = resp.status_code == 401
                        out.status, out.error = "FAILED", f"http_{resp.status_code}"
                        log.warning("agent refused: HTTP %s %s", resp.status_code, text[:120])
                        return
                    breaker.success()
                    async for evt in _iter_sse(resp.aiter_lines()):
                        await self._on_agent_event(evt, out, emit, source, label)
                        if evt.get("type") == "COMPLETE":
                            break
                    if out.status == "PENDING" and out.run_id:  # stream ended without COMPLETE
                        try:
                            await self._poll_run(out)
                        except TinyFishError as perr:
                            self._spawn(self.cancel_run(out.run_id))
                            out.status, out.error = "FAILED", perr.code
                    elif out.status == "PENDING":
                        out.status, out.error = "FAILED", "STREAM_ENDED"
                    return
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                log.warning("agent stream dropped (%s); run %s", type(exc).__name__, out.run_id)
                if out.run_id:
                    try:
                        await self._poll_run(out)
                    except TinyFishError as perr:
                        self._spawn(self.cancel_run(out.run_id))
                        out.status, out.error = "FAILED", perr.code
                else:
                    breaker.failure()
                    out.status, out.error = "FAILED", "TRANSPORT_ERROR"
                return

    async def cancel_run(self, run_id: str) -> bool:
        """POST /v1/runs/{id}/cancel. Best effort: a run that already finished is fine."""
        try:
            await self._request("agent", "POST", f"{self.s.tinyfish_agent_base}/v1/runs/{run_id}/cancel",
                                timeout=20.0, want_json=False)
            self.counters["runs_cancelled"] += 1
            return True
        except TinyFishError as exc:
            log.info("cancel of run %s not accepted: %s", run_id, exc.code)
            return False

    async def _on_agent_event(self, evt: dict, out: AgentOutcome, emit: Emit | None,
                              source: str | None, label: str | None) -> None:
        kind = evt.get("type")
        out.run_id = evt.get("run_id") or out.run_id
        if kind == "STREAMING_URL":
            out.streaming_url = evt.get("streaming_url")
            if emit:
                await emit("agent_streaming_url", {"source": source, "label": label or source,
                                                   "streaming_url": out.streaming_url})
        elif kind == "PROGRESS":
            purpose = evt.get("purpose") or ""
            out.progress.append(purpose)
            out.steps += 1
            if emit:
                await emit("agent_progress", {"source": source, "label": label or source,
                                              "purpose": purpose})
        elif kind == "COMPLETE":
            out.status = evt.get("status", "FAILED")
            out.result = evt.get("result")
            err = evt.get("error")
            out.error = (err.get("code") if isinstance(err, dict) else err) or None

    async def _poll_run(self, out: AgentOutcome, *, every: float = 4.0, limit_s: float = 300) -> None:
        deadline = time.time() + limit_s
        while time.time() < deadline:
            run = await self.get_run(out.run_id or "")
            status = run.get("status")
            if status in ("COMPLETED", "FAILED", "CANCELLED"):
                out.status, out.result = status, run.get("result")
                out.steps = run.get("num_of_steps") or out.steps
                err = run.get("error") or {}
                out.error = err.get("code") if isinstance(err, dict) else err
                return
            await asyncio.sleep(every)
        await self.cancel_run(out.run_id or "")  # still running and nobody will read it: stop the billing
        out.status, out.error = "FAILED", "TIMEOUT"

    async def _recover_spend(self, goal: str) -> None:
        """Once a day, before the first paid run: reads today's runs of this goal back from TinyFish, so
        the daily cap still counts them when the ledger was lost with the disk (a host that restarts or
        sleeps). What the ledger already holds is not counted twice. Best effort: if the list cannot
        be read, the ledger alone counts, and the next run tries again."""
        if self.guard.daily_budget_usd <= 0:
            return
        day = self.guard.day_start()
        async with self._recover_lock:
            if self._recovered_day == day:
                return
            since = datetime.fromtimestamp(day, UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
            steps, cursor = 0, None
            try:
                for _page in range(5):
                    params = {"created_after": since, "goal": goal[:200], "limit": 100} | ({"cursor": cursor} if cursor else {})
                    body = (await self._request("runs", "GET", f"{self.s.tinyfish_agent_base}/v1/runs", params=params,
                                                timeout=10.0, attempts=1)).json()
                    rows = [r for r in body.get("data") or [] if isinstance(r, dict) and r.get("goal") == goal]
                    steps += sum(max(int(r.get("num_of_steps") or 0), 1) for r in rows)
                    cursor = (body.get("pagination") or {}).get("next_cursor")
                    if not cursor:
                        break
            except (TinyFishError, AttributeError, TypeError, ValueError) as exc:
                log.info("today's earlier runs could not be read back: %s", getattr(exc, "code", type(exc).__name__))
                return
            missing = steps * self.s.rate_agent_step - self.store.spend_since(day, product="agent")
            self.guard.recover(day, max(0.0, round(missing, 5)))
            self._recovered_day = day

    async def _fill_steps(self, out: AgentOutcome) -> None:
        try:
            run = await self.get_run(out.run_id or "")
            out.steps = run.get("num_of_steps") or out.steps
        except TinyFishError:
            pass

    async def get_run(self, run_id: str) -> dict:
        resp = await self._request("agent", "GET", f"{self.s.tinyfish_agent_base}/v1/runs/{run_id}",
                                   timeout=30.0)
        return resp.json()

    # --- TinyBrowser -----------------------------------------------------------------
    async def browser_create(self, url: str | None = None, timeout_seconds: int = 90) -> dict:
        self._require_key()
        held = self._reserve("browser", round(timeout_seconds / 60 * self.s.rate_browser_minute, 5))
        body: dict[str, Any] = {"timeout_seconds": timeout_seconds}
        if url:
            body["url"] = url
        session_id = None
        try:
            resp = await self._request("browser", "POST", self.s.tinyfish_browser_url, json=body, timeout=60.0,
                                       attempts=1)
            data = resp.json()
            session_id = data.get("session_id")
        finally:
            if not session_id:
                self.guard.release(held)
        self._browser_holds[session_id] = held
        return data

    async def browser_close(self, session_id: str) -> None:
        try:
            with contextlib.suppress(TinyFishError):
                await self._request("browser", "DELETE", f"{self.s.tinyfish_browser_url}/{session_id}",
                                    timeout=30.0, want_json=False)
        finally:
            self.guard.release(self._browser_holds.pop(session_id, 0.0))

    # --- TinyMonitor -----------------------------------------------------------------
    async def find_monitor(self, name: str) -> str | None:
        """The id of this account's monitor with that name, paused or not; None when there is none."""
        self._require_key()
        resp = await self._request("monitor", "GET", f"{self.s.tinyfish_agent_base}/v1/monitors", timeout=30.0,
                                   attempts=1)
        rows = resp.json().get("monitors")
        if not isinstance(rows, list):
            raise TinyFishError("monitor", "bad_response", "TinyFish's list of monitors could not be read", 502)
        return next((str(m["id"]) for m in rows if isinstance(m, dict) and m.get("name") == name and m.get("id")
                     and m.get("status") != "cancelled"), None)

    async def create_monitor(self, *, kind: str, config: dict, cron: str, name: str,
                             purpose: str | None = None, webhook_url: str | None = None) -> dict:
        self._require_key()
        self.guard.release(self._reserve("monitor", self.s.rate_monitor_run))
        body: dict[str, Any] = {"type": kind, "config": config, "schedule_cron": cron, "name": name}
        if purpose:
            body["purpose"] = purpose
        if webhook_url:
            body["webhook_url"] = webhook_url
        resp = await self._request("monitor", "POST", f"{self.s.tinyfish_agent_base}/v1/monitors",
                                   json=body, timeout=60.0, attempts=1)
        self._log(None, "monitor", "monitor", 1, True, name)
        return resp.json()


def _is_json_object(resp: httpx.Response) -> bool:
    try:
        return isinstance(resp.json(), dict)
    except ValueError:
        return False


def _norm_url(u: str | None) -> str:
    u = (u or "").strip().split("#")[0]
    scheme, _, rest = u.partition("://")
    host, slash, path = rest.partition("/")
    return f"{scheme.lower()}://{host.lower().removeprefix('www.')}{slash}{path}".rstrip("/")


def _align_urls(requested: list[str], data: dict) -> None:
    """Callers look results up by the URL they asked for. If TinyFish echoes a slightly different
    form (trailing slash, case, www), point the result back at the requested URL and keep the
    echoed one in `returned_url`. Text under another key is normalised to `text`."""
    wanted = {_norm_url(u): u for u in requested}
    asked = set(requested)
    for key in ("results", "errors"):
        for r in data.get(key) or []:
            if not isinstance(r, dict):
                continue
            if key == "results" and r.get("text") is None:
                r["text"] = r.get("content") or r.get("markdown") or ""
            if r.get("url") not in asked and (match := wanted.get(_norm_url(r.get("url")))):
                r["returned_url"], r["url"] = r.get("url"), match


async def _iter_sse(lines: AsyncIterator[str]) -> AsyncIterator[dict]:
    """Parses `data: {...}` lines separated by blank lines. Unknown or malformed events are
    skipped; HEARTBEAT is dropped."""
    buf: list[str] = []
    async for raw in lines:
        line = raw.rstrip("\r")
        if line.startswith("data:"):
            buf.append(line[5:].lstrip())
            continue
        if line == "" and buf:
            payload = "\n".join(buf)
            buf = []
            try:
                evt = json.loads(payload)
            except ValueError:
                continue
            if isinstance(evt, dict) and evt.get("type") != "HEARTBEAT":
                yield evt
    if buf:
        try:
            evt = json.loads("\n".join(buf))
            if isinstance(evt, dict) and evt.get("type") != "HEARTBEAT":
                yield evt
        except ValueError:
            return
