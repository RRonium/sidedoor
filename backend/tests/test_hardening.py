"""The TinyFish client and the orchestrator under failure: retries, breakers, politeness,
single-flight, the credit guard, run cancellation, deadlines, live previews and the search gate."""

import asyncio
import hashlib
import json
import time

import httpx
import pytest

from sidedoor.adapters.base import Adapter, AdapterResult, SearchContext, fetch_pages
from sidedoor.adapters.common import make_event
from sidedoor.models import Profile, SourceState, Status
from sidedoor.orchestrator import Orchestrator
from sidedoor.pipeline import verify
from sidedoor.store import Store
from sidedoor.tinyfish import Ladder, TinyFishClient, TinyFishError
from tests.conftest import FROZEN, ReplayTinyFish

PROFILE = Profile(institution="VIT Vellore", year_of_study=3, team_size=3, interests=["AI"])


def _client(settings, handler, **over) -> TinyFishClient:
    s = settings.model_copy(update=over)
    transport = handler if isinstance(handler, httpx.AsyncBaseTransport) else httpx.MockTransport(handler)
    return TinyFishClient(s, Store(":memory:"), transport=transport)


def _ok_fetch(request: httpx.Request) -> httpx.Response:
    urls = json.loads(request.content)["urls"]
    return httpx.Response(200, json={"results": [{"url": u, "final_url": u, "title": "t", "text": "# Hack\nRegister"} for u in urls],
                                     "errors": []})


class SlowFetch(httpx.AsyncBaseTransport):
    """Fetch answers after `delay` seconds (per call); URLs containing 'slow' take `slow` seconds."""

    def __init__(self, delay: float = 0.0, slow: float = 5.0) -> None:
        self.delay, self.slow, self.calls = delay, slow, 0

    async def handle_async_request(self, request):
        self.calls += 1
        urls = json.loads(request.content)["urls"]
        await asyncio.sleep(self.slow if any("slow" in u for u in urls) else self.delay)
        return _ok_fetch(request)


# ---- retries, Retry-After, breakers ----------------------------------------------------------
async def test_transient_errors_are_retried_with_backoff(settings):
    seq = iter([503, 502, 200])

    def handler(request):
        code = next(seq)
        return _ok_fetch(request) if code == 200 else httpx.Response(code, json={"error": {"code": "busy"}})

    c = _client(settings, handler, retry_attempts=3)
    data = await c.fetch(["https://a.com/x"])
    assert data["results"] and c.counters["retries_fetch"] == 2
    assert c.breakers.get("fetch").state.value == "closed"


async def test_retry_after_header_is_honoured(settings, monkeypatch):
    waits: list[float] = []
    real_sleep = asyncio.sleep

    async def fake_sleep(s):
        waits.append(s)
        await real_sleep(0)

    monkeypatch.setattr("sidedoor.tinyfish.client.asyncio.sleep", fake_sleep)
    seq = iter([429, 200])

    def handler(request):
        return _ok_fetch(request) if next(seq) == 200 else httpx.Response(429, headers={"Retry-After": "2"}, json={})

    c = _client(settings, handler)
    await c.fetch(["https://a.com/y"])
    assert waits == [2.0]


async def test_breaker_opens_after_repeated_5xx_and_stops_calling(settings):
    calls = {"n": 0}

    def handler(request):
        calls["n"] += 1
        return httpx.Response(500, json={"error": {"code": "down"}})

    c = _client(settings, handler, retry_attempts=1, breaker_threshold=2)
    for u in ("https://a.com/1", "https://a.com/2"):
        with pytest.raises(TinyFishError):
            await c.fetch([u])
    with pytest.raises(TinyFishError) as err:
        await c.fetch(["https://a.com/3"])
    assert err.value.code == "circuit_open" and calls["n"] == 2
    assert c.counters["breaker_rejections"] == 1


async def test_a_4xx_is_an_answer_not_an_outage(settings):
    c = _client(settings, lambda r: httpx.Response(404, json={"error": {"code": "nope"}}), breaker_threshold=1)
    for _ in range(3):
        with pytest.raises(TinyFishError):
            await c.search("x")
    assert c.breakers.get("search").state.value == "closed"


