"""Regression tests for the lower-severity backend bugs B16 to B34."""

from __future__ import annotations

import asyncio
import csv
import io
import json
from datetime import date, datetime

import httpx
import pytest
from fastapi.testclient import TestClient

from sidedoor import opportunities as opps
from sidedoor.adapters import college, devfolio, luma
from sidedoor.api.main import create_app
from sidedoor.config import Settings
from sidedoor.hardcode_scan import scan
from sidedoor.models import Event
from sidedoor.pipeline import bait, dates, dedupe, door, eligibility, export, verify
from sidedoor.store import Store
from sidedoor.tinyfish import TinyFishClient, TinyFishError, looks_blocked

from .conftest import FROZEN, ReplayTinyFish

NOW = datetime(2026, 12, 24, 12, 0, tzinfo=dates.IST)
PROFILE = {"institution": "Zebulon Secret Institute", "year_of_study": 3, "team_size": 3, "interests": ["AI"],
           "window_days": 90}


@pytest.fixture
def clock():
    dates.freeze(NOW)
    yield
    dates.freeze(FROZEN)


def _event(name: str = "Ev", **kw) -> Event:
    return Event(**({"id": name, "event_name": name, "event_url": f"https://x.test/{name}", "retrieved_at": NOW,
                     "sources": ["unstop"]} | kw))


def _settings(tmp_path, **kw) -> Settings:
    base = dict(_env_file=None, tinyfish_api_key="test-key", data_dir=tmp_path, retry_base_s=0.001,
                retry_cap_s=0.01, site_min_interval_s=0.0, preview_min_interval_s=0.0)
    return Settings(**(base | kw))


def _app(tmp_path, transport=None, **kw):
    s = _settings(tmp_path, **kw)
    client = TinyFishClient(s, Store(s.db_path), transport=transport or ReplayTinyFish())
    return create_app(s, client=client), client


def _messages(text: str) -> list[dict]:
    return [json.loads(line[6:]) for line in text.splitlines() if line.startswith("data: ")]


class Fake(httpx.AsyncBaseTransport):
    def __init__(self, answer):
        self.answer, self.calls = answer, []

    async def handle_async_request(self, request):
        self.calls.append((request.method, request.url.path))
        return await self.answer(request)


def _client(tmp_path, answer, **kw) -> tuple[TinyFishClient, Fake]:
    s = _settings(tmp_path, **kw)
    fake = Fake(answer)
    return TinyFishClient(s, Store(s.db_path), transport=fake), fake


# --- B16 ----------------------------------------------------------------------------------------
@pytest.mark.parametrize(("line", "level"), [
    ("Winner: PPI at Razorpay", 5), ("Winner: Internship at Acme", 5), ("Winner: internship at Acme", 5),
    ("Winner: Interview with Google", 5), ("Winner: Pre-Placement Offer from Acme", 5),
    ("Winner: PPO", 3), ("Winner: Job Offer", 3), ("Winner: Pre-Placement Offer", 3),
    ("Winner: pre-placement offer", 3), ("Winner: Internship with Stipend", 3),
    ("No PPO or job offers are provided", 0), ("This does not guarantee a job offer", 0),
    ("A PPO is not offered", 0), ("No entry fee, internships for winners", 3),
])
def test_door_needs_a_named_employer_and_reads_negations(line, level):
    assert door.assess(_event(prize_lines=[line])).level == level


# --- B17, B18, B19 --------------------------------------------------------------------------------
def test_rerank_answers_for_the_asking_profile_and_metrics_hide_search_ids(tmp_path):
    app, _ = _app(tmp_path)
    c = TestClient(app)
    sid = next(m for m in _messages(c.post("/api/search", json=PROFILE).text) if m["type"] == "results")["search_id"]
    stored = app.state.orch.results.get(sid)
    ev = stored.events[0]
    ev.eligibility_text = "Only for students of Zebulon Secret Institute"
    eligibility.apply([ev], stored.profile)

    other = c.post(f"/api/rerank/{sid}", json=PROFILE | {"institution": "Totally Other College"}).json()
    mine = next(e for e in other["events"] if e["id"] == ev.id)
    assert mine["eligibility_label"] == "not eligible" and "Zebulon" in mine["eligibility_reason"]
    assert ev.eligibility_label.value == "eligible"  # the stored search is untouched

    app.state.orch.running["abc123"] = {"started": 0.0, "stage": "verify"}
    assert "abc123" not in c.get("/api/metrics").text


