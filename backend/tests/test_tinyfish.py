"""TinyFish client and escalation ladder, against the replay transport."""

import json

import httpx
import pytest

from sidedoor.config import Settings
from sidedoor.pipeline import sponsors
from sidedoor.store import Store
from sidedoor.tinyfish import Ladder, NotConfigured, TinyFishClient, TinyFishError, looks_blocked
from sidedoor.tinyfish.client import _iter_sse
from tests.conftest import ReplayTinyFish, load


async def _lines(chunks):
    for c in chunks:
        yield c


async def test_sse_parser_skips_heartbeats_and_bad_json():
    raw = ['data: {"type":"STARTED","run_id":"r"}', "", "data: {not json}", "",
           'data: {"type":"HEARTBEAT"}', "", 'data: {"type":"COMPLETE","status":"COMPLETED","result":{"a":1}}', ""]
    events = [e async for e in _iter_sse(_lines(raw))]
    assert [e["type"] for e in events] == ["STARTED", "COMPLETE"]


async def test_agent_stream_forwards_live_view_and_progress(client, replay):
    seen = []

    async def emit(kind, payload):
        seen.append((kind, payload))

    out = await client.agent("https://devfolio.co/hackathons/open", "goal", search_id="s1", source="devfolio", emit=emit)
    kinds = [k for k, _ in seen]
    assert kinds[0] == "agent_started" and "agent_streaming_url" in kinds and kinds[-1] == "agent_done"
    assert any(p.get("purpose", "").startswith("Scrolling") for k, p in seen if k == "agent_progress")
    assert out.ok and out.status == "COMPLETED" and len(out.result["hackathons"]) == 5
    assert out.streaming_url.startswith("https://stream.")
    assert out.steps == 2  # one per PROGRESS event
    summary = client.store.ledger_summary("s1")
    assert summary["products"]["agent"]["calls"] == 1
    assert summary["products"]["agent"]["cost_usd"] == pytest.approx(0.032)


async def test_fetch_retries_once_on_503_and_caches(settings):
    replay = ReplayTinyFish(fail_fetch_once=True)
    c = TinyFishClient(settings, Store(":memory:"), transport=replay)
    url = "https://mlh.io/seasons/2027/events"
    first = await c.fetch([url], search_id="s", source="mlh")
    assert first["results"][0]["text"] and replay.calls["fetch"] == 2  # 503, then success
    await c.fetch([url], search_id="s", source="mlh")
    assert replay.calls["fetch"] == 2  # served from the session cache
    assert c.store.ledger_summary("s")["cache_hits"] == 1
    await c.fetch([url], search_id="s", source="mlh", ttl=0)
    assert replay.calls["fetch"] == 3  # ttl=0 always goes live


async def test_client_error_is_not_retried(settings):
    calls = {"n": 0}

    def handler(request):
        calls["n"] += 1
        return httpx.Response(403, json={"error": {"code": "FORBIDDEN", "message": "no"}})

    c = TinyFishClient(settings, Store(":memory:"), transport=httpx.MockTransport(handler))
    with pytest.raises(TinyFishError) as err:
        await c.search("x")
    assert err.value.code == "FORBIDDEN" and calls["n"] == 1


async def test_missing_key_refuses_to_run(tmp_path):
    c = TinyFishClient(Settings(tinyfish_api_key="", data_dir=tmp_path), Store(":memory:"), transport=ReplayTinyFish())
    with pytest.raises(NotConfigured):
        await c.fetch(["https://example.com"])


def test_looks_blocked():
    assert looks_blocked("Please verify you are human. Are you a robot?")
    assert not looks_blocked("# Innerve 11.0\nRuns from Jan 29 - 30, 2027 " + "x" * 4000)


async def test_ladder_escalates_then_remembers(client):
    ladder = Ladder(client)
    parse_text = lambda text, r: []  # noqa: E731 - fetch finds nothing on Devfolio's JS shell
    parse_agent = lambda res: res.get("hackathons") or []  # noqa: E731
    first = await ladder.read("https://devfolio.co/hackathons/open", source="devfolio", search_id="a",
                              parse_text=parse_text, goal="g", parse_agent=parse_agent)
    assert first.ok and first.tier == "agent_lite" and first.tried == ["fetch", "agent_lite"]
    assert client.store.get_playbook("devfolio.co")["tier"] == "agent_lite"
    second = await ladder.read("https://devfolio.co/hackathons/open", source="devfolio", search_id="b",
                               parse_text=parse_text, goal="g", parse_agent=parse_agent)
    assert second.from_playbook and second.tried == ["agent_lite"]  # skips the wasted Fetch


async def test_ladder_stops_at_a_captcha_and_reports_blocked(settings):
    c = TinyFishClient(settings, Store(":memory:"), transport=ReplayTinyFish(agent_blocked=True))
    res = await Ladder(c).read("https://devfolio.co/hackathons/open", source="devfolio", search_id="x",
                               parse_text=lambda t, r: [], goal="g", parse_agent=lambda r: r.get("hackathons") or [])
    assert not res.ok and res.blocked
    assert res.tried == ["fetch", "agent_lite"]  # never a stealth browser or a proxy after a CAPTCHA
    assert res.error == "captcha"  # the run's own reason


async def test_ladder_respects_agent_budget(client):
    res = await Ladder(client, budget=lambda: False).read(
        "https://devfolio.co/hackathons/open", source="devfolio", search_id="x",
        parse_text=lambda t, r: [], goal="g", parse_agent=lambda r: [r])
    assert not res.ok and res.tried == ["fetch"] and res.error == "no_items_found"


def test_sponsor_board_detection_and_parsing():
    ats, token, _ = sponsors.detect_board(["https://www.acme.com/about", "https://boards.greenhouse.io/airbnb"])
    assert (ats, token) == ("greenhouse", "airbnb")
    assert sponsors.detect_board(["https://jobs.lever.co/palantir/123"])[:2] == ("lever", "palantir")
    assert sponsors.detect_board(["https://acme.com/careers"])[0] is None
    gh = sponsors.parse_roles("greenhouse", json.dumps(load("greenhouse_jobs.json")))
    assert len(gh) == 6 and gh[0]["url"].startswith("https://careers.airbnb.com/")
    lv = sponsors.parse_roles("lever", json.dumps(load("lever_postings.json")))
    assert len(lv) == 3 and lv[0]["url"].startswith("https://jobs.lever.co/palantir/")
    assert sponsors.is_company("Atlassian") and not sponsors.is_company("IIT Bombay")
    assert sponsors.skills_in("Machine Learning Intern, Python") == ["python", "machine learning"]


async def test_agent_result_is_reused_within_the_session(client, replay):
    from sidedoor.adapters import devfolio

    kw = dict(source="devfolio", search_id="s", parse_text=devfolio.parse_listing_text, goal=devfolio.GOAL,
              output_schema=devfolio.SCHEMA, parse_agent=devfolio.parse_agent)
    first = await Ladder(client).read(devfolio.LISTING, **kw)
    second = await Ladder(client).read(devfolio.LISTING, **kw)
    assert first.ok and second.ok and first.reused_age_s is None and second.reused_age_s is not None
    assert replay.calls["agent"] == 1 and len(second.items) == len(first.items)  # one paid run, not two
    client.cache.clear()  # a fresh search forgets it
    await Ladder(client).read(devfolio.LISTING, **kw)
    assert replay.calls["agent"] == 2
