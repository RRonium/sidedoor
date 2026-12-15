"""The prep brief and the HackerEarth source, on responses recorded from the live web through
TinyFish (tests/fixtures). Rows built by hand appear only where a test needs a shape the recorded
responses do not contain, and say so."""

from __future__ import annotations

import json

import httpx
import pytest

from sidedoor import brief, programmes
from sidedoor.adapters import hack2skill, hackerearth
from sidedoor.adapters.base import SearchContext
from sidedoor.api.main import create_app
from sidedoor.models import Profile, SourceState
from sidedoor.pipeline import door, prep
from sidedoor.pipeline.dates import now_ist
from sidedoor.tinyfish import TinyFishError

from .conftest import FIX, load


def unstop_rows() -> dict[str, dict]:
    rows = load("unstop_hackathons.json")["data"]["data"] + load("unstop_hiring_challenges.json")["data"]["data"]
    return {r["title"].strip(): r for r in rows}


def sections(title: str) -> dict[str, dict]:
    return {s["key"]: s for s in prep.extract(prep.html_to_doc(unstop_rows()[title]["details"]))}


# ---------------------------------------------------------------------------------- the extractor

def test_sections_come_from_the_pages_own_headings():
    s = sections("Hacktron 2026")
    assert s["problem"]["heading"] == "Problem Statements" and s["judging"]["heading"] == "Judging Criteria"
    assert [i["text"] for i in s["judging"]["items"]] == [
        "Innovation & Creativity – 25%", "Technical Implementation – 25%", "Real-World Impact – 20%",
        "Feasibility & Scalability – 20%", "Presentation & Documentation – 10%"]
    # each named problem statement is a sub-heading on the page, and stays one
    named = [i["text"] for i in s["problem"]["items"] if i["sub"]]
    assert named[0].startswith("CIVICNEX") and len(named) == 5


def test_every_line_of_a_brief_is_on_the_page():
    """Nothing is written by SideDoor: each line is a run of the organiser's own words."""
    for title, row in unstop_rows().items():
        page = prep._plain(prep.html_to_doc(row["details"]).replace("\n", " "))
        for sec in prep.extract(prep.html_to_doc(row["details"])):
            for item in sec["items"]:
                text = item["text"].removesuffix(" …")
                for part in text.split(" – "):  # a table row is its cells joined
                    assert part in page, (title, sec["key"], part)


def test_a_table_row_stays_one_line():
    judging = [i["text"] for i in sections("ASIA Hackathon")["judging"]["items"]]
    assert judging[:3] == ["Criteria – Points", "Innovation & Originality – 25", "Technical Implementation – 20"]


def test_named_rounds_are_listed_under_rounds_whatever_their_names_say():
    s = sections("EY Techathon 7.0")  # "Round 1: Idea Submission" is a round, not the submission rules
    assert set(s) == {"rounds"}
    steps = [i["text"] for i in s["rounds"]["items"] if i["sub"]]
    assert steps[0] == "Round 1: Idea Submission" and steps[1].startswith("Round 2")


def test_eligibility_criteria_is_not_read_as_judging_criteria():
    s = sections("L'Oréal Brandstorm 2027")
    assert s["team"]["heading"] == "Eligibility Criteria" and s["judging"]["heading"] == "Judging Criteria"


def test_one_line_labels_count_as_sections():
    s = sections("Hack On-Line")  # "Tracks: Agriculture, Healthcare, ..." in a list
    assert s["problem"]["heading"] == "Tracks" and s["problem"]["items"][0]["text"].startswith("Agriculture, Healthcare")
    assert s["rules"]["heading"] == "Core Rules"
    theme = sections("Baloon National Hackathon 2.0")["problem"]  # "Theme: ..." as a heading
    assert theme["heading"] == "Theme" and theme["items"][0]["text"].startswith("Smartify the Physical World")


