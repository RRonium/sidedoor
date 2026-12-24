"""Unstop, through its public JSON listing, read with TinyFetch (free).

Two feeds: `hackathons` and `hiring-challenges`. The second is how SideDoor finds hackathons and
competitions that exist to hire; its prizes carry structured pre-placement flags. Live on
14 Dec 2026 the feeds held 205 open hackathons and 42 open hiring challenges."""

from __future__ import annotations

import contextlib
import json
import logging
import time

from ..models import Mode, SourceState
from ..pipeline.dates import parse_datetime, parse_deadline, states_time
from ..pipeline.prep import html_to_doc
from ..pipeline.text import career_sentences, inr, parse_money, strip_html
from ..tinyfish import TinyFishError, is_block
from .base import Adapter, AdapterResult, SearchContext
from .common import add_receipts, make_event

API = "https://unstop.com/api/public/opportunity/search-result?opportunity={kind}&per_page={n}&oppstatus=open&page={page}"
PER_PAGE = 100
EXTRA_PAGES = 2  # read only when the first pages come back full
SITE = "https://unstop.com/"
log = logging.getLogger("sidedoor.adapters")
_MODE = {"online": Mode.online, "offline": Mode.onsite, "hybrid": Mode.hybrid}


def _rows(text: str | None) -> list | None:
    """The listing rows of one feed page, or None when the page is not the JSON we expect."""
    try:
        body = json.loads(text or "")
    except ValueError:
        return None
    page = body.get("data") if isinstance(body, dict) else None
    rows = page.get("data") if isinstance(page, dict) else None
    return rows if isinstance(rows, list) else None


def feed_urls(hackathon_pages: int = 2) -> list[tuple[str, str]]:
    urls = [("hackathons", API.format(kind="hackathons", n=PER_PAGE, page=p)) for p in range(1, hackathon_pages + 1)]
    urls.append(("hiring-challenges", API.format(kind="hiring-challenges", n=50, page=1)))
    return urls


def prize_lines(prizes: list[dict] | None) -> tuple[list[str], float | None]:
    lines: list[str] = []
    total = 0.0
    for p in prizes or []:
        parts = [str(p.get("rank") or "Prize").strip()]
        cash = p.get("cash")
        if cash:
            parts.append(inr(cash) if (p.get("currencyCode") or "INR") == "INR" else f"{cash} {p.get('currencyCode')}")
            if (p.get("currencyCode") or "INR") == "INR":
                total += float(cash)
        if p.get("others"):
            parts.append(str(p["others"]).strip())
        flags = []
        if p.get("pre_placement_opportunity"):
            flags.append("pre-placement opportunity")
        if p.get("pre_placement_internship"):
            flags.append("pre-placement internship")
        line = ": ".join([parts[0], " + ".join(parts[1:])]) if len(parts) > 1 else parts[0]
        if flags:
            line += f" [{' and '.join(flags)} flagged by Unstop]"
        lines.append(line)
    return list(dict.fromkeys(lines)), (total or None)


def to_event(o: dict, *, kind: str, api_url: str, now, usd_inr: float):
    title = (o.get("title") or "").strip()
    public = o.get("public_url") or ""
    if not title or not public:
        return None, ""
    url = SITE + public.lstrip("/")
    regn = o.get("regnRequirements") or {}
    deadline = parse_deadline(regn.get("end_regn_dt"), ref=now)
    end = parse_datetime(o.get("end_date"), ref=now)
    lines, total = prize_lines(o.get("prizes"))
    others_money, _ = parse_money(" ".join(lines), usd_inr)
    elig_names = [f.get("name") for f in (o.get("filters") or []) if f.get("type") == "eligible" and f.get("name")]
    addr = o.get("address_with_country_logo") or {}
    venue = ", ".join(x for x in (addr.get("city"), addr.get("state")) if isinstance(x, str) and x) or None
    country = addr.get("country")
    country = country.get("name") if isinstance(country, dict) else country
    details = strip_html(o.get("details"))
    themes = [w.get("name") for w in (o.get("workfunction") or []) if w.get("name")]
    themes += [s.get("skill_name") or s.get("skill") for s in (o.get("required_skills") or [])][:6]
    lo, hi = regn.get("min_team_size"), regn.get("max_team_size")
    org = (o.get("organisation") or {}).get("name")
    otype = o.get("type") or "hackathons"
    ev = make_event(
        source="unstop", name=title, url=url, now=now, source_url=api_url, method="fetch",
        snippet=json.dumps({"title": title, "end_regn_dt": regn.get("end_regn_dt"), "region": o.get("region")})[:300],
        end=end, deadline=deadline,
        organiser=org,
        type={"hackathons": "hackathon", "competitions": "competition", "workshops": "workshop",
              "quizzes": "competition"}.get(otype, "other"),
        mode=_MODE.get((o.get("region") or "").lower(), Mode.unknown),
        venue=venue, region="India" if country in (None, "", "India") else str(country),
        eligibility_text="; ".join(elig_names) or None,
        team_size=f"{lo}-{hi}" if lo and hi else None,
        fee="Unstop marks this listing as paid" if o.get("isPaid") else "not stated",
        prize_pool=inr(total) if total else None,
        prize_pool_inr=total or others_money,
        prize_lines=lines,
        career_lines=career_sentences(details),
        themes=[t for t in themes if t],
        registration_url=url,
        register_count=o.get("registerCount"),
        is_hiring_challenge=(kind == "hiring-challenges"),
        is_paid=bool(o.get("isPaid")),
    )
    if o.get("regn_open") in (1, True, "1") and str(o.get("status") or "").upper() == "LIVE":
        ev.feed_open = True
        ev.feed_note = "Unstop's live feed, read in this search, lists registration as open (regn_open=1, status=LIVE)."
    if deadline:
        ev.add_receipt("registration_deadline", api_url, "fetch", f"end_regn_dt: {regn.get('end_regn_dt')}", now,
                       day_only=not states_time(str(regn.get("end_regn_dt"))))
    if end:
        ev.add_receipt("end_date", api_url, "fetch", f"end_date: {o.get('end_date')}", now)
    if lines:
        ev.add_receipt("prizes", api_url, "fetch", " | ".join(lines)[:400], now)
    if elig_names:
        ev.add_receipt("eligibility_text", api_url, "fetch", "eligible: " + ", ".join(elig_names), now)
    add_receipts(ev, api_url, "fetch", now, organiser=ev.organiser, mode=ev.mode, venue=ev.venue,
                 team_size=ev.team_size, fee="marked as paid" if o.get("isPaid") else None,
                 register_count=ev.register_count, prizes=None if lines else ev.prize_pool)
    if kind == "hiring-challenges":
        ev.add_receipt("door", api_url, "fetch", "Listed in Unstop's hiring-challenges feed", now)
    return ev, details


