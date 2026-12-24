"""Regression tests for the critical and high bugs found in the 24 December backend review."""

import asyncio
import json
import sqlite3
import time
import tomllib
from datetime import date, datetime
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from sidedoor.adapters import devfolio, devpost, hackerearth, luma
from sidedoor.adapters.base import SearchContext
from sidedoor.adapters.common import make_event
from sidedoor.adapters.devpost import DevpostAdapter
from sidedoor.adapters.luma import LumaAdapter
from sidedoor.adapters.reskilll import ReskilllAdapter
from sidedoor.api.main import create_app
from sidedoor.models import EligibilityLabel, Event, Profile, Status
from sidedoor.pipeline import dates, dedupe, eligibility, export, rank, verify
from sidedoor.pipeline.text import parse_money, parse_prize
from sidedoor.store import Store
from sidedoor.tinyfish import Ladder, TinyFishClient
from tests.conftest import FROZEN, ReplayTinyFish, load

PROFILE = Profile(institution="VIT Vellore", year_of_study=2, team_size=3, interests=["Qxzsecretinterest"])


def ev(name="Some Hack", source="unstop", **kw) -> Event:
    return Event(**({"id": f"{source}-{name}", "event_name": name, "event_url": f"https://{source}.example/{name}",
                     "sources": [source], "retrieved_at": FROZEN} | kw))


def ctx(settings, client) -> SearchContext:
    async def emit(*_a):
        return None

    return SearchContext(search_id="s", profile=PROFILE, settings=settings, client=client, emit=emit,
                         started_at=FROZEN, deadline=time.monotonic() + 60)


def client_for(settings, transport) -> TinyFishClient:
    return TinyFishClient(settings, Store(":memory:"), transport=transport)


def messages(text: str) -> list[dict]:
    return [json.loads(line[6:]) for line in text.splitlines() if line.startswith("data: ")]


# --- B01: Luma ------------------------------------------------------------------------------------
def test_luma_dates_are_read_from_the_live_layout_without_guessing_a_later_year():
    past = luma.parse_page(load("luma_event_past.md"), None, FROZEN)
    assert (past["start"], past["end"]) == (date(2026, 2, 7), date(2026, 2, 8))  # not February 2027
    ahead = luma.parse_page(load("luma_event_upcoming.md"), None, FROZEN)
    assert (ahead["start"], ahead["end"]) == (date(2027, 1, 15), date(2027, 1, 15))


@pytest.mark.parametrize("text,status", [
    (load("luma_event_past.md"), Status.closed),
    ("# Hack\n\nRegistration\n\nRegistration Closed\n\nThis event is not currently taking registrations.", Status.closed),
    ("# Hack\n\nRegistration\n\nWelcome! To join the event, please register below.", Status.unverified),  # undated
])
def test_a_past_or_undated_luma_event_is_never_open(text, status):
    e = ev(source="luma", registration_url="https://luma.com/abcd")
    assert verify.classify(e, text, None)[0] is status


# --- B02: dedupe ----------------------------------------------------------------------------------
@pytest.mark.parametrize("a,b,kw_a,kw_b", [
    ("Craft Fest (Andhra Pradesh)", "Craft Fest (Madhya Pradesh)", {}, {}),
    ("Campus Challenge Season 4 | B-Track", "Campus Challenge Season 4 | D-Track", {}, {}),
    ("Zeta Hack 2026", "Zeta Hack 2027", {}, {}),
    ("AI Hackathon", "Gen AI Hackathon", {}, {}),
    ("Zeta Sprint", "Zeta Sprint for Women", {}, {}),
    ("Zeta Test - Set A", "Zeta Test - Set B", {}, {}),
    ("Zeta Hack", "Zeta Hack", {"organiser": "Alpha College"}, {"organiser": "Omega University"}),
    ("Zeta Hack", "Zeta Hack", {"venue": "Pune, India"}, {"venue": "Chennai, India"}),
    ("AI Hackathon", "AI Hackathon", {}, {}),  # a name anybody could use, and nothing else to go on
])
def test_different_events_are_not_merged(a, b, kw_a, kw_b):
    assert not dedupe.same_event(ev(a, **kw_a), ev(b, "devpost", **kw_b))


