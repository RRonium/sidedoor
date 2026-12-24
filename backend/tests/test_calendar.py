"""Google Calendar reminders: off without settings, the connection, what a reminder may say, one
event per click, and nothing private in logs, on disk or in answers."""

import asyncio
import base64
import gc
import hashlib
import io
import logging
import time
import weakref
from datetime import date, datetime, timedelta
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from sidedoor.adapters import devpost, hackerearth, unstop
from sidedoor.api.calendar import Expiring, Flow, Session
from sidedoor.api.main import create_app
from sidedoor.config import Settings
from sidedoor.google_calendar import SCOPE, GoogleCalendar
from sidedoor.models import Event, Profile, Status
from sidedoor.obs import setup_logging
from sidedoor.opportunities import Opportunity, _unstop_row
from sidedoor.orchestrator import Orchestrator, SearchResult
from sidedoor.pipeline import reminders
from sidedoor.pipeline.dates import IST
from sidedoor.pipeline.dedupe import merge

from .fake_google import TOKEN, FakeGoogle, error

NOW = datetime(2026, 12, 14, 10, 0, tzinfo=IST)
HDR = {"X-Requested-With": "sidedoor"}
REDIRECT = "http://testserver/api/calendar/callback"


def make_event(**kw) -> Event:
    receipts = kw.pop("receipts", ["registration_deadline", "start_date"])
    ev = Event(**{"id": "ev1", "event_name": "Sample Hack", "event_url": "https://example.org/hack", "retrieved_at": NOW,
                  "registration_deadline": "2026-12-20T18:30+05:30", "start_date": "2027-01-05",
                  "status": Status.open, **kw})
    for f in receipts:
        ev.add_receipt(f, "https://example.org/list", "fetch", "as stated", NOW)
    return ev


def make_op(**kw) -> Opportunity:
    return Opportunity(**{"id": "op1", "title": "Python Internship", "company": "Example Labs", "url": "https://example.org/job",
                          "source": "unstop", "source_url": "https://example.org/feed", "retrieved_at": NOW,
                          "deadline": "2026-12-22T00:00:00+05:30", "deadline_day_only": True, **kw})


@pytest.fixture
def google() -> FakeGoogle:
    return FakeGoogle()


@pytest.fixture
def app(settings, client, google):
    # model_copy skips validation, so the test host needs no https
    s = settings.model_copy(update={"google_client_id": "cid", "google_client_secret": "shh-secret",
                                    "google_redirect_uri": REDIRECT})
    app = create_app(s, client=client, google=GoogleCalendar(s, transport=google))
    seed(app)
    return app


def seed(app) -> None:
    result = SearchResult.__new__(SearchResult)
    result.search_id, result.events = "s1", [make_event()]
    result.profile = Profile(institution="Test College", year_of_study=2, team_size=2, interests=["Web"])
    app.state.orch.results.put(result)
    app.state.finder._remember([make_op()])


@pytest.fixture
def http(app):
    with TestClient(app, raise_server_exceptions=False) as h:
        h.event = app.state.orch.results.get("s1").events[0]
        yield h


def connect(http, **answer):
    r = http.get("/api/calendar/connect", follow_redirects=False)
    q = {k: v[0] for k, v in parse_qs(urlsplit(r.headers["location"]).query).items()}
    page = http.get("/api/calendar/callback", params={"state": q["state"], "code": "one-time-code", **answer})
    return q, page


def add(http, headers=HDR, **kw):
    body = {"kind": "hackathon", "item_id": "ev1", "search_id": "s1", "date": "deadline", **kw}
    return http.post("/api/calendar/reminders", json=body, headers=headers)


