"""Regression tests for the December review: the static-file route, institution matching,
fair page slots, shared requests, sponsor boards, Prove-it's name check, paced previews,
listing-only events and the watch endpoint."""

import asyncio
import hashlib
import json
import time

import httpx
import pytest
from fastapi.testclient import TestClient

from sidedoor.adapters.base import Adapter, AdapterResult, SearchContext
from sidedoor.adapters.common import make_event
from sidedoor.adapters.unstop import UnstopAdapter
from sidedoor.api import main as api_main
from sidedoor.models import EligibilityLabel, Profile, SourceState, Status
from sidedoor.orchestrator import Orchestrator, SearchResult
from sidedoor.pipeline import door, eligibility, rank, sponsors, verify
from sidedoor.prove_it import run as prove_run
from sidedoor.resilience import _WeightedSlots
from sidedoor.store import Store
from sidedoor.tinyfish import Ladder, TinyFishClient
from tests.conftest import FROZEN

PROFILE = Profile(institution="VIT Vellore", year_of_study=3, team_size=3, interests=["AI"])


def _client(settings, handler, **over) -> TinyFishClient:
    return TinyFishClient(settings.model_copy(update=over), Store(":memory:"), transport=httpx.MockTransport(handler))


def _event(name="Alpha Hack", **fields):
    base = {"source": "unstop", "name": name, "url": "https://unstop.com/e/1", "now": FROZEN,
            "source_url": "https://unstop.com", "method": "fetch", "start": FROZEN.date().replace(day=28),
            "registration_url": "https://unstop.com/e/1"}
    return make_event(**(base | fields))


# --- the static-file route never leaves web/dist --------------------------------------------
@pytest.fixture
def site(tmp_path, settings, client, monkeypatch):
    dist = tmp_path / "site" / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<!doctype html><title>app</title>")
    (dist / "assets" / "app-abc123.js").write_text("console.log(1)")
    (tmp_path / "site" / "secret.env").write_text("TINYFISH_API_KEY=do-not-leak")
    monkeypatch.setattr(api_main, "WEB_DIST", dist)
    with TestClient(api_main.create_app(settings, client=client), raise_server_exceptions=False) as http:
        yield http


@pytest.mark.parametrize("path", [
    "/..%2Fsecret.env", "/%2e%2e/secret.env", "/assets/..%2F..%2Fsecret.env", "/..%2F..%2F..%2F..%2Fetc%2Fhostname",
    "/assets%2F..%2F..%2Fsecret.env",
])
def test_files_outside_the_web_folder_are_never_served(site, path):
    r = site.get(path)
    assert "do-not-leak" not in r.text
    assert r.status_code == 404 or "<title>app</title>" in r.text


def test_the_site_is_served_and_unknown_api_paths_are_errors(site):
    assert "<title>app</title>" in site.get("/").text
    assert "<title>app</title>" in site.get("/any/client/route").text  # the app handles its own routes
    asset = site.get("/assets/app-abc123.js")
    assert asset.status_code == 200 and "immutable" in asset.headers["cache-control"]
    missing = site.get("/api/does-not-exist")
    assert missing.status_code == 404 and missing.json()["error"]["code"] == "not_found"


# --- institution matching ---------------------------------------------------------------------
@pytest.mark.parametrize("mine,named,expected", [
    ("VIT Vellore", "VIT Vellore", "yes"),
    ("Vellore Institute of Technology", "VIT", "yes"),
    ("VIT", "Vellore Institute of Technology", "yes"),
    ("VIT Vellore", "VIT", "partly"),
    ("IIT Delhi", "IITs", "partly"),
    ("SRM Institute of Science and Technology", "SRMIST", "partly"),
    ("Anna University", "Delhi University", "no"),  # "university" identifies nothing
    ("IIT Bombay", "IIT Delhi", "no"),
    ("IIT Bombay", "Indian Institute of Technology Delhi", "no"),
    ("IIT Bombay", "Indian Institute of Technology Bombay", "partly"),
    ("My College", "the University", None),
])
def test_same_institution(mine, named, expected):
    assert eligibility.same_institution(mine, named) == expected