async def test_site_breaker_pauses_a_blocking_site_only(settings):
    sent: list[list[str]] = []

    def handler(request):
        urls = json.loads(request.content)["urls"]
        sent.append(urls)
        return httpx.Response(200, json={
            "results": [{"url": u, "text": "# ok"} for u in urls if "bad.com" not in u],
            "errors": [{"url": u, "error": "bot_blocked"} for u in urls if "bad.com" in u]})

    c = _client(settings, handler, site_breaker_threshold=2)
    await c.fetch(["https://bad.com/1", "https://good.com/1"])
    await c.fetch(["https://bad.com/2"])
    out = await c.fetch(["https://bad.com/3", "https://good.com/2"])
    assert sent[-1] == ["https://good.com/2"]  # bad.com no longer sent
    assert {"url": "https://bad.com/3", "error": "site_paused"} in out["errors"]
    assert out["results"][0]["url"] == "https://good.com/2"
    assert "bad.com" in c.stats()["sites_unhealthy"]


async def test_identical_reads_in_flight_share_one_call(settings):
    t = SlowFetch(delay=0.05)
    c = _client(settings, t)
    a, b = await asyncio.gather(c.fetch(["https://a.com/1"], ttl=0), c.fetch(["https://a.com/1"], ttl=0))
    assert t.calls == 1 and a["results"] == b["results"] and c.counters["coalesced"] == 1


async def test_cache_is_bounded(settings):
    c = _client(settings, _ok_fetch, cache_max_items=3)
    for i in range(6):
        await c.fetch([f"https://a.com/{i}"])
    assert len(c.cache) == 3 and c.cache.evictions == 3


# ---- credit guard and agent runs ---------------------------------------------------------------
async def test_daily_budget_blocks_agent_runs_without_calling(settings):
    replay = ReplayTinyFish()
    c = _client(settings, replay, daily_budget_usd=0.1)  # below one run (~$0.32)
    with pytest.raises(TinyFishError) as err:
        await c.agent("https://devfolio.co/hackathons/open", "goal")
    assert err.value.code == "daily_budget_reached" and replay.calls["agent"] == 0
    assert c.guard.status()["refusals"] == 1


async def test_spend_counts_against_the_budget(settings):
    replay = ReplayTinyFish()
    c = _client(settings, replay, daily_budget_usd=0.5, agent_run_estimate_steps=10)  # $0.16 a run
    c.store.log(search_id=None, product="agent", source="x", units=25, cost_usd=0.4, ok=True)
    with pytest.raises(TinyFishError):
        await c.agent("https://devfolio.co/hackathons/open", "goal")


async def test_ladder_falls_back_when_budget_is_spent(settings):
    replay = ReplayTinyFish()
    c = _client(settings, replay, daily_budget_usd=0)
    res = await Ladder(c).read("https://devfolio.co/hackathons/open", source="devfolio", search_id="s",
                               parse_text=lambda t, r: [], goal="g", parse_agent=lambda r: [r])
    assert not res.ok and res.error == "agent_disabled" and replay.calls["agent"] == 0


class HangingAgent(httpx.AsyncBaseTransport):
    """run-sse sends STARTED with a run id, then never finishes. Records cancel requests."""

    def __init__(self) -> None:
        self.cancelled: list[str] = []

    async def handle_async_request(self, request):
        if request.url.path.endswith("/cancel"):
            self.cancelled.append(request.url.path.split("/")[3])
            return httpx.Response(200, json={"status": "CANCELLED"})
        if request.method == "GET":
            return httpx.Response(200, json={"data": [], "pagination": {}})

        class Stream(httpx.AsyncByteStream):
            async def __aiter__(self):
                yield b'data: {"type": "STARTED", "run_id": "run_hang"}\n\n'
                await asyncio.sleep(3600)

        return httpx.Response(200, headers={"content-type": "text/event-stream"}, stream=Stream())