# --- availability -----------------------------------------------------------------------------------
def test_without_settings_the_feature_is_off_and_nothing_breaks(settings, client):
    off = settings.model_copy(update={"google_client_id": "", "google_client_secret": "", "google_redirect_uri": ""})
    with TestClient(create_app(off, client=client)) as h:
        assert h.get("/api/calendar/status").json() == {"available": False, "connected": False, "expires_in_s": None, "origin": None}
        for r in (h.get("/api/calendar/connect", follow_redirects=False), h.get("/api/calendar/callback"), add(h)):
            assert r.status_code == 503 and r.json()["error"]["code"] == "calendar_unavailable"
        assert h.get("/api/health").json()["ok"]


def test_settings_are_checked():
    half = Settings(google_client_id="cid", google_client_secret="", google_redirect_uri="")
    assert not half.has_google and "google_incomplete" in [p["code"] for p in half.problems()]
    for bad in ("http://example.org/api/calendar/callback", "http://localhost.example.org/api/calendar/callback",
                "https://example.org/other"):
        with pytest.raises(ValidationError):
            Settings(google_redirect_uri=bad)
    ok = Settings(google_client_id="cid", google_client_secret="shh", google_redirect_uri="http://localhost:5173/api/calendar/callback")
    assert ok.has_google and "shh" not in repr(ok)


# --- connecting -------------------------------------------------------------------------------------
def test_connecting_asks_for_the_narrow_scope_only_and_adds_nothing(http, google):
    q, page = connect(http)
    assert q["scope"] == SCOPE == "https://www.googleapis.com/auth/calendar.app.created"
    assert q["access_type"] == "online" and q["code_challenge_method"] == "S256" and q["redirect_uri"] == REDIRECT
    assert '"connected"' in page.text and TOKEN not in page.text and "one-time-code" not in page.text
    (cookie,) = [c.lower() for c in page.headers.get_list("set-cookie") if c.startswith("sd_gcal=")]
    assert "httponly" in cookie and "samesite=strict" in cookie and TOKEN not in cookie
    form = {k: v[0] for k, v in parse_qs(google.requests[0].content.decode()).items()}
    digest = hashlib.sha256(form.pop("code_verifier").encode()).digest()
    assert q["code_challenge"] == base64.urlsafe_b64encode(digest).rstrip(b"=").decode()
    assert form == {"code": "one-time-code", "client_id": "cid", "client_secret": "shh-secret",
                    "redirect_uri": REDIRECT, "grant_type": "authorization_code"}
    s = http.get("/api/calendar/status")
    assert s.json()["connected"] and 3400 < s.json()["expires_in_s"] <= 3539 and TOKEN not in s.text
    assert [r.url.path for r in google.requests] == ["/token"] and not google.calendars


@pytest.mark.parametrize("scheme", ["https", "http"])
def test_cookies_are_httponly_and_secure_on_https(settings, client, google, scheme):
    s = settings.model_copy(update={"google_client_id": "cid", "google_client_secret": "x",
                                    "google_redirect_uri": f"{scheme}://testserver/api/calendar/callback"})
    with TestClient(create_app(s, client=client, google=GoogleCalendar(s, transport=google)), base_url=f"{scheme}://testserver") as h:
        first = h.get("/api/calendar/connect", follow_redirects=False)
        state = parse_qs(urlsplit(first.headers["location"]).query)["state"][0]
        last = h.get("/api/calendar/callback", params={"state": state, "code": "x"})
        cookies = [c.lower() for resp in (first, last) for c in resp.headers.get_list("set-cookie")]
        assert len(cookies) == 3  # the sign-in cookie set and cleared, the session cookie set
        assert all("httponly" in c and ("; secure" in c) is (scheme == "https") for c in cookies), cookies


def test_the_answer_must_match_the_browser_that_asked_and_works_once(app, http, google):
    r = http.get("/api/calendar/connect", follow_redirects=False)
    state = parse_qs(urlsplit(r.headers["location"]).query)["state"][0]
    stranger = TestClient(app)
    assert '"expired"' in stranger.get("/api/calendar/callback", params={"state": state, "code": "x"}).text
    assert '"connected"' in http.get("/api/calendar/callback", params={"state": state, "code": "x"}).text
    assert '"expired"' in http.get("/api/calendar/callback", params={"state": state, "code": "x"}).text
    assert '"expired"' in http.get("/api/calendar/callback", params={"state": "made-up", "code": "x"}).text
    assert len(google.requests) == 1


