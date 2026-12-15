"""Adapters parsing real responses recorded from the live web on 14 Dec 2026."""

import json

from sidedoor.adapters import devfolio, devpost, mlh, reskilll, unstop
from sidedoor.models import Mode
from sidedoor.pipeline import dates
from tests.conftest import load

NOW = dates.now_ist


def test_unstop_hackathon_fields():
    data = load("unstop_hackathons.json")
    o = data["data"]["data"][0]
    ev, details = unstop.to_event(o, kind="hackathons", api_url="https://unstop.com/api", now=NOW(), usd_inr=85)
    assert ev.event_name == "Hacktron 2026"
    assert ev.event_url.startswith("https://unstop.com/hackathons/hacktron-2026")
    assert ev.registration_deadline == "2026-12-20T23:53+05:30"
    assert ev.days_left == 6
    assert ev.mode is Mode.online
    assert ev.team_size == "1-4"
    assert ev.prize_pool == "₹1,75,000"  # sum of the three cash prizes
    assert ev.prize_lines[0].startswith("1st Prize: ₹1,00,000")
    assert ev.eligibility_text == "All"
    assert any(r.field == "registration_deadline" for r in ev.receipts)
    assert "HACKTRON 2026" in details


def test_unstop_hiring_challenge_flags_pre_placement():
    rows = load("unstop_hiring_challenges.json")["data"]["data"]
    events = [unstop.to_event(o, kind="hiring-challenges", api_url="u", now=NOW(), usd_inr=85)[0] for o in rows]
    events = [e for e in events if e]
    assert all(e.is_hiring_challenge for e in events)
    flagged = [line for e in events for line in e.prize_lines if "flagged by Unstop" in line]
    assert flagged, "the recorded feed contains prizes with pre-placement flags"
    assert any("Paid Internship opportunities" in line for e in events for line in e.prize_lines)


def test_unstop_feed_urls_cover_both_feeds():
    kinds = [k for k, _ in unstop.feed_urls()]
    assert kinds.count("hackathons") == 2 and "hiring-challenges" in kinds


def test_devfolio_agent_result_and_event_pages():
    run = load("devfolio_agent_run.json")
    cards = devfolio.parse_agent(run["result"])
    assert len(cards) == 5 and cards[0]["hackathon_url"] == "https://hackfinity27.devfolio.co/"
    assert devfolio.parse_agent({"blocked": True, "hackathons": [{"name": "x", "hackathon_url": "y"}]}) == []
    info = devfolio.parse_event_page(load("devfolio_event_innerve.md"), NOW())
    assert str(info["start"]) == "2027-01-29" and str(info["end"]) == "2027-01-30"
    assert info["venue"] == "Pune, India"
    assert info["team_size"] == "2-4"
    assert info["fee"] == "Free"
    assert dates.days_until(info["deadline"]) == 16
    assert any("₹12,00,000" in line for line in info["prize_lines"])


def test_devfolio_listing_fetch_returns_nothing_so_ladder_escalates():
    shell = "Skip to content\nHome\nBlog\nJoin Devfolio\nSign in\nApplications open"
    assert devfolio.parse_listing_text(shell, {}) == []


def test_devpost_fields():
    h = json.loads((__import__("pathlib").Path(__file__).parent / "fixtures" / "devpost_api.json").read_text())["hackathons"][0]
    ev = devpost.to_event(h, api_url="u", now=NOW(), usd_inr=85)
    assert ev.event_name.startswith("Codegeist 2026")
    assert ev.start_date == "2026-10-27" and ev.end_date == "2026-12-22"
    assert ev.mode is Mode.online
    assert ev.organiser == "Atlassian"
    assert ev.prize_pool == "$120,000"
    assert ev.prize_pool_inr == 120_000 * 85


def test_mlh_parse_maps_links_and_country():
    d = load("mlh_2027.json")
    rows = mlh.parse(d["text"], d["links"], NOW())
    tech = next(r for r in rows if r["name"] == "Techacks 5.0")
    assert str(tech["start"]) == "2027-01-15" and str(tech["end"]) == "2027-01-16"
    assert tech["country"] == "India"
    assert tech["url"] == "https://techacks.tech/"
    assert len(rows) >= 10


def test_mlh_season_url():
    assert mlh.season_url(NOW()) == "https://mlh.io/seasons/2027/events"


def test_reskilll_keeps_only_open_cards_with_dates():
    d = load("reskilll_allhacks.json")
    rows = reskilll.parse(d["text"], d["links"])
    open_rows = [r for r in rows if r["open"]]
    closed = [r for r in rows if not r["open"]]
    assert open_rows and closed
    first = open_rows[0]
    assert first["name"] == "MIT India Hackathon 2027 · Indore Round"
    assert first["regn_end"] == "2027-01-30"