def test_a_page_without_those_headings_gives_nothing_and_says_so():
    page = load("devfolio_event_innerve.md")
    assert prep.extract(page) == []
    assert prep.missing([]) == ["Problem statements and themes", "How it is judged", "Rounds and timeline", "What to submit"]
    assert prep.extract("") == [] and prep.extract(None) == []


@pytest.mark.parametrize("heading,key", [
    ("Judging Criteria", "judging"), ("Evaluation Rubric (100 Points)", "judging"), ("What to Submit", "submission"),
    ("Submission Guidelines", "submission"), ("Problem Statements", "problem"), ("Innovation Tracks", "problem"),
    ("Track Record", None), ("Stage 2 – Prototype", "rounds"), ("Timeline", "rounds"), ("Rules & Guidelines", "rules"),
    ("Who Can Participate?", "team"), ("Eligibility & Participation", "team"), ("About the Hackathon", None),
    ("Prizes & Rewards", None), ("Every eligible participant gets a certificate and goodies", None),
])
def test_headings_are_classified_on_their_own_words(heading, key):
    assert prep.classify(heading) == key


def test_a_long_section_is_cut_and_marked():
    doc = "## Rules\n" + "\n".join(f"- rule number {i} " + "x" * 60 for i in range(80))
    sec = prep.extract(doc)[0]
    assert sec["truncated"] and len(sec["items"]) <= prep.MAX_ITEMS
    long_line = prep.extract("## Rules\n- " + "word " * 200)[0]["items"][0]["text"]
    assert long_line.endswith(" …") and len(long_line) <= prep.MAX_ITEM_CHARS + 2


# ------------------------------------------------------------------------------ earlier editions

CODEGEIST = ("Codegeist 2026: Build with context. Ship with confidence.", "Atlassian", "https://codegeist2026.devpost.com/")


def test_series_name_drops_the_year_the_edition_and_the_subtitle():
    cases = {"Codegeist 2026: Build with context. Ship with confidence.": "Codegeist", "EY Techathon 7.0": "EY Techathon",
             "Arbiter Hacks V1": "Arbiter Hacks", "HACK WITH GDG S4": "HACK WITH GDG", "Innerve 11.0": "Innerve",
             "Cloud9 x JetBrains: Sky's The Limit Hackathon 2026": "Cloud9 x JetBrains", "The Hackathon": "", "": ""}
    for name, want in cases.items():
        assert prep.series_name(name) == want, name


def test_past_editions_from_devposts_real_answer():
    body = (FIX / "devpost_ended_codegeist.json").read_text()
    rows = prep.past_editions(*CODEGEIST, {"series": body})
    assert [r["title"] for r in rows] == ["Codegeist 2024", "Codegeist Unleashed", "Codegeist 2022", "Atlassian Codegeist 2016"]
    first = rows[0]
    assert first == {"title": "Codegeist 2024", "url": "https://codegeist.devpost.com/", "relation": "same series",
                     "dates": "Oct 15 - Dec 10, 2024", "organiser": "Atlassian", "registrations": 3704, "prize": "$170,000",
                     "winners_announced": True, "gallery_url": "https://codegeist.devpost.com/project-gallery"}
    assert rows[-1]["winners_announced"] is False  # stated by Devpost, not assumed


def test_a_shared_name_is_not_enough_when_the_organisers_differ():
    body = (FIX / "devpost_ended_codegeist.json").read_text()
    assert prep.past_editions("Codegeist Mania", "Someone Else", "https://x.devpost.com/", {"series": body}) == []
    # with no organiser stated on our side, a distinctive name is accepted
    assert len(prep.past_editions("Codegeist 2026", None, "https://x.devpost.com/", {"series": body})) == 4
    # a different hackathon by the same organiser is listed as exactly that
    other = prep.past_editions("Forge Cup", "Atlassian", "https://x.devpost.com/", {"organiser": body})
    assert len(other) == 4 and {r["relation"] for r in other} == {"same organiser"}