def test_declined_failed_and_unticked_permission(http, google):
    assert '"declined"' in connect(http, error="access_denied", code="")[1].text
    google.fail = [httpx.Response(400, json={"error": "invalid_grant"})]
    assert '"failed"' in connect(http)[1].text
    google.fail = [httpx.ConnectTimeout("slow")]
    assert '"failed"' in connect(http)[1].text
    google.token["scope"] = "openid"
    assert '"no_permission"' in connect(http)[1].text and google.revoked == [TOKEN]
    assert not http.get("/api/calendar/status").json()["connected"]


def test_disconnect_forgets_and_revokes(http, google):
    connect(http)
    assert http.post("/api/calendar/disconnect").status_code == 403  # a plain cross-site form cannot do it
    assert http.post("/api/calendar/disconnect", headers=HDR).json() == {"connected": False, "revoked": True}
    assert google.revoked == [TOKEN] and add(http).status_code == 401
    connect(http)
    google.fail = [httpx.ConnectError("down")]
    assert http.post("/api/calendar/disconnect", headers=HDR).json() == {"connected": False, "revoked": False}
    assert not http.get("/api/calendar/status").json()["connected"]


def test_reconnecting_ends_the_old_connection(http):
    connect(http)
    old = http.cookies.get("sd_gcal")
    r = http.get("/api/calendar/connect", follow_redirects=False)
    state = parse_qs(urlsplit(r.headers["location"]).query)["state"][0]
    http.cookies.delete("sd_gcal")  # as in a browser: a Strict cookie is not sent when Google redirects back
    assert '"connected"' in http.get("/api/calendar/callback", params={"state": state, "code": "x"}).text
    assert http.cookies.get("sd_gcal") != old and http.get("/api/calendar/status").json()["connected"]
    http.cookies.clear()
    assert not http.get("/api/calendar/status", headers={"cookie": f"sd_gcal={old}"}).json()["connected"]


async def test_tokens_leave_memory_when_they_expire():
    box = Expiring(10)
    soon = time.monotonic() + 0.03
    box.put("s", Session("token", soon))
    box.put("f", Flow("verifier", "browser", soon))
    box.put("later", Session("token", soon + 60))
    await asyncio.sleep(0.08)  # nobody asked for them in the meantime
    assert len(box) == 1 and "later" in box


async def test_an_entry_takes_its_timer_with_it(monkeypatch):
    loop, timers = asyncio.get_running_loop(), []
    real = loop.call_later
    monkeypatch.setattr(loop, "call_later", lambda *a, **kw: timers.append(real(*a, **kw)) or timers[-1])
    box = Expiring(5)
    for i in range(50):
        box.put(str(i), Flow("verifier", "browser", time.monotonic() + 600))
    box.pop("49")
    assert len(timers) == 50 and sum(not t.cancelled() for t in timers) == len(box) == 4
    box.put("k", Flow("old", "browser", time.monotonic() + 0.02))
    box.put("k", Flow("new", "browser", time.monotonic() + 600))
    monkeypatch.undo()
    await asyncio.sleep(0.05)  # the first one's time is up; the entry that replaced it stays
    assert box.live("k").verifier == "new"


async def test_an_entry_that_leaves_is_really_gone():
    """Its timer must not keep it: with a limit of 5, only 5 are held however many sign-ins start."""
    box, seen = Expiring(5), []
    for i in range(50):
        entry = Flow("verifier", "browser", time.monotonic() + 600)
        seen.append(weakref.ref(entry))
        box.put(str(i), entry)
        del entry
    gc.collect()
    assert len(box) == 5 and sum(r() is not None for r in seen) == 5
    box.pop("49")
    box.put("48", Flow("verifier", "browser", time.monotonic() + 600))  # replaced
    gc.collect()
    assert len(box) == 4 and sum(r() is not None for r in seen) == 3
    box.put("47", Flow("v", "b", time.monotonic() - 1))
    assert box.live("47") is None and box.live("46") is not None and box.live(None) is None


