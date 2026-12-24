"""College and community sites, discovered live with TinySearch and read with TinyFetch.

No site list is hardcoded: each search asks TinySearch for official college or community
hackathon pages, drops the platforms other adapters already cover and social media, then reads
the pages. Extraction is conservative: a page becomes an event only if it names a hackathon and
shows at least one date; every value is quoted from the page. Missing values stay 'not stated'."""

from __future__ import annotations

import asyncio
import re
import time
from urllib.parse import urlparse

from ..models import SourceState
from ..pipeline.dates import parse_deadline, parse_range
from ..pipeline.text import career_sentences, clean, inr, parse_prize
from .base import Adapter, AdapterResult, SearchContext, fetch_pages, search_errors
from .common import add_receipts, make_event, norm_mode

COVERED = ("unstop.com", "devfolio.co", "devpost.com", "luma.com", "lu.ma", "mlh.io", "mlh.com",
           "reskilll.com")
SOCIAL = ("instagram.com", "linkedin.com", "facebook.com", "x.com", "twitter.com", "youtube.com",
          "reddit.com", "quora.com", "medium.com", "t.me", "whatsapp.com")
AGGREGATOR_HINT = re.compile(r"\b(calendar|list of|top \d+|best hackathons|hackathons in india)\b", re.I)
_HACK = re.compile(r"\b(hackathon|buildathon|codeathon|ideathon|hack)\b", re.I)
_DEADLINE = re.compile(
    r"(last date|deadline|registrations? (?:close|closes|ends?|open till)|register by|apply by)[^\n]{0,20}?[:\-–]?\s*([^\n]{4,40})",
    re.I,
)
_DATES = re.compile(r"(?:dates?|when|event date|hackathon on|schedule)\s*[:\-–]\s*([^\n]{4,50})", re.I)
_ELIG = re.compile(r"[^\n]*\b(eligib\w*|open to|who can (?:participate|apply))\b[^\n]{0,200}", re.I)
_TEAM = re.compile(r"team(?:s)? (?:size|of)\D{0,12}(\d+)\s*(?:-|–|to)\s*(\d+)", re.I)


def queries(profile) -> list[str]:
    interest = profile.interests[0] if profile.interests else "technology"
    return [
        "college hackathon India 2027 registration open",
        f"{interest} hackathon India students registration",
        "techfest hackathon 2027 India engineering college",
    ]


def keep_url(url: str) -> bool:
    host = urlparse(url).netloc.lower()
    return bool(host) and not any(host == d or host.endswith("." + d) for d in COVERED + SOCIAL)


def extract(text: str, title: str | None, url: str, now) -> dict | None:
    head = text[:12000]
    name = clean((title or "").split("|")[0].split(" - ")[0])
    if m := re.search(r"^#\s+(.+)$", head, re.M):
        heading = clean(m.group(1))
        if _HACK.search(heading) and len(heading) < 90:
            name = heading
    if not name or not _HACK.search(name) or AGGREGATOR_HINT.search(name):
        return None
    deadline_raw = deadline = None
    if m := _DEADLINE.search(head):
        deadline_raw = clean(m.group(0))
        deadline = parse_deadline(m.group(2), ref=now)
    start = end = None
    dates_raw = None
    if m := _DATES.search(head):
        dates_raw = clean(m.group(0))
        start, end = parse_range(m.group(1), ref=now)
    if not (deadline or start):
        return None
    elig = None
    if m := _ELIG.search(head):
        elig = clean(m.group(0))[:240]
    team = f"{m.group(1)}-{m.group(2)}" if (m := _TEAM.search(head)) else None
    money = parse_prize(head, 85.0)
    return {"name": name, "deadline": deadline, "deadline_raw": deadline_raw, "start": start, "end": end,
            "dates_raw": dates_raw, "eligibility": elig, "team": team, "money": money,
            "mode": norm_mode(head[:3000]), "career": career_sentences(head)}

_CLOCK = re.compile(r"\d{1,2}[:.]\d{2}\b(?!\.?\d)|\d\s*[ap]\.?m\b|midnight|noon", re.I)  # a time of day is stated


class CollegeSitesAdapter(Adapter):
    name = "college"
    kind = "college"
    home_url = "https://www.tinyfish.ai"

    def __init__(self, max_pages: int = 10) -> None:
        self.max_pages = max_pages

    async def collect(self, ctx: SearchContext) -> AdapterResult:
        t0 = time.time()
        results = await asyncio.gather(*(
            ctx.client.search(q, search_id=ctx.search_id, source=self.name, location="IN",
                              purpose="Find official college or community pages for upcoming student hackathons in India")
            for q in queries(ctx.profile)), return_exceptions=True)
        candidates: dict[str, str] = {}
        for res in results:
            if isinstance(res, BaseException):
                continue
            for item in res:
                url = item.get("url") or ""
                if keep_url(url) and not AGGREGATOR_HINT.search(item.get("title") or ""):
                    candidates.setdefault(url, item.get("title") or "")
        urls = list(candidates)[: self.max_pages]
        if not urls:
            return AdapterResult([], self.report(SourceState.failed, method="search", reason=search_errors(results) or "no candidate pages"))
        events, sites = [], set()
        read = await fetch_pages(ctx, urls, source=self.name)
        for url in urls:
            if (r := read.pages.get(url)) is None:
                continue
            info = extract(r.get("text") or "", r.get("title") or candidates.get(r["url"]), r["url"], ctx.started_at)
            if not info:
                continue
            host = urlparse(r["url"]).netloc
            sites.add(host)
            ev = make_event(
                source=self.name, name=info["name"], url=r["url"], now=ctx.started_at, source_url=r["url"],
                method="fetch", snippet=info["deadline_raw"] or info["dates_raw"] or info["name"],
                start=info["start"], end=info["end"], deadline=info["deadline"], mode=info["mode"],
                eligibility_text=info["eligibility"], team_size=info["team"],
                prize_pool=inr(info["money"]) if info["money"] else None,
                prize_pool_inr=info["money"], career_lines=info["career"],
                registration_url=r["url"], organiser=host, region="India",
            )
            add_receipts(ev, r["url"], "fetch", ctx.started_at, mode=ev.mode, team_size=ev.team_size,
                         prizes=ev.prize_pool)
            # The organiser shown is the site the page is on, not a name read from it.
            add_receipts(ev, r["url"], "derived", ctx.started_at, organiser=ev.organiser)
            if info["deadline_raw"]:
                ev.add_receipt("registration_deadline", r["url"], "fetch", info["deadline_raw"], ctx.started_at,
                               day_only=not _CLOCK.search(info["deadline_raw"]))
            if info["start"]:
                ev.add_receipt("event_dates", r["url"], "fetch", info["dates_raw"], ctx.started_at)
            if info["eligibility"]:
                ev.add_receipt("eligibility_text", r["url"], "fetch", info["eligibility"], ctx.started_at)
            ctx.page_texts[ev.id] = (r.get("text") or "")[:20000]
            events.append(ev)
        state = read.state(events=len(events))
        missed = search_errors(results)
        if state is SourceState.ok and missed:
            state = SourceState.partial
        found = f"{len(sites)} site(s): {', '.join(sorted(sites))[:160]}" if sites else "no dated hackathon pages"
        return AdapterResult(events, self.report(
            state, method="search + fetch", events=len(events),
            reason="; ".join(r for r in (found, missed, read.note()) if r),
            duration_s=round(time.time() - t0, 1)))