@pytest.mark.parametrize("institution,text,label", [
    ("Anna University", "Open only for students of Delhi University", EligibilityLabel.not_eligible),
    ("Anna University", "Only for students of Anna University", EligibilityLabel.eligible),
    ("VIT Vellore", "Only for students of VIT", EligibilityLabel.likely),
    ("IIT Bombay", "Exclusively for students of IIT Delhi", EligibilityLabel.not_eligible),
])
def test_a_college_restriction_is_matched_on_the_words_that_identify_it(institution, text, label):
    ev = _event(eligibility_text=text)
    got, reason = eligibility.assess(ev, PROFILE.model_copy(update={"institution": institution}))
    assert got is label and reason


# --- page slots: first come first served, and safe to cancel -------------------------------------
async def test_page_slots_are_fair_and_survive_cancellation():
    slots = _WeightedSlots(10)
    assert await slots.acquire(8) == 8
    order: list[str] = []

    async def take(name: str, n: int) -> None:
        await slots.acquire(n)
        order.append(name)

    big = asyncio.create_task(take("big", 10))
    await asyncio.sleep(0)
    small = asyncio.create_task(take("small", 2))  # would fit now, but must not jump the queue
    await asyncio.sleep(0.01)
    assert order == [] and slots.used == 8
    slots.release(8)
    await big
    assert order == ["big"] and slots.used == 10
    slots.release(10)
    await small
    assert order == ["big", "small"] and slots.used == 2
    slots.release(2)

    # A cancelled waiter gives its place up; whoever is behind it gets in; nothing leaks.
    await slots.acquire(10)
    first = asyncio.create_task(take("first", 10))
    await asyncio.sleep(0)
    second = asyncio.create_task(take("second", 3))
    await asyncio.sleep(0.01)
    first.cancel()
    await asyncio.gather(first, return_exceptions=True)
    slots.release(10)
    await second
    assert slots.used == 3
    slots.release(3)
    assert slots.used == 0 and not slots._waiters


# --- shared requests ---------------------------------------------------------------------------
async def test_a_waiter_reads_for_itself_when_the_caller_that_owned_the_request_is_cancelled(settings):
    calls = 0

    async def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        await asyncio.sleep(0.15)
        urls = json.loads(request.content)["urls"]
        return httpx.Response(200, json={"results": [{"url": u, "final_url": u, "text": "# Hack"} for u in urls], "errors": []})

    client = _client(settings, handler)
    owner = asyncio.create_task(client.fetch(["https://a.com/1"], ttl=0))
    await asyncio.sleep(0.02)
    waiter = asyncio.create_task(client.fetch(["https://a.com/1"], ttl=0))
    await asyncio.sleep(0.02)
    owner.cancel()
    data = await waiter
    assert data["results"][0]["text"] == "# Hack" and calls == 2
    assert not client._inflight
    await client.aclose()


async def test_identical_searches_in_flight_share_one_call(settings):
    calls = 0

    async def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        await asyncio.sleep(0.05)
        return httpx.Response(200, json={"results": [{"url": "https://x.com", "title": "x"}, "junk"]})

    client = _client(settings, handler)
    a, b = await asyncio.gather(client.search("acme careers"), client.search("acme careers"))
    assert calls == 1 and a == b == [{"url": "https://x.com", "title": "x"}]  # non-dict rows are dropped
    await client.aclose()


async def test_a_blocked_page_is_not_served_again_from_the_cache(settings):
    texts = iter(["Access denied. Verify you are human (captcha).", "# Real page\nRegister now"])

    def handler(request: httpx.Request) -> httpx.Response:
        urls = json.loads(request.content)["urls"]
        return httpx.Response(200, json={"results": [{"url": urls[0], "final_url": urls[0], "text": next(texts)}], "errors": []})

    client = _client(settings, handler, site_breaker_threshold=5)
    first = await client.fetch(["https://a.com/1"])
    second = await client.fetch(["https://a.com/1"])
    assert "captcha" in first["results"][0]["text"] and second["results"][0]["text"].startswith("# Real page")
    await client.aclose()


