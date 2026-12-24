"""Runs one search end to end and streams progress as events.

  1 Input      validated Profile; one heavy search at a time (SearchGate)
  2 Discovery  all adapters in parallel, each bounded by the source deadline; one failure never
               stops the rest. As each source answers, a provisional ranked preview is streamed.
  3 Extraction inside adapters (Fetch first, Agent only where needed, pages read in parallel)
  4 Normalise  adapters emit canonical Event records; window filter here
  5 Enrich     dedupe -> eligibility -> door -> sponsor hiring check (time-boxed) -> door -> bait
  6 Verify     every candidate link re-opened live (ttl=0), time-boxed; late ones stay unverified
  7 Present    ranked lanes, receipts, ledger, exports

Every stage emits a typed message; the API turns them into Server-Sent Events. If the consumer
goes away, the pipeline is cancelled (and so are its agent runs on TinyFish)."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from datetime import date, timedelta

from .adapters import Adapter, AdapterResult, SearchContext, default_adapters
from .config import Settings
from .models import Event, Profile, SourceReport, SourceState, Status
from .obs import Metrics, search_id_var
from .pipeline import bait, dedupe, door, eligibility, rank, sponsors, verify
from .pipeline.dates import days_until, now_ist, parse_datetime
from .resilience import Lease, SearchGate
from .store import Store
from .tinyfish import TinyFishClient

log = logging.getLogger("sidedoor.search")


@dataclass
class SearchResult:
    search_id: str
    profile: Profile
    events: list[Event]
    sources: list[SourceReport]
    started_at: str
    finished_at: str | None = None
    merged: int = 0
    filtered_out: dict[str, int] = field(default_factory=dict)
    sponsors_checked: int = 0
    docs: dict[str, str] = field(default_factory=dict)  # event id -> page text read in the search, with its structure
    briefs: dict[str, dict] = field(default_factory=dict)  # event id -> prep brief, once built

    def ranked(self, profile: Profile | None = None) -> list[Event]:
        return rank.rank(self.events, profile or self.profile)

    def summary(self) -> dict:
        srcs = {s for e in self.events for s in e.sources}
        return {
            "search_id": self.search_id, "started_at": self.started_at, "finished_at": self.finished_at,
            "events": len(self.events), "open": sum(e.status is Status.open for e in self.events),
            "hiring_lane": sum(e.door.level >= 1 for e in self.events), "sources_with_events": sorted(srcs),
            "merged_duplicates": self.merged, "filtered_out": self.filtered_out,
            "sponsors_checked": self.sponsors_checked,
        }


class SearchStore:
    """Keeps the latest results in memory for re-ranking, exports and Prove-it."""

    def __init__(self, keep: int = 20) -> None:
        self._items: dict[str, SearchResult] = {}
        self._keep = keep

    def put(self, r: SearchResult) -> None:
        self._items[r.search_id] = r
        while len(self._items) > self._keep:
            self._items.pop(next(iter(self._items)))

    def get(self, search_id: str) -> SearchResult | None:
        return self._items.get(search_id)

    def latest(self) -> SearchResult | None:
        return next(reversed(self._items.values()), None) if self._items else None


def in_window(ev: Event, today: date, window_days: int) -> bool:
    """Upcoming within the window, or registration still open (FR-3.4 guards the rest)."""
    horizon = today + timedelta(days=window_days)
    dl = parse_datetime(ev.registration_deadline).date() if ev.registration_deadline else None
    start = date.fromisoformat(ev.start_date) if ev.start_date else None
    end = date.fromisoformat(ev.end_date) if ev.end_date else None
    if dl and dl < today:
        return False
    if end and end < today:
        return False
    return not (start and start > horizon and not (dl and dl <= horizon))


class Orchestrator:
    def __init__(self, settings: Settings, store: Store, client: TinyFishClient,
                 adapters: list[Adapter] | None = None, *, metrics: Metrics | None = None) -> None:
        self.s, self.store, self.client = settings, store, client
        self.adapters = adapters if adapters is not None else default_adapters(settings)
        self.results = SearchStore()
        self.gate = SearchGate(limit=settings.max_concurrent_searches, max_hold_s=settings.search_deadline_s + 60)
        self.metrics = metrics or Metrics()
        self.running: dict[str, dict] = {}  # search_id -> {"started": monotonic, "stage": str}
        self.heartbeat_s = 15.0  # an SSE comment keeps proxies from closing a quiet stream

    async def run(self, profile: Profile, *, lease: Lease | None = None) -> AsyncIterator[dict]:
        """Yields {"type": ..., ...} messages until a final {"type": "done"}. Pass a `lease` taken
        from `self.gate` (the API does, so it can answer 429 before streaming); without one, the
        search takes its own or reports `search_busy`."""
        lease = lease or self.gate.try_acquire()
        if lease is None:
            self.metrics.inc("searches_rejected_busy")
            yield {"type": "error", "code": "search_busy",
                   "message": "Another search is running. Try again when it finishes.",
                   "retry_after_s": self.gate.retry_after_s()}
            yield {"type": "done", "search_id": None, "ok": False}
            return
        search_id = uuid.uuid4().hex[:12]
        token = search_id_var.set(search_id)
        queue: asyncio.Queue[dict] = asyncio.Queue()
        started = now_ist()
        t0 = time.monotonic()
        self.running[search_id] = {"started": t0, "stage": "discovery"}
        self.metrics.inc("searches_started")

        async def emit(kind: str, payload: dict) -> None:
            if kind == "stage":
                self.running.get(search_id, {})["stage"] = payload.get("stage")
            await queue.put({"type": kind, **payload})

        adapters = self.adapters_for(profile)
        ctx = SearchContext(search_id=search_id, profile=profile, settings=self.s, client=self.client,
                            emit=emit, started_at=started, deadline=t0 + self.s.source_timeout_s)
        log.info("search started", extra={"sources": len(adapters), "window_days": profile.window_days,
                                          "lane": profile.lane})
        outcome = "cancelled"
        task: asyncio.Task | None = None
        getter: asyncio.Task | None = None
        try:
            yield {"type": "search_started", "search_id": search_id, "started_at": started.isoformat(),
                   "sources": [{"source": a.name, "kind": a.kind, "url": a.home_url} for a in adapters],
                   "budget": self.client.guard.status(),
                   "limits": {"source_timeout_s": self.s.source_timeout_s,
                              "search_deadline_s": self.s.search_deadline_s,
                              "max_agent_runs": self.s.max_agent_runs_per_search}}
            task = asyncio.create_task(self._pipeline(ctx, emit, adapters))
            deadline = t0 + self.s.search_deadline_s
            while True:
                getter = getter or asyncio.create_task(queue.get())
                remaining = deadline - time.monotonic()
                done, _ = await asyncio.wait({getter, task}, timeout=max(0.0, min(remaining, self.heartbeat_s)),
                                             return_when=asyncio.FIRST_COMPLETED)
                if not done and time.monotonic() < deadline:
                    yield {"type": "heartbeat", "elapsed_s": round(time.monotonic() - t0, 1)}
                    continue
                if not done:  # hard deadline: never leave a client waiting forever
                    getter.cancel()
                    task.cancel()
                    outcome = "timeout"
                    log.error("search hit the hard deadline", extra={"deadline_s": self.s.search_deadline_s})
                    yield {"type": "error", "code": "search_timeout",
                           "message": f"The search took longer than {self.s.search_deadline_s:.0f}s and was stopped."}
                    yield {"type": "done", "search_id": search_id, "ok": False}
                    return
                if getter in done:
                    msg = getter.result()
                    getter = None
                    yield msg
                    if msg["type"] == "done":
                        outcome = "ok"
                        break
                    continue
                getter.cancel()
                while not queue.empty():
                    msg = queue.get_nowait()
                    yield msg
                    if msg["type"] == "done":
                        outcome = "ok"
                        return
                exc = None if task.cancelled() else task.exception()
                outcome = "failed"
                if exc:
                    log.error("pipeline crashed", exc_info=exc)
                yield {"type": "error", "code": "pipeline_failed",
                       "message": f"Search failed: {type(exc).__name__}" if exc else "The search stopped early."}
                yield {"type": "done", "search_id": search_id, "ok": False}
                return
        finally:
            if getter and not getter.done():
                getter.cancel()
            if task and not task.done():
                task.cancel()  # consumer left or deadline hit: stop spending
                await asyncio.gather(task, return_exceptions=True)
            lease.release()
            self.running.pop(search_id, None)
            elapsed = time.monotonic() - t0
            self.metrics.inc(f"searches_{outcome}")
            self.metrics.observe("search", elapsed)
            log.info("search finished", extra={"search_id": search_id, "outcome": outcome,
                                               "duration_s": round(elapsed, 1)})
            with contextlib.suppress(ValueError):  # closed from another context (client went away)
                search_id_var.reset(token)

    async def _run_adapter(self, adapter: Adapter, ctx: SearchContext, emit) -> AdapterResult:
        await emit("source_started", {"source": adapter.name, "kind": adapter.kind, "url": adapter.home_url})
        t0 = time.time()
        try:
            res = await asyncio.wait_for(adapter.collect(ctx), timeout=self.s.source_timeout_s)
        except TimeoutError:
            res = AdapterResult([], adapter.report(SourceState.failed, reason="timeout",
                                                   duration_s=round(time.time() - t0, 1)))
        except Exception as exc:  # an adapter bug must never take the search down
            log.exception("adapter %s failed", adapter.name)
            res = AdapterResult([], adapter.report(SourceState.failed, reason=f"error: {type(exc).__name__}",
                                                   duration_s=round(time.time() - t0, 1)))
        self.metrics.inc(f"source_{adapter.name}_{res.report.state.value}")
        self.metrics.observe(f"source_{adapter.name}", time.time() - t0)
        log.info("source done", extra={"source": adapter.name, "state": res.report.state.value,
                                       "events": len(res.events), "method": res.report.method,
                                       "duration_s": res.report.duration_s, "reason": res.report.reason})
        await emit("source_done", res.report.model_dump())
        return res

    def adapters_for(self, profile: Profile) -> list[Adapter]:
        if not profile.sources:
            return list(self.adapters)
        wanted = {s.lower() for s in profile.sources}
        return [a for a in self.adapters if a.name in wanted] or list(self.adapters)

    def preview(self, raw: list[Event], profile: Profile, today: date,
                live_pages: dict[str, dict] | None = None) -> tuple[list[Event], dict]:
        """A ranking of what has arrived so far: window, dedupe, eligibility, door, and each link's
        status from evidence already in hand (its page read live, or its source's live feed).
        Links not yet checked stay `unverified`. Works on copies, so the final pipeline sees
        untouched events. Returns the ranked list and true counts for the whole set."""
        copies = [e.model_copy(deep=True) for e in raw if in_window(e, today, profile.window_days)]
        unique, _ = dedupe.dedupe(copies)
        eligibility.apply(unique, profile)
        door.apply(unique)
        checking = 0
        for e in unique:
            known = verify.resolve(e, live_pages or {})
            e.status = known[0] if known else Status.unverified
            checking += known is None
        ranked = rank.rank(unique, profile)
        counts = {"total": len(ranked), "hired_total": sum(e.door.level >= 1 for e in ranked),
                  "verified_open": sum(e.status is Status.open for e in ranked), "checking": checking}
        return ranked, counts

    async def _prefetch(self, ctx: SearchContext, events: list[Event], asked: set[str], after) -> None:
        """Re-opens, in the background, the links of events that just arrived and that nothing has
        checked yet, so verification is mostly done by the time the slowest source answers."""
        today = ctx.started_at.date()
        urls = [verify._url(e) for e in events
                if in_window(e, today, ctx.profile.window_days) and verify.resolve(e, ctx.live_pages) is None]
        urls = [u for u in dict.fromkeys(urls) if u not in asked]
        if not urls:
            return
        asked.update(urls)
        try:
            await verify.fetch_live(urls, self.client, ctx.live_pages, search_id=ctx.search_id)
        except Exception:  # a background check must never hurt the search
            log.exception("link prefetch failed")
        await after()

    async def _pipeline(self, ctx: SearchContext, emit, adapters: list[Adapter]) -> None:
        profile = ctx.profile
        today = ctx.started_at.date()
        arrived: list[Event] = []
        done_count = 0
        asked: set[str] = set()
        background: list[asyncio.Task] = []
        settled = False  # once the final pipeline starts, previews stop

        last_preview = float("-inf")
        trailing: asyncio.Task | None = None

        async def preview_later(delay: float) -> None:
            await asyncio.sleep(delay)
            await send_preview()

        async def send_preview() -> None:
            """Streams the ranking of what has arrived. Paced: when several sources and link checks
            land together, the first preview goes out at once and one more follows the burst,
            instead of re-ranking and re-sending the whole list for each of them."""
            nonlocal last_preview, trailing
            if settled or not self.s.partial_results or not arrived:
                return
            wait = self.s.preview_min_interval_s - (time.monotonic() - last_preview)
            if wait > 0:
                if trailing is None or trailing.done() or trailing is asyncio.current_task():
                    trailing = asyncio.create_task(preview_later(wait))
                    background.append(trailing)
                return
            last_preview = time.monotonic()
            ranked, counts = self.preview(arrived, profile, today, ctx.live_pages)
            await emit("partial_results", {
                "search_id": ctx.search_id, "provisional": True, "sources_done": done_count,
                "sources_total": len(adapters), **counts,
                "events": [e.model_dump(mode="json", exclude={"receipts"}) | {"receipts": []}
                           for e in ranked[: self.s.partial_limit]],
            })

        warmed = False

        async def warm_sponsors() -> None:
            """While the slowest source is still working, look up the sponsors' careers boards for
            what has arrived. The answers land in the session cache, so the real sponsor check at
            the end is instant. Works on copies; nothing here reaches the results."""
            copies = [e.model_copy(deep=True) for e in arrived if in_window(e, today, profile.window_days)]
            unique, _ = dedupe.dedupe(copies)
            door.apply(unique)
            try:
                await sponsors.check(unique, self.client, profile, search_id=ctx.search_id,
                                     budget_s=self.s.sponsor_budget_s)
            except Exception:
                log.debug("sponsor warm-up skipped", exc_info=True)

        async def run_and_preview(adapter: Adapter) -> AdapterResult:
            nonlocal done_count, warmed
            res = await self._run_adapter(adapter, ctx, emit)
            done_count += 1
            arrived.extend(res.events)
            if res.events and self.s.has_tinyfish:
                background.append(asyncio.create_task(self._prefetch(ctx, res.events, asked, send_preview)))
            if not warmed and self.s.has_tinyfish and arrived and done_count == len(adapters) - 1:
                warmed = True
                background.append(asyncio.create_task(warm_sponsors()))
            if res.events and done_count < len(adapters):
                await send_preview()
            return res

        sponsor_task: asyncio.Task | None = None
        try:
            results = await asyncio.gather(*(run_and_preview(a) for a in adapters))
            settled = True
            reports = [r.report for r in results]
            raw = [e for r in results for e in r.events]
            await emit("stage", {"stage": "normalise", "message": f"{len(raw)} listings from {len(reports)} sources"})

            t_stage = time.monotonic()
            windowed = [e for e in raw if in_window(e, today, profile.window_days)]
            filtered = {"outside_window_or_past": len(raw) - len(windowed)}
            unique, merged = dedupe.dedupe(windowed)
            page_texts: dict[str, str] = {}
            for e in unique:  # carry page text from every merged id
                ids = [e.id, *e.merged_ids]
                page_texts[e.id] = "\n".join(t for i in ids if (t := ctx.page_texts.get(i)))
                if e.id not in ctx.page_docs and (doc := next((ctx.page_docs[i] for i in ids if i in ctx.page_docs), None)):
                    ctx.page_docs[e.id] = doc
            await emit("stage", {"stage": "dedupe", "message": f"{len(unique)} hackathons after merging {merged} duplicates"})
            self.metrics.observe("stage_normalise_dedupe", time.monotonic() - t_stage)

            eligibility.apply(unique, profile)
            door.apply(unique)

            # Sponsor careers boards and the remaining link checks run side by side.
            t_stage = time.monotonic()
            sponsor_task = (asyncio.create_task(sponsors.check(unique, self.client, profile, search_id=ctx.search_id,
                                                               budget_s=self.s.sponsor_budget_s))
                            if self.s.has_tinyfish else None)

            async def on_verify(done: int, total: int) -> None:
                await emit("stage", {"stage": "verify", "message": f"Checked {done} of {total} links live"})

            if self.s.has_tinyfish:
                if background:  # let checks already in flight land instead of asking twice
                    await asyncio.wait(background, timeout=min(self.s.verify_budget_s, 20.0))
                left = max(5.0, self.s.verify_budget_s - (time.monotonic() - t_stage))
                await verify.verify(unique, self.client, search_id=ctx.search_id, on_progress=on_verify,
                                    page_texts=page_texts, budget_s=left, live_pages=ctx.live_pages)
            self.metrics.observe("stage_verify", time.monotonic() - t_stage)

            checked = 0
            if sponsor_task:
                await emit("stage", {"stage": "sponsors", "message": "Reading sponsors' careers boards"})
                try:
                    checked = await sponsor_task
                except Exception:  # sponsor checks are an enrichment; never fatal
                    log.exception("sponsor check failed")
            self.metrics.observe("stage_sponsors_and_verify", time.monotonic() - t_stage)
            door.apply(unique)
        finally:  # also on failure or when the client leaves: nothing keeps reading in the background
            for t in (*background, sponsor_task):
                if t is not None and not t.done():
                    t.cancel()

        for e in unique:
            if e.registration_deadline:
                dl = parse_datetime(e.registration_deadline)
                e.days_left = days_until(dl, ref=now_ist()) if dl else e.days_left
        bait.apply(unique, all_text=page_texts)

        result = SearchResult(search_id=ctx.search_id, profile=profile, events=unique, sources=reports,
                              started_at=ctx.started_at.isoformat(), finished_at=now_ist().isoformat(),
                              merged=merged, filtered_out=filtered, sponsors_checked=checked,
                              docs={e.id: (ctx.page_docs.get(e.id) or page_texts.get(e.id) or "")[:20000] for e in unique})
        self.results.put(result)
        ranked = result.ranked()
        ledger = self.store.ledger_summary(ctx.search_id)
        how = {"page": 0, "feed": 0}
        for e in unique:
            if e.status is Status.open:
                how["page" if verify._url(e) in ctx.live_pages else "feed"] += 1
        log.info("results ready", extra={"events": len(unique), "shown": len(ranked), "merged": merged,
                                         "cost_usd": ledger["total_cost_usd"], "calls": ledger["calls"],
                                         "open_by_page": how["page"], "open_by_feed": how["feed"]})
        await emit("results", {
            "search_id": ctx.search_id, "summary": result.summary() | {"open_by_page": how["page"], "open_by_feed": how["feed"]},
            "events": [e.model_dump(mode="json") for e in ranked],
            "all_events": len(unique),
            "sources": [r.model_dump() for r in reports],
            "ledger": ledger,
            "budget": self.client.guard.status(),
        })
        await emit("done", {"search_id": ctx.search_id, "ok": True})