def test_past_editions_never_lists_the_event_itself_or_an_open_one():
    body = json.loads((FIX / "devpost_ended_codegeist.json").read_text())
    body["hackathons"][0]["url"] = CODEGEIST[2]          # by hand: the event's own page
    body["hackathons"][1]["open_state"] = "open"          # by hand: still running
    body["hackathons"].append("not a row")                # by hand: an odd row
    rows = prep.past_editions(*CODEGEIST, {"series": json.dumps(body), "organiser": "<html>not json"})
    assert [r["title"] for r in rows] == ["Codegeist Unleashed", "Atlassian Codegeist 2016"]


def test_past_queries_ask_devpost_for_ended_hackathons_only():
    q = dict(prep.past_queries(CODEGEIST[0], CODEGEIST[1]))
    assert q == {"series": "https://devpost.com/api/hackathons?search=Codegeist&status[]=ended",
                 "organiser": "https://devpost.com/api/hackathons?search=Atlassian&status[]=ended"}
    assert prep.past_queries("The Hackathon", None) == []
    assert [k for k, _ in prep.past_queries("Innerve 11.0", "Innerve")] == ["series"]  # no second, identical search


# ----------------------------------------------------------------------------------- the endpoint

async def _searched(settings, client):
    app = create_app(settings, client=client)
    http = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")
    profile = Profile(institution="Anna University", year_of_study=3, team_size=3, interests=["ai"], window_days=60)
    r = await http.post("/api/search", json=profile.model_dump(mode="json"))
    msgs = [json.loads(line[6:]) for line in r.text.splitlines() if line.startswith("data: ")]
    search_id = next(m for m in msgs if m["type"] == "results")["search_id"]
    events = app.state.orch.results.get(search_id).events
    return http, search_id, {e.event_name.strip(): e for e in events}


async def test_brief_uses_what_the_search_already_read(settings, client, replay):
    http, sid, events = await _searched(settings, client)
    before = dict(replay.calls)
    r = await http.post(f"/api/prep/{sid}/{events['Hacktron 2026'].id}")
    b = r.json()
    assert r.status_code == 200 and b["page"]["read"] == "search" and b["page"]["error"] is None
    assert [s["key"] for s in b["sections"]] == ["problem", "judging"]
    assert b["not_stated"] == ["Rounds and timeline", "What to submit"]
    assert b["past"]["source"] == "Devpost" and b["past"]["editions"] == [] and b["past"]["error"] is None
    assert replay.calls["fetch"] == before["fetch"] + 1, "one Devpost search, and no second read of the page"
    again = await http.post(f"/api/prep/{sid}/{events['Hacktron 2026'].id}")
    assert again.json() == b and replay.calls["fetch"] == before["fetch"] + 1, "built once, then served from memory"
    await http.aclose()


async def test_brief_finds_earlier_editions_on_devpost(settings, client):
    http, sid, events = await _searched(settings, client)
    ev = next(e for n, e in events.items() if n.startswith("Codegeist 2026"))
    b = (await http.post(f"/api/prep/{sid}/{ev.id}")).json()
    assert b["page"]["read"] == "now" and b["page"]["error"] is None  # Devpost events are listed from a feed
    assert [s["key"] for s in b["sections"]] == ["problem", "judging", "submission"]  # from the real page, read just now
    latest = b["past"]["editions"][0]
    assert [w["title"] for w in latest["winners"]] == ["Capable Images for Confluence", "Campaign Analyser", "Compass Whiteboard"]
    assert latest["winners"][0]["url"].startswith("https://devpost.com/software/") and latest["winners_more"] is False
    assert all("winners" not in e for e in b["past"]["editions"][1:]), "one gallery is read, the latest with winners"
    assert [e["title"] for e in b["past"]["editions"]][:2] == ["Codegeist 2024", "Codegeist Unleashed"]
    assert all(e["gallery_url"].endswith("/project-gallery") for e in b["past"]["editions"])
    assert b["past"]["searched"] == ["https://devpost.com/api/hackathons?search=Codegeist&status[]=ended",
                                     "https://devpost.com/api/hackathons?search=Atlassian&status[]=ended"]
    await http.aclose()