async def test_creating_a_monitor_is_never_retried(settings):
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(503, json={"error": {"code": "unavailable", "message": "later"}})

    client = _client(settings, handler)
    with pytest.raises(Exception, match="unavailable"):
        await client.create_monitor(kind="fetch", config={"url": "https://x.com"}, cron="0 9 * * *", name="t")
    assert calls == 1  # a retry could create the monitor twice
    await client.aclose()


# --- sponsor boards ---------------------------------------------------------------------------
@pytest.mark.parametrize("name,token,title,expected", [
    ("Airbnb", "airbnb", None, True),
    ("Example Corp", "examplecorp", None, True),
    ("Tata Consultancy Services", "tcs", None, True),
    ("EY", "ey", None, True),
    ("EY", "stripe", "Jobs at EY", True),
    ("EY", "eygds", None, False),
    ("Acme", "stripe", "Jobs at Stripe", False),
])
def test_board_belongs_to(name, token, title, expected):
    assert sponsors.board_belongs_to(name, token, title) is expected


async def test_another_employers_job_board_is_never_counted_as_the_sponsors(settings):
    fetched: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":  # TinySearch
            return httpx.Response(200, json={"results": [
                {"url": "https://boards.greenhouse.io/stripe/jobs/1", "title": "Software Intern at Stripe"},
                {"url": "https://www.acme.com/careers", "title": "Careers at Acme"}]})
        fetched.extend(json.loads(request.content)["urls"])
        return httpx.Response(200, json={"results": [], "errors": []})

    client = _client(settings, handler)
    sponsor = await sponsors.check_company(client, "Acme", PROFILE, "s1")
    assert sponsor.ats is None and sponsor.open_intern_roles is None and not fetched
    assert sponsor.careers_url == "https://www.acme.com/careers" and "none are counted" in (sponsor.note or "")
    await client.aclose()


# --- Prove it and listing-only events look at the whole page -------------------------------------
async def test_prove_it_finds_the_event_name_anywhere_on_its_page(settings):
    name = "Quantum Leap Buildathon"

    def handler(request: httpx.Request) -> httpx.Response:
        urls = json.loads(request.content)["urls"]
        text = "Skip to content. Sign in. Host an event. " * 40 + f"\n# {name}\nRegister by 30 December."
        return httpx.Response(200, json={"results": [{"url": u, "final_url": u, "title": None, "text": text} for u in urls],
                                         "errors": []})

    client = _client(settings, handler)
    ev = _event(name)
    ev.status = Status.open
    ev.eligibility_reason = "Open to all."
    result = SearchResult(search_id="s1", profile=PROFILE, events=[ev], sources=[], started_at=FROZEN.isoformat())
    checks = {c["key"]: c async for c in prove_run(result, client) if c["type"] == "check"}
    assert checks["links"]["ok"], checks["links"]["detail"]
    await client.aclose()


def test_an_event_with_no_page_of_its_own_is_confirmed_on_the_live_listing_page():
    ev = _event("Quantum Leap Buildathon", registration_url=None)
    listing = "Upcoming hackathons\n" + "Some Other Hack 2026\n" * 300 + "Quantum Leap Buildathon · 28 Dec\n"
    status, note = verify.classify(ev, listing, "https://unstop.com/hackathons")
    assert status is Status.open and "listing page" in note
    gone, _ = verify.classify(ev, "Upcoming hackathons\n" + "Some Other Hack 2026\n" * 300, None)
    assert gone is Status.unverified


# --- previews are paced ------------------------------------------------------------------------
class Static(Adapter):
    kind = "platform"

    def __init__(self, name: str, n: int, delay: float = 0.0) -> None:
        self.name, self.n, self.delay, self.home_url = name, n, delay, f"https://{name}.com"

    async def collect(self, ctx) -> AdapterResult:
        await asyncio.sleep(self.delay)
        def word(i: int) -> str:  # names with nothing in common, so nothing merges
            return hashlib.md5(f"{self.name}{i}".encode()).hexdigest()[:9] + " " + hashlib.md5(f"{i}{self.name}".encode()).hexdigest()[:9]

        evs = [make_event(source=self.name, name=word(i), now=ctx.started_at,
                          url=f"https://{self.name}.com/{i}", source_url=self.home_url, method="fetch",
                          start=FROZEN.date().replace(day=28), registration_url=f"https://{self.name}.com/{i}")
               for i in range(self.n)]
        return AdapterResult(evs, self.report(SourceState.ok, method="fetch", events=len(evs)))


