"""What a calendar reminder may say (pure functions).

A date is offered only if SideDoor read it: for a hackathon it needs the receipt that supplied it, and is named as that source names it; for an
internship it is the listing's own closing date. Otherwise the student can pick a day, and the
reminder says that they did. Status is worded as it was found; "open" only when it was checked."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from typing import Any, Literal

from ..models import Event, Status
from ..opportunities import Opportunity
from .dates import IST, now_ist, parse_datetime, to_ist

DateKey = Literal["deadline", "start", "own"]
SLOT = timedelta(minutes=30)  # a stated closing time is shown as the half hour that ends at it
MAX_AHEAD = timedelta(days=730)


@dataclass(frozen=True)
class DateFact:
    key: DateKey
    label: str
    title: str
    on: date
    at: datetime | None  # only when the source states a time of day
    source_url: str | None = None
    read_at: datetime | None = None
    approximate: bool = False  # the time was worked out from a countdown, not stated

    def when(self) -> str:
        day = f"{self.on.day} {self.on:%b %Y}"
        return f"{day}, {'about ' if self.approximate else ''}{self.at:%H:%M} IST" if self.at else day

    def public(self) -> dict[str, Any]:
        return {"key": self.key, "label": self.label, "date": self.on.isoformat(), "when": self.when(),
                "source_url": self.source_url, "read_at": self.read_at.isoformat() if self.read_at else None}


@dataclass(frozen=True)
class Subject:
    """The hackathon or internship a reminder is about."""

    id: str
    name: str
    url: str
    note: str  # what SideDoor knows about whether it is open
    dates: list[DateFact] = field(default_factory=list)
    blocked: str | None = None  # why no reminder is offered at all


def _split(iso: str, day_only: bool) -> tuple[date, datetime | None] | None:
    """The day, and the time of day if the source stated one. A stated 00:00 is a time: the cutoff is
    when that day begins, not when it ends."""
    dt = parse_datetime(iso)
    if dt is None:
        return None
    return dt.date(), None if day_only or len(iso) <= 10 else dt


def _ahead(d: date, at: datetime | None, now: datetime) -> bool:
    return at > now if at else d >= now.date()


def _stamp(dt: datetime) -> str:
    dt = to_ist(dt)
    return f"{dt.day} {dt:%b %Y, %H:%M} IST"


def from_event(ev: Event, now: datetime | None = None) -> Subject:
    now = now or now_ist()
    dates: list[DateFact] = []
    for attr, key in (("registration_deadline", "deadline"), ("start_date", "start")):
        value, origin = getattr(ev, attr), ev.date_origins.get(attr)
        if not value or origin is None or (key == "deadline" and ev.status is Status.closed):
            continue  # no receipt, no offer
        if (split := _split(value, origin.day_only)) and _ahead(*split, now):
            dates.append(DateFact(key, origin.label, f"{origin.label}: {ev.event_name}", *split,
                                  origin.receipt.url, origin.receipt.at, origin.approximate))
    checked = next((r.at for r in reversed(ev.receipts) if r.field == "status"), ev.retrieved_at)
    note = {
        Status.open: f"It was open when SideDoor checked on {_stamp(checked)}.",
        Status.closed: f"It was closed when SideDoor checked on {_stamp(checked)}.",
        Status.cancelled: "The page says this event is cancelled.",
        Status.unverified: "SideDoor could not confirm that it is open.",
    }[ev.status]
    return Subject(id=ev.id, name=ev.event_name, url=ev.registration_url or ev.event_url, note=note, dates=dates,
                   blocked="The page says this event is cancelled, so no reminder is offered."
                   if ev.status is Status.cancelled else None)


def from_opportunity(op: Opportunity, now: datetime | None = None) -> Subject:
    now = now or now_ist()
    name = f"{op.title}, {op.company}" if op.company else op.title
    dates = []
    if op.deadline and (split := _split(op.deadline, op.deadline_day_only)) and _ahead(*split, now):
        dates.append(DateFact("deadline", op.deadline_is, f"{op.deadline_is}: {name}", *split,
                              op.source_url, op.retrieved_at))
    return Subject(id=op.id, name=name, url=op.url, dates=dates,
                   note=f"Listed when SideDoor read the source on {_stamp(op.retrieved_at)}; it has not been checked since.")


def own_date(subject: Subject, on: date, now: datetime | None = None) -> DateFact:
    """A day the student picked. Raises ValueError when it is past or too far away."""
    today = (now or now_ist()).date()
    if on < today:
        raise ValueError("Pick today or a later day.")
    if on > today + MAX_AHEAD:
        raise ValueError("Pick a day within the next two years.")
    return DateFact("own", "The day you picked", f"Reminder: {subject.name}", on, None)


def _notify(fact: DateFact, start: datetime, lead_days: int, now: datetime) -> int | None:
    """Minutes before the start. The lead the student chose, or the next one that is still ahead;
    None when it is too late for any. For an all-day entry the first choice lands at 09:00."""
    day = 24 * 60
    options = [lead_days * day, day, 180, 30] if fact.at else [lead_days * day - 540, day - 540, 360, 0]
    return next((m for m in options if start - timedelta(minutes=m) > now), None)


def build(subject: Subject, fact: DateFact, *, lead_days: int = 1,
          now: datetime | None = None) -> tuple[dict[str, Any], datetime | None]:
    """The Google Calendar event, and when Google will notify the student (None: too late for one)."""
    now = now or now_ist()
    if fact.at:
        start = fact.at - SLOT if fact.key == "deadline" else fact.at
        end = start + SLOT
        when = {"start": {"dateTime": start.isoformat()}, "end": {"dateTime": end.isoformat()}}
    else:
        start = datetime.combine(fact.on, time(0), tzinfo=IST)
        when = {"start": {"date": fact.on.isoformat()}, "end": {"date": (fact.on + timedelta(days=1)).isoformat()}}
    minutes = _notify(fact, start, lead_days, now)
    if fact.key == "own":
        origin = f"You picked this day ({fact.when()}) in SideDoor. It is not a date from the organiser."
    else:
        origin = f"{fact.label}: {fact.when()}."
        if fact.approximate:
            origin += " The page shows a countdown, not a time; SideDoor worked this out from it."
        if fact.source_url and fact.read_at:
            origin += f" Read from {fact.source_url} on {_stamp(fact.read_at)}."
    event: dict[str, Any] = {
        # The same reminder always has the same id, so clicking twice updates it. Hex is valid base32hex.
        "id": "sd" + hashlib.sha256(f"{subject.id}|{fact.key}".encode()).hexdigest()[:40],
        "summary": fact.title[:300],
        "description": "\n\n".join([origin, subject.note, subject.url,
                                    "Dates change. Confirm on the official page before you act."]),
        **when,
        "transparency": "transparent",  # a reminder does not make the student look busy
        "reminders": {"useDefault": False,
                      "overrides": [] if minutes is None else [{"method": "popup", "minutes": minutes}]},
    }
    if subject.url.startswith(("https://", "http://")):
        event["source"] = {"title": "Official page", "url": subject.url}
    return event, None if minutes is None else start - timedelta(minutes=minutes)