async def test_a_read_that_fails_is_reported_and_tried_again_next_time(settings, client):
    http, sid, events = await _searched(settings, client)
    result = http._transport.app.state.orch.results.get(sid)
    ev = next(e for n, e in events.items() if n.startswith("Codegeist 2026"))

    class Limited:  # the page read fails the way a used-up daily allowance does; Devpost's search still answers
        calls = 0

        async def fetch(self, urls, **kw):
            Limited.calls += 1
            if "api/hackathons" in urls[0]:
                return await client.fetch(urls, **kw)
            raise TinyFishError("fetch", "rate_limited", "daily free Fetch limit reached")

    b = await brief.build(result, ev, Limited())
    assert b["page"] == {"url": ev.event_url, "read": "failed", "at": b["page"]["at"], "error": "rate_limited"}
    assert b["sections"] == [] and len(b["not_stated"]) == 4 and len(b["past"]["editions"]) == 4
    assert b["past"]["editions"][0]["winners_error"] == "rate_limited" and "winners" not in b["past"]["editions"][0]
    assert ev.id not in result.briefs, "a brief with a failed read is not kept"

    class Down:  # nothing answers
        async def fetch(self, urls, **kw):
            raise TinyFishError("fetch", "timeout", "no answer")

    b = await brief.build(result, ev, Down())
    assert b["page"]["error"] == "timeout" and b["past"] == {**b["past"], "editions": [], "error": "timeout"}

    ok = await brief.build(result, ev, client)  # the next request reads it and keeps it
    assert ok["page"]["error"] is None and result.briefs[ev.id] is ok
    await http.aclose()


async def test_brief_reads_the_page_when_the_search_found_no_sections(settings, client):
    http, sid, events = await _searched(settings, client)
    ev = next(e for n, e in events.items() if n.startswith("Innerve"))
    b = (await http.post(f"/api/prep/{sid}/{ev.id}")).json()
    assert b["page"] == {"url": ev.event_url, "read": "now", "at": b["page"]["at"], "error": None}
    assert b["sections"] == [] and len(b["not_stated"]) == 4  # the page really has none of these headings
    await http.aclose()


async def test_brief_for_an_unknown_event_or_search_is_a_404(settings, client):
    http, sid, _events = await _searched(settings, client)
    assert (await http.post(f"/api/prep/{sid}/nope")).status_code == 404
    assert (await http.post("/api/prep/nope/nope")).status_code == 404
    await http.aclose()


# ------------------------------------------------------------------------------------ HackerEarth

def test_hackerearth_row_from_the_real_feed():
    row = load("hackerearth_events.json")["response"][0]
    ev, about = hackerearth.to_event(row, now=now_ist())
    assert ev.event_name == "ContextCon: Remember Everything" and ev.type == "hackathon" and ev.sources == ["hackerearth"]
    assert ev.event_url == "https://www.hackerearth.com/challenges/hackathon/contextcon-remember-everything/"
    assert ev.start_date == "2026-11-07" and ev.end_date == "2027-01-17"
    assert ev.registration_deadline.startswith("2027-01-17T23:00")  # 17:30 UTC, stated in IST
    assert ev.feed_open and "running now" in ev.feed_note and not ev.is_hiring_challenge
    # what the feed does not state stays unknown
    assert ev.prize_pool is None and ev.organiser is None and ev.team_size is None and ev.mode.value == "not stated"
    assert about.startswith("Meko solves the three problems")
    assert any(r.field == "dates" and "Jan 17, 2027" in r.snippet for r in ev.receipts)


@pytest.mark.parametrize("url,kind", [
    ("https://www.hackerearth.com/challenges/hackathon/some-hack/", "hackathon"),
    ("https://www.hackerearth.com/challenges/hiring/acme-hiring-challenge/", "hiring challenge"),
    ("https://www.hackerearth.com/challenges/competitive/monthly-easy/", None),
    ("https://www.hackerearth.com/challenges/", None), ("https://www.hackerearth.com/practice/", None),
])
def test_hackerearth_keeps_hackathons_and_hiring_challenges_only(url, kind):
    assert hackerearth.kind_of(url) == kind


