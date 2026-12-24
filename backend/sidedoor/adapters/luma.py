"""Luma. TinySearch finds hackathon event pages on luma.com and lu.ma; TinyFetch reads each page
(free) for its title, date and place. Luma event pages are server-rendered, so no Agent is needed."""

from __future__ import annotations

import asyncio
import re
import time
from datetime import date

from ..models import Mode, SourceState
from ..pipeline.dates import parse_datetime
from ..pipeline.text import career_sentences, clean, inr, parse_prize
from ..tinyfish import TinyFishError
from .base import Adapter, AdapterResult, SearchContext, fetch_pages, search_errors
from .common import add_receipts, make_event

_EVENT_URL = re.compile(r"^https?://(?:www\.)?(?:luma\.com|lu\.ma)/[A-Za-z0-9_-]{4,}$")
_SKIP = re.compile(r"/(discover|home|signin|calendar|user|explore|[a-z]{2}-[a-z]{2})$", re.I)  # last: locales
_DAY_LINE = re.compile(
    r"^(Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday),\s+([A-Z][a-z]+ \d{1,2}(?:, \d{4})?)", re.M)
_TIME_LINE = re.compile(r"^\d{1,2}:\d{2}\s*[AP]M\s*-\s*(?:([A-Z][a-z]{2} \d{1,2}),\s*)?\d{1,2}:\d{2}\s*[AP]M", re.M)
_YEAR = re.compile(r"\b20\d\d\b")
_WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
_HACK = re.compile(r"\b(hack|hackathon|buildathon|build night|codeathon|ideathon|jam)\b", re.I)


def queries(profile) -> list[str]:
    base = ["hackathon India", "hackathon Bengaluru", "hackathon Chennai"]
    if profile.interests:
        base.append(f"{profile.interests[0]} hackathon India")
    return base


def _day(weekday: str, text: str, now) -> date | None:
    """The day on a Luma page. Luma prints the year only when it is not the current one, and always
    the weekday, so "Saturday, February 7" read in December is the one that has passed. When the
    weekday fits no nearby year the day is not known, and nothing is guessed."""
    dt = parse_datetime(text, ref=now)
    if dt is None or _YEAR.search(text):
        return dt.date() if dt else None
    for year in (now.year, now.year + 1, now.year - 1):
        try:
            day = dt.date().replace(year=year)
        except ValueError:
            continue
        if _WEEKDAYS[day.weekday()] == weekday.lower():
            return day
    return None


def parse_page(text: str, title: str | None, now) -> dict | None:
    name = clean((title or "").replace("· Luma", "").strip(" ·"))
    if not name and (m := re.search(r"^#\s+(.+)$", text, re.M)):
        name = clean(m.group(1))
    if not name or not _HACK.search(name + " " + text[:600]):
        return None
    start = end = None
    top = text.split("\nAbout Event", 1)[0]  # below it are the host's own words, with other dates in them
    if m := _DAY_LINE.search(top):
        start = _day(m.group(1), m.group(2), now)
        tail = top[m.end(): m.end() + 120]
        if start and (t := _TIME_LINE.search(tail.strip())) and t.group(1):
            e = parse_datetime(f"{t.group(1)}, {start.year}", ref=now)
            end = e.date() if e else None
            if end and end < start:
                end = end.replace(year=end.year + 1)  # Dec 31 to Jan 1
    online = bool(re.search(r"\b(virtual|online|zoom|google meet)\b", text[:1500], re.I))
    place = None
    if m := re.search(r"^(.{3,60},\s*(?:India|Karnataka|Tamil Nadu|Maharashtra|Kerala|Telangana|Delhi))\s*$", text, re.M):
        place = clean(m.group(1))
    money = parse_prize(text[:8000], 85.0)
    return {"name": name, "start": start, "end": end or start, "online": online, "place": place,
            "money": money, "career": career_sentences(text[:6000])}


class LumaAdapter(Adapter):
    name = "luma"
    kind = "platform"
    home_url = "https://luma.com/discover"

    async def collect(self, ctx: SearchContext) -> AdapterResult:
        t0 = time.time()
        found: dict[str, str] = {}
        try:
            results = await asyncio.gather(*(
                ctx.client.search(q, search_id=ctx.search_id, source=self.name, include_domains="luma.com,lu.ma",
                                  location="IN", purpose="Find upcoming hackathon event pages on Luma")
                for q in queries(ctx.profile)), return_exceptions=True)
        except TinyFishError as exc:
            return AdapterResult([], self.report(SourceState.failed, method="search", reason=exc.code))
        for res in results:
            if isinstance(res, BaseException):
                continue
            for item in res:
                url = (item.get("url") or "").split("?")[0].rstrip("/")
                if _EVENT_URL.match(url) and not _SKIP.search(url):
                    found.setdefault(url, item.get("title") or "")
        urls = list(found)[:20]
        if not urls:
            return AdapterResult([], self.report(SourceState.failed, method="search",
                                                 reason=search_errors(results) or "no event pages found"))
        events = []
        read = await fetch_pages(ctx, urls, source=self.name)
        for url in urls:
            if (r := read.pages.get(url)) is None:
                continue
            info = parse_page(r.get("text") or "", r.get("title") or found.get(r["url"]), ctx.started_at)
            if not info:
                continue
            ev = make_event(
                source=self.name, name=info["name"], url=r["url"], now=ctx.started_at, source_url=r["url"],
                method="fetch", snippet=f"{info['name']} · {info['start'] or 'date not stated'}",
                start=info["start"], end=info["end"],
                mode=Mode.online if info["online"] else (Mode.onsite if info["place"] else Mode.unknown),
                venue=info["place"], region="India" if info["place"] or info["online"] else None,
                prize_pool=inr(info["money"]) if info["money"] else None,
                prize_pool_inr=info["money"], career_lines=info["career"], registration_url=r["url"],
                type="hackathon",
            )
            add_receipts(ev, r["url"], "fetch", ctx.started_at, mode=ev.mode, venue=ev.venue, prizes=ev.prize_pool)
            if info["start"]:
                ev.add_receipt("event_dates", r["url"], "fetch",
                               f"Starts {info['start']}" + (f", ends {info['end']}" if info["end"] != info["start"] else ""),
                               ctx.started_at)
            ctx.page_texts[ev.id] = (r.get("text") or "")[:20000]
            events.append(ev)
        state = read.state(events=len(events))
        missed = search_errors(results)
        if missed and state is SourceState.ok:
            state = SourceState.partial
        reason = "; ".join(r for r in (missed, read.note()) if r) or (None if events else "no hackathon pages found")
        return AdapterResult(events, self.report(state, method="search + fetch", events=len(events),
                                                 reason=reason, duration_s=round(time.time() - t0, 1)))
