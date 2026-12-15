"""Helpers adapters share: building an Event with receipts, and mode/region normalisation."""

from __future__ import annotations

import re
from datetime import date, datetime

from ..models import Event, Mode
from ..pipeline.dates import days_until, iso_date, iso_datetime, parse_datetime
from ..pipeline.text import clean, name_key, stable_id

_ONLINE = re.compile(r"\b(online|virtual|remote|digital)\b", re.I)
_HYBRID = re.compile(r"\bhybrid\b", re.I)
_ONSITE = re.compile(r"\b(offline|on[- ]?site|in[- ]person|physical|venue)\b", re.I)


def norm_mode(text: str | None) -> Mode:
    if not text:
        return Mode.unknown
    if _HYBRID.search(text):
        return Mode.hybrid
    if _ONLINE.search(text):
        return Mode.online
    if _ONSITE.search(text):
        return Mode.onsite
    return Mode.unknown


def make_event(
    *,
    source: str,
    name: str,
    url: str,
    now: datetime,
    source_url: str,
    method: str,
    snippet: str = "",
    start: date | datetime | None = None,
    end: date | datetime | None = None,
    deadline: datetime | None = None,
    **fields,
) -> Event:
    name = clean(name)
    start_iso = iso_date(start) if start else None
    deadline_iso = iso_datetime(deadline) if deadline else None
    ev = Event(
        id=stable_id(source, name_key(name), url),
        event_name=name,
        event_url=url,
        start_date=start_iso,
        end_date=iso_date(end) if end else start_iso,
        registration_deadline=deadline_iso,
        sources=[source],
        source_urls=[url] if url == source_url else [url, source_url],
        retrieved_at=now,
        **fields,
    )
    ev.add_receipt("event_name", source_url, method, snippet or name, now)
    if deadline:
        ev.days_left = days_until(deadline, ref=now)
    elif start:
        ev.days_left = days_until(start if isinstance(start, date) else start.date(), ref=now)
    return ev


def deadline_from(text: str | None, now: datetime) -> datetime | None:
    return parse_datetime(text, ref=now) if text else None