def test_the_same_event_still_merges_and_keeps_its_deadline_and_day_count():
    a = ev("Zeta Hack 11.0", "devfolio", venue="Bangalore")
    b = make_event(source="unstop", name="ZETA Hackathon 11", url="https://u.example/z", now=FROZEN, source_url="https://u.example",
                   method="fetch", deadline=datetime(2026, 12, 20, 18, tzinfo=dates.IST), venue="Bengaluru, Karnataka")
    out, merged = dedupe.dedupe([a, b])
    assert merged == 1 and out[0].registration_deadline and out[0].days_left == 6


# --- B03, B15: eligibility ------------------------------------------------------------------------
YES, NO, MAYBE = EligibilityLabel.eligible, EligibilityLabel.not_eligible, EligibilityLabel.unclear


@pytest.mark.parametrize("text,year,label", [
    ("Open to 1st, 2nd and 3rd year students", 1, YES),
    ("Open to 1st, 2nd and 3rd year students", 4, NO),
    ("Open to 2nd and 3rd year students", 2, YES),
    ("2nd to 4th year students", 3, YES),
    ("Open to pre-final year students", 3, YES),
    ("Open to pre-final year students", 1, NO),
    ("Open to pre-final year students", 4, MAYBE),  # year 4 of a five-year degree
    ("Open to all years except first year students", 2, YES),
    ("Open to all years except first year students", 1, NO),
    ("Open to all students. First year students are welcome too", 3, YES),
    ("Each team must have at least one first year student", 3, MAYBE),
    ("First year students are not eligible", 1, NO),
    ("II and III year students", 2, MAYBE),
    ("Batch of 2028 only", 2, MAYBE),
])
def test_year_rules(text, year, label):
    got, reason = eligibility.assess(ev(eligibility_text=text), PROFILE.model_copy(update={"year_of_study": year}))
    assert got is label, reason


@pytest.mark.parametrize("mine,text,label", [
    ("Vellore Institute of Technology", "Only students of VIT Bhopal", MAYBE),
    ("Vellore Institute of Technology", "Students of VIT Chennai only", MAYBE),
    ("VIT Vellore", "Only for students of VIT Bhopal", NO),
    ("VIT Vellore", "Only for students of VIT Vellore. Teams of 4", YES),
    ("Delhi Technological University", "Only for students of University of Delhi", MAYBE),
    ("IIT Delhi", "Only for students of University of Delhi", MAYBE),
    ("Any College", "Only for students of any recognised university", YES),
    ("Any College", "Open to students of any college in Kerala", MAYBE),
    ("Any College", "Only for 2nd year students of IIT Bombay", NO),
    ("VIT Vellore", "Only for first year students of VIT Vellore", NO),
])
def test_institution_rules(mine, text, label):
    got, reason = eligibility.assess(ev(eligibility_text=text), PROFILE.model_copy(update={"institution": mine}))
    assert got is label, reason


# --- B04 and the names of deadlines ---------------------------------------------------------------
def test_a_start_date_is_never_reported_as_registration_closing():
    e = make_event(source="mlh", name="X Hack", url="https://x.example", now=FROZEN, source_url="https://x.example",
                   method="fetch", start=date(2026, 12, 20))
    rank.describe(e, PROFILE)
    assert e.days_left is None and "No registration deadline is stated." in e.fit.reasons


