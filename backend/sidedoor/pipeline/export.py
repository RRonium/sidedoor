"""CSV, JSON and iCalendar exports (FR-3.7). The calendar gets one all-day entry per event and a
separate reminder on the registration deadline, because the two dates usually differ."""

from __future__ import annotations

import csv
import io
import json
from datetime import UTC, date, datetime, timedelta

from ..models import Event
from .dates import IST, parse_datetime
from .text import stable_id

CSV_FIELDS = [
    "event_name", "organiser", "type", "start_date", "end_date", "registration_deadline", "deadline_is", "days_left",
    "status", "mode", "venue", "region", "eligibility_label", "eligibility_reason", "eligibility_text",
    "team_size", "fee", "prize_pool", "themes", "door_level", "door_label", "door_quote", "bait_flags",
    "matches_interests", "register_count", "event_url", "registration_url", "sources", "retrieved_at",
]


def csv_safe(value):
    """Spreadsheets run a cell that starts like a formula. Names and descriptions come from strangers'
    listings, so such a cell is prefixed with an apostrophe and stays text. Numbers are left alone."""
    if isinstance(value, str) and value.lstrip(" \n").startswith(("=", "+", "-", "@", "\t", "\r")):
        return "'" + value
    return value


def _deadline_is(ev: Event) -> str:
    """What the deadline is in the source's terms, and how exactly it is known."""
    if not ev.registration_deadline:
        return ""
    return f"{ev.deadline_label}{' (time worked out from a countdown)' if ev.deadline_approximate else ''}" \
           f"{' (day only, no time stated)' if ev.deadline_day_only else ''}"


def _deadline_when(ev: Event) -> str:
    dt = parse_datetime(ev.registration_deadline)
    if dt is None:
        return ""
    day = f"{dt.day} {dt:%b %Y}"
    if ev.deadline_day_only:
        return day
    return f"{day}, about {dt:%H:%M} IST (worked out from the page's countdown)" if ev.deadline_approximate \
        else f"{day}, {dt:%H:%M} IST"


def _row(ev: Event) -> dict:
    return {
        "event_name": ev.event_name, "organiser": ev.organiser or "not stated", "type": ev.type,
        "start_date": ev.start_date or "not stated", "end_date": ev.end_date or "not stated",
        "registration_deadline": ev.registration_deadline or "not stated",
        "deadline_is": _deadline_is(ev), "days_left": "" if ev.days_left is None else ev.days_left, "status": ev.status.value,
        "mode": ev.mode.value, "venue": ev.venue or "not stated", "region": ev.region or "not stated",
        "eligibility_label": ev.eligibility_label.value, "eligibility_reason": ev.eligibility_reason,
        "eligibility_text": ev.eligibility_text or "not stated", "team_size": ev.team_size or "not stated",
        "fee": ev.fee or "not stated", "prize_pool": ev.prize_pool or "not stated",
        "themes": "; ".join(ev.themes), "door_level": ev.door.level, "door_label": ev.door.label,
        "door_quote": ev.door.quote or "", "bait_flags": "; ".join(ev.bait_flags),
        "matches_interests": "; ".join(ev.fit.matched), "register_count": "" if ev.register_count is None else ev.register_count,
        "event_url": ev.event_url, "registration_url": ev.registration_url or "",
        "sources": "; ".join(ev.sources), "retrieved_at": ev.retrieved_at.isoformat(timespec="seconds"),
    }


def to_csv(events: list[Event]) -> str:
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=CSV_FIELDS)
    w.writeheader()
    for ev in events:
        w.writerow({k: csv_safe(v) for k, v in _row(ev).items()})
    return buf.getvalue()


def to_json(events: list[Event], meta: dict | None = None) -> str:
    return json.dumps(
        {"meta": meta or {}, "events": [json.loads(ev.model_dump_json()) for ev in events]},
        ensure_ascii=False, indent=2,
    )


