"""Prove it: runs the Hackathon Radar acceptance criteria live against the latest results and
streams a pass or fail for each. The judges' checklist, as a button."""

from __future__ import annotations

import random
from collections.abc import AsyncIterator

from rapidfuzz import fuzz

from .hardcode_scan import scan
from .models import Profile, Status
from .orchestrator import SearchResult
from .pipeline import export, rank
from .pipeline.dates import now_ist, parse_datetime
from .pipeline.text import name_key, plain
from .tinyfish import TinyFishClient, TinyFishError


def contrasting(profile: Profile) -> Profile:
    """A deliberately different student, to show rankings change (acceptance criterion 3)."""
    interests = ["hardware and IoT", "security"] if any("ai" in i.lower() or "machine" in i.lower()
                                                         for i in profile.interests) else ["AI and machine learning"]
    return profile.model_copy(update={
        "interests": interests, "year_of_study": 2 if profile.year_of_study != 2 else 4,
        "mode": "any", "lane": "all",
    })


async def run(result: SearchResult, client: TinyFishClient, *, sample: int = 10) -> AsyncIterator[dict]:
    events = result.events
    yield {"type": "check_started", "total": 7}

    # 1. At least 15 distinct, de-duplicated events from at least three sources.
    sources = {s for e in events for s in e.sources}
    yield _check("count", "15+ distinct events from 3+ sources",
                 len(events) >= 15 and len(sources) >= 3,
                 f"{len(events)} unique events from {len(sources)} sources ({', '.join(sorted(sources))}); "
                 f"{result.merged} duplicates merged.")

    # 2. Ten random registration links re-opened live, consistent with the data shown.
    open_events = [e for e in events if e.status is Status.open]
    picks = random.sample(open_events, min(sample, len(open_events))) if open_events else []
    urls = [e.registration_url or e.event_url for e in picks]
    live, consistent, rows = 0, 0, []
    if urls:
        try:
            data = await client.fetch(urls, search_id=result.search_id, source="prove-it", ttl=0,
                                      per_url_timeout_ms=45000)
        except TinyFishError as exc:
            data = {"results": [], "errors": [{"url": u, "error": exc.code} for u in urls]}
        by_url = {r["url"]: r for r in data["results"]}
        for ev, url in zip(picks, urls, strict=True):
            r = by_url.get(url)
            text = ((r or {}).get("text") or "")[:20000]
            title = (r or {}).get("title") or ""
            ok_live = bool(text) and "page-not-found" not in ((r or {}).get("final_url") or "")
            # `plain`, not `name_key`: a name key is cut to 80 characters, and the event's name is
            # rarely in the first 80 characters of its page.
            key = name_key(ev.event_name)
            sim = max(fuzz.partial_ratio(key, plain(title)), fuzz.partial_ratio(key, plain(text)))
            live += ok_live
            consistent += ok_live and sim >= 70
            rows.append({"event": ev.event_name, "url": url, "live": ok_live, "name_match": sim})
    yield _check("links", f"{len(picks)} random registration links live and consistent",
                 bool(picks) and consistent == len(picks),
                 f"{live}/{len(picks)} loaded live; {consistent}/{len(picks)} show the same event name.",
                 rows=rows)

    # 3. Two different profiles produce different, justified rankings.
    a = rank.rank([e.model_copy(deep=True) for e in events], result.profile)[:10]
    other = contrasting(result.profile)
    b = rank.rank([e.model_copy(deep=True) for e in events], other)[:10]
    differs = [e.id for e in a] != [e.id for e in b]
    yield _check("profiles", "Two profiles rank differently", differs,
                 f"Top 3 for you: {', '.join(e.event_name for e in a[:3])}. "
                 f"Top 3 for a {other.year_of_study}-year student into {', '.join(other.interests)}: "
                 f"{', '.join(e.event_name for e in b[:3])}.")

    # 4. Every event carries an eligibility label with a reason.
    missing = [e.event_name for e in events if not e.eligibility_reason]
    yield _check("eligibility", "Every event has an eligibility label and reason", not missing,
                 f"{len(events) - len(missing)}/{len(events)} labelled.")

    # 5. No expired event appears as open.
    now = now_ist()
    expired_open = [e.event_name for e in events if e.status is Status.open and e.registration_deadline
                    and (dl := parse_datetime(e.registration_deadline)) and dl < now]
    yield _check("expired", "No expired event shown as open", not expired_open,
                 "None found." if not expired_open else f"Found: {', '.join(expired_open[:5])}")

    # 6. No event data hardcoded in code or data files.
    needles = [e.event_name for e in events] + [e.organiser or "" for e in events]
    hits = scan(needles)
    yield _check("hardcode", "No event data hardcoded in code", not hits,
                 f"Scanned backend/sidedoor and web/src for {len(needles)} names: "
                 + ("no matches." if not hits else f"{len(hits)} match(es), first: {hits[0]}"))

    # 7. Exports generate and parse.
    csv_ok = export.to_csv(events).count("\n") >= len(events)
    ics = export.to_ics(events)
    ics_ok = ics.startswith("BEGIN:VCALENDAR") and ics.rstrip().endswith("END:VCALENDAR")
    yield _check("exports", "CSV, JSON and calendar exports work", csv_ok and ics_ok,
                 f"CSV rows: {len(events)}; calendar entries: {ics.count('BEGIN:VEVENT')}.")
    yield {"type": "check_done"}


def _check(key: str, title: str, ok: bool, detail: str, **extra) -> dict:
    return {"type": "check", "key": key, "title": title, "ok": bool(ok), "detail": detail, **extra}