def test_every_output_names_a_deadline_as_its_source_does():
    row = load("devpost_api.json")["hackathons"][0]
    dp = devpost.to_event(row, api_url="u", now=FROZEN, usd_inr=85)
    he = next(e for r in load("hackerearth_events.json")["response"] if (e := hackerearth.to_event(r, now=FROZEN)[0]))
    df = make_event(source="devfolio", name="Countdown Hack", url="https://d.example", now=FROZEN, source_url="https://d.example",
                    method="fetch", deadline=dates.parse_countdown("16d:11h:35m"))
    df.add_receipt("registration_deadline", "https://d.example", "fetch", "Applications close in 16d:11h:35m", FROZEN,
                   deadline_is="Applications close", approximate=True)
    assert (dp.deadline_label, dp.deadline_day_only) == ("Submissions close", True)
    assert he.deadline_label == "Challenge ends"
    ics = export.to_ics([dp, he, df]).replace("\r\n ", "")
    assert "Registration closes" not in ics and "registration closes" not in ics
    assert "SUMMARY:Submissions close: " in ics and "SUMMARY:Challenge ends: " in ics
    assert "about 23:35 IST (worked out from the page's countdown)" in ics
    dumped = df.model_dump(mode="json")
    assert dumped["deadline_label"] == "Applications close" and dumped["deadline_approximate"] is True
    rank.describe(dp, PROFILE)
    assert any(r.startswith("Submissions close in ") for r in dp.fit.reasons)
    assert "submissions close in" in export.to_digest([dp])


# --- B05: nothing the student typed reaches the disk -------------------------------------------------
def test_interests_and_tags_are_never_written_to_disk(settings, replay):
    store = Store(settings.db_path)
    with TestClient(create_app(settings, client=TinyFishClient(settings, store, transport=replay))) as http:
        http.post("/api/search", json=PROFILE.model_dump())
        http.post("/api/opportunities", json={"tags": ["Zzsecretskill"]})
        assert store.ledger_summary()["calls"] > 5
        on_disk = b"".join(p.read_bytes() for p in settings.data_dir.rglob("*") if p.is_file()).lower()
    assert b"qxzsecret" not in on_disk and b"zzsecret" not in on_disk


def test_notes_already_in_the_ledger_are_cleared_once(tmp_path):
    path = tmp_path / "old.sqlite3"
    old = Store(path)
    old.log(search_id="a", product="search", source="luma", units=1, cost_usd=0, ok=True, note="Qxzsecretinterest hackathon")
    old.log(search_id="a", product="agent", source="devfolio", units=1, cost_usd=0.2, ok=True, note="COMPLETED")
    old._db.execute("PRAGMA user_version = 0")
    old._db.commit()
    old._db.close()
    again = Store(path)
    assert again.ledger_summary()["calls"] == 2 and again.spend_since(0) == 0.2
    assert [r[0] for r in again._db.execute("SELECT note FROM ledger ORDER BY id")] == [None, "COMPLETED"]
    again._db.close()
    assert not any(b"Qxzsecret" in p.read_bytes() for p in tmp_path.iterdir())
    assert sqlite3.connect(path).execute("PRAGMA user_version").fetchone()[0] == 1


# --- B06: an export belongs to its search ---------------------------------------------------------
def test_an_opportunity_export_needs_the_id_of_its_own_search(settings, client):
    with TestClient(create_app(settings, client=client)) as http:
        ids = []
        for tag in ("Python", "React"):
            msgs = messages(http.post("/api/opportunities", json={"tags": [tag]}).text)
            ids.append(next(m for m in msgs if m["type"] == "opp_results")["summary"]["search_id"])
        assert all(len(i) >= 32 for i in ids)
        assert http.get("/api/opportunities/export.csv").status_code == 404
        assert http.get("/api/opportunities/export.csv?search_id=opp-1").status_code == 404
        first = http.get("/api/opportunities/export.csv", params={"search_id": ids[0]})
        assert first.status_code == 200 and "Python" in first.text  # not replaced by the later search


# --- B07: one monitor for the whole server ----------------------------------------------------------
async def test_simultaneous_clicks_and_restarts_create_one_monitor(settings):
    class Slow(ReplayTinyFish):
        async def handle_async_request(self, request):
            await asyncio.sleep(0.02)
            return await super().handle_async_request(request)

    replay = Slow()
    for _restart in range(2):  # each on an empty database, as on a host whose disk is temporary
        app = create_app(settings, client=TinyFishClient(settings, Store(":memory:"), transport=replay))
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as http:
            answers = await asyncio.gather(*(http.post("/api/watch", json={}) for _ in range(5)))
        assert all(a.json()["monitor"] == {"id": "mon_test"} for a in answers)
    assert replay.calls["monitor"] == 1


