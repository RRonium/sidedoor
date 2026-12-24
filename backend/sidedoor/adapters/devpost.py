"""Devpost, through its public hackathon listing JSON, read with TinyFetch (free).
A community source: 147 open or upcoming hackathons on 14 Dec 2026, nine per page."""

from __future__ import annotations

import html
import json
import re
import time
from datetime import datetime
from datetime import time as dtime

from ..models import Mode, SourceState
from ..pipeline.dates import IST, parse_range
from ..pipeline.text import clean, parse_money
from ..tinyfish import TinyFishError
from .base import Adapter, AdapterResult, SearchContext, unread
from .common import add_receipts, make_event

API = "https://devpost.com/api/hackathons?status[]=upcoming&status[]=open&page={page}"


def to_event(h: dict, *, api_url: str, now, usd_inr: float):
    title, url = (h.get("title") or "").strip(), h.get("url")
    if not title or not url:
        return None
    start, end = parse_range(h.get("submission_period_dates"), ref=now)
    loc = ((h.get("displayed_location") or {}).get("location") or "").strip()
    online = loc.lower() == "online"
    prize_text = clean(html.unescape(re.sub(r"<[^>]+>", "", h.get("prize_amount") or "")))
    money, _ = parse_money(prize_text, usd_inr)
    deadline = datetime.combine(end, dtime(23, 59), tzinfo=IST) if end else None
    ev = make_event(
        source="devpost", name=title, url=url, now=now, source_url=api_url, method="fetch",
        snippet=f"{title} · {h.get('submission_period_dates')} · {loc}",
        start=start, end=end, deadline=deadline,
        organiser=h.get("organization_name") or None,
        type="invite-only" if h.get("invite_only") else "hackathon",
        mode=Mode.online if online else (Mode.onsite if loc else Mode.unknown),
        venue=None if online else loc or None,
        region=None if online else (loc.split(",")[-1].strip() if loc else None),
        eligibility_text=(h.get("eligibility_requirement_invite_only_description") or None),
        prize_pool=prize_text or None, prize_pool_inr=money,
        prize_lines=[f"Prizes: {prize_text}"] if prize_text else [],
        themes=[t.get("name") for t in (h.get("themes") or []) if t.get("name")],
        registration_url=url, register_count=h.get("registrations_count"),
    )
    if h.get("open_state") == "open":
        ev.feed_open = True
        ev.feed_note = "Devpost's live feed, read in this search, lists this hackathon as open."
    add_receipts(ev, api_url, "fetch", now, organiser=ev.organiser, mode=ev.mode, venue=ev.venue,
                 prizes=ev.prize_pool, register_count=ev.register_count, eligibility_text=ev.eligibility_text)
    if h.get("submission_period_dates"):
        ev.add_receipt("dates", api_url, "fetch", f"submission period: {h['submission_period_dates']}", now,
                       deadline_is="Submissions close", day_only=True)
    return ev


class DevpostAdapter(Adapter):
    name = "devpost"
    kind = "community"
    home_url = "https://devpost.com/hackathons"

    def __init__(self, pages: int = 4) -> None:
        self.pages = pages

    async def collect(self, ctx: SearchContext) -> AdapterResult:
        t0 = time.time()
        urls = [API.format(page=p) for p in range(1, self.pages + 1)]
        try:
            # Live (ttl=0): events are shown as open on this feed's word, so it is read in this search.
            data = await ctx.client.fetch(urls, search_id=ctx.search_id, source=self.name, per_url_timeout_ms=45000,
                                          ttl=0)
        except TinyFishError as exc:
            return AdapterResult([], self.report(SourceState.failed, method="fetch", reason=exc.code))
        events, seen = [], set()
        pages_read = 0
        for r in data["results"]:
            try:
                body = json.loads(r.get("text") or "{}")
            except ValueError:
                continue
            rows = body.get("hackathons") if isinstance(body, dict) else None
            pages_read += isinstance(rows, list)
            for h in rows if isinstance(rows, list) else []:
                if not isinstance(h, dict) or h.get("id") in seen:
                    continue
                seen.add(h.get("id"))
                try:
                    ev = to_event(h, api_url=r["url"], now=ctx.started_at, usd_inr=ctx.settings_usd_inr)
                except (AttributeError, KeyError, TypeError, ValueError):  # one odd row never costs the feed
                    continue
                if ev:
                    events.append(ev)
        problem = unread(data)
        missing = len(urls) - pages_read
        state = problem[0] if problem else SourceState.failed if not pages_read else \
            SourceState.partial if missing else SourceState.ok
        codes = ", ".join(dict.fromkeys(str(e.get("error")) for e in data["errors"])) or "not the feed's JSON"
        reason = problem[1] if problem else f"{missing} of {len(urls)} pages not read ({codes})" if missing else \
            None if events else "no hackathon is listed right now"
        return AdapterResult(events, self.report(state, method="fetch (JSON)", events=len(events),
                                                 reason=reason,
                                                 duration_s=round(time.time() - t0, 1)))