def test_a_connection_ends_with_its_token(http, monkeypatch):
    connect(http)
    real = time.monotonic
    monkeypatch.setattr("sidedoor.api.calendar.time.monotonic", lambda: real() + 3600)
    assert not http.get("/api/calendar/status").json()["connected"] and add(http).status_code == 401


# --- adding a reminder ------------------------------------------------------------------------------
def test_one_click_adds_one_event_and_a_second_updates_it(http, google):
    connect(http)
    first = add(http).json()
    assert first["created"] and first["link"].startswith("https://www.google.com/calendar/")
    again = add(http, lead_days=3).json()
    assert not again["created"]
    assert len(google.calendars) == 1
    (events,) = google.calendars.values()
    (ev,) = events.values()
    assert ev["summary"] == "Registration closes: Sample Hack" and ev["status"] == "confirmed"
    assert ev["end"]["dateTime"].startswith("2026-12-20T18:30") and ev["start"]["dateTime"].startswith("2026-12-20T18:00")
    assert ev["reminders"] == {"useDefault": False, "overrides": [{"method": "popup", "minutes": 3 * 1440}]}
    assert "https://example.org/list" in ev["description"]


def test_the_remembered_calendar_is_reused_and_replaced_when_gone(http, google):
    connect(http)
    cid = add(http).json()["calendar_id"]
    connect(http)  # a new session: the browser sends back the id it kept
    assert add(http, calendar_id=cid, date="start").json()["calendar_id"] == cid and len(google.calendars) == 1
    del google.calendars[cid]
    google.calendars["other@group.calendar.google.com"] = {}
    r = add(http, calendar_id=cid).json()
    assert r["created"] and r["calendar_id"] != cid
    for bad in ("primary", "student@example.edu", "../x@group.calendar.google.com"):
        assert add(http, calendar_id=bad).status_code == 422


def test_a_failure_after_the_calendar_is_made_does_not_make_another(http, google):
    connect(http)
    google.fail_events = [error(500, "backendError"), httpx.ReadTimeout("slow"), error(401, "authError")]
    ids = {add(http).json()["error"]["calendar_id"] for _ in range(3)}
    assert ids == set(google.calendars) and len(ids) == 1
    connect(http)  # the connection ended with that 401; the browser had been told the id
    assert add(http, calendar_id=ids.pop()).json()["created"] and len(google.calendars) == 1


@pytest.fixture
async def aio(app):
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url="http://testserver") as h:
        await connect_async(h)
        yield h


async def connect_async(h: httpx.AsyncClient) -> None:
    r = await h.get("/api/calendar/connect")
    state = parse_qs(urlsplit(r.headers["location"]).query)["state"][0]
    await h.get("/api/calendar/callback", params={"state": state, "code": "x"})


CLICK = {"kind": "hackathon", "item_id": "ev1", "search_id": "s1"}


async def test_two_quick_clicks_make_one_calendar(aio, google):
    google.delay = 0.02
    both = await asyncio.gather(*(aio.post("/api/calendar/reminders", json={**CLICK, "date": d}, headers=HDR)
                                  for d in ("deadline", "start")))
    assert [r.status_code for r in both] == [200, 200] and len(google.calendars) == 1


async def test_disconnect_waits_for_the_reminder_being_written(aio, google):
    google.delay = 0.02
    writing = asyncio.create_task(aio.post("/api/calendar/reminders", json={**CLICK, "date": "deadline"}, headers=HDR))
    await asyncio.sleep(0.01)
    waiting = asyncio.create_task(aio.post("/api/calendar/reminders", json={**CLICK, "date": "start"}, headers=HDR))
    await asyncio.sleep(0.005)
    off = await aio.post("/api/calendar/disconnect", headers=HDR)
    assert (await writing).status_code == 200 and off.json()["revoked"] and (await waiting).status_code == 401
    assert google.requests[-1].url.path == "/revoke"


