"""HackerEarth, through the public JSON feed its own browser extension reads (no login), read with
TinyFetch (free). It lists the challenges that are running or about to start: hackathons, company
hiring challenges and coding contests. SideDoor keeps the first two.

The feed states a title, a start and an end, a status and a short description. It does not state
prizes, team size, organiser or whether the event is online, so those stay "not stated"."""

from __future__ import annotations

import json
import time
from datetime import datetime

from ..models import SourceState
from ..pipeline.dates import IST
from ..pipeline.text import clean
from ..tinyfish import TinyFishError
from .base import Adapter, AdapterResult, SearchContext, unread
from .common import make_event

FEED = "https://www.hackerearth.com/chrome-extension/events/"
KINDS = {"hackathon": "hackathon", "hiring": "hiring challenge"}  # the category in a challenge's own URL
LIVE = {"ONGOING": "running now", "UPCOMING": "upcoming"}


def kind_of(url: str) -> str | None:
    """The category HackerEarth files a challenge under, from its URL
    (`/challenges/hackathon/<slug>/`, `/challenges/hiring/<slug>/`). None for anything else."""
    parts = [p for p in url.split("?")[0].split("/") if p]
    if "challenges" not in parts:
        return None
    i = parts.index("challenges")
    return KINDS.get(parts[i + 1].lower()) if len(parts) > i + 2 else None


def _when(value: object) -> datetime | None:
    try:
        dt = datetime.fromisoformat(str(value).strip())
    except ValueError:
        return None
    return dt.astimezone(IST) if dt.tzinfo else None  # a time without a zone is not a time we can state


def to_event(row: dict, *, now: datetime):
    title, url = clean(row.get("title") or ""), (row.get("url") or "").strip()
    kind = kind_of(url)
    if not title or not url.startswith("https://www.hackerearth.com/") or kind is None:
        return None, ""
    start, end = _when(row.get("start_utc_tz")), _when(row.get("end_utc_tz"))
    if end is None:
        return None, ""
    status = str(row.get("status") or "").upper()
    about = clean(row.get("description") or "").rstrip(". ")
    ev = make_event(
        source="hackerearth", name=title, url=url, now=now, source_url=FEED, method="fetch",
        snippet=f"{title} · {row.get('start_timestamp') or ''} to {row.get('end_timestamp') or ''} · {status}",
        start=start.date() if start else None, end=end.date(), deadline=end,
        type=kind, registration_url=(row.get("subscribe") or url).strip() or url,
        is_hiring_challenge=kind == "hiring challenge",
    )
    if status in LIVE:
        ev.feed_open = True
        ev.feed_note = f"HackerEarth's live feed, read in this search, lists this challenge as {LIVE[status]}."
    ev.add_receipt("dates", FEED, "fetch",
                   f"starts {row.get('start_timestamp') or start}; ends {row.get('end_timestamp') or end}", now,
                   deadline_is="Challenge ends")
    return ev, about


class HackerEarthAdapter(Adapter):
    name = "hackerearth"
    kind = "platform"
    home_url = "https://www.hackerearth.com/challenges/"

    async def collect(self, ctx: SearchContext) -> AdapterResult:
        t0 = time.time()
        try:
            # Live (ttl=0): events are shown as open on this feed's word, so it is read in this search.
            data = await ctx.client.fetch([FEED], search_id=ctx.search_id, source=self.name, per_url_timeout_ms=45000,
                                          ttl=0)
        except TinyFishError as exc:
            return AdapterResult([], self.report(SourceState.failed, method="fetch", reason=exc.code))
        result = next(iter(data.get("results") or []), None)
        try:
            body = json.loads((result or {}).get("text") or "")
        except ValueError:
            body = None
        rows = body.get("response") if isinstance(body, dict) else None
        if not isinstance(rows, list):
            state, reason = unread(data) or (SourceState.failed, "feed not readable")
            return AdapterResult([], self.report(state, method="fetch (JSON)", reason=reason,
                                                 duration_s=round(time.time() - t0, 1)))
        events, other = [], 0
        for row in rows:
            if not isinstance(row, dict):
                continue
            try:
                ev, about = to_event(row, now=ctx.started_at)
            except (AttributeError, KeyError, TypeError, ValueError):  # one odd row never costs the feed
                continue
            if ev is None:
                other += 1
                continue
            if about:
                ctx.page_texts[ev.id] = about
            events.append(ev)
        # An empty feed is a true answer (nothing is running), not a failure.
        note = f"{other} coding contest(s) or other listings left out" if other else None
        if not events:
            note = "no hackathon or hiring challenge is listed right now" + (f"; {note}" if note else "")
        return AdapterResult(events, self.report(SourceState.ok, method="fetch (JSON)", events=len(events), reason=note,
                                                 duration_s=round(time.time() - t0, 1)))
