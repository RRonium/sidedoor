"""Builds the prep brief for one event of a finished search.

Two reads, both through TinyFish Fetch: the event's own page (only when the search did not already
read text with sections in it), and Devpost's public search for ended hackathons, to find earlier
editions. Either can fail without costing the other, and a failure is reported, never filled in."""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime
from typing import TYPE_CHECKING

from .models import Event
from .pipeline import prep
from .pipeline.dates import now_ist
from .tinyfish import TinyFishClient, TinyFishError

if TYPE_CHECKING:
    from .orchestrator import SearchResult

log = logging.getLogger("sidedoor.brief")
_locks: dict[str, asyncio.Lock] = {}


async def build(result: SearchResult, event: Event, client: TinyFishClient) -> dict:
    """The brief for `event`, built once per search and then served from memory. Two people asking
    for the same brief at the same time share one build."""
    key = f"{result.search_id}:{event.id}"
    lock = _locks.setdefault(key, asyncio.Lock())
    try:
        async with lock:
            cached = result.briefs.get(event.id)
            if cached is not None:
                return cached
            brief = await _build(result, event, client)
            failed = brief["page"]["error"] or brief["past"]["error"] or any(e.get("winners_error") for e in brief["past"]["editions"])
            if not failed:
                result.briefs[event.id] = brief  # a brief with a failed read is built again next time
            return brief
    finally:
        if not lock.locked():
            _locks.pop(key, None)


async def _build(result: SearchResult, event: Event, client: TinyFishClient) -> dict:
    page, sections = await _page(result, event, client)
    past = await _past(result, event, client)
    return {
        "event_id": event.id,
        "event_name": event.event_name,
        "page": page,
        "sections": sections,
        "not_stated": prep.missing(sections),
        "past": past,
    }


def _iso(dt: datetime) -> str:
    return dt.isoformat(timespec="seconds")


async def _page(result: SearchResult, event: Event, client: TinyFishClient) -> tuple[dict, list[dict]]:
    url = event.event_url
    sections = prep.extract(result.docs.get(event.id))
    if sections:
        return {"url": url, "read": "search", "at": _iso(event.retrieved_at), "error": None}, sections
    # The search read a feed for this event, or a page with no sections in it: read the page itself.
    try:
        data = await client.fetch([url], search_id=result.search_id, source="prep", per_url_timeout_ms=45000)
    except TinyFishError as exc:
        return {"url": url, "read": "failed", "at": _iso(now_ist()), "error": exc.code}, []
    row = next((r for r in data.get("results") or [] if r.get("text")), None)
    if row is None:
        err = next((str(e.get("error")) for e in data.get("errors") or []), "empty page")
        return {"url": url, "read": "failed", "at": _iso(now_ist()), "error": err}, []
    return {"url": url, "read": "now", "at": _iso(now_ist()), "error": None}, prep.extract(row["text"][:60000])


async def _past(result: SearchResult, event: Event, client: TinyFishClient) -> dict:
    queries = prep.past_queries(event.event_name, event.organiser)
    out = {"source": "Devpost", "searched": [u for _, u in queries], "editions": [], "error": None}
    if not queries:
        return out
    try:
        data = await client.fetch([u for _, u in queries], search_id=result.search_id, source="prep",
                                  per_url_timeout_ms=30000)
    except TinyFishError as exc:
        out["error"] = exc.code
        return out
    by_url = {r.get("url"): r.get("text") or "" for r in data.get("results") or []}
    bodies = {kind: by_url.get(url, "") for kind, url in queries}
    if not any(bodies.values()):
        out["error"] = next((str(e.get("error")) for e in data.get("errors") or []), "no answer")
        return out
    out["editions"] = prep.past_editions(event.event_name, event.organiser, event.event_url, bodies)
    await _winners(result, out["editions"], client)
    return out


async def _winners(result: SearchResult, editions: list[dict], client: TinyFishClient) -> None:
    """Adds the projects Devpost marks as winners to the latest earlier edition of the same series
    that has announced them. One read of that edition's public gallery; other editions keep their link."""
    target = next((e for e in editions if e["relation"] == "same series" and e["winners_announced"] and e["gallery_url"]), None)
    if target is None:
        return
    try:
        data = await client.fetch([target["gallery_url"]], search_id=result.search_id, source="prep", fmt="html",
                                  include_selectors=[".gallery-item"], per_url_timeout_ms=45000)
    except TinyFishError as exc:
        target["winners_error"] = exc.code
        return
    row = next((r for r in data.get("results") or [] if r.get("text")), None)
    if row is None:
        target["winners_error"] = next((str(e.get("error")) for e in data.get("errors") or []), "empty page")
        return
    projects = prep.gallery_projects(row["text"])
    won = [{k: p[k] for k in ("title", "tagline", "url")} for p in projects if p["winner"]]
    target["winners"] = won[:12]
    # Winners come first in a gallery, so a first page that is all winners may not be all of them.
    target["winners_more"] = len(won) > 12 or (bool(projects) and len(won) == len(projects))