async def test_previews_are_paced_and_the_last_one_is_complete(settings, client):
    adapters = [Static("alpha", 3), Static("beta", 2, 0.04), Static("gamma", 1, 0.08), Static("delta", 0, 0.7)]

    async def previews(interval: float) -> list[dict]:
        s = settings.model_copy(update={"preview_min_interval_s": interval})
        orch = Orchestrator(s, client.store, client, adapters=adapters)
        return [m async for m in orch.run(PROFILE) if m["type"] == "partial_results"]

    eager, paced = await previews(0.0), await previews(0.3)
    assert len(paced) < len(eager) and len(paced) <= 3
    assert paced[0]["total"] == 3  # the first one is immediate
    assert paced[-1]["total"] == 6 == eager[-1]["total"]  # and nothing is lost: a final one follows the burst


# --- the watch endpoint ---------------------------------------------------------------------------
def test_watch_checks_its_webhook_and_never_creates_the_same_monitor_twice(settings, client, replay):
    with TestClient(api_main.create_app(settings, client=client), raise_server_exceptions=False) as http:
        bad = http.post("/api/watch", json={"webhook_url": "http://insecure.example/hook"})
        assert bad.status_code == 422 and bad.json()["error"]["code"] == "invalid_webhook"
        first = http.post("/api/watch", json={"webhook_url": "https://hooks.example/x"})
        again = http.post("/api/watch", json={"webhook_url": "https://hooks.example/x"})
        assert first.status_code == again.status_code == 200
        assert first.json()["existing"] is False and again.json()["existing"] is True
        assert replay.calls["monitor"] == 1


# --- source feeds: read live, survive odd rows, read on when a page is full ------------------------
def _ctx(settings, client) -> SearchContext:
    async def emit(*_a):
        return None

    return SearchContext(search_id="s", profile=PROFILE, settings=settings, client=client, emit=emit,
                         started_at=FROZEN, deadline=time.monotonic() + 120)


def _unstop_row(i: int) -> dict:
    return {"id": i, "type": "hackathons", "title": f"Hack {hashlib.md5(str(i).encode()).hexdigest()[:10]}",
            "public_url": f"hackathons/h-{i}", "regn_open": 1, "status": "LIVE", "region": "online",
            "regnRequirements": {"end_regn_dt": "2026-12-28T23:59:00+05:30"}}


async def test_unstop_feeds_are_read_live_and_odd_rows_are_skipped(settings):
    bodies: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        bodies.append(body)
        results = []
        for u in body["urls"]:
            rows: list = [_unstop_row(1), "junk", {"id": 2, "type": "hackathons", "title": "No link"},
                          {"id": 3, "type": "hackathons", "title": "Odd Prizes Hack", "public_url": "hackathons/h-3",
                           "prizes": "not a list"}] if "opportunity=hackathons" in u and "page=1" in u else []
            results.append({"url": u, "final_url": u, "text": json.dumps({"data": {"data": rows}})})
        return httpx.Response(200, json={"results": results, "errors": []})

    client = _client(settings, handler)
    res = await UnstopAdapter().collect(_ctx(settings, client))
    assert all(b["ttl"] == 0 for b in bodies)  # "open" rests on the feed, so the feed is never a cached copy
    assert [e.registration_url for e in res.events] == ["https://unstop.com/hackathons/h-1"]
    assert res.report.state is SourceState.ok and res.events[0].feed_open
    await client.aclose()


async def test_unstop_reads_further_pages_only_when_the_first_ones_are_full(settings):
    asked: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        results = []
        for u in json.loads(request.content)["urls"]:
            asked.append(u)
            page = int(u.rsplit("page=", 1)[1])
            n = {1: 100, 2: 100, 3: 7}.get(page, 0) if "opportunity=hackathons" in u else 0
            rows = [_unstop_row(page * 1000 + i) for i in range(n)]
            results.append({"url": u, "final_url": u, "text": json.dumps({"data": {"data": rows}})})
        return httpx.Response(200, json={"results": results, "errors": []})

    client = _client(settings, handler)
    res = await UnstopAdapter().collect(_ctx(settings, client))
    assert len(res.events) == 207 and res.report.state is SourceState.ok
    assert sum("opportunity=hackathons" in u for u in asked) == 4  # pages 1-2, then 3-4 because both were full
    await client.aclose()


