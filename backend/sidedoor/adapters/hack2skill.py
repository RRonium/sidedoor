"""Hack2skill, through its public hackathon listing, read with TinyFetch (free; the page is
rendered in a real browser). The listing shows nine hackathons a page and SideDoor reads the first
page: name, free or paid, virtual / hybrid / in person, the day registration ends, and whether
registration is open. Prizes, team size and organiser are not on the listing, so they stay "not
stated".

The listing prints dates in the reader's time zone, and TinyFish's browser is not in India, so the
day shown can be one day earlier than the day in India. SideDoor keeps the day shown, which is
never the later of the two, and the receipt carries the page's own words."""

from __future__ import annotations

import re
import time
from datetime import datetime
from datetime import time as dtime

from ..models import Mode, SourceState
from ..pipeline.dates import IST
from ..pipeline.text import clean
from ..tinyfish import TinyFishError
from .base import Adapter, AdapterResult, SearchContext
from .common import add_receipts, make_event

LISTING = "https://hack2skill.com/hackathons-listing"
_KIND = re.compile(r"^(Free|Paid)\s*\|\s*(Virtual|Hybrid|In Person)$")
_DATE = re.compile(r"^[A-Za-z]{3},\s+([A-Za-z]{3})\s+(\d{1,2}),\s+(\d{4})\b")
_EVENT_LINK = re.compile(r"^https://hack2skill\.com/event/[^/?#]+/?$")
MODES = {"Virtual": Mode.online, "Hybrid": Mode.hybrid, "In Person": Mode.onsite}


def parse(text: str, links: list[str]) -> tuple[list[dict], str | None]:
    """Rows of the listing as `[{name, paid, mode, closes, closes_text, open, url}]`, each hackathon
    once. The page lists names in the text and addresses in its links, both in page order; they are
    paired by position, and only when there is exactly one address per name. Otherwise nothing is
    returned, with the reason: a wrong pairing would send a student to the wrong registration page."""
    lines = [ln.strip() for ln in (text or "").splitlines() if ln.strip()]
    rows: dict[str, dict] = {}
    for i, line in enumerate(lines):
        kind = _KIND.match(line)
        if not kind or i == 0:
            continue
        name = clean(lines[i - 1])
        after = lines[i + 1:i + 5]
        when = next((ln for ln in after if _DATE.match(ln)), None)
        state = next((ln for ln in after if ln in ("Register Now", "Registration Closed")), None)
        if not name or name in rows or when is None or state is None:
            continue
        m = _DATE.match(when)
        try:
            closes = datetime.strptime(f"{m.group(1)} {m.group(2)} {m.group(3)}", "%b %d %Y").date()
        except ValueError:
            continue
        rows[name] = {"name": name, "paid": kind.group(1) == "Paid", "mode": MODES[kind.group(2)], "closes": closes,
                      "closes_text": when, "open": state == "Register Now"}
    urls = list(dict.fromkeys(u.rstrip("/") + "/" for u in links or [] if _EVENT_LINK.match(u)))
    if not rows:
        return [], "no hackathon found on the listing"
    if len(urls) != len(rows):
        return [], f"the listing shows {len(rows)} hackathons but {len(urls)} event links, so they cannot be paired"
    return [{**row, "url": url} for row, url in zip(rows.values(), urls, strict=True)], None


class Hack2skillAdapter(Adapter):
    name = "hack2skill"
    kind = "platform"
    home_url = LISTING

    async def collect(self, ctx: SearchContext) -> AdapterResult:
        t0 = time.time()
        try:
            # Live (ttl=0): "Register Now" on this page is why an event is shown as open.
            data = await ctx.client.fetch([LISTING], search_id=ctx.search_id, source=self.name, links=True, ttl=0,
                                          per_url_timeout_ms=60000)
        except TinyFishError as exc:
            return AdapterResult([], self.report(SourceState.failed, method="fetch", reason=exc.code))
        page = next((r for r in data.get("results") or [] if r.get("text")), None)
        if page is None:
            reason = next((str(e.get("error")) for e in data.get("errors") or []), "empty page")
            return AdapterResult([], self.report(SourceState.failed, method="fetch", reason=reason))
        rows, problem = parse(page["text"], page.get("links") or [])
        if problem:
            return AdapterResult([], self.report(SourceState.failed, method="fetch", reason=problem,
                                                 duration_s=round(time.time() - t0, 1)))
        events, closed = [], 0
        for row in rows:
            if not row["open"]:
                closed += 1
                continue
            ev = make_event(
                source=self.name, name=row["name"], url=row["url"], now=ctx.started_at, source_url=LISTING, method="fetch",
                snippet=f"{row['name']} · {'Paid' if row['paid'] else 'Free'} · registrations end {row['closes_text']} · Register Now",
                deadline=datetime.combine(row["closes"], dtime(23, 59), tzinfo=IST), mode=row["mode"], is_paid=row["paid"], type="hackathon", registration_url=row["url"],
            )
            ev.feed_open = True
            ev.feed_note = "Hack2skill's listing, read in this search, shows \"Register Now\" for this hackathon."
            ev.add_receipt("registration_deadline", LISTING, "fetch",
                           f"Registrations Ends On: {row['closes_text']} (the page shows the day in its reader's time zone; "
                           "in India it can be the next day)", ctx.started_at, day_only=True)
            add_receipts(ev, LISTING, "fetch", ctx.started_at, mode=ev.mode, fee="Paid" if row["paid"] else None)
            events.append(ev)
        note = "first page of the listing (nine a page)" + (f"; {closed} already closed, left out" if closed else "")
        return AdapterResult(events, self.report(SourceState.ok, method="fetch", events=len(events), reason=note,
                                                 duration_s=round(time.time() - t0, 1)))
