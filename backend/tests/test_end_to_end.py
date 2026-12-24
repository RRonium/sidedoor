"""The whole pipeline and the HTTP API, end to end, on recorded live responses.

These are the bounty's acceptance criteria as tests."""

import json

import pytest
from fastapi.testclient import TestClient

from sidedoor.api.main import create_app
from sidedoor.config import Settings
from sidedoor.models import Profile, Status
from sidedoor.orchestrator import Orchestrator
from sidedoor.prove_it import run as prove_run
from sidedoor.store import Store
from sidedoor.tinyfish import TinyFishClient
from tests.conftest import ReplayTinyFish

PROFILE = Profile(institution="VIT Vellore", year_of_study=3, team_size=3,
                  interests=["AI and machine learning"], skills=["python", "react"])


async def collect(orch, profile=PROFILE):
    msgs = [m async for m in orch.run(profile)]
    return msgs, next(m for m in msgs if m["type"] == "results")


@pytest.fixture
def orch(settings, client):
    return Orchestrator(settings, client.store, client)


async def test_pipeline_meets_acceptance_criteria(orch, replay):
    msgs, res = await collect(orch)
    types = [m["type"] for m in msgs]
    assert types[0] == "search_started" and types[-1] == "done"
    assert types.count("source_started") == 9 and types.count("source_done") == 9

    events = res["events"]
    summary = res["summary"]
    # 1. 15+ distinct, de-duplicated events from 3+ sources.
    assert summary["events"] >= 15
    assert len(summary["sources_with_events"]) >= 3
    assert summary["merged_duplicates"] >= 1  # Techacks 5.0 is on both Devfolio and MLH
    techacks = [e for e in events if e["event_name"] == "Techacks 5.0"]
    assert len(techacks) == 1 and set(techacks[0]["sources"]) >= {"devfolio", "mlh"}
    # 4. Every event labelled with a reason; nothing closed shown.
    assert all(e["eligibility_label"] and e["eligibility_reason"] for e in events)
    assert all(e["status"] not in ("closed", "cancelled") for e in events)
    # The postponed Devfolio event is not shown as open.
    gdg = next(e for e in events if e["event_name"] == "HACK WITH GDG S4")
    assert gdg["status"] == "unverified" and any("postponed" in f for f in gdg["bait_flags"])
    # Every event has receipts and a retrieval time.
    assert all(e["receipts"] and e["retrieved_at"] for e in events)
    # Agent wall and ladder messages were streamed.
    assert "agent_streaming_url" in types and "agent_progress" in types and "ladder_step" in types
    # Hiring lane: Unstop's hiring-challenge feed produced door levels with quotes.
    doors = [e for e in events if e["door"]["level"] >= 4]
    assert doors and all(e["door"]["quote"] for e in doors)
    # Sponsor hiring check ran against careers boards.
    assert summary["sponsors_checked"] >= 1
    # Economy: exactly one Agent run (Devfolio listing); everything else free.
    assert replay.calls["agent"] == 1
    ledger = res["ledger"]
    assert ledger["products"]["agent"]["calls"] == 1 and ledger["free_share"] > 0.8
    # Reports for every source, including the college sites found by search.
    by_src = {r["source"]: r for r in res["sources"]}
    assert by_src["college"]["events"] >= 1 and "techfest.example.edu" in by_src["college"]["reason"]
    assert by_src["devfolio"]["method"].startswith("agent_lite")


async def test_failed_source_never_stops_the_search(settings):
    class Broken(ReplayTinyFish):
        async def handle_async_request(self, request):
            if b"mlh.io" in request.content:
                raise RuntimeError("boom")
            return await super().handle_async_request(request)

    c = TinyFishClient(settings, Store(":memory:"), transport=Broken())
    _, res = await collect(Orchestrator(settings, c.store, c))
    mlh = next(r for r in res["sources"] if r["source"] == "mlh")
    assert mlh["state"] == "failed"
    assert res["summary"]["events"] >= 15


async def test_second_run_uses_playbook(orch, replay):
    await collect(orch)
    msgs, _ = await collect(orch)
    steps = [m for m in msgs if m["type"] == "ladder_step" and m["source"] == "devfolio"]
    assert steps[0]["tier"] == "agent_lite" and steps[0]["from_playbook"]


async def test_prove_it_passes(orch, client):
    _, res = await collect(orch)
    result = orch.results.get(res["search_id"])
    checks = [m async for m in prove_run(result, client)]
    by_key = {c["key"]: c for c in checks if c["type"] == "check"}
    assert set(by_key) == {"count", "links", "profiles", "eligibility", "expired", "hardcode", "exports"}
    failing = {k: v["detail"] for k, v in by_key.items() if not v["ok"]}
    assert not failing, failing


async def test_sources_can_be_chosen(orch):
    msgs, _ = await collect(orch, PROFILE.model_copy(update={"sources": ["unstop", "devpost", "mlh"]}))
    assert [m["source"] for m in msgs if m["type"] == "source_started"] == ["unstop", "devpost", "mlh"]


# ---- HTTP API -----------------------------------------------------------------------------
def _sse(text: str) -> list[dict]:
    return [json.loads(line[6:]) for line in text.splitlines() if line.startswith("data: ")]


