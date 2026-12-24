"""Major League Hacking season page, read with TinyFetch (free). A community source; most events
are in North America, so the ranking marks on-site events abroad as high effort."""

from __future__ import annotations

import re
import time
from urllib.parse import parse_qs, urlparse

from ..models import Mode, SourceState
from ..pipeline.dates import now_ist, parse_range
from ..pipeline.text import clean
from ..tinyfish import TinyFishError
from .base import Adapter, AdapterResult, SearchContext, unread
from .common import add_receipts, make_event

_YEAR = re.compile(r"^###\s+(20\d\d)\s*$")
_NAME = re.compile(r"^####\s+(.+)$")
_DATES = re.compile(r"^[A-Z]{3}\s+\d{1,2}(\s*-\s*([A-Z]{3}\s+)?\d{1,2})?$")
_COUNTRY = {"IN": "India", "US": "United States", "CA": "Canada", "GB": "United Kingdom", "UK": "United Kingdom"}


def season_url(now=None) -> str:
    now = now or now_ist()
    season = now.year + 1 if now.month >= 8 else now.year
    return f"https://mlh.io/seasons/{season}/events"


def parse(text: str, links: list[str], now) -> list[dict]:
    by_name: dict[str, str] = {}
    for link in links or []:
        q = parse_qs(urlparse(link).query)
        if "utm_content" in q:
            by_name[q["utm_content"][0].strip().lower()] = link.split("?")[0]
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    out, year = [], None
    i = 0
    while i < len(lines):
        if m := _YEAR.match(lines[i]):
            year = int(m.group(1))
        elif m := _NAME.match(lines[i]):
            name = clean(m.group(1))
            dates = lines[i + 1] if i + 1 < len(lines) else ""
            place = lines[i + 2] if i + 2 < len(lines) else ""
            kind = lines[i + 3] if i + 3 < len(lines) else ""
            if _DATES.match(dates.upper()):
                start, end = parse_range(dates.title(), ref=now, default_year=year)
                cc = place.split(",")[-1].strip().upper() if "," in place else ""
                out.append({"name": name, "start": start, "end": end, "place": place, "dates_raw": dates,
                            "country": _COUNTRY.get(cc, cc or None), "kind": kind,
                            "url": by_name.get(name.lower())})
                i += 3
        i += 1
    return out


class MLHAdapter(Adapter):
    name = "mlh"
    kind = "community"
    home_url = "https://mlh.io"

    async def collect(self, ctx: SearchContext) -> AdapterResult:
        t0 = time.time()
        url = season_url(ctx.started_at)
        try:
            data = await ctx.client.fetch([url], search_id=ctx.search_id, source=self.name, links=True)
        except TinyFishError as exc:
            return AdapterResult([], self.report(SourceState.failed, method="fetch", reason=exc.code, url=url))
        if problem := unread(data):
            return AdapterResult([], self.report(problem[0], method="fetch", url=url, reason=problem[1]))
        r = data["results"][0]
        rows = parse(r.get("text") or "", r.get("links") or [], ctx.started_at)
        events = []
        for row in rows:
            kind = row["kind"].lower()
            mode = Mode.online if "digital" in kind else Mode.hybrid if "hybrid" in kind else Mode.onsite
            ev = make_event(
                source=self.name, name=row["name"], url=row["url"] or url, now=ctx.started_at,
                source_url=url, method="fetch", snippet=f"{row['name']} · {row['dates_raw']} · {row['place']}",
                start=row["start"], end=row["end"], mode=mode,
                venue=row["place"] or None, region=row["country"] or None,
                themes=[t for t in re.split(r"(?<=[a-z])(?=[A-Z])", row["kind"]) if t and t not in ("In-Person", "Digital", "Hybrid")],
                registration_url=row["url"],
                eligibility_text="MLH member event; check the event site for eligibility.",
            )
            ev.add_receipt("dates", url, "fetch", f"{row['dates_raw']} ({row['place']})", ctx.started_at)
            add_receipts(ev, url, "fetch", ctx.started_at, mode=ev.mode, venue=ev.venue)
            add_receipts(ev, url, "derived", ctx.started_at, eligibility_text=ev.eligibility_text)
            events.append(ev)
        state = SourceState.ok if events else SourceState.failed
        return AdapterResult(events, self.report(state, method="fetch", events=len(events), url=url,
                                                 reason=None if events else "no events found on the season page",
                                                 duration_s=round(time.time() - t0, 1)))
