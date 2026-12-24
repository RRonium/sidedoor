"""Devfolio. The open-hackathons listing renders only with JavaScript, so it climbs the ladder to
TinyAgent (free Fetch returns an empty shell, tested 14 Dec 2026). Each hackathon's own page is
server-rendered, so the details come back through free TinyFetch, ten pages per call."""

from __future__ import annotations

import re
import time

from ..models import Mode, SourceState
from ..pipeline.dates import parse_countdown, parse_datetime, parse_range
from ..pipeline.text import career_sentences, clean, inr, parse_prize
from .base import Adapter, AdapterResult, SearchContext, fetch_pages
from .common import add_receipts, make_event

LISTING = "https://devfolio.co/hackathons/open"

GOAL = (
    "This page lists hackathons whose applications are open. Scroll down until no new hackathon "
    "cards load, or until you have 30 cards. For each card return: name (as written), hackathon_url "
    "(the link the card opens), dates_text (the date text exactly as shown on the card), mode "
    "(online, offline or hybrid if shown), city (if shown), applications_status (exactly as shown), "
    "themes (tags shown on the card). Do not open any card. Do not sign in or click Apply. If a login "
    "wall or captcha appears, stop and set blocked to true with the reason."
)
SCHEMA = {
    "type": "object",
    "properties": {
        "blocked": {"type": "boolean"},
        "reason": {"type": "string"},
        "hackathons": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"}, "hackathon_url": {"type": "string"},
                    "dates_text": {"type": "string"}, "mode": {"type": "string"}, "city": {"type": "string"},
                    "applications_status": {"type": "string"},
                    "themes": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["name", "hackathon_url"],
            },
        },
    },
    "required": ["hackathons"],
}

_RUNS = re.compile(r"Runs from\s+(.+?)\n", re.I)
_HAPPENING = re.compile(r"Happening\s+(.+?)\n", re.I)
_CLOSES = re.compile(r"Applications close in\s+([\dd:hm\s]+)", re.I)
_TEAM = re.compile(r"Team size\s+(\d+\s*-\s*\d+)", re.I)
_FEE = re.compile(r"Registration costs\?\s+(.+?)\n", re.I)
_PRIZE_LINE = re.compile(r"(₹|\$|prize|reward|winner|runner)", re.I)


def parse_listing_text(text: str, _r: dict) -> list[dict]:
    """Free-Fetch attempt at the listing. Devfolio returns no cards to Fetch, so this usually
    yields nothing and the ladder moves to TinyAgent."""
    cards = re.findall(r"\((https://[a-z0-9-]+\.devfolio\.co/?)\)", text)
    return [{"name": u.split("//")[1].split(".")[0], "hackathon_url": u} for u in dict.fromkeys(cards)]


def parse_agent(result) -> list[dict]:
    if not isinstance(result, dict) or result.get("blocked"):
        return []
    rows = result.get("hackathons")
    out = []
    for h in rows if isinstance(rows, list) else []:  # an agent writes this JSON: trust its shape for nothing
        if not isinstance(h, dict):
            continue
        name, url = h.get("name"), h.get("hackathon_url")
        if isinstance(name, str) and name.strip() and isinstance(url, str) and url.startswith("https://"):
            themes = h.get("themes")
            text_only = {k: h[k] if isinstance(h.get(k), str) else None
                         for k in ("city", "mode", "dates_text", "applications_status") if k in h}
            out.append(h | text_only | {"name": name.strip(), "hackathon_url": url.strip(),
                            "themes": [t for t in themes if isinstance(t, str)] if isinstance(themes, list) else []})
    return out


def parse_event_page(text: str, now) -> dict:
    out: dict = {}
    if m := _RUNS.search(text + "\n"):
        start, end = parse_range(m.group(1), ref=now)
        out["start"], out["end"], out["dates_raw"] = start, end, clean(m.group(1))
    if m := _HAPPENING.search(text + "\n"):
        out["venue"] = clean(m.group(1))
    if m := _CLOSES.search(text):
        out["deadline"] = parse_countdown(m.group(1), ref=now)
        out["deadline_raw"] = clean(m.group(1))
    if m := _TEAM.search(text):
        out["team_size"] = m.group(1).replace(" ", "")
    if m := _FEE.search(text + "\n"):
        fee = clean(m.group(1))
        out["fee"] = "Free" if fee.lower() in ("nada.", "nada", "free", "none") else fee
    prize_lines = [clean(ln.strip("*# >")) for ln in text.splitlines()
                   if _PRIZE_LINE.search(ln) and 6 < len(ln) < 220]
    out["prize_lines"] = list(dict.fromkeys(prize_lines))[:8]
    out["career_lines"] = career_sentences(text)
    return out


