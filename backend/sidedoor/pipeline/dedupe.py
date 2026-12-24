"""Cross-source de-duplication. Merges the same event listed on several platforms while keeping
every source link (FR-3.2). Fuzzy on name, checked against dates so 'HackX 2026' and 'HackX 2027'
never merge."""

from __future__ import annotations

from datetime import date

from rapidfuzz import fuzz

from ..models import Event
from .text import core_name, name_key

# Which source wins when two disagree. An event's own page beats an aggregator.
SOURCE_RANK = ["devfolio", "unstop", "devpost", "hackerearth", "hack2skill", "college", "mlh", "reskilll", "luma"]


def _rank(src: str) -> int:
    return SOURCE_RANK.index(src) if src in SOURCE_RANK else len(SOURCE_RANK)


def _d(s: str | None) -> date | None:
    try:
        return date.fromisoformat(s[:10]) if s else None
    except ValueError:
        return None


def same_event(a: Event, b: Event) -> bool:
    ka, kb = name_key(a.event_name), name_key(b.event_name)
    if not ka or not kb:
        return False
    score = fuzz.token_set_ratio(ka, kb)
    core = fuzz.ratio(core_name(a.event_name), core_name(b.event_name)) if core_name(a.event_name) and core_name(b.event_name) else 0
    if score < 90 and not (score >= 80 and core >= 92):
        return False
    # Different editions share names: require compatible dates when both are known.
    sa, sb = _d(a.start_date), _d(b.start_date)
    if sa and sb and abs((sa - sb).days) > 4:
        return False
    ea, eb = _d(a.end_date), _d(b.end_date)
    if not (sa and sb) and ea and eb and abs((ea - eb).days) > 7:
        return False
    # Guard against short generic names ("Hackathon", "Ideathon") merging across organisers.
    if len(ka) < 9 and a.organiser and b.organiser:
        return fuzz.token_set_ratio(a.organiser.lower(), b.organiser.lower()) >= 80
    return True


def merge(primary: Event, other: Event) -> Event:
    """Fill gaps in `primary` from `other`; keep every source, URL and receipt."""
    a, b = (primary, other) if _rank(primary.sources[0]) <= _rank(other.sources[0]) else (other, primary)
    merged = a.model_copy(deep=True)
    for field in ("organiser", "start_date", "end_date", "registration_deadline", "venue", "region",
                  "eligibility_text", "team_size", "fee", "prize_pool", "prize_pool_inr",
                  "registration_url", "register_count", "is_paid"):
        if getattr(merged, field) in (None, "", []) and getattr(b, field) not in (None, "", []):
            setattr(merged, field, getattr(b, field))
            if field in b.date_origins:
                merged.date_origins[field] = b.date_origins[field]
    if merged.mode.value == "not stated" and b.mode.value != "not stated":
        merged.mode = b.mode
    merged.is_hiring_challenge = a.is_hiring_challenge or b.is_hiring_challenge
    for url in (a.event_url, b.event_url, b.registration_url):
        if url and url not in merged.source_urls:
            merged.source_urls.append(url)
    for lst in ("sources", "source_urls", "themes", "prize_lines", "career_lines"):
        cur = getattr(merged, lst)
        for item in getattr(b, lst):
            if item not in cur:
                cur.append(item)
    merged.receipts.extend(r for r in b.receipts if r not in merged.receipts)
    return merged


def dedupe(events: list[Event]) -> tuple[list[Event], int]:
    """Returns (unique events, number merged)."""
    out: list[Event] = []
    merged_count = 0
    for ev in sorted(events, key=lambda e: _rank(e.sources[0] if e.sources else "")):
        for i, kept in enumerate(out):
            if same_event(kept, ev):
                out[i] = merge(kept, ev)
                merged_count += 1
                break
        else:
            out.append(ev)
    return out, merged_count