def test_requests_that_are_not_a_connected_click_are_refused(http, google):
    assert add(http).json()["error"]["code"] == "google_session_expired"
    connect(http)
    assert add(http, headers={}).status_code == 403
    assert add(http, item_id="nope").status_code == 404 and add(http, search_id=None).status_code == 404
    assert add(http, date="own").status_code == 422 and add(http, date="own", own_date="2020-01-01").status_code == 422
    assert not google.calendars


def test_internships_use_the_listing_date(http, google):
    connect(http)
    assert add(http, kind="internship", item_id="op1", search_id=None).json()["title"] == "Applications close: Python Internship, Example Labs"
    (events,) = google.calendars.values()
    (ev,) = events.values()
    assert ev["start"] == {"date": "2026-12-22"} and ev["end"] == {"date": "2026-12-23"}


@pytest.mark.parametrize(("bad", "status", "code"), [
    (error(401, "authError"), 401, "google_session_expired"), (error(403, "rateLimitExceeded"), 429, "google_rate_limited"),
    (error(403, "accessNotConfigured"), 503, "google_not_enabled"), (error(403, "forbidden"), 403, "google_permission"),
    (error(500, "backendError"), 502, "google_unavailable"), (error(400, "invalid"), 502, "google_error"),
    (httpx.ReadTimeout("slow"), 504, "google_timeout"), (httpx.ConnectError("down"), 502, "google_unavailable")])
def test_google_failures_are_clear_and_leak_nothing(http, google, bad, status, code):
    connect(http)
    google.fail = [bad]
    r = add(http)
    assert (r.status_code, r.json()["error"]["code"]) == (status, code) and "student@" not in r.text
    assert http.get("/api/calendar/status").json()["connected"] is (code != "google_session_expired")


def test_nothing_private_is_logged_or_written_to_disk(http, google, settings):
    assert len([f for f in logging.getLogger("uvicorn.access").filters if type(f).__name__ == "HideOAuthQuery"]) == 1
    out = io.StringIO()
    setup_logging("DEBUG", "json", stream=out, force=True)
    try:
        connect(http)
        google.fail = [error(500, "backendError")]
        add(http)
        add(http)
        http.post("/api/calendar/disconnect", headers=HDR)
    finally:
        setup_logging("INFO", "text", force=True)
    on_disk = b"".join(p.read_bytes() for p in settings.data_dir.rglob("*") if p.is_file())
    for secret in (TOKEN, "one-time-code", "shh-secret", "student@", "group.calendar"):
        assert secret not in out.getvalue() and secret.encode() not in on_disk, secret
    rec = logging.LogRecord("uvicorn.access", 20, "", 0, '%s - "%s %s HTTP/%s" %d',
                            ("1.2.3.4", "GET", "/api/calendar/callback?state=abc&code=one-time-code", "1.1", 200), None)
    assert logging.getLogger("uvicorn.access").filter(rec) and "code=" not in rec.getMessage() and "/api/calendar/callback" in rec.getMessage()


# --- what a reminder may say ------------------------------------------------------------------------
def keys(s: reminders.Subject) -> list[str]:
    return [d.key for d in s.dates]


def test_only_dates_with_a_receipt_are_offered():
    assert keys(reminders.from_event(make_event(), NOW)) == ["deadline", "start"]
    assert keys(reminders.from_event(make_event(receipts=["registration_deadline"]), NOW)) == ["deadline"]
    assert keys(reminders.from_event(make_event(receipts=["dates"]), NOW)) == ["deadline", "start"]
    assert keys(reminders.from_event(make_event(receipts=[]), NOW)) == []
    assert keys(reminders.from_event(make_event(registration_deadline=None, start_date=None), NOW)) == []
    assert keys(reminders.from_opportunity(make_op(deadline=None), NOW)) == []


