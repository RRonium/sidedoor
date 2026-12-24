"""Every call SideDoor makes to Google, and nothing else.

This is the one module besides `tinyfish/client.py` allowed to open a connection. It exists because a
student's own calendar cannot be written through TinyFish. It never reads event or job data: it only
connects the account the student chose, creates SideDoor's own calendar in it, and writes the single
reminder they clicked.

The scope is `calendar.app.created`: SideDoor can make its own secondary calendar and manage events on
that calendar only. It cannot see the student's other calendars or events, their name or their email.
No refresh token is requested, so access ends by itself after about an hour.

Google's error bodies can quote account details, so they are never logged or passed on; errors carry
our own code and message."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import quote, urlencode

import httpx

from .config import Settings

log = logging.getLogger("sidedoor.google")

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
REVOKE_URL = "https://oauth2.googleapis.com/revoke"
CALENDAR_API = "https://www.googleapis.com/calendar/v3"
SCOPE = "https://www.googleapis.com/auth/calendar.app.created"
CALENDAR_NAME = "SideDoor"
_LINK_PREFIXES = ("https://www.google.com/calendar/", "https://calendar.google.com/")
_RATE_REASONS = {"rateLimitExceeded", "userRateLimitExceeded", "quotaExceeded", "calendarUsageLimitsExceeded"}


class GoogleError(Exception):
    """A failed call to Google. `message` is written for the student."""

    def __init__(self, status: int, code: str, message: str, *, retry_after: int | None = None) -> None:
        super().__init__(code)
        self.status, self.code, self.message, self.retry_after = status, code, message, retry_after


@dataclass(frozen=True)
class Token:
    access_token: str = field(repr=False)
    expires_in: int
    can_write: bool  # Google lets people untick permissions, so what was granted is always checked


class GoogleCalendar:
    def __init__(self, settings: Settings, *, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self.s = settings
        self._http = httpx.AsyncClient(transport=transport, follow_redirects=False,
                                       timeout=httpx.Timeout(settings.google_timeout_s))

    async def aclose(self) -> None:
        await self._http.aclose()

    # --- connecting ------------------------------------------------------------------------------
    def auth_url(self, *, state: str, challenge: str) -> str:
        return AUTH_URL + "?" + urlencode({
            "client_id": self.s.google_client_id, "redirect_uri": self.s.google_redirect_uri,
            "response_type": "code", "scope": SCOPE, "access_type": "online", "state": state,
            "code_challenge": challenge, "code_challenge_method": "S256",
        })

    async def exchange(self, code: str, verifier: str) -> Token:
        r = await self._send("POST", TOKEN_URL, data={
            "code": code, "client_id": self.s.google_client_id, "client_secret": self.s.google_client_secret,
            "redirect_uri": self.s.google_redirect_uri, "grant_type": "authorization_code", "code_verifier": verifier})
        body = _json(r)
        if r.status_code != 200 or not isinstance(body.get("access_token"), str):
            reason = body.get("error") if body.get("error") in ("invalid_grant", "invalid_client", "redirect_uri_mismatch",
                                                                "unauthorized_client") else "other"
            log.warning("google token exchange refused", extra={"status": r.status_code, "reason": reason})
            raise GoogleError(502, "google_connect_failed", "Google did not complete the connection. Try again.")
        try:
            expires_in = int(body.get("expires_in") or 0)
        except (TypeError, ValueError):
            expires_in = 0
        return Token(body["access_token"], expires_in, SCOPE in str(body.get("scope") or "").split())

    async def revoke(self, token: str) -> bool:
        """Withdraws the student's permission at Google. False when Google did not confirm it."""
        try:
            r = await self._send("POST", REVOKE_URL, data={"token": token})  # in the body: URLs end up in logs
        except GoogleError:
            return False
        return r.status_code == 200

    # --- the calendar ----------------------------------------------------------------------------
    async def create_calendar(self, token: str) -> str:
        r = await self._api("POST", "/calendars", token, {
            "summary": CALENDAR_NAME, "timeZone": "Asia/Kolkata",
            "description": "Reminders you added from SideDoor. Delete this calendar at any time."})
        calendar_id = _json(r).get("id")
        if not isinstance(calendar_id, str) or not calendar_id:
            raise GoogleError(502, "google_error", "Google did not create the calendar. Try again.")
        return calendar_id

    async def put_event(self, token: str, calendar_id: str, event: dict[str, Any]) -> tuple[bool, str | None]:
        """Adds one event, or updates it if this reminder was added before (the id is the same each
        time, so a second click or a retry never makes a duplicate). Returns (created, link)."""
        path = f"/calendars/{quote(calendar_id, safe='')}/events"
        r = await self._api("POST", path, token, event, allow=(409,))
        created = r.status_code != 409
        if not created:  # also brings back a reminder the student had deleted
            r = await self._api("PUT", f"{path}/{event['id']}", token, {**event, "status": "confirmed"})
        link = _json(r).get("htmlLink")
        return created, link if isinstance(link, str) and link.startswith(_LINK_PREFIXES) else None

    # --- plumbing --------------------------------------------------------------------------------
    async def _send(self, method: str, url: str, **kw: Any) -> httpx.Response:
        try:
            return await self._http.request(method, url, **kw)
        except httpx.TimeoutException:
            raise GoogleError(504, "google_timeout", "Google took too long to answer. Try again.") from None
        except httpx.HTTPError as exc:
            log.warning("google unreachable", extra={"error": type(exc).__name__})
            raise GoogleError(502, "google_unavailable", "Google could not be reached. Try again.") from None

    async def _api(self, method: str, path: str, token: str, body: dict[str, Any], *,
                   allow: tuple[int, ...] = ()) -> httpx.Response:
        r = await self._send(method, CALENDAR_API + path, json=body, headers={"Authorization": f"Bearer {token}"})
        if r.is_success or r.status_code in allow:
            return r
        reason = _reason(r)
        log.warning("google calendar call failed", extra={"status": r.status_code, "reason": reason})
        if r.status_code == 401:
            raise GoogleError(401, "google_session_expired", "Your Google connection has ended. Connect again.")
        if r.status_code == 404:
            raise GoogleError(404, "google_calendar_missing", "The SideDoor calendar was not found in this account.")
        if r.status_code == 429 or reason in _RATE_REASONS:
            raise GoogleError(429, "google_rate_limited", "Google is limiting requests. Try again in a minute.", retry_after=60)
        if reason == "accessNotConfigured":
            raise GoogleError(503, "google_not_enabled", "Google Calendar is not switched on for this SideDoor server.")
        if r.status_code == 403:
            raise GoogleError(403, "google_permission", "Google refused access to the calendar. Disconnect, then connect "
                                                        "again and allow the calendar permission.")
        if r.status_code >= 500:
            raise GoogleError(502, "google_unavailable", "Google Calendar is not answering properly. Try again.")
        raise GoogleError(502, "google_error", "Google did not accept the reminder.")


def _json(r: httpx.Response) -> dict[str, Any]:
    try:
        body = r.json()
    except ValueError:
        return {}
    return body if isinstance(body, dict) else {}


def _reason(r: httpx.Response) -> str:
    """Google's machine-readable reason. Letters only, so nothing personal can reach a log line."""
    err = _json(r).get("error")
    errors = err.get("errors") if isinstance(err, dict) else None
    first = errors[0] if isinstance(errors, list) and errors and isinstance(errors[0], dict) else {}
    reason = str(first.get("reason") or "")
    return reason if reason.isascii() and reason.isalpha() and len(reason) <= 60 else "other"