def test_hackerearth_hiring_challenge_is_door_level_four_and_says_whose_category():
    row = dict(load("hackerearth_events.json")["response"][0])  # by hand: the real row, refiled under /hiring/
    row["url"] = row["subscribe"] = "https://www.hackerearth.com/challenges/hiring/contextcon-remember-everything/"
    ev, _ = hackerearth.to_event(row, now=now_ist())
    assert ev.type == "hiring challenge" and ev.is_hiring_challenge
    door.apply([ev])
    assert ev.door.level == 4 and "HackerEarth's hiring-challenge category" in ev.door.quote


def test_hackerearth_skips_rows_it_cannot_state_honestly():
    good = load("hackerearth_events.json")["response"][0]
    for change in ({"end_utc_tz": "soon"}, {"end_utc_tz": "2027-01-17 17:30:00"}, {"title": ""},
                   {"url": "https://example.com/challenges/hackathon/x/"}):  # by hand: each breaks one field
        assert hackerearth.to_event({**good, **change}, now=now_ist()) == (None, "")


async def _collect(client, settings, text: str | None):
    async def emit(_type, _data):
        return None

    class Feed:
        async def fetch(self, urls, **_kw):
            return {"results": [] if text is None else [{"url": urls[0], "text": text}], "errors": []}

    ctx = SearchContext(search_id="t", profile=Profile(institution="X University", year_of_study=2, team_size=2,
                                                       interests=["ai"]), settings=settings,
                        client=Feed(), emit=emit, started_at=now_ist())
    return await hackerearth.HackerEarthAdapter().collect(ctx), ctx


async def test_hackerearth_adapter_states(client, settings):
    out, ctx = await _collect(client, settings, (FIX / "hackerearth_events.json").read_text())
    assert out.report.state == SourceState.ok and len(out.events) == 1 and ctx.page_texts[out.events[0].id]
    empty, _ = await _collect(client, settings, json.dumps({"response": []}))
    assert empty.report.state == SourceState.ok and empty.events == [] and "no hackathon" in empty.report.reason
    for broken in ("<html>login</html>", json.dumps({"detail": "gone"}), None):
        bad, _ = await _collect(client, settings, broken)
        assert bad.report.state == SourceState.failed and bad.events == []
    contests = {"response": [{"title": "Monthly Easy", "url": "https://www.hackerearth.com/challenges/competitive/monthly-easy/",
                              "end_utc_tz": "2027-01-17 17:30:00+00:00"}, "odd row"]}  # by hand
    only, _ = await _collect(client, settings, json.dumps(contests))
    assert only.report.state == SourceState.ok and only.events == [] and "1 coding contest" in only.report.reason


# ------------------------------------------------------------------ real Devpost pages and galleries

def test_real_devpost_pages_give_criteria_not_the_judges():
    twilio = {s["key"]: s for s in prep.extract(load("devpost_event_twilio.md"))}
    assert set(twilio) == {"judging", "submission"}, "prize names like 'Track 1: 1st place' are not tracks"
    assert twilio["judging"]["heading"] == "Judging Criteria" and twilio["judging"]["items"][0]["text"] == "Technological Implementation"
    assert twilio["submission"]["heading"] == "Requirements"
    codegeist = {s["key"]: s for s in prep.extract(load("devpost_event_codegeist2026.md"))}
    assert codegeist["problem"]["heading"] == "Categories" and len(codegeist["problem"]["items"]) == 3
    assert codegeist["judging"]["items"][0]["text"] == "Technological Implementation - 20%"
    assert [i["text"] for i in codegeist["submission"]["items"] if i["sub"]] == ["What to Build", "What to Submit"]