def test_past_dates_are_not_offered():
    late = datetime(2026, 12, 20, 19, 0, tzinfo=IST)
    assert keys(reminders.from_event(make_event(), late)) == ["start"]
    assert keys(reminders.from_opportunity(make_op(), datetime(2026, 12, 23, tzinfo=IST))) == []


def test_status_is_never_overstated(http, google):
    unverified = reminders.from_event(make_event(status=Status.unverified), NOW)
    event, _ = reminders.build(unverified, unverified.dates[0], now=NOW)
    assert "could not confirm that it is open" in event["description"] and "was open" not in event["description"]
    assert keys(reminders.from_event(make_event(status=Status.closed), NOW)) == ["start"]
    http.event.status = Status.cancelled
    connect(http)
    assert http.get("/api/calendar/options", params={"kind": "hackathon", "item_id": "ev1", "search_id": "s1"}).json()["dates"] == []
    assert add(http, date="own", own_date="2027-01-01").status_code == 409 and not google.calendars


def test_a_day_the_student_picked_says_so():
    s = reminders.from_event(make_event(receipts=[]), NOW)
    event, _ = reminders.build(s, reminders.own_date(s, date(2026, 12, 30), NOW), now=NOW)
    assert event["summary"] == "Reminder: Sample Hack" and event["start"] == {"date": "2026-12-30"}
    assert "You picked this day (30 Dec 2026)" in event["description"] and "not a date from the organiser" in event["description"]
    with pytest.raises(ValueError):
        reminders.own_date(s, date(2026, 12, 13), NOW)
    with pytest.raises(ValueError):
        reminders.own_date(s, date(2036, 1, 1), NOW)


def test_a_day_without_a_stated_time_stays_a_day():
    for stamp in ("2026-12-20T00:00+05:30", "2026-12-20T23:59+05:30", "2026-12-20"):
        ev = make_event(registration_deadline=stamp, receipts=[])
        ev.add_receipt("registration_deadline", "https://example.org/list", "fetch", "20 December", NOW, day_only=True)
        s = reminders.from_event(ev, NOW)
        event, at = reminders.build(s, s.dates[0], now=NOW)
        assert event["start"] == {"date": "2026-12-20"} and s.dates[0].when() == "20 Dec 2026"
        assert at == datetime(2026, 12, 19, 9, 0, tzinfo=IST)


def test_a_stated_midnight_is_the_start_of_that_day_not_the_end():
    s = reminders.from_event(make_event(registration_deadline="2026-12-20T00:00+05:30"), NOW)
    event, at = reminders.build(s, s.dates[0], now=NOW)
    assert event["end"]["dateTime"] == "2026-12-20T00:00:00+05:30" and s.dates[0].when() == "20 Dec 2026, 00:00 IST"
    assert at < datetime(2026, 12, 19, 0, 0, tzinfo=IST)
    noon = datetime(2026, 12, 20, 12, 0, tzinfo=IST)
    assert keys(reminders.from_event(make_event(registration_deadline="2026-12-20T00:00+05:30"), noon)) == ["start"]
    row = {"id": 1, "title": "Python Internship", "public_url": "x", "regnRequirements": {"end_regn_dt": "2026-12-20T00:00:00+05:30"}}
    assert not opp(row).deadline_day_only and opp({**row, "regnRequirements": {"end_regn_dt": "2026-12-20"}}).deadline_day_only


def opp(row: dict) -> Opportunity:
    return _unstop_row(row, "https://example.org/feed", NOW, "internship")