async def test_abandoned_agent_run_is_cancelled_on_tinyfish(settings):
    t = HangingAgent()
    c = _client(settings, t)
    task = asyncio.create_task(c.agent("https://x.com", "goal", search_id="s1"))
    await asyncio.sleep(0.1)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    await c.aclose()  # waits for the background cancel
    assert t.cancelled == ["run_hang"] and c.guard.reserved_usd == 0
    assert c.store.ledger_summary("s1")["products"]["agent"]["failed"] == 1


async def test_agent_start_refusal_is_retried_once(settings):
    replay = ReplayTinyFish()
    first = {"done": False}

    class Flaky(httpx.AsyncBaseTransport):
        async def handle_async_request(self, request):
            if request.url.path.endswith("run-sse") and not first["done"]:
                first["done"] = True
                return httpx.Response(503, json={})
            return await replay.handle_async_request(request)

    c = _client(settings, Flaky())
    out = await c.agent("https://devfolio.co/hackathons/open", "goal")
    assert out.ok and replay.calls["agent"] == 1 and c.counters["retries_agent"] == 1


# ---- deadlines ---------------------------------------------------------------------------------
def _ctx(settings, client, deadline_in: float | None) -> SearchContext:
    async def emit(*_a):
        return None

    return SearchContext(search_id="s", profile=PROFILE, settings=settings, client=client, emit=emit,
                         started_at=FROZEN, deadline=None if deadline_in is None else time.monotonic() + deadline_in)


async def test_page_reads_run_in_parallel(settings):
    c = _client(settings, SlowFetch(delay=0.2))
    urls = [f"https://site{i}.com/p" for i in range(40)]  # 4 batches
    t0 = time.monotonic()
    read = await fetch_pages(_ctx(settings, c, None), urls, source="t")
    assert len(read.pages) == 40 and read.batches == 4
    assert time.monotonic() - t0 < 0.6  # parallel, not 4 x 0.2s


async def test_page_reads_return_what_arrived_by_the_deadline(settings):
    c = _client(settings, SlowFetch(delay=0.01, slow=5))
    urls = [f"https://fast{i}.com/" for i in range(10)] + [f"https://slow{i}.com/" for i in range(10)]
    t0 = time.monotonic()
    read = await fetch_pages(_ctx(settings, c, 0.5), urls, source="t", margin_s=0.1)
    assert time.monotonic() - t0 < 1.5
    assert len(read.pages) == 10 and read.late == 1 and "time limit" in read.note()


async def test_verify_marks_late_links_unverified_never_open(settings):
    c = _client(settings, SlowFetch(delay=0.01, slow=5))
    def url(i: int) -> str:
        return f"https://{'slow' if i >= 10 else 'fast'}{i}.com/"

    evs = [make_event(source="t", name=f"Hack {i}", url=url(i), now=FROZEN, source_url="https://t",
                      method="fetch", registration_url=url(i)) for i in range(12)]  # batch 1 fast, batch 2 slow
    await verify.verify(evs, c, search_id="s", budget_s=0.3)
    by = {e.event_name: e for e in evs}
    assert all(by[f"Hack {i}"].status is Status.open for i in range(10))
    late = by["Hack 11"]
    assert late.status is Status.unverified and "time limit" in late.receipts[-1].snippet


# ---- orchestrator --------------------------------------------------------------------------------
NAMES = ["Quantum", "Nebula", "Falcon", "Monsoon", "Saffron", "Granite", "Velvet", "Cobalt"]


class Static(Adapter):
    def __init__(self, name: str, n: int, delay: float = 0.0) -> None:
        self.name, self.n, self.delay = name, n, delay

    async def collect(self, ctx):
        await asyncio.sleep(self.delay)
        evs = [make_event(source=self.name, name=f"{NAMES[i]} {self.name.title()} Build Sprint", url=f"https://{self.name}.com/{i}",
                          now=ctx.started_at, source_url=f"https://{self.name}.com", method="fetch",
                          start=FROZEN.date().replace(day=28), registration_url=f"https://{self.name}.com/{i}")
               for i in range(self.n)]
        return AdapterResult(evs, self.report(SourceState.ok, method="fetch", events=len(evs)))


