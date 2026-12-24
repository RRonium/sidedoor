"""Google Calendar reminders. Optional: without GOOGLE_* settings the web app hides the feature.

  GET  /api/calendar/status       is it available here, is this browser connected
  GET  /api/calendar/connect      opened in a pop-up: sends the student to Google
  GET  /api/calendar/callback     Google sends them back here; the pop-up tells the app and closes
  POST /api/calendar/disconnect   forgets the connection and withdraws the permission at Google
  GET  /api/calendar/options      which dates SideDoor read for one hackathon or internship
  POST /api/calendar/reminders    adds one reminder, for one click

The access token is held in this process's memory only, for at most the hour Google gives it, under a
random id in an HttpOnly cookie. It is never written to disk, logged or sent to the browser. A restart
forgets it and the student connects again. Dates and titles come from the server's own search results,
never from the request."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import logging
import secrets
import time
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Literal
from urllib.parse import urlsplit

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from pydantic import BaseModel, Field

from ..config import Settings
from ..google_calendar import GoogleCalendar, GoogleError
from ..obs import Metrics
from ..pipeline import reminders
from .errors import ApiError

SESSION_COOKIE, FLOW_COOKIE = "sd_gcal", "sd_gcal_flow"
COOKIE_PATH = "/api/calendar"
FLOW_TTL_S = 600
MAX_FLOWS, MAX_SESSIONS = 500, 1000
Kind = Literal["hackathon", "internship"]


@dataclass
class Flow:
    verifier: str = field(repr=False)
    browser: str = field(repr=False)  # must match the flow cookie: the answer belongs to who asked
    expires: float
    replaces: str | None = field(default=None, repr=False)  # the connection this one takes over from


@dataclass
class Session:
    token: str = field(repr=False)
    expires: float
    calendar_id: str | None = None
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)  # one Google change at a time per connection


class Expiring:
    """A small in-memory map. Each entry is dropped the moment it expires, whether or not anyone asks
    for it again, and the oldest goes first once it is full. An entry that leaves takes its timer with
    it: a timer left running would keep the entry, and the token in it, in memory."""

    def __init__(self, limit: int) -> None:
        self.limit = limit
        self._items: OrderedDict[str, tuple[Any, asyncio.TimerHandle]] = OrderedDict()

    def __len__(self) -> int:
        return len(self._items)

    def __contains__(self, key: str) -> bool:
        return key in self._items

    def put(self, key: str, value: Any) -> None:
        self.pop(key)
        wait = max(0.0, value.expires - time.monotonic())
        self._items[key] = value, asyncio.get_running_loop().call_later(wait, self.pop, key)
        while len(self._items) > self.limit:
            self.pop(next(iter(self._items)))

    def pop(self, key: str | None) -> Any:
        value, timer = self._items.pop(key, (None, None)) if key else (None, None)
        if timer:
            timer.cancel()
        return value

    def live(self, key: str | None) -> Any:
        value = self._items[key][0] if key in self._items else None
        if value is not None and value.expires <= time.monotonic():
            self.pop(key)
            return None
        return value


class ReminderBody(BaseModel):
    kind: Kind
    item_id: str = Field(min_length=1, max_length=100)
    search_id: str | None = Field(default=None, max_length=100)
    date: reminders.DateKey
    own_date: date | None = None
    lead_days: Literal[1, 3, 7] = 1
    # The browser remembers which calendar is SideDoor's, so the next visit does not make another.
    # Only a secondary calendar's address is accepted, never "primary" or a person's address.
    calendar_id: str | None = Field(default=None, max_length=200, pattern=r"^[A-Za-z0-9_-]+@group\.calendar\.google\.com$")


class HideOAuthQuery(logging.Filter):
    """uvicorn's access log prints full URLs. Google's answer carries a one-time code in its query,
    so that query is cut from the line."""

    def filter(self, record: logging.LogRecord) -> bool:
        args = record.args
        if isinstance(args, tuple) and len(args) >= 3 and str(args[2]).startswith(f"{COOKIE_PATH}/callback"):
            record.args = (*args[:2], f"{COOKIE_PATH}/callback", *args[3:])
        return True


_hide_oauth_query = HideOAuthQuery()

RESULTS = {
    "connected": "Google Calendar is connected. You can close this window.",
    "declined": "Nothing was connected. You can close this window.",
    "no_permission": "The calendar permission was not allowed, so nothing was connected. You can close this window.",
    "expired": "This sign-in took too long or was started elsewhere. Close this window and try again.",
    "failed": "Google did not complete the connection. Close this window and try again.",
}


def _result_page(result: str) -> HTMLResponse:
    """Tells the app how it went, then closes. BroadcastChannel rather than window.opener, because
    Google's pages may cut the link between the two windows."""
    nonce = secrets.token_urlsafe(16)
    html = (f'<!doctype html><html lang="en"><meta charset="utf-8"><title>SideDoor</title>'
            f'<body style="font:16px system-ui,sans-serif;margin:48px"><p>{RESULTS[result]}</p>'
            f'<script nonce="{nonce}">try{{new BroadcastChannel("sidedoor-calendar").postMessage({json.dumps(result)})}}catch(e){{}}'
            f'setTimeout(function(){{window.close()}},{300 if result == "connected" else 2500})</script></body></html>')
    return HTMLResponse(html, headers={
        "Content-Security-Policy": f"default-src 'none'; script-src 'nonce-{nonce}'; style-src 'unsafe-inline'; frame-ancestors 'none'"})