def test_api_end_to_end(settings, client):
    app = create_app(settings, client=client)
    with TestClient(app) as http:
        health = http.get("/api/health").json()
        assert health["tinyfish_configured"] and len(health["sources"]) == 9

        bad = http.post("/api/search", json={"interests": []})
        assert bad.status_code == 422  # interests are required by the bounty

        r = http.post("/api/search", json=PROFILE.model_dump())
        assert r.status_code == 200 and r.headers["content-type"].startswith("text/event-stream")
        msgs = _sse(r.text)
        results = next(m for m in msgs if m["type"] == "results")
        sid = results["search_id"]

        hired = http.post(f"/api/rerank/{sid}", json={**PROFILE.model_dump(), "lane": "hired", "hiring_weight": 1}).json()
        assert hired["events"] and all(e["door"]["level"] >= 1 for e in hired["events"])
        other = http.post(f"/api/rerank/{sid}", json={**PROFILE.model_dump(), "interests": ["hardware"],
                                                     "hiring_weight": 0}).json()
        assert [e["id"] for e in other["events"][:10]] != [e["id"] for e in results["events"][:10]]

        csv = http.get(f"/api/export/{sid}.csv")
        assert csv.status_code == 200 and csv.text.startswith("event_name,")
        ics = http.get(f"/api/export/{sid}.ics")
        assert "BEGIN:VCALENDAR" in ics.text and ics.headers["content-type"].startswith("text/calendar")
        js = http.get(f"/api/export/{sid}.json").json()
        assert js["events"] and js["meta"]["search_id"] == sid
        assert "Confirm on the official page" in http.get(f"/api/export/{sid}.txt").text
        assert http.get(f"/api/export/{sid}.pdf").status_code == 400

        checks = _sse(http.post(f"/api/prove-it/{sid}").text)
        assert all(c["ok"] for c in checks if c["type"] == "check")

        ledger = http.get(f"/api/ledger?search_id={sid}").json()
        assert ledger["search"]["calls"] > 0 and ledger["rates"]["agent_step"] == 0.016
        assert http.get("/api/playbooks").json()["playbooks"][0]["domain"] == "devfolio.co"
        assert http.post("/api/watch", json={}).status_code == 200
        assert http.get("/api/searches/nope").status_code == 404


def test_api_refuses_to_search_without_a_key(tmp_path):
    app = create_app(Settings(tinyfish_api_key="", data_dir=tmp_path))
    with TestClient(app) as http:
        r = http.post("/api/search", json=PROFILE.model_dump())
        assert r.status_code == 503 and "live data" in r.json()["detail"]


def test_no_event_data_hardcoded_in_code():
    from sidedoor.hardcode_scan import scan
    from tests.conftest import load
    names = [o["title"].strip() for o in load("unstop_hackathons.json")["data"]["data"]]
    names += [h["name"] for h in load("devfolio_agent_run.json")["result"]["hackathons"]]
    assert scan(names) == []


def test_status_enum_values_match_bounty_schema():
    assert {s.value for s in Status} == {"open", "closed", "cancelled", "unverified"}


def test_every_web_read_goes_through_the_tinyfish_client():
    """The hackathon's rule, enforced: no module but the TinyFish client may open a connection.
    (Screenshot receipts drive TinyBrowser over CDP, which is TinyFish too.) The one named exception
    writes to the student's own Google Calendar, may talk to Google only, and reads no listings."""
    import re
    from pathlib import Path

    root = Path(__file__).resolve().parents[1] / "sidedoor"
    banned = re.compile(r"^\s*(?:import|from)\s+(httpx|requests|aiohttp|urllib3|urllib\.request|socket|websockets|"
                        r"http\.client|selenium|bs4|scrapy|mechanize|pycurl)\b", re.M)
    allowed = {"tinyfish/client.py", "google_calendar.py"}
    offenders = {str(p.relative_to(root)): banned.findall(p.read_text())
                 for p in root.rglob("*.py") if str(p.relative_to(root)) not in allowed and banned.search(p.read_text())}
    assert not offenders, offenders
    client_src = (root / "tinyfish" / "client.py").read_text()
    hosts = set(re.findall(r"https://([a-z0-9.-]+)", (root / "config.py").read_text()))
    assert hosts and all(h.endswith("tinyfish.ai") for h in hosts), hosts  # every endpoint is TinyFish's
    assert "self.s.tinyfish_" in client_src
    google_hosts = set(re.findall(r"https?://([a-z0-9.-]+)", (root / "google_calendar.py").read_text()))
    assert google_hosts == {"accounts.google.com", "oauth2.googleapis.com", "www.googleapis.com",  # called
                            "www.google.com", "calendar.google.com"}, google_hosts  # links to the event


async def test_feed_listed_events_need_no_page_fetch_and_previews_are_truthful(orch, replay):
    msgs, res = await collect(orch)
    verify_fetched = [u for u in replay.fetched if u.startswith("https://unstop.com/") and "/api/" not in u]
    unstop_events = sum("unstop" in e["sources"] for e in res["events"])
    # Unstop's live feed already states registration status; only a listing it does not mark as
    # open has its page re-opened.
    assert len(verify_fetched) <= 1 < unstop_events
    partial = [m for m in msgs if m["type"] == "partial_results"]
    assert partial and all(p["total"] == len(p["events"]) for p in partial)
    assert partial[-1]["verified_open"] > 0 and partial[-1]["hired_total"] < partial[-1]["total"]
    assert res["summary"]["open_by_feed"] > 0 and res["summary"]["open_by_page"] > 0
    assert res["summary"]["open_by_feed"] + res["summary"]["open_by_page"] == res["summary"]["open"]


async def test_second_search_reuses_the_agent_listing_and_says_so(orch, replay):
    await collect(orch)
    _, res = await collect(orch)
    assert replay.calls["agent"] == 1
    dev = next(r for r in res["sources"] if r["source"] == "devfolio")
    assert dev["method"].startswith("reused listing") and "re-read live" in dev["reason"]
    assert res["ledger"]["total_cost_usd"] == 0  # nothing paid on the second run