async def test_partial_results_stream_as_sources_answer(settings, client):
    orch = Orchestrator(settings, client.store, client, adapters=[Static("alpha", 3), Static("beta", 2, 0.05),
                                                                   Static("gamma", 0, 0.1)])
    msgs = [m async for m in orch.run(PROFILE)]
    kinds = [m["type"] for m in msgs]
    partial = [m for m in msgs if m["type"] == "partial_results"]
    assert partial and partial[0]["sources_done"] == 1 and partial[0]["total"] == 3
    assert kinds.index("partial_results") < kinds.index("results")
    assert all(e["status"] in ("unverified", "open") and e["receipts"] == [] for p in partial for e in p["events"])
    assert partial[-1]["total"] == 5 and all(p["total"] == len(p["events"]) for p in partial)
    # Links are re-opened in the background, so a preview already carries real statuses.
    assert any(p["verified_open"] > 0 for p in partial)
    assert all(p["verified_open"] + p["checking"] == p["total"] for p in partial)
    final = next(m for m in msgs if m["type"] == "results")
    assert len(final["events"]) == 5 and all(e["receipts"] for e in final["events"])
    assert all(e["status"] == "open" for e in final["events"])


async def test_preview_counts_are_never_capped(settings, client):
    class Many(Static):
        async def collect(self, ctx):
            def word(i: int) -> str:  # 120 names with nothing in common, so nothing merges
                return hashlib.md5(str(i).encode()).hexdigest()[:9] + " " + hashlib.md5(str(i + 999).encode()).hexdigest()[:9]

            evs = [make_event(source=self.name, name=word(i), now=ctx.started_at,
                              url=f"https://{self.name}.com/{i}", source_url=f"https://{self.name}.com", method="fetch",
                              start=FROZEN.date().replace(day=28), registration_url=f"https://{self.name}.com/{i}",
                              organiser=f"Org {i}", career_lines=["Top teams get internship opportunities."] if i % 3 == 0 else [])
                   for i in range(self.n)]
            return AdapterResult(evs, self.report(SourceState.ok, method="fetch", events=len(evs)))

    orch = Orchestrator(settings, client.store, client, adapters=[Many("alpha", 120), Static("beta", 1, 0.2)])
    msgs = [m async for m in orch.run(PROFILE)]
    first = next(m for m in msgs if m["type"] == "partial_results")
    assert first["total"] == 120 == len(first["events"])  # everything found, not a top-50 slice
    assert first["hired_total"] == 40 == sum(e["door"]["level"] >= 1 for e in first["events"])


async def test_links_checked_by_a_live_feed_or_an_adapter_are_not_fetched_again(settings):
    seen: list[str] = []

    class Count(httpx.AsyncBaseTransport):
        async def handle_async_request(self, request):
            seen.extend(json.loads(request.content)["urls"])
            return _ok_fetch(request)

    c = _client(settings, Count())
    live: dict[str, dict] = {"https://read.com/": {"url": "https://read.com/", "text": "# Hack\nRegister now"}}

    def ev(name, url, **kw):
        e = make_event(source="t", name=name, url=url, now=FROZEN, source_url="https://t", method="fetch", registration_url=url)
        for k, v in kw.items():
            setattr(e, k, v)
        return e

    feed = ev("Feed Hack", "https://feed.com/", feed_open=True, feed_note="Feed says open.")
    read = ev("Read Hack", "https://read.com/")
    todo = ev("Todo Hack", "https://todo.com/")
    assert verify.resolve(feed, live) == (Status.open, "Feed says open.") and verify.resolve(todo, live) is None
    await verify.verify([feed, read, todo], c, search_id="s", live_pages=live)
    assert seen == ["https://todo.com/"]  # one page fetched, not three
    assert [e.status for e in (feed, read, todo)] == [Status.open] * 3
    assert feed.receipts[-1].snippet == "Feed says open."