def test_each_deadline_is_called_what_it_is():
    dp = devpost.to_event({"title": "Sample Hack", "url": "https://sample.devpost.com/", "submission_period_dates": "Dec 1 - 22, 2026"},
                          api_url="https://example.org/dp", now=NOW, usd_inr=85)
    he, _ = hackerearth.to_event({"title": "Sample Challenge", "url": "https://www.hackerearth.com/challenges/hackathon/sample/",
                                  "status": "ONGOING", "start_utc_tz": "2026-12-01T00:00:00+00:00",
                                  "end_utc_tz": "2026-12-22T12:30:00+00:00"}, now=NOW)
    un, _ = unstop.to_event({"title": "Sample Hack", "public_url": "hackathons/x", "regnRequirements": {"end_regn_dt": "2026-12-20T18:30:00+05:30"}},
                            kind="hackathons", api_url="https://example.org/un", now=NOW, usd_inr=85)
    titles = [reminders.from_event(e, NOW).dates[0].title for e in (dp, he, un)]
    assert titles == ["Submissions close: Sample Hack", "Challenge ends: Sample Challenge", "Registration closes: Sample Hack"]
    assert reminders.from_event(dp, NOW).dates[0].at is None  # Devpost's list gives a day, no time
    listing = {"id": 1, "title": "Python Internship", "public_url": "x", "end_date": "2026-12-22T18:00:00+05:30"}
    assert opp(listing).deadline_is == "Listing ends"
    assert opp({**listing, "regnRequirements": {"end_regn_dt": "2026-12-20T18:00:00+05:30"}}).deadline_is == "Applications close"
    assert "deadline_is" not in opp(listing).model_dump() and "date_origins" not in dp.model_dump()


async def test_a_time_worked_out_from_a_countdown_is_called_approximate(settings, client):
    """Devfolio shows "Applications close in 17d:12h:7m": run the recorded pages through a search."""
    orch = Orchestrator(settings, client.store, client)
    profile = Profile(institution="Test College", year_of_study=3, team_size=3, interests=["Web"])
    sid = next(m["search_id"] for m in [m async for m in orch.run(profile)] if m["type"] == "results")
    counted = [e for e in orch.results.get(sid).events
               if (o := e.date_origins.get("registration_deadline")) and "devfolio" in o.receipt.url]
    assert counted
    for ev in counted:
        s = reminders.from_event(ev)
        fact = s.dates[0]
        text = reminders.build(s, fact)[0]["description"]
        assert fact.label == "Applications close" and ", about " in fact.when() and ", about " in text
        assert "The page shows a countdown, not a time" in text


def test_after_a_merge_a_date_is_credited_to_the_source_that_stated_it():
    # Unstop is kept and has no deadline; the other listing supplies it. Both have receipts about dates.
    a = make_event(id="a", sources=["unstop"], registration_deadline=None, receipts=["start_date"])
    b = make_event(id="b", sources=["reskilll"], start_date="2027-01-06", receipts=[])
    b.add_receipt("registration_deadline", "https://example.org/second", "fetch", "closes 20 Dec", NOW)
    facts = {d.key: d for d in reminders.from_event(merge(a, b), NOW).dates}
    assert facts["deadline"].source_url == "https://example.org/second"
    assert facts["start"].source_url == "https://example.org/list" and facts["start"].on == date(2027, 1, 5)
    # The kept listing's own deadline has no receipt: the other source's receipt must not vouch for it.
    c = make_event(id="c", sources=["unstop"], registration_deadline="2026-12-25T18:00+05:30", receipts=[])
    assert keys(reminders.from_event(merge(c, b), NOW)) == []


def test_the_notification_is_never_in_the_past():
    s = reminders.from_event(make_event(), NOW)
    closes = datetime(2026, 12, 20, 18, 30, tzinfo=IST)
    for hours, expect in ((200, True), (30, True), (5, True), (1.2, True), (0.4, False)):
        now = closes - timedelta(hours=hours)
        event, at = reminders.build(s, s.dates[0], lead_days=7, now=now)
        assert (at is not None and at > now) is expect and bool(event["reminders"]["overrides"]) is expect