def test_csv_cells_that_look_like_formulas_stay_text():
    ev = _event("x", organiser="@SUM(1+1)", days_left=-1)
    ev.event_name = '=HYPERLINK("http://evil.example","Click")'
    row = next(csv.DictReader(io.StringIO(export.to_csv([ev]))))
    assert row["event_name"].startswith("'=") and row["organiser"] == "'@SUM(1+1)" and row["days_left"] == "-1"
    op = opps.Opportunity(id="1", title="=1+1 Intern", company="+cmd", url="u", source="s", source_url="s",
                          retrieved_at=NOW)
    cells = list(csv.reader(io.StringIO(opps.to_csv([op]))))[1]
    assert cells[0] == "'=1+1 Intern" and cells[1] == "'+cmd"


# --- B20, B21, B22, B29 ---------------------------------------------------------------------------
def test_a_chunked_body_over_the_cap_is_refused_and_a_small_one_still_works(tmp_path):
    app, _ = _app(tmp_path)
    c = TestClient(app)
    headers = {"content-type": "application/json"}

    def big():
        yield json.dumps(PROFILE | {"region": "x" * 200_000}).encode()

    r = c.post("/api/rerank/nope", content=big(), headers=headers)
    assert r.status_code == 413 and r.json()["error"]["code"] == "payload_too_large"

    def small():
        body = json.dumps(PROFILE).encode()
        yield body[:10]
        yield body[10:]

    assert c.post("/api/rerank/nope", content=small(), headers=headers).status_code == 404


def test_a_500_keeps_its_request_id_and_headers(tmp_path):
    app, _ = _app(tmp_path)

    @app.get("/api/boom")
    async def boom():
        raise RuntimeError("secret detail")

    app.router.routes.insert(0, app.router.routes.pop())  # ahead of the single-page-app catch-all
    r = TestClient(app).get("/api/boom", headers={"X-Request-ID": "abc123", "Origin": "http://localhost:5173"})
    assert r.status_code == 500 and r.json()["error"]["request_id"] == "abc123"
    assert r.headers["x-request-id"] == "abc123" and r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["access-control-allow-origin"] == "http://localhost:5173" and "secret" not in r.text


async def test_a_200_that_is_not_json_is_a_tinyfish_error(tmp_path):
    async def gateway(_request):
        return httpx.Response(200, text="<html>gateway</html>")

    client, _ = _client(tmp_path, gateway)
    with pytest.raises(TinyFishError) as err:
        await client.fetch(["https://a.test/x"])
    assert err.value.code == "bad_response"
    with pytest.raises(TinyFishError):
        await client.search("q")


def test_a_very_long_path_is_not_a_500(tmp_path):
    app, _ = _app(tmp_path)
    assert TestClient(app).get("/" + "a" * 5000).status_code in (200, 404)


# --- B23 ------------------------------------------------------------------------------------------
def test_every_stated_fact_has_its_own_receipt(tmp_path):
    app, _ = _app(tmp_path)
    c = TestClient(app)
    results = next(m for m in _messages(c.post("/api/search", json=PROFILE).text) if m["type"] == "results")
    checked = 0
    for e in results["events"]:
        have = {r["field"] for r in e["receipts"]}
        for field in ("organiser", "venue", "team_size", "register_count", "eligibility_text"):
            if e[field] not in (None, ""):
                assert field in have, (e["event_name"], e["sources"], field)
                checked += 1
        if e["mode"] != "not stated":
            assert "mode" in have, (e["event_name"], e["sources"], "mode")
        if e["fee"] not in (None, "", "not stated"):
            assert "fee" in have, (e["event_name"], e["sources"], "fee")
        if e["prize_pool"]:
            assert "prizes" in have, (e["event_name"], e["sources"], "prizes")
    assert checked > 20


# --- B24, B25 -------------------------------------------------------------------------------------
def test_a_day_only_deadline_lasts_the_whole_day(clock):
    dl = dates.parse_deadline("24 December 2026")
    assert (dl.hour, dl.minute) == (23, 59)
    assert dates.parse_deadline("24 December 2026, 12:00 AM").hour == 0
    info = college.extract("# Winter Hackathon\n\nLast date: 24 December 2026", "t", "https://c.ac.in/h", NOW)
    assert verify.status_from_dates(_event(registration_deadline=dates.iso_datetime(info["deadline"]))) is None