def test_a_monitor_that_keeps_failing_is_rate_limited(settings):
    class Down(ReplayTinyFish):
        async def handle_async_request(self, request):
            if request.url.path == "/v1/monitors" and request.method == "POST":
                self.calls["monitor"] += 1
                return httpx.Response(500, json={"error": {"code": "down", "message": "no"}})
            return await super().handle_async_request(request)

    down = Down()
    with TestClient(create_app(settings, client=client_for(settings, down)), raise_server_exceptions=False) as http:
        codes = [http.post("/api/watch", json={}).status_code for _ in range(6)]
    assert down.calls["monitor"] == 3 and codes[3:] == [429, 429, 429]


# --- B08: closed and cancelled wording ----------------------------------------------------------------
@pytest.mark.parametrize("text,status", [
    ("Registrations are now closed.", Status.closed),
    ("Applications have closed.", Status.closed),
    ("Registration for this hackathon has closed.", Status.closed),
    ("Sorry, you can no longer register.", Status.closed),
    ("We are not accepting any new applications.", Status.closed),
    ("This hackathon has been called off.", Status.cancelled),
    ("The hackathon has been canceled.", Status.cancelled),
    ("This event is now cancelled.", Status.cancelled),
    ("This hackathon will not take place.", Status.cancelled),
    ("Early bird registration is closed. Regular registration open now.", Status.open),
    ("Register now. FAQ: What happens after submissions closed? Judging.", Status.open),
    ("If the event is cancelled, fees are refunded.", Status.open),
    ("The event may be cancelled in bad weather.", Status.open),
    ("Workshop registrations are closed. Register for the hackathon.", Status.open),
    ("Registration closes on 5 January.", Status.open),
    ("The hackathon is over 36 hours long.", Status.open),
])
def test_closing_words_are_read_as_a_sentence(text, status):
    assert verify.classify(ev(registration_url="https://x.example/r"), "# A Hack\n" + text, None)[0] is status


# --- B09: prizes ------------------------------------------------------------------------------------
@pytest.mark.parametrize("text,amount", [
    ("$100 merchandise", 8500), ("₹500 laptop bags", 500), ("$50 kit", 4250), ("₹5L in prizes", 500_000),
    ("₹1.5 crore", 15_000_000), ("$2k", 170_000),
])
def test_a_unit_is_a_whole_word(text, amount):
    assert parse_money(text, 85.0)[0] == amount


@pytest.mark.parametrize("text,amount", [
    ("Hosted by a startup that raised $5M.", None),
    ("$100 merchandise for winners", None),
    ("Registration fee: ₹500", None),
    ("Rent ₹90,000\nPrize pool ₹50,000\nPartner rewards up to ₹1,00,000", 50_000),
    ("## Prizes\n* 1st: ₹20,000\n* 2nd: ₹10,000\n## Venue\nRent ₹90,000", 20_000),
])
def test_only_prize_lines_state_a_prize(text, amount):
    assert parse_prize(text, 85.0) == amount


# --- B10: dates ---------------------------------------------------------------------------------------
@pytest.mark.parametrize("text,start,end", [
    ("15-17 January 2027", date(2027, 1, 15), date(2027, 1, 17)),
    ("15th to 17th Jan 2027", date(2027, 1, 15), date(2027, 1, 17)),
    ("15 January - 17 January 2027", date(2027, 1, 15), date(2027, 1, 17)),
    ("28 Dec - 3 Jan 2027", date(2026, 12, 28), date(2027, 1, 3)),
    ("Jan 15 to 17, 2027", date(2027, 1, 15), date(2027, 1, 17)),
    ("2027-01-15 to 2027-01-17", date(2027, 1, 15), date(2027, 1, 17)),
])
def test_day_first_ranges(text, start, end):
    assert dates.parse_range(text) == (start, end)


@pytest.mark.parametrize("text", ["2 days left", "Round 2 submission", "extended! 500 seats", "You may bring 2 friends", "2027"])
def test_a_number_without_a_month_is_not_a_date(text):
    assert dates.parse_datetime(text) is None and dates.parse_deadline(text) is None