async def test_a_reused_agent_result_does_not_count_as_a_run(settings, client):
    runs = {"n": 0}

    def budget() -> bool:
        runs["n"] += 1
        return True

    kw = {"source": "devfolio", "search_id": "s", "parse_text": None, "goal": "List the open hackathons",
          "parse_agent": lambda r: [r] if r else []}
    first = await Ladder(client, budget=budget).read("https://devfolio.co/hackathons/open", **kw)
    again = await Ladder(client, budget=budget).read("https://devfolio.co/hackathons/open", **kw)
    assert first.ok and again.ok and again.reused_age_s is not None
    assert runs["n"] == 1


# --- there is no score, and the explanation of the order is the order ---------------------------
def test_no_score_is_computed_or_sent_anywhere(settings, client):
    ev = _event("Applied AI Build Night", prize_pool_inr=100000.0, prize_lines=["Winner: PPO with Acme Labs"])
    ev.door = door.assess(ev)
    rank.rank([ev], PROFILE)
    sent = json.dumps(ev.model_dump(mode="json"))
    assert '"score"' not in sent and '"final"' not in sent and "hiring_weight" not in Profile.model_fields
    assert ev.fit.order_all == 1 and ev.fit.order_hired == 1 and ev.fit.matched


def test_the_explanation_of_the_order_matches_the_rule(settings, client):
    how = rank.explain()
    assert [s["rule"] for s in how["all"]["steps"]] == [
        "Can you enter?", "Is it on your topics?", "Is it in the format you asked for?", "Closes sooner", "Bigger prize"]
    assert how["hired"]["steps"][1]["rule"].startswith("How strong is the evidence")
    assert [x["level"] for x in how["door"]["levels"]] == [5, 4, 3, 2, 1, 0]
    assert {x["label"] for x in how["eligibility"]["labels"]} == {x.value for x in EligibilityLabel}
    assert "no score" in how["summary"].lower()
    with TestClient(api_main.create_app(settings, client=client), raise_server_exceptions=False) as http:
        assert http.get("/api/ordering").json() == json.loads(json.dumps(how))
        assert http.get("/api/scoring").status_code == 404


# --- the live check: the same checks, here against recorded pages --------------------------------
async def test_live_check_reports_each_source_with_facts(settings, client, capsys):
    from sidedoor import programmes
    programmes._cache = None
    from sidedoor import live_check

    checks = await live_check.run_checks(settings, client, agent=False)
    by = {c.key: c for c in checks}
    assert by["key"].ok and by["search"].ok and by["links"].ok and by["internships"].ok
    assert by["unstop"].ok and "events" in by["unstop"].detail and "via fetch" in by["unstop"].detail
    assert by["devfolio"].ok and "not run" in by["devfolio"].detail  # nothing paid unless asked for
    assert by["prep"].ok and "lines per section: problem" in by["prep"].detail and "earlier on Devpost" in by["prep"].detail
    assert by["hackerearth"].ok and "1 events" in by["hackerearth"].detail
    assert by["hack2skill"].ok and "7 events" in by["hack2skill"].detail
    assert by["programmes"].ok and "Google Summer of Code: next" in by["programmes"].detail
    assert live_check.report(checks, client.store.ledger_summary("live-check")) == 0
    assert "checks passed" in capsys.readouterr().out
    paid = await live_check.run_checks(settings, client, agent=True)
    assert "agent" in next(c for c in paid if c.key == "devfolio").detail


async def test_live_check_says_so_when_the_key_is_missing(settings, client):
    from sidedoor import live_check

    checks = await live_check.run_checks(settings.model_copy(update={"tinyfish_api_key": ""}), client)
    assert [c.key for c in checks] == ["key"] and not checks[0].ok
    assert live_check.report(checks, {}) == 1