def test_a_yearless_date_takes_the_nearest_year():
    ref = datetime(2027, 1, 2, tzinfo=dates.IST)
    assert dates.parse_range("Dec 28 - Jan 3", ref=ref) == (date(2026, 12, 28), date(2027, 1, 3))
    assert dates.parse_range("Dec 28 - 30", ref=ref) == (date(2026, 12, 28), date(2026, 12, 30))
    assert dates.parse_datetime("28 December", ref=ref).year == 2026
    assert dates.parse_datetime("15 June", ref=ref).year == 2027
    assert dates.parse_range("Oct 1 - Dec 30", ref=NOW) == (date(2026, 10, 1), date(2026, 12, 30))
    assert dates.parse_datetime("29 February", ref=datetime(2027, 12, 1, tzinfo=dates.IST)).date() == date(2028, 2, 29)


# --- B26 ------------------------------------------------------------------------------------------
async def test_mcp_tool_says_what_is_wrong(tmp_path, monkeypatch):
    pytest.importorskip("mcp")
    from sidedoor import mcp_server

    args = {"institution": "X College", "year_of_study": 2, "team_size": 2, "interests": ["AI"]}

    async def call(key: str, **extra) -> dict:
        monkeypatch.setattr(mcp_server, "get_settings", lambda: _settings(tmp_path, tinyfish_api_key=key))
        out = await mcp_server.build().call_tool("find_hackathons", args | extra)
        return out[1] if isinstance(out, tuple) else json.loads(out[0].text)

    assert "TINYFISH_API_KEY" in (await call(""))["error"]
    assert "limit" in (await call("test-key", limit=-1))["error"]


# --- B27 ------------------------------------------------------------------------------------------
async def test_open_browser_sessions_hold_their_budget(tmp_path):
    async def answer(request):
        await asyncio.sleep(0.01)
        return httpx.Response(200, json={"session_id": f"s{len(fake.calls)}", "cdp_url": "wss://x"})

    client, fake = _client(tmp_path, answer, daily_budget_usd=0.004)
    got = await asyncio.gather(*(client.browser_create() for _ in range(5)), return_exceptions=True)
    sessions = [g for g in got if isinstance(g, dict)]
    assert len(sessions) == 1
    await client.browser_close(sessions[0]["session_id"])
    assert client.guard.reserved_usd == 0


async def test_a_run_still_going_at_the_poll_limit_is_cancelled(tmp_path):
    async def answer(_request):
        return httpx.Response(200, json={"status": "RUNNING"})

    client, fake = _client(tmp_path, answer)
    from sidedoor.tinyfish.client import AgentOutcome
    out = AgentOutcome(run_id="r2", status="PENDING", result=None)
    await client._poll_run(out, every=0.01, limit_s=0.03)
    assert out.error == "TIMEOUT" and ("POST", "/v1/runs/r2/cancel") in fake.calls


def test_screenshot_receipts_are_off_unless_enabled(tmp_path):
    app, _ = _app(tmp_path)
    c = TestClient(app)
    assert c.get("/api/health").json()["receipts_available"] is False
    sid = next(m for m in _messages(c.post("/api/search", json=PROFILE).text) if m["type"] == "results")["search_id"]
    eid = app.state.orch.results.get(sid).events[0].id
    r = c.post(f"/api/receipts/{sid}/{eid}")
    assert r.status_code == 501 and "ENABLE_BROWSER_RECEIPTS" in r.text


# --- B28 ------------------------------------------------------------------------------------------
def test_two_cards_never_share_a_link_or_id():
    cards = ("## Web\nAcme\nPune\n₹ 5,000 /month\n3 Months\n\n## Data\nAcme\nPune\n₹ 6,000 /month\n3 Months\n\n"
             "## Banner\nbad\n")
    links = [f"https://internshala.com/internship/detail/{t}-internship-in-pune-at-acme{n}"
             for t, n in (("web", 1), ("data", 2))]
    got = opps.parse_internshala(cards, links, "https://internshala.com/internships/p/", NOW)
    assert [o.url for o in got] == links and len({o.id for o in got}) == 2
    vague = opps.parse_internshala(cards, ["https://internshala.com/internship/detail/x-at-acme1",
                                           "https://internshala.com/internship/detail/y-at-acme2"],
                                   "https://internshala.com/internships/p/", NOW)
    assert len({o.id for o in vague}) == 2 and all(o.url.endswith("/p/") for o in vague)


