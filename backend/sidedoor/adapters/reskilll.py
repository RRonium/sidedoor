"""Reskilll's Indian hackathon listing, read with TinyFetch (free). Each card carries its
registration window and an open or closed state; only open cards are kept."""

from __future__ import annotations

import re
import time

from rapidfuzz import fuzz

from ..models import SourceState
from ..pipeline.dates import IST, parse_datetime
from ..pipeline.text import clean, slug
from ..tinyfish import TinyFishError
from .base import Adapter, AdapterResult, SearchContext, unread
from .common import make_event

URL = "https://reskilll.com/allHacks"
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def parse(text: str, links: list[str]) -> list[dict]:
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    hack_links = [link for link in (links or []) if "/hack/" in link]
    out: list[dict] = []
    for i, ln in enumerate(lines):
        if ln != "Registration Start:" or i + 3 >= len(lines):
            continue
        start, end_label, end = lines[i + 1], lines[i + 2], lines[i + 3]
        state = lines[i + 4] if i + 4 < len(lines) else ""
        if not (_DATE.match(start) and end_label.startswith("Registration End") and _DATE.match(end)):
            continue
        # The event name is the nearest line above that is not a description or a button.
        j, name, blurb = i - 1, None, None
        while j >= 0 and j >= i - 3:
            cand = lines[j]
            if cand in ("Register Now", "Registration Closed") or cand.startswith("Registration"):
                break
            if len(cand) <= 80 and not cand.endswith(".") and ". " not in cand:
                name = cand
                break
            blurb = blurb or cand
            j -= 1
        if not name:
            continue
        url = _match_link(name, hack_links)
        out.append({"name": clean(name.lstrip("#").strip()), "regn_start": start, "regn_end": end,
                    "open": state == "Register Now", "blurb": blurb, "url": url})
    return out


_GENERIC_TAILS = {"hack", "hackathon", "hackathons", "allhacks", "event", "events"}
_GENERIC_WORDS = {"hackathon", "hack", "build", "challenge", "national", "india", "the", "with", "and",
                  "for", "round", "edition", "summit", "fest", "tech", "week"}


def _distinctive(name: str) -> list[str]:
    tokens = re.findall(r"[a-z0-9]+", name.lower())
    return [t for t in tokens if len(t) >= 3 and not t.isdigit() and t not in _GENERIC_WORDS]


def _match_link(name: str, links: list[str]) -> str | None:
    """Pairs a card with its /hack/<slug> link. Conservative: the link must contain the name's
    first distinctive word, so a weak match returns None and the event falls back to the
    listing page rather than to a wrong link."""
    words = _distinctive(name)
    if not words:
        return None
    s = slug(name).replace("-", "")
    best, best_score = None, 0.0
    for link in dict.fromkeys(links):
        tail = link.rstrip("/").rsplit("/", 1)[-1].lower()
        if len(tail) < 4 or tail in _GENERIC_TAILS or words[0] not in tail:
            continue
        score = max(fuzz.ratio(s, tail), fuzz.partial_ratio(tail, s))
        if score > best_score:
            best, best_score = link, score
    return best if best_score >= 70 else None


class ReskilllAdapter(Adapter):
    name = "reskilll"
    kind = "community"
    home_url = URL

    async def collect(self, ctx: SearchContext) -> AdapterResult:
        t0 = time.time()
        try:
            data = await ctx.client.fetch([URL], search_id=ctx.search_id, source=self.name, links=True)
        except TinyFishError as exc:
            return AdapterResult([], self.report(SourceState.failed, method="fetch", reason=exc.code))
        if problem := unread(data):
            return AdapterResult([], self.report(problem[0], method="fetch", reason=problem[1]))
        r = data["results"][0]
        cards = parse(r.get("text") or "", r.get("links") or [])
        rows = [row for row in cards if row["open"]]
        events = []
        for row in rows:
            dl = parse_datetime(row["regn_end"] + "T23:59:00+05:30")
            ev = make_event(
                source=self.name, name=row["name"], url=row["url"] or URL, now=ctx.started_at, source_url=URL,
                method="fetch", snippet=f"{row['name']} · registration {row['regn_start']} to {row['regn_end']}",
                deadline=dl.astimezone(IST) if dl else None, registration_url=row["url"],
                career_lines=[row["blurb"]] if row.get("blurb") else [],
            )
            ev.add_receipt("registration_deadline", URL, "fetch", f"Registration End: {row['regn_end']}", ctx.started_at,
                           day_only=True)
            events.append(ev)
        # No card at all means the page is not the listing (it is down, or laid out anew), not that
        # nothing is open.
        state = SourceState.ok if cards else SourceState.failed
        reason = None if events else "every listed hackathon is closed" if cards else "no hackathon card found on the page"
        return AdapterResult(events, self.report(state, method="fetch", events=len(events), reason=reason,
                                                 duration_s=round(time.time() - t0, 1)))
