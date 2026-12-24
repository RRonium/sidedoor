"""Google, as far as SideDoor uses it, for tests. Written from Google's reference documentation (not
recorded): no test signs in to, or writes to, a real account."""

from __future__ import annotations

import asyncio
import json
from urllib.parse import parse_qs, unquote

import httpx

from sidedoor.google_calendar import SCOPE

TOKEN = "ya29.secret-token"


class FakeGoogle(httpx.AsyncBaseTransport):
    def __init__(self) -> None:
        self.calendars: dict[str, dict[str, dict]] = {}
        self.requests: list[httpx.Request] = []
        self.token = {"access_token": TOKEN, "expires_in": 3599, "scope": SCOPE, "token_type": "Bearer"}
        self.revoked: list[str] = []
        self.fail: list[httpx.Response | Exception] = []  # served, in order, before anything else
        self.fail_events: list[httpx.Response | Exception] = []  # the same, for writing an event only
        self.delay = 0.0

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        await asyncio.sleep(self.delay)
        queue = self.fail or (self.fail_events if "/events" in request.url.path else [])
        if queue:
            bad = queue.pop(0)
            if isinstance(bad, Exception):
                raise bad
            return bad
        path = unquote(request.url.path)
        if request.url.host == "oauth2.googleapis.com":
            form = {k: v[0] for k, v in parse_qs(request.content.decode()).items()}
            if path == "/revoke":
                self.revoked.append(form["token"])
                return httpx.Response(200, json={})
            return httpx.Response(200, json=self.token)
        if request.headers.get("authorization") != f"Bearer {TOKEN}":
            return error(401, "authError")
        body = json.loads(request.content)
        parts = path.removeprefix("/calendar/v3/").split("/")
        if parts == ["calendars"]:
            cid = f"c{len(self.calendars)}made@group.calendar.google.com"
            self.calendars[cid] = {}
            return httpx.Response(200, json={"id": cid, **body})
        events = self.calendars.get(parts[1])
        if events is None:
            return error(404, "notFound")
        if request.method == "POST" and body["id"] in events:
            return error(409, "duplicate")
        events[body["id"]] = body
        return httpx.Response(200, json={**body, "htmlLink": f"https://www.google.com/calendar/event?eid={body['id']}"})


def error(status: int, reason: str) -> httpx.Response:
    return httpx.Response(status, json={"error": {"code": status, "message": "about student@example.edu",
                                                  "errors": [{"reason": reason, "message": "about student@example.edu"}]}})