def test_the_judging_panel_and_the_prize_list_are_passed_over():
    doc = ("### Judges\n\nA. Person\n\nHead of Things\n\n### Judging Criteria\n\n* Impact\n\n### Prizes\n\n"
           "###### Track 1: 1st place\n\n$5\n\n### Tracks\n\n* Health\n\n##### Bonus Prizes\n\n* Best use of X\n")  # by hand
    got = {s["key"]: [i["text"] for i in s["items"]] for s in prep.extract(doc)}
    assert got == {"judging": ["Impact"], "problem": ["Health"]}
    assert prep.classify("Judges") is None and prep.classify("How projects are judged") == "judging"


def test_gallery_projects_from_a_real_devpost_gallery():
    projects = prep.gallery_projects(load("devpost_gallery_codegeist.html"))
    assert [(p["title"], p["winner"]) for p in projects] == [
        ("Capable Images for Confluence", True), ("Campaign Analyser", True), ("Compass Whiteboard", True),
        ("Team Work", False), ("Issue Helper", False)]
    assert projects[0]["url"] == "https://devpost.com/software/capable-images-for-confluence-asset-library-image-manager"
    assert projects[0]["tagline"].startswith("Effortlessly share, manage, and insert images")
    assert set(projects[0]) == {"title", "tagline", "url", "winner"}, "people's names on a card are not read"
    assert prep.gallery_projects("") == [] and prep.gallery_projects("<div class='gallery-item'>no link</div>") == []


# ------------------------------------------------------------------------------------- Hack2skill

def test_hack2skill_rows_from_the_real_listing():
    page = load("hack2skill_listing.json")
    rows, problem = hack2skill.parse(page["text"], page["links"])
    assert problem is None and len(rows) == 9, "featured hackathons are repeated on the page and listed once"
    by = {r["name"]: r for r in rows}
    assert by["Buildathon 1.0"] == {"name": "Buildathon 1.0", "paid": True, "mode": hack2skill.Mode.onsite, "open": True,
                                    "closes": by["Buildathon 1.0"]["closes"], "closes_text": "Thu, Dec 17, 2026 (EST)",
                                    "url": "https://hack2skill.com/event/buildathon2187/"}
    assert by["Buildathon 1.0"]["closes"].isoformat() == "2026-12-17"
    assert by["HACK CITY"]["url"].endswith("/event/hackcity/") and by["HACK CITY"]["mode"] == hack2skill.Mode.online
    assert [r["name"] for r in rows if not r["open"]] == ["Futuready by H2S · Karnavati University, Gandhinagar",
                                                          "Futuready by H2S · Parul University, Vadodara"]


def test_hack2skill_never_pairs_names_and_links_it_cannot_count():
    page = load("hack2skill_listing.json")
    rows, problem = hack2skill.parse(page["text"], page["links"][:-3])  # by hand: one event link missing
    assert rows == [] and "cannot be paired" in problem
    assert hack2skill.parse("Sign in to continue", []) == ([], "no hackathon found on the listing")
    assert hack2skill.parse("", None)[0] == []


async def test_hack2skill_adapter_states(settings):
    page = load("hack2skill_listing.json")

    async def collect(result):
        class Listing:
            async def fetch(self, urls, **kw):
                assert kw.get("ttl") == 0 and kw.get("links") is True
                return result

        async def emit(_type, _data):
            return None

        ctx = SearchContext(search_id="t", profile=Profile(institution="X University", year_of_study=2, team_size=2, interests=["ai"]),
                            settings=settings, client=Listing(), emit=emit, started_at=now_ist())
        return await hack2skill.Hack2skillAdapter().collect(ctx)

    ok = await collect({"results": [page], "errors": []})
    assert ok.report.state == SourceState.ok and len(ok.events) == 7 and "2 already closed" in ok.report.reason
    ev = next(e for e in ok.events if e.event_name == "A&T Ownlython 2027")
    assert ev.is_paid is True and ev.mode.value == "online" and ev.registration_deadline.startswith("2026-12-25T23:59")
    assert ev.feed_open and "Register Now" in ev.feed_note and ev.prize_pool is None and ev.organiser is None
    assert any(r.field == "registration_deadline" and "Fri, Dec 25, 2026 (EST)" in r.snippet for r in ev.receipts)
    for broken in ({"results": [], "errors": [{"url": "x", "error": "target_http_error"}]},
                   {"results": [{"url": "x", "text": "Sign in to continue", "links": []}], "errors": []}):
        bad = await collect(broken)
        assert bad.report.state == SourceState.failed and bad.events == [] and bad.report.reason