class UnstopAdapter(Adapter):
    name = "unstop"
    kind = "platform"
    home_url = "https://unstop.com/hackathons"

    async def collect(self, ctx: SearchContext) -> AdapterResult:
        t0 = time.time()
        feeds = feed_urls()
        events, seen, failures = [], set(), []
        causes: list[str] = []
        full_pages = 0

        async def read(batch: list[tuple[str, str]]) -> None:
            """Reads feed pages live (ttl=0): an event is shown as open on this feed's word, so the
            feed must be read in this search, never served from a cache."""
            nonlocal full_pages
            data = await ctx.client.fetch([u for _, u in batch], search_id=ctx.search_id, source=self.name,
                                          fmt="markdown", per_url_timeout_ms=60000, ttl=0)
            by_url = {r.get("url"): r for r in data["results"]}
            errors = {e.get("url"): str(e.get("error")) for e in data["errors"]}
            for kind, url in batch:
                rows = _rows((by_url.get(url) or {}).get("text"))
                if rows is None:
                    failures.append(kind)
                    causes.append(errors.get(url) or "not the feed's JSON")
                    continue
                full_pages += kind == "hackathons" and len(rows) >= PER_PAGE
                for o in rows:
                    if not isinstance(o, dict) or o.get("id") in seen or o.get("type") not in ("hackathons", "competitions"):
                        continue
                    seen.add(o.get("id"))
                    try:
                        ev, details = to_event(o, kind=kind, api_url=url, now=ctx.started_at, usd_inr=ctx.settings_usd_inr)
                    except (AttributeError, KeyError, TypeError, ValueError):  # one odd row never costs the feed
                        log.warning("unstop: skipped a malformed row", exc_info=True)
                        continue
                    if ev:
                        ctx.page_texts[ev.id] = details
                        ctx.page_docs[ev.id] = html_to_doc(o.get("details"))[:20000]
                        events.append(ev)

        try:
            await read(feeds)
            pages = sum(kind == "hackathons" for kind, _ in feeds)
            if full_pages == pages and (ctx.time_left(20.0) or 0) > 0:  # every page was full: there are more
                more = [("hackathons", API.format(kind="hackathons", n=PER_PAGE, page=p))
                        for p in range(pages + 1, pages + 1 + EXTRA_PAGES)]
                known = len(failures)
                with contextlib.suppress(TinyFishError):
                    await read(more)
                del failures[known:], causes[known:]  # a page past the end is not a failure
        except TinyFishError as exc:
            if not events:
                return AdapterResult([], self.report(SourceState.failed, method="fetch", reason=exc.code))
            failures.append(exc.code)
        state = SourceState.ok if not failures else SourceState.partial if events else \
            SourceState.blocked if causes and all(map(is_block, causes)) else SourceState.failed
        why = f" ({', '.join(dict.fromkeys(causes))})" if causes else ""
        return AdapterResult(events, self.report(state, method="fetch (JSON)", events=len(events),
                                                 reason=f"feeds not read: {', '.join(dict.fromkeys(failures))}{why}" if failures else None,
                                                 duration_s=round(time.time() - t0, 1)))
