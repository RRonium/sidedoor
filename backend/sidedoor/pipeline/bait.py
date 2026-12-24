"""Bait check: neutral facts a student should check before trusting a hiring promise.
Never calls anything a scam. Each flag is a plain, verifiable statement."""

from __future__ import annotations

import re
from collections import Counter

from ..models import Event
from .text import NAMED_OFFER

# "TBA" counts only next to "date": a prize or venue still to be announced is not a postponement.
_POSTPONED = re.compile(r"\b(?:postponed|rescheduled|dates? (?:to be|will be) announced"
                        r"|dates?\b[^.,;|\n\d]{0,20}\b(?:tba|tbd)|(?:tba|tbd) dates?)\b", re.I)
_CANCELLED = re.compile(r"\b(cancelled|canceled|called off)\b", re.I)


def apply(events: list[Event], *, all_text: dict[str, str] | None = None) -> None:
    all_text = all_text or {}
    hiring_by_org = Counter(
        (e.organiser or "").strip().lower() for e in events if e.is_hiring_challenge and e.organiser
    )
    for ev in events:
        flags: list[str] = []
        org = (ev.organiser or "").strip().lower()
        vague = ev.door.level == 3 or (ev.door.level == 4 and ev.door.quote in ev.prize_lines)
        if vague and ev.door.quote and not NAMED_OFFER.search(ev.door.quote):
            flags.append("The promise names no employer or role.")
        if org and hiring_by_org.get(org, 0) >= 3:
            flags.append(f"This organiser has {hiring_by_org[org]} open hiring challenges right now.")
        if ev.is_paid:
            flags.append("The listing is marked as paid entry.")
        if ev.door.level >= 3 and not ev.prize_pool_inr:
            flags.append("No prize amount is stated.")
        text = all_text.get(ev.id, "")
        if _POSTPONED.search(text):
            flags.append("The page says the event is postponed or its dates are not announced.")
        if _CANCELLED.search(text):
            flags.append("The page mentions a cancellation.")
        ev.bait_flags = flags