# --------------------------------------------------------------------------- open-source programmes

def test_timeline_reads_only_the_dated_timeline_section():
    steps = programmes.timeline(load("programme_gsoc_timeline.md"))
    by = {m["when"]: m for m in steps}
    assert by["March 30 - 18:00 UTC"] == {"when": "March 30 - 18:00 UTC", "what": "GSoC contributor application deadline",
                                          "date": "2027-03-30"}
    assert by["February 18 - March 14"]["date"] == "2027-02-18" and steps[0]["date"] == "2027-01-18"
    assert len(steps) >= 14 and [m["when"] for m in steps[:3]] == ["January 18 - 18:00 UTC", "February 2 - 18:00 UTC", "February 2 - 17"]
    # the same page ends with a summary of another year's dates; none of it is in the timeline
    assert "close April 8" in load("programme_gsoc_timeline.md") and not any("April 8" in m["when"] + m["what"] for m in steps)
    assert programmes.timeline(load("programme_outreachy.md")) == [] and programmes.timeline("") == []


def test_programme_card_is_the_pages_own_words():
    from datetime import date
    gsoc = programmes.describe(programmes.PAGES[0], load("programme_gsoc_timeline.md"), today=date(2027, 3, 16))
    assert gsoc["about"].startswith("Google Summer of Code (GSoC) is a program where mentoring organizations")
    assert gsoc["next"]["what"] == "GSoC contributor application deadline" and gsoc["error"] is None
    assert programmes.describe(programmes.PAGES[0], load("programme_gsoc_timeline.md"), today=date(2028, 1, 1))["next"] is None
    out = programmes.describe(programmes.PAGES[1], load("programme_outreachy.md"), today=date(2026, 12, 15))
    assert out["about"].startswith("Outreachy is a paid, remote internship program.") and out["timeline"] == [] and out["next"] is None
    mlh = programmes.describe(programmes.PAGES[2], load("programme_mlh_fellowship.md"), today=date(2026, 12, 15))
    assert mlh["about"].startswith("A fully remote, 12-week internship alternative") and mlh["timeline"] == []
    for card in (gsoc, out, mlh):
        assert card["about"] in " ".join(load(f"programme_{'gsoc_timeline' if card['id'] == 'gsoc' else card['id'].replace('-', '_')}.md").split())


async def test_programmes_endpoint_reads_each_page_and_reports_a_failure(settings, client, replay):
    programmes._cache = None
    http = httpx.AsyncClient(transport=httpx.ASGITransport(app=create_app(settings, client=client)), base_url="http://test")
    body = (await http.get("/api/programmes")).json()
    assert [p["id"] for p in body["programmes"]] == ["gsoc", "outreachy", "mlh-fellowship"] and body["cached"] is False
    assert all(p["error"] is None and p["about"] for p in body["programmes"]) and body["programmes"][0]["timeline"]
    calls = replay.calls["fetch"]
    assert (await http.get("/api/programmes")).json()["cached"] is True and replay.calls["fetch"] == calls
    await http.aclose()

    class Down:
        async def fetch(self, urls, **kw):
            raise TinyFishError("fetch", "rate_limited", "daily free Fetch limit reached")

    programmes._cache = None
    failed = await programmes.read(Down())
    assert all(p["error"] == "rate_limited" and p["about"] is None and p["timeline"] == [] for p in failed["programmes"])
    assert programmes._cache is None, "a failed read is not kept"
