"""Date parsing for the many formats sources use. Everything ends up as ISO in Asia/Kolkata.

Formats seen live on 14 Dec 2026:
  Unstop    2026-12-20T23:53:13+05:30
  Devfolio  "Starts 16/12/26" (DD/MM/YY), "Jan 22 - 24, 2027", "Applications close in 17d:12h:7m"
  Devpost   "Oct 27 - Dec 22, 2026", "Nov 11, 2026 - Jan 11, 2027"
  MLH       "JAN 08 - 10" under a "### 2027" heading
  Reskilll  "2027-01-30"
  Pages     "15 December 2026, 11:59 PM IST", "31st Dec 2026"
"""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from dateutil import parser as du

IST = ZoneInfo("Asia/Kolkata")

_MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]
_MON = r"(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
_ORD = re.compile(r"(\d)(st|nd|rd|th)\b", re.I)
_DMY_SLASH = re.compile(r"\b(\d{1,2})/(\d{1,2})/(\d{2,4})\b")
_RANGE_SAME_MONTH = re.compile(rf"\b{_MON}\.?\s+(\d{{1,2}})\s*[-–]\s*(\d{{1,2}})(?:,?\s*(\d{{4}}))?", re.I)
_RANGE_TWO_MONTHS = re.compile(
    rf"\b{_MON}\.?\s+(\d{{1,2}})(?:,?\s*(\d{{4}}))?\s*[-–]\s*{_MON}\.?\s+(\d{{1,2}})(?:,?\s*(\d{{4}}))?", re.I
)
_COUNTDOWN = re.compile(r"(\d+)\s*d\s*[:\s]\s*(\d+)\s*h(?:\s*[:\s]\s*(\d+)\s*m)?", re.I)
_ISO = re.compile(r"\b\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}(?::\d{2})?(?:\.\d+)?(?:Z|[+-]\d{2}:?\d{2})?)?\b")


_FROZEN: datetime | None = None


def now_ist() -> datetime:
    """Current time in IST. Tests freeze it with `freeze()` so recorded fixtures stay valid."""
    return _FROZEN or datetime.now(IST)


def freeze(at: datetime | None) -> None:
    global _FROZEN
    _FROZEN = to_ist(at) if at else None


def _month(m: str) -> int:
    m = m.lower()[:3]
    return _MONTHS.index(m) + 1 if m in _MONTHS else 0


def _year_for(month: int, day: int, ref: date, explicit: str | None) -> int:
    if explicit:
        return int(explicit)
    year = ref.year
    # Events listed without a year are upcoming: roll forward if the date already passed long ago.
    try:
        candidate = date(year, month, day)
    except ValueError:
        return year
    if candidate < ref - timedelta(days=60):
        year += 1
    return year


def to_ist(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=IST)
    return dt.astimezone(IST)


def iso_date(d: date | datetime | None) -> str | None:
    if d is None:
        return None
    if isinstance(d, datetime):
        d = to_ist(d).date()
    return d.isoformat()


def iso_datetime(dt: datetime | None) -> str | None:
    return to_ist(dt).isoformat(timespec="minutes") if dt else None


def parse_datetime(text: str | None, *, ref: datetime | None = None, dayfirst: bool = True) -> datetime | None:
    """One point in time. Naive values are taken as IST. Returns None rather than guessing."""
    if not text or not str(text).strip():
        return None
    ref = ref or now_ist()
    s = _ORD.sub(r"\1", str(text)).replace("IST", "").strip()
    if m := _ISO.search(s):
        try:
            return to_ist(du.isoparse(m.group(0).replace(" ", "T")))
        except ValueError:
            pass
    if m := _DMY_SLASH.search(s):
        d, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
        y = y + 2000 if y < 100 else y
        try:
            return datetime(y, mo, d, tzinfo=IST)
        except ValueError:
            return None
    try:
        default = datetime(ref.year, 1, 1)
        dt = du.parse(s, fuzzy=True, dayfirst=dayfirst, default=default)
    except (ValueError, OverflowError):
        return None
    if not re.search(r"\d", s):
        return None
    has_year = bool(re.search(r"\b(19|20)\d{2}\b", s))
    if not has_year:
        dt = dt.replace(year=_year_for(dt.month, dt.day, ref.date(), None))
    return to_ist(dt)


def parse_range(text: str | None, *, ref: datetime | None = None,
                default_year: int | None = None) -> tuple[date | None, date | None]:
    """A start and end date from a range such as 'Jan 22 - 24, 2027' or 'Oct 27 - Dec 22, 2026'."""
    if not text:
        return None, None
    ref = ref or now_ist()
    s = _ORD.sub(r"\1", text)
    year_hint = str(default_year) if default_year else None
    if m := _RANGE_TWO_MONTHS.search(s):
        m1, d1, y1, m2, d2, y2 = m.groups()
        y2v = y2 or y1 or year_hint
        y1v = y1 or (str(int(y2v) - 1) if y2v and _month(m1) > _month(m2) else y2v) if y2v else None
        start = _safe(_year_for(_month(m1), int(d1), ref.date(), y1v), _month(m1), int(d1))
        end = _safe(_year_for(_month(m2), int(d2), ref.date(), y2v), _month(m2), int(d2))
        if start and end and end < start and not y2:
            end = _safe(end.year + 1, end.month, end.day)
        return start, end
    if m := _RANGE_SAME_MONTH.search(s):
        mo, d1, d2, y = m.groups()
        yv = _year_for(_month(mo), int(d1), ref.date(), y or year_hint)
        return _safe(yv, _month(mo), int(d1)), _safe(yv, _month(mo), int(d2))
    single = parse_datetime(s, ref=ref)
    return (single.date(), single.date()) if single else (None, None)


def parse_countdown(text: str | None, *, ref: datetime | None = None) -> datetime | None:
    """'17d:12h:7m' style countdowns (Devfolio's 'Applications close in')."""
    if not text:
        return None
    if m := _COUNTDOWN.search(text):
        days, hours, mins = int(m.group(1)), int(m.group(2)), int(m.group(3) or 0)
        return (ref or now_ist()) + timedelta(days=days, hours=hours, minutes=mins)
    return None


def days_until(dt: datetime | date | None, *, ref: datetime | None = None) -> int | None:
    if dt is None:
        return None
    ref = ref or now_ist()
    if isinstance(dt, datetime):
        return int((to_ist(dt) - ref).total_seconds() // 86400)
    return (dt - ref.date()).days


def _safe(y: int, m: int, d: int) -> date | None:
    try:
        return date(y, m, d)
    except ValueError:
        return None
