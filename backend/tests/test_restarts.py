"""What must hold when the server is stopped, loses its disk, or runs with another TinyFish key; and
the last leftovers of the December review."""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime

import httpx
import pytest
from fastapi.testclient import TestClient

from sidedoor.adapters import devfolio, unstop
from sidedoor.api import main as api_main
from sidedoor.hardcode_scan import scanned
from sidedoor.models import EligibilityLabel, Event, Profile
from sidedoor.pipeline import eligibility
from sidedoor.store import Store
from sidedoor.tinyfish import TinyFishClient, TinyFishError

from .conftest import FROZEN, ReplayTinyFish

YES, NO, MAYBE = EligibilityLabel.eligible, EligibilityLabel.not_eligible, EligibilityLabel.unclear


def _client(settings, transport) -> TinyFishClient:
    return TinyFishClient(settings, Store(":memory:"), transport=transport)


# --- the monitor ------------------------------------------------------------------------------------
def test_a_monitor_the_account_already_has_is_reused_and_a_cancelled_one_is_not(settings):
    replay = ReplayTinyFish()
    replay.monitors = [{"id": "other", "name": "Something else", "status": "active"},
                       {"id": "gone", "name": api_main.WATCH_NAME, "status": "cancelled"},
                       {"id": "kept", "name": api_main.WATCH_NAME, "status": "paused"}]
    with TestClient(api_main.create_app(settings, client=_client(settings, replay))) as http:
        assert http.post("/api/watch", json={}).json() == {"monitor": {"id": "kept"}, "existing": True}
    replay.monitors = replay.monitors[:2]
    with TestClient(api_main.create_app(settings, client=_client(settings, replay))) as http:
        assert http.post("/api/watch", json={}).json() == {"monitor": {"id": "mon_test"}, "existing": False}
    assert replay.calls["monitor"] == 1


def test_a_monitor_deleted_at_tinyfish_can_be_made_again(settings, monkeypatch):
    monkeypatch.setattr(api_main, "WATCH_TRUST_S", 0.0)
    replay = ReplayTinyFish()
    with TestClient(api_main.create_app(settings, client=_client(settings, replay))) as http:
        http.post("/api/watch", json={})
        assert http.post("/api/watch", json={}).json()["existing"] is True
        replay.monitors.clear()
        assert http.post("/api/watch", json={}).json()["existing"] is False


def test_no_monitor_is_created_when_the_list_cannot_be_read(settings):
    class Unlisted(ReplayTinyFish):
        async def handle_async_request(self, request):
            if request.url.path == "/v1/monitors" and request.method == "GET":
                return httpx.Response(500, json={"error": {"code": "down", "message": "no"}})
            return await super().handle_async_request(request)

    replay = Unlisted()
    with TestClient(api_main.create_app(settings, client=_client(settings, replay))) as http:
        assert http.post("/api/watch", json={}).status_code == 502
    assert replay.calls["monitor"] == 0


# --- the daily cap ----------------------------------------------------------------------------------
class Account(ReplayTinyFish):
    """TinyFish still knows today's runs."""

    def __init__(self, runs: list[dict]) -> None:
        super().__init__()
        self.runs, self.asked = runs, []

    async def handle_async_request(self, request):
        if request.url.path == "/v1/runs":
            self.asked.append(dict(request.url.params))
            return httpx.Response(200, json={"data": self.runs, "pagination": {"next_cursor": None}})
        return await super().handle_async_request(request)