def to_digest(events: list[Event], *, title: str = "SideDoor weekly digest", top: int = 10) -> str:
    """A short, shareable plain-text digest for WhatsApp, Telegram or email."""
    lines = [title, ""]
    for i, ev in enumerate(events[:top], 1):
        when = ev.start_date or "dates not stated"
        what = ev.deadline_label if ev.deadline_label not in (None, "Deadline") else "closes"
        closes = f"{what.lower()} in {ev.days_left} day(s)" if ev.days_left is not None and ev.days_left >= 0 else "deadline not stated"
        door = f" | Door {ev.door.level}: {ev.door.label}" if ev.door.level else ""
        lines.append(f"{i}. {ev.event_name} ({ev.mode.value}, {when}) - {closes}{door}")
        lines.append(f"   {ev.eligibility_label.value}: {ev.eligibility_reason}")
        lines.append(f"   {ev.registration_url or ev.event_url}")
    lines += ["", "Live data, time-stamped. Confirm on the official page before you register."]
    return "\n".join(lines)


def _esc(s: str) -> str:
    return s.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")


def _fold(line: str) -> str:
    """RFC 5545 lines are at most 75 octets; continuation lines start with a space."""
    out, cur = [], line.encode()
    while len(cur) > 75:
        cut = 75
        while (cur[cut] & 0xC0) == 0x80:  # never split a UTF-8 sequence
            cut -= 1
        out.append(cur[:cut].decode())
        cur = b" " + cur[cut:]
    out.append(cur.decode())
    return "\r\n".join(out)


def to_ics(events: list[Event], *, calendar_name: str = "SideDoor hackathons") -> str:
    stamp = datetime.now(IST).astimezone(UTC).strftime("%Y%m%dT%H%M%SZ")
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//SideDoor//Hackathon Radar//EN",
             "CALSCALE:GREGORIAN", f"X-WR-CALNAME:{_esc(calendar_name)}", "X-WR-TIMEZONE:Asia/Kolkata"]
    for ev in events:
        url = ev.registration_url or ev.event_url
        desc = (f"Status: {ev.status.value}. Eligibility: {ev.eligibility_label.value} - {ev.eligibility_reason} "
                f"Door Strength {ev.door.level}: {ev.door.label}. Register: {url}. "
                f"Confirm details on the official page before acting.")
        if ev.start_date:
            start = date.fromisoformat(ev.start_date)
            end = date.fromisoformat(ev.end_date) if ev.end_date else start
            lines += ["BEGIN:VEVENT", f"UID:{stable_id(ev.id)}-event@sidedoor", f"DTSTAMP:{stamp}",
                      f"DTSTART;VALUE=DATE:{start:%Y%m%d}",
                      f"DTEND;VALUE=DATE:{(max(end, start) + timedelta(days=1)):%Y%m%d}",
                      _fold(f"SUMMARY:{_esc(ev.event_name)}"), _fold(f"DESCRIPTION:{_esc(desc)}"),
                      _fold(f"URL:{url}"), "END:VEVENT"]
        if ev.registration_deadline:
            d = ev.registration_deadline[:10]
            dl = date.fromisoformat(d)
            lines += ["BEGIN:VEVENT", f"UID:{stable_id(ev.id)}-deadline@sidedoor", f"DTSTAMP:{stamp}",
                      f"DTSTART;VALUE=DATE:{dl:%Y%m%d}", f"DTEND;VALUE=DATE:{(dl + timedelta(days=1)):%Y%m%d}",
                      _fold(f"SUMMARY:{_esc(f'{ev.deadline_label}: {ev.event_name}')}"),
                      _fold(f"DESCRIPTION:{_esc(f'{ev.deadline_label}: {_deadline_when(ev)}. {desc}')}"), _fold(f"URL:{url}"),
                      "BEGIN:VALARM", "ACTION:DISPLAY", "TRIGGER:-P1D",
                      _fold(f"DESCRIPTION:{_esc(f'Tomorrow: {ev.deadline_label} ({ev.event_name})')}"),
                      "END:VALARM", "END:VEVENT"]
    lines.append("END:VCALENDAR")
    return "\r\n".join(lines) + "\r\n"