async def test_a_link_that_cannot_be_opened_is_unverified_not_open(settings):
    def handler(request):
        urls = json.loads(request.content)["urls"]
        return httpx.Response(200, json={"results": [], "errors": [{"url": u, "error": "page_not_found"} for u in urls]})

    c = _client(settings, handler)
    e = make_event(source="t", name="Gone Hack", url="https://gone.com/", now=FROZEN, source_url="https://t",
                   method="fetch", registration_url="https://gone.com/")
    await verify.verify([e], c, search_id="s")
    assert e.status is Status.unverified and "could not be re-opened" in e.receipts[-1].snippet


async def test_busy_gate_rejects_a_second_search(settings, client):
    orch = Orchestrator(settings, client.store, client, adapters=[Static("alpha", 1)])
    held = orch.gate.try_acquire()
    msgs = [m async for m in orch.run(PROFILE)]
    assert msgs[0]["code"] == "search_busy" and msgs[-1] == {"type": "done", "search_id": None, "ok": False}
    held.release()
    msgs = [m async for m in orch.run(PROFILE)]
    assert msgs[-1]["ok"] is True and orch.gate.active == 0


async def test_leaving_the_stream_cancels_the_search_and_frees_the_gate(settings, client):
    orch = Orchestrator(settings, client.store, client, adapters=[Static("alpha", 1, delay=30)])
    gen = orch.run(PROFILE)
    first = await gen.__anext__()
    assert first["type"] == "search_started" and orch.gate.active == 1
    await asyncio.wait_for(gen.aclose(), 2)
    assert orch.gate.active == 0 and orch.running == {}
    assert orch.metrics.counters["searches_cancelled"] == 1


async def test_hard_deadline_ends_a_stuck_search(settings):
    s = settings.model_copy(update={"source_timeout_s": 0.2, "search_deadline_s": 0.6, "verify_budget_s": 30})
    c = TinyFishClient(s, Store(":memory:"), transport=SlowFetch(delay=10))
    orch = Orchestrator(s, c.store, c, adapters=[Static("alpha", 2)])
    orch.heartbeat_s = 0.1
    t0 = time.monotonic()
    msgs = [m async for m in orch.run(PROFILE)]
    assert time.monotonic() - t0 < 2
    assert any(m["type"] == "heartbeat" for m in msgs)
    assert msgs[-2]["code"] == "search_timeout" and msgs[-1]["ok"] is False
    assert orch.gate.active == 0


async def test_adapter_timeout_is_reported_not_fatal(settings, client):
    s = settings.model_copy(update={"source_timeout_s": 0.2})
    orch = Orchestrator(s, client.store, client, adapters=[Static("alpha", 2), Static("stuck", 2, delay=5)])
    msgs = [m async for m in orch.run(PROFILE)]
    res = next(m for m in msgs if m["type"] == "results")
    stuck = next(r for r in res["sources"] if r["source"] == "stuck")
    assert stuck["state"] == "failed" and stuck["reason"] == "timeout" and len(res["events"]) == 2


async def test_budget_status_is_reported_with_the_search(settings, client):
    orch = Orchestrator(settings, client.store, client, adapters=[Static("alpha", 1)])
    msgs = [m async for m in orch.run(PROFILE)]
    started = msgs[0]
    assert started["budget"]["daily_budget_usd"] == settings.daily_budget_usd
    assert started["limits"]["max_agent_runs"] == settings.max_agent_runs_per_search


async def test_fetch_results_are_matched_back_to_the_requested_urls(settings):
    def handler(request):
        return httpx.Response(200, json={"results": [
            {"url": "https://WWW.Example.com/Hack", "final_url": "https://example.com/hack", "content": "# Hack"}],
            "errors": [{"url": "https://other.com/x/", "error": "page_not_found"}]})

    c = _client(settings, handler)
    data = await c.fetch(["https://example.com/Hack/", "https://other.com/x"])
    assert data["results"][0]["url"] == "https://example.com/Hack/" and data["results"][0]["text"] == "# Hack"
    assert data["errors"][0]["url"] == "https://other.com/x"