def router(settings: Settings, google: GoogleCalendar, find: Callable[[Kind, str, str | None], reminders.Subject | None],
           metrics: Metrics) -> APIRouter:
    api = APIRouter(prefix="/api/calendar")
    flows, sessions = Expiring(MAX_FLOWS), Expiring(MAX_SESSIONS)
    secure = settings.google_redirect_uri.startswith("https://")
    parts = urlsplit(settings.google_redirect_uri)
    origin = f"{parts.scheme}://{parts.netloc}"
    logging.getLogger("uvicorn.access").addFilter(_hide_oauth_query)

    def need_available() -> None:
        if not settings.has_google:
            raise ApiError(503, "calendar_unavailable", "Google Calendar is not set up on this SideDoor server.")

    def need_own_page(request: Request) -> None:
        # Another site can make a browser send a form, but not this header.
        if request.headers.get("x-requested-with") != "sidedoor":
            raise ApiError(403, "forbidden", "This request must come from SideDoor.")

    def subject_for(kind: Kind, item_id: str, search_id: str | None) -> reminders.Subject:
        subject = find(kind, item_id, search_id)
        if subject is None:
            raise ApiError(404, "not_found", "SideDoor no longer holds this result. Run the search again, then add the reminder.")
        return subject

    async def write(session: Session, event: dict) -> tuple[bool, str | None]:
        if session.calendar_id is None:  # kept at once: a failure after this must not make a second one
            session.calendar_id = await google.create_calendar(session.token)
        return await google.put_event(session.token, session.calendar_id, event)

    @api.get("/status")
    async def status(request: Request):
        s = sessions.live(request.cookies.get(SESSION_COOKIE)) if settings.has_google else None
        return {"available": settings.has_google, "connected": s is not None,
                "expires_in_s": max(0, int(s.expires - time.monotonic())) if s else None,
                "origin": origin if settings.has_google else None}

    @api.get("/connect")
    async def connect(request: Request):
        need_available()
        state, verifier, browser = (secrets.token_urlsafe(32) for _ in range(3))
        verifier += secrets.token_urlsafe(16)  # PKCE asks for 43 to 128 characters
        flows.put(state, Flow(verifier, browser, time.monotonic() + FLOW_TTL_S,
                              # Known here only: the Strict session cookie is not sent on Google's redirect.
                              replaces=request.cookies.get(SESSION_COOKIE)))
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
        resp = RedirectResponse(google.auth_url(state=state, challenge=challenge), status_code=302)
        # Lax: the browser must send it when Google redirects back.
        resp.set_cookie(FLOW_COOKIE, browser, max_age=FLOW_TTL_S, path=COOKIE_PATH, httponly=True, secure=secure, samesite="lax")
        return resp

    @api.get("/callback", include_in_schema=False)
    async def callback(request: Request, state: str = "", code: str = "", error: str = ""):
        need_available()

        def finish(result: str) -> HTMLResponse:
            metrics.inc(f"calendar_connect_{result}")
            page = _result_page(result)
            page.delete_cookie(FLOW_COOKIE, path=COOKIE_PATH, httponly=True, secure=secure, samesite="lax")
            return page

        flow = flows.live(state)
        if flow is None or not secrets.compare_digest(flow.browser.encode(), request.cookies.get(FLOW_COOKIE, "").encode()):
            return finish("expired")
        flows.pop(state)  # one use
        if error or not code:
            return finish("declined" if error == "access_denied" else "failed")
        try:
            token = await google.exchange(code, flow.verifier)
        except GoogleError:
            return finish("failed")
        if not token.can_write:
            await google.revoke(token.access_token)
            return finish("no_permission")
        lifetime = token.expires_in - 60
        if lifetime <= 0:
            return finish("failed")
        sessions.pop(flow.replaces)
        sid = secrets.token_urlsafe(32)
        sessions.put(sid, Session(token.access_token, time.monotonic() + lifetime))
        page = finish("connected")
        page.set_cookie(SESSION_COOKIE, sid, max_age=lifetime, path=COOKIE_PATH, httponly=True, secure=secure, samesite="strict")
        return page

    @api.post("/disconnect")
    async def disconnect(request: Request):
        need_own_page(request)
        sid = request.cookies.get(SESSION_COOKIE)
        s = sessions.live(sid)
        sessions.pop(sid)  # forgotten here whatever Google answers
        revoked = False
        if s:
            async with s.lock:  # let a reminder that is being written finish first
                revoked = await google.revoke(s.token)
        resp = JSONResponse({"connected": False, "revoked": revoked})
        resp.delete_cookie(SESSION_COOKIE, path=COOKIE_PATH, httponly=True, secure=secure, samesite="strict")
        return resp

    @api.get("/options")
    async def options(kind: Kind, item_id: str, search_id: str | None = None):
        need_available()
        s = subject_for(kind, item_id, search_id)
        return {"dates": [] if s.blocked else [d.public() for d in s.dates], "note": s.note, "blocked": s.blocked}

    @api.post("/reminders")
    async def add(body: ReminderBody, request: Request):
        need_available()
        need_own_page(request)
        sid = request.cookies.get(SESSION_COOKIE)
        session: Session | None = sessions.live(sid)
        if session is None:
            raise ApiError(401, "google_session_expired", "Connect your Google account first.")
        subject = subject_for(body.kind, body.item_id, body.search_id)
        if subject.blocked:
            raise ApiError(409, "no_reminder", subject.blocked)
        if body.date == "own":
            if body.own_date is None:
                raise ApiError(422, "invalid_input", "Pick a day for the reminder.")
            try:
                fact = reminders.own_date(subject, body.own_date)
            except ValueError as exc:
                raise ApiError(422, "invalid_input", str(exc)) from None
        elif (fact := next((d for d in subject.dates if d.key == body.date), None)) is None:
            raise ApiError(409, "no_date", "SideDoor has no upcoming date from the source for this. Pick a day yourself.")
        event, notify_at = reminders.build(subject, fact, lead_days=body.lead_days)
        try:
            async with session.lock:
                if sessions.live(sid) is not session:  # disconnected while this click waited
                    raise GoogleError(401, "google_session_expired", "Connect your Google account first.")
                known = session.calendar_id = session.calendar_id or body.calendar_id
                try:
                    created, link = await write(session, event)
                except GoogleError as exc:
                    # The remembered calendar was deleted, or belongs to another account: make one.
                    if not known or exc.code not in ("google_calendar_missing", "google_permission"):
                        raise
                    session.calendar_id = None
                    created, link = await write(session, event)
        except GoogleError as exc:
            metrics.inc("calendar_reminder_failed")
            if exc.code == "google_session_expired":
                sessions.pop(sid)
            # The browser keeps the calendar's id even now, or the next connection would make another.
            raise ApiError(exc.status, exc.code, exc.message, retry_after=exc.retry_after,
                           calendar_id=session.calendar_id) from None
        metrics.inc("calendar_reminders")
        return {"created": created, "title": event["summary"], "when": fact.when(), "date": fact.on.isoformat(),
                "own_date": fact.key == "own", "notify_at": notify_at.isoformat() if notify_at else None,
                "link": link, "calendar_id": session.calendar_id}

    return api