async def test_the_daily_cap_counts_runs_a_lost_ledger_has_forgotten(settings):
    account = Account([{"goal": "g", "num_of_steps": 180}, {"goal": "another app's run", "num_of_steps": 900}])
    client = _client(settings, account)  # 180 steps are $2.88 of the $3.00 cap
    with pytest.raises(TinyFishError) as err:
        await client.agent("https://x.test", "g")
    assert err.value.code == "daily_budget_reached" and account.calls["agent"] == 0
    assert client.guard.spent_today() == pytest.approx(2.88) and len(account.asked) == 1
    since = datetime.strptime(account.asked[0]["created_after"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)
    assert since.timestamp() == client.guard.day_start()


async def test_runs_the_ledger_still_holds_are_not_counted_twice(settings):
    client = _client(settings, Account([{"goal": "g", "num_of_steps": 10}]))
    client.store.log(search_id=None, product="agent", source="devfolio", units=10, cost_usd=0.16, ok=True)
    await client._recover_spend("g")
    assert client.guard.spent_today() == pytest.approx(0.16)


# --- stopping ---------------------------------------------------------------------------------------
def test_the_server_does_not_wait_for_ever_for_an_open_stream(monkeypatch):
    import uvicorn

    asked = {}
    monkeypatch.setattr(uvicorn, "run", lambda *_a, **kw: asked.update(kw))
    api_main.run()
    assert 0 < asked["timeout_graceful_shutdown"] <= 15  # hosts kill the process after about 30 s


async def test_a_run_abandoned_as_the_server_stops_is_still_cancelled(settings):
    cancelled = []

    async def answer(request):
        if request.url.path.endswith("/cancel"):
            cancelled.append(request.url.path)
            return httpx.Response(200, json={})
        if request.method == "GET":
            return httpx.Response(200, json={"data": []})

        class Stream(httpx.AsyncByteStream):
            async def __aiter__(self):
                yield b'data: {"type": "STARTED", "run_id": "r9"}\n\n'
                await asyncio.sleep(3600)

        return httpx.Response(200, headers={"content-type": "text/event-stream"}, stream=Stream())

    client = _client(settings, httpx.MockTransport(answer))
    task = asyncio.create_task(client.agent("https://x.test", "g"))
    await asyncio.sleep(0.05)
    task.cancel()
    await client.aclose()  # at once, as uvicorn does: the task has not even seen its cancellation
    assert cancelled == ["/v1/runs/r9/cancel"]


# --- the key ----------------------------------------------------------------------------------------
def test_a_key_tinyfish_refuses_is_reported_until_one_works(settings):
    class Refusing(ReplayTinyFish):
        refuse = True

        async def handle_async_request(self, request):
            if self.refuse:
                return httpx.Response(401, json={"error": {"code": "INVALID_API_KEY", "message": "Invalid key"}})
            return await super().handle_async_request(request)

    replay = Refusing()
    with TestClient(api_main.create_app(settings, client=_client(settings, replay))) as http:
        assert http.get("/api/ready").status_code == 200
        http.post("/api/watch", json={})
        ready = http.get("/api/ready")
        assert ready.status_code == 503 and ready.json()["checks"]["tinyfish_key"] == {"ok": False}
        assert [p["code"] for p in http.get("/api/health").json()["problems"]] == ["api_key_rejected"]
        replay.refuse = False
        http.post("/api/watch", json={})
        assert http.get("/api/ready").status_code == 200


def test_the_defaults_are_the_documented_ones(monkeypatch):
    """A server without a .env file must behave like one with the example's values."""
    for name in ("SOURCE_TIMEOUT_S", "SEARCH_DEADLINE_S", "VERIFY_BUDGET_S", "SPONSOR_BUDGET_S", "DAILY_BUDGET_USD",
                 "MAX_AGENT_RUNS_PER_SEARCH", "AGENT_CONCURRENCY", "ENABLE_BROWSER_RECEIPTS"):
        monkeypatch.delenv(name, raising=False)
    from sidedoor.config import Settings as S

    example = api_main.WEB_DIST.parents[1] / ".env.example"
    if not example.exists():
        pytest.skip("no .env.example here")
    plain, documented = S(_env_file=None), S(_env_file=example)
    for name in ("source_timeout_s", "search_deadline_s", "verify_budget_s", "sponsor_budget_s", "daily_budget_usd",
                 "max_agent_runs_per_search", "agent_concurrency", "enable_browser_receipts"):
        assert getattr(plain, name) == getattr(documented, name), name


# --- final year -------------------------------------------------------------------------------------
@pytest.mark.parametrize("text,year,degree,label", [
    ("Final year students only", 3, None, MAYBE),
    ("Final year students only", 3, "B.Tech", NO),
    ("Final year students only", 4, None, YES),
    ("Final year students only", 5, None, YES),
    ("Final year students only", 2, None, NO),
    ("Final year students only", 2, "MBA", YES),
    ("Final year students only", 5, "B.Arch", YES),
    ("Final year students only", 4, "B.Arch", NO),
    ("Open to 2nd year and final year students", 3, None, MAYBE),
    ("Open to 3rd and final year students", 3, None, YES),
    ("Open to all years except final year students", 3, None, MAYBE),
    ("Open to all years except final year students", 2, None, YES),
    ("Open to pre-final year students", 3, None, YES),
    ("Open to pre-final year students", 4, "B.Arch", YES),
    ("4th year students only", 3, None, NO),
])
def test_final_year_depends_on_the_length_of_the_degree(text, year, degree, label):
    profile = Profile(institution="X College", year_of_study=year, team_size=3, interests=["AI"], degree=degree)
    ev = Event(id="e", event_name="E", event_url="https://x.test", retrieved_at=FROZEN, eligibility_text=text)
    got, reason = eligibility.assess(ev, profile)
    assert got is label, reason


# --- a receipt for every date -----------------------------------------------------------------------
def test_every_date_of_every_event_has_a_receipt(settings, client):
    with TestClient(api_main.create_app(settings, client=client)) as http:
        body = http.post("/api/search", json={"institution": "X College", "year_of_study": 3, "team_size": 3,
                                              "interests": ["AI"], "window_days": 90}).text
        msgs = [json.loads(line[6:]) for line in body.splitlines() if line.startswith("data: ")]
        sid = next(m for m in msgs if m["type"] == "results")["search_id"]
        events = http.app.state.orch.results.get(sid).events
    assert len(events) > 40
    missing = [(e.event_name, f) for e in events for f in ("start_date", "end_date", "registration_deadline")
               if getattr(e, f) and f not in e.date_origins]
    assert missing == []


def test_unstop_end_date_is_receipted_without_calling_it_a_deadline():
    ev, _ = unstop.to_event({"title": "T", "public_url": "hackathons/t", "end_date": "2026-12-30T18:00:00+05:30"},
                            kind="hackathons", api_url="https://unstop.com/feed", now=FROZEN, usd_inr=85.0)
    assert ev.date_origins["end_date"].label == "Event ends" and ev.registration_deadline is None


async def test_an_empty_answer_from_fetch_moves_the_ladder_on(settings, client):
    async def nothing(*_a, **_kw):
        return {"results": [], "errors": []}

    client.fetch = nothing
    from sidedoor.tinyfish import Ladder
    res = await Ladder(client).read(devfolio.LISTING, source="devfolio", search_id="s", tiers=("fetch",),
                                    parse_text=devfolio.parse_listing_text)
    assert not res.ok and res.error == "empty_answer"


def test_prove_it_names_only_folders_it_read():
    assert "sidedoor" in scanned()