# --- B30, B31, B32, B33 ---------------------------------------------------------------------------
def test_ordinary_words_are_not_a_bot_check():
    for text in ("# Unblocked: Road-blocked founders hackathon. Register now",
                 "# Build a CAPTCHA alternative hackathon. Register now"):
        assert not looks_blocked(text), text
    for text in ("Please complete the captcha to continue.", "Sorry, you have been blocked", "Access denied",
                 "# Blocked", "403 Blocked", "Your request has been blocked.", "A CAPTCHA appeared",
                 '{"reason": "captcha required"}', "Attention Required! | Cloudflare"):
        assert looks_blocked(text), text


def test_only_an_unannounced_date_reads_as_postponed():
    def flags(text):
        e = _event()
        bait.apply([e], all_text={e.id: text})
        return e.bait_flags

    assert flags("Venue: TBA. Prize TBD. Join us!") == [] and flags("Date: 5 Jan, venue TBA") == []
    for text in ("Dates: TBA", "The event is postponed", "TBA date", "Dates to be announced"):
        assert flags(text), text


def test_url_filters_reject_only_what_they_mean_to():
    for url in ("https://luma.com/ai-hackathon", "https://luma.com/hack-night"):
        assert not luma._SKIP.search(url)
    assert luma._SKIP.search("https://luma.com/en-us")
    assert college.keep_url("https://phoenix.com/hack") and college.keep_url("https://hacksummit.me/x")
    assert not college.keep_url("https://x.com/a") and not college.keep_url("https://www.lu.ma/a")


def test_hardcode_scan_allows_the_platforms_sidedoor_reads():
    assert scan(["HackerEarth", "Major League Hacking", "hack2skill.com", "www.hackerearth.com",
                 "Google Summer of Code", "Company careers boards"]) == []


# --- B34 ------------------------------------------------------------------------------------------
def test_merged_listings_are_remembered_so_their_text_is_kept():
    a = _event("a", event_name="Orbit Hackathon", sources=["unstop"])
    b = _event("b", event_name="Orbit Hackathon", sources=["luma"])
    unique, _ = dedupe.dedupe([a, b])
    assert [unique[0].id, *unique[0].merged_ids] == ["a", "b"]


def test_a_non_string_city_does_not_reach_the_event():
    row = devfolio.parse_agent({"hackathons": [{"name": "x", "hackathon_url": "https://x.devfolio.co",
                                                "city": {"n": 1}, "dates_text": 5}]})[0]
    assert row["city"] is None and row["dates_text"] is None


def test_short_tags_and_remote_places_match_narrowly():
    assert opps.match_tags(["Go"], "Go-To-Market Intern") == [] and opps.match_tags(["C"], "C-Suite Intern") == []
    assert opps.match_tags(["R"], "R&D Intern") == []
    assert opps.match_tags(["Go"], "Go Developer Intern") == ["Go"]
    assert opps.match_tags(["C"], "Embedded C Intern") == ["C"] and opps.match_tags(["AI"], "AI-powered") == ["AI"]
    for loc in ("Remote - Germany", "Remote, Brazil", "Remote - US"):
        assert not opps._for_india(loc), loc
    for loc in ("Remote", "Remote - India", "Bengaluru", "Remote (Anywhere)"):
        assert opps._for_india(loc), loc


async def test_fetch_reads_every_url_and_sse_ignores_non_objects(tmp_path):
    async def echo(request):
        if request.url.path.endswith("run-sse"):
            return httpx.Response(200, headers={"content-type": "text/event-stream"}, content=b"data: 5\n\n")
        urls = json.loads(request.content)["urls"]
        return httpx.Response(200, json={"results": [{"url": u, "text": "x"} for u in urls], "errors": []})

    client, _ = _client(tmp_path, echo)
    data = await client.fetch([f"https://a.test/{i}" for i in range(23)])
    assert len(data["results"]) == 23
    out = await client.agent("https://x.test", "g")
    assert out.status == "FAILED" and client.guard.reserved_usd == 0