class DevfolioAdapter(Adapter):
    name = "devfolio"
    kind = "platform"
    home_url = LISTING

    async def collect(self, ctx: SearchContext) -> AdapterResult:
        t0 = time.time()
        res = await ctx.ladder.read(
            LISTING, source=self.name, search_id=ctx.search_id, parse_text=parse_listing_text,
            goal=GOAL, output_schema=SCHEMA, parse_agent=parse_agent, emit=ctx.emit,
            label="Devfolio · open hackathons",
        )
        if not res.ok:
            state = SourceState.blocked if res.blocked else SourceState.failed
            return AdapterResult([], self.report(state, method=" → ".join(res.tried), reason=res.error,
                                                 duration_s=round(time.time() - t0, 1)))
        cards = res.items[:30]
        urls = [c["hackathon_url"].rstrip("/") + "/" for c in cards]
        read = await fetch_pages(ctx, urls, source=self.name)  # parallel, bounded by the source deadline
        pages = read.pages
        events = []
        now = ctx.started_at
        for card, url in zip(cards, urls, strict=True):
            page = pages.get(url)
            text = (page or {}).get("text") or ""
            info = parse_event_page(text, now) if text else {}
            start = info.get("start")
            if not start:
                start_dt = parse_datetime(card.get("dates_text"), ref=now)
                start = start_dt.date() if start_dt else None
            prize_money = parse_prize(text, ctx.settings_usd_inr)
            mode_raw = str(card.get("mode") or "").lower()
            mode = Mode.online if mode_raw == "online" else Mode.onsite if mode_raw in ("offline", "in-person") \
                else Mode.hybrid if mode_raw == "hybrid" else Mode.unknown
            ev = make_event(
                source=self.name, name=card["name"], url=url, now=now, source_url=LISTING,
                method=(res.tier and ("agent" if res.tier.startswith("agent") else "fetch")) or "agent",
                snippet=f"{card['name']} · {card.get('dates_text') or ''} · {card.get('applications_status') or ''}",
                start=start, end=info.get("end") or start, deadline=info.get("deadline"),
                mode=mode, venue=info.get("venue") or (card.get("city") or None),
                region="India" if "india" in (info.get("venue") or "").lower() or mode is Mode.online else None,
                team_size=info.get("team_size"), fee=info.get("fee"),
                prize_pool=inr(prize_money) if prize_money else None, prize_pool_inr=prize_money,
                prize_lines=info.get("prize_lines", []), career_lines=info.get("career_lines", []),
                themes=[t for t in card.get("themes") or [] if t and t != "No Restrictions"] or
                       (["open innovation"] if "No Restrictions" in (card.get("themes") or []) else []),
                registration_url=url,
            )
            listing_method = "agent" if not res.tier or res.tier.startswith("agent") else "fetch"
            add_receipts(ev, LISTING, listing_method, now, mode=ev.mode,
                         venue=None if info.get("venue") else ev.venue)
            if start and not info.get("start"):  # the page gave no date; the listing's card did
                ev.add_receipt("event_dates", LISTING, listing_method, f"on the card: {card.get('dates_text')}", now)
            if text:
                ctx.page_texts[ev.id] = text[:20000]
                add_receipts(ev, page.get("final_url") or url, "fetch", now, venue=info.get("venue"),
                             team_size=ev.team_size, fee=ev.fee,
                             prizes=" | ".join(info.get("prize_lines", [])) or None)
                if info.get("start"):
                    ev.add_receipt("event_dates", page.get("final_url") or url, "fetch",
                                   f"Runs from {info['dates_raw']}", now)
                if info.get("deadline_raw"):
                    ev.add_receipt("registration_deadline", page.get("final_url") or url, "fetch",
                                   f"Applications close in {info['deadline_raw']}", now,
                                   deadline_is="Applications close", approximate=True)
            events.append(ev)
        reused = f"listing reused from {max(1, round(res.reused_age_s / 60))} min ago, every page re-read live" \
            if res.reused_age_s is not None else None
        reason = "; ".join(r for r in (reused or ("playbook hit" if res.from_playbook else None), read.note()) if r) or None
        # The listing answered, so unread event pages make this partial, never blocked or failed.
        state = SourceState.ok if read.note() is None else SourceState.partial
        return AdapterResult(events, self.report(
            state, method=f"{'reused listing' if res.reused_age_s is not None else res.tier} + fetch details",
            events=len(events), reason=reason,
            duration_s=round(time.time() - t0, 1)))
