"""Open-source programmes a student can apply to, read live from each programme's own page with
TinyFetch (free). For each one SideDoor shows the page's first descriptive sentence and, when the
page has a dated timeline, its milestones in the page's own words. A page that states no dates is
shown as stating none.

Which pages are read is a fixed list (below). What they say is never stored in code."""

from __future__ import annotations

import re
import time
from datetime import date, datetime

from .pipeline.dates import now_ist
from .pipeline.text import clean
from .tinyfish import TinyFishClient, TinyFishError

PAGES = [
    {"id": "gsoc", "name": "Google Summer of Code", "url": "https://developers.google.com/open-source/gsoc/timeline"},
    {"id": "outreachy", "name": "Outreachy", "url": "https://www.outreachy.org/apply/"},
    {"id": "mlh-fellowship", "name": "MLH Fellowship", "url": "https://fellowship.mlh.io/"},
]
KEEP_S = 6 * 3600  # programme pages change rarely; one read serves six hours
_cache: tuple[float, list[dict], str] | None = None

_HEAD = re.compile(r"^(#{1,6})\s+(.+?)\s*$")
_YEAR = re.compile(r"\b(20\d{2})\b")
_DAY = re.compile(r"\b(january|february|march|april|may|june|july|august|september|october|november|december)\s+(\d{1,2})\b", re.I)
_LINK = re.compile(r"\[([^\]]*)\]\([^)]*\)")


def about(text: str) -> str | None:
    """The first full sentence-like line of the page, as written."""
    for raw in (text or "").splitlines():
        line = clean(_LINK.sub(r"\1", raw.strip().lstrip("*-• ").strip()))
        if len(line) >= 80 and not raw.lstrip().startswith("#"):
            return line[:400]
    return None


def timeline(text: str) -> list[dict]:
    """Milestones under the page's "<year> Timeline" heading: `[{when, what, date}]`. `when` and
    `what` are the page's words; `date` is the first day named in `when`, in that heading's year.
    Anything outside that section is ignored, including summaries of other years' dates."""
    out: list[dict] = []
    year: int | None = None
    depth = 0
    current: dict | None = None
    for raw in (text or "").splitlines():
        line = raw.rstrip()
        head = _HEAD.match(line)
        if head:
            level, title = len(head.group(1)), clean(head.group(2))
            if year is None:
                y = _YEAR.search(title)
                if y and "timeline" in title.lower():
                    year, depth = int(y.group(1)), level
                continue
            if level <= depth:
                break  # the timeline section has ended
            day = _DAY.search(title)
            current = None
            if day:
                try:
                    when = datetime.strptime(f"{day.group(1)} {day.group(2)} {year}", "%B %d %Y").date()
                except ValueError:
                    continue
                current = {"when": title, "what": "", "date": when.isoformat()}
                out.append(current)
            continue
        if year is not None and current is not None and line.strip():
            piece = clean(_LINK.sub(r"\1", line.strip().lstrip("*-• ").strip()))
            current["what"] = f"{current['what']} {piece}".strip()[:300]
    return [m for m in out if m["what"]]


def describe(page: dict, text: str | None, *, today: date, error: str | None = None) -> dict:
    steps = timeline(text or "")
    return {
        "id": page["id"], "name": page["name"], "url": page["url"], "error": error,
        "about": about(text or ""),
        "timeline": steps,
        # the page lists some periods after the dates inside them, so "next" is the earliest day still ahead
        "next": min((m for m in steps if m["date"] >= today.isoformat()), key=lambda m: m["date"], default=None),
    }


async def read(client: TinyFishClient) -> dict:
    """Every programme page, read now unless read in the last six hours."""
    global _cache
    if _cache and time.monotonic() - _cache[0] < KEEP_S:
        return {"programmes": _cache[1], "read_at": _cache[2], "cached": True}
    now = now_ist()
    try:
        data = await client.fetch([p["url"] for p in PAGES], source="programmes", per_url_timeout_ms=45000)
    except TinyFishError as exc:
        return {"programmes": [describe(p, None, today=now.date(), error=exc.code) for p in PAGES],
                "read_at": now.isoformat(timespec="seconds"), "cached": False}
    by_url = {r.get("url"): r.get("text") or "" for r in data.get("results") or []}
    errors = {e.get("url"): str(e.get("error")) for e in data.get("errors") or []}
    rows = [describe(p, by_url.get(p["url"]), today=now.date(),
                     error=None if by_url.get(p["url"]) else errors.get(p["url"], "empty page")) for p in PAGES]
    stamp = now.isoformat(timespec="seconds")
    if all(r["error"] is None for r in rows):
        _cache = (time.monotonic(), rows, stamp)
    return {"programmes": rows, "read_at": stamp, "cached": False}