# --- B11: a source that was not read says so -------------------------------------------------------------
class Refused(ReplayTinyFish):
    """Every page whose address contains `match` answers with `code`."""

    def __init__(self, match: str = "", code: str = "bot_blocked"):
        super().__init__()
        self.match, self.code = match, code

    async def handle_async_request(self, request):
        if request.url.host == "api.fetch.tinyfish.ai":
            urls = json.loads(request.content)["urls"]
            bad = [u for u in urls if self.match in u]
            good = [r for u in urls if u not in bad and (r := self._fetch_one(u))]
            return httpx.Response(200, json={"results": good, "errors": [{"url": u, "error": self.code} for u in bad]})
        return await super().handle_async_request(request)


async def test_every_source_reports_a_block_as_blocked(settings):
    with TestClient(create_app(settings, client=client_for(settings, Refused()))) as http:
        res = next(m for m in messages(http.post("/api/search", json=PROFILE.model_dump()).text) if m["type"] == "results")
        states = {s["source"]: (s["state"], s["reason"]) for s in res["sources"]}
        opps = next(m for m in messages(http.post("/api/opportunities", json={"tags": ["Python"]}).text)
                    if m["type"] == "opp_results")
    assert len(states) == 9 and {s for s, _ in states.values()} == {"blocked"}
    assert all(reason for _, reason in states.values())
    assert {s["state"] for s in opps["sources"]} == {"blocked"}


async def test_a_partly_read_feed_is_partial(settings):
    report = (await DevpostAdapter().collect(ctx(settings, client_for(settings, Refused("page=2", "timeout"))))).report
    assert report.state.value == "partial" and "1 of 4 pages not read (timeout)" in report.reason


async def test_a_failed_search_and_a_maintenance_page_are_failures(settings):
    class Broken(ReplayTinyFish):
        async def handle_async_request(self, request):
            if request.url.host == "api.search.tinyfish.ai":
                return httpx.Response(401, json={"error": {"code": "invalid_api_key", "message": "no"}})
            return await super().handle_async_request(request)

        def _fetch_one(self, url):
            return {"url": url, "text": "Down for maintenance", "links": []}

    c = ctx(settings, client_for(settings, Broken()))
    found = (await LumaAdapter().collect(c)).report
    assert found.state.value == "failed" and "invalid_api_key" in found.reason
    down = (await ReskilllAdapter().collect(c)).report
    assert down.state.value == "failed" and down.reason


# --- B12: a refusal ends the climb ----------------------------------------------------------------------
@pytest.mark.parametrize("transport,tried", [
    (Refused("devfolio.co/hackathons/open"), ["fetch"]),
    (ReplayTinyFish(agent_blocked=True), ["fetch", "agent_lite"]),
])
async def test_nothing_climbs_past_a_bot_check(settings, transport, tried):
    c = client_for(settings, transport)
    c.store.save_playbook("devfolio.co", "agent_stealth")  # learned before this rule: must not be a way round it
    res = await Ladder(c).read(devfolio.LISTING, source="devfolio", search_id="x", parse_text=devfolio.parse_listing_text,
                               goal="g", parse_agent=devfolio.parse_agent)
    assert res.blocked and not res.ok and res.tried == tried


# --- B13 ---------------------------------------------------------------------------------------------------
def test_the_mcp_extra_stays_on_the_version_the_server_is_written_for():
    project = tomllib.loads((Path(__file__).parents[1] / "pyproject.toml").read_text())["project"]
    assert project["optional-dependencies"]["mcp"] == ["mcp>=1.2,<2"]


# --- B14: interests are whole words ------------------------------------------------------------------------
@pytest.mark.parametrize("interest,name,topic", [
    ("Blockchain", "Deep Learning and UX sprint", "off"),
    ("HTML", "Machine Learning quiz", "off"),
    ("Email marketing", "Applied AI quiz", "off"),
    ("Linux", "UI UX quiz", "off"),
    ("Open source", "Open Innovation quiz", "open"),
    ("AI", "AI Agents quiz", "match"),
    ("Blockchain", "Web3 quiz", "match"),
    ("Cyber security", "Cybersecurity quiz", "match"),
])
def test_interests_match_whole_words(interest, name, topic):
    terms = rank._interest_terms([interest])
    assert rank.interest_match(ev(name, type="competition"), terms)[1] == topic
