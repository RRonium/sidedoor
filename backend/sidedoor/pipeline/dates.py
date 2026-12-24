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
_DASH = r"\s*(?:[-–—]|to|until|till)\s*"
_RANGE_SAME_MONTH = re.compile(rf"\b{_MON}\.?\s+(\d{{1,2}}){_DASH}(\d{{1,2}})(?:,?\s*(\d{{4}}))?", re.I)
_RANGE_TWO_MONTHS = re.compile(
    rf"\b{_MON}\.?\s+(\d{{1,2}})(?:,?\s*(\d{{4}}))?{_DASH}{_MON}\.?\s+(\d{{1,2}})(?:,?\s*(\d{{4}}))?", re.I
)
# The same two shapes with the day first: "15-17 January 2027", "28 Dec 2026 to 3 Jan 2027".
_DMY_SAME_MONTH = re.compile(rf"\b(\d{{1,2}}){_DASH}(\d{{1,2}})\s+{_MON}\b\.?(?:,?\s*(\d{{4}}))?", re.I)
_DMY_TWO_MONTHS = re.compile(
    rf"\b(\d{{1,2}})\s+{_MON}\b\.?(?:,?\s*(\d{{4}}))?{_DASH}(\d{{1,2}})\s+{_MON}\b\.?(?:,?\s*(\d{{4}}))?", re.I)
# A date needs a day beside a month. Without this, a loose parser reads "2 days left" as the 2nd.
_DAY_AND_MONTH = re.compile(
    rf"\b\d{{1,2}}\s*(?:of\s+)?[-/,]?\s*{_MON}\b|\b{_MON}\b\.?[\s,/-]*\d{{1,2}}(?![\d:])|\b\d{{1,2}}[-.]\d{{1,2}}[-.]\d{{4}}\b", re.I)
_COUNTDOWN = re.compile(r"(\d+)\s*d\s*[:\s]\s*(\d+)\s*h(?:\s*[:\s]\s*(\d+)\s*m)?", re.I)
_ISO = re.compile(r"\b\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}(?::\d{2})?(?:\.\d+)?(?:Z|[+-]\d{2}:?\d{2})?)?\b")


_CLOCK = re.compile(r"\d{1,2}:\d{2}|\d{1,2}\.\d{2}\s*(?:[ap]\.?m\b|hrs\b)|\d\s*[ap]\.?m\b|midnight|noon", re.I)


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
    # Listed without a year: the occurrence from 60 days back to about ten months ahead, so that
    # "28 Dec" read on 2 January is last week, not next December.
    for year in (ref.year - 1, ref.year, ref.year + 1):
        try:
            candidate = date(year, month, day)
        except ValueError:
            continue
        if candidate >= ref - timedelta(days=60):
            return year
    return ref.year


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
    if not _DAY_AND_MONTH.search(s):
        return None
    try:
        default = datetime(2000, 1, 1)  # a leap year, so "29 Feb" parses; the real year follows
        dt = du.parse(s, fuzzy=True, dayfirst=dayfirst, default=default)
    except (ValueError, OverflowError):
        return None
    if not re.search(r"\d", s):
        return None
    years = re.findall(r"\b(?:19|20)\d{2}\b", s)
    if years and str(dt.year) not in years:  # the parser took another number for the year
        return None
    has_year = bool(years)
    if not has_year:
        try:
            dt = dt.replace(year=_year_for(dt.month, dt.day, ref.date(), None))
        except ValueError:  # 29 February with no leap year in reach
            return None
    return to_ist(dt)


def states_time(text: str | None) -> bool:
    return bool(_CLOCK.search(text or ""))


def parse_deadline(text: str | None, *, ref: datetime | None = None) -> datetime | None:
    """Like `parse_datetime`, but a deadline given as a day with no time lasts to the end of that day."""
    dt = parse_datetime(text, ref=ref)
    if dt and (dt.hour, dt.minute, dt.second) == (0, 0, 0) and not states_time(str(text)):
        dt = dt.replace(hour=23, minute=59)
    return dt


def parse_range(text: str | None, *, ref: datetime | None = None,
                default_year: int | None = None) -> tuple[date | None, date | None]:
    """A start and end date from a range such as 'Jan 22 - 24, 2027' or 'Oct 27 - Dec 22, 2026'."""
    if not text:
        return None, None
    ref = ref or now_ist()
    s = _ORD.sub(r"\1", text)
    year_hint = str(default_year) if default_year else None
    for rx in (_ISO, _DMY_SLASH):  # "2027-01-15 to 2027-01-17", "15/01/2027 - 17/01/2027"
        if len(found := [m.group(0) for m in rx.finditer(s)]) >= 2:
            first, last = (parse_datetime(x, ref=ref) for x in found[:2])
            if first and last and last >= first:
                return first.date(), last.date()
    if m := _DMY_TWO_MONTHS.search(s) or _RANGE_TWO_MONTHS.search(s):
        if m.re is _DMY_TWO_MONTHS:
            d1, m1, y1, d2, m2, y2 = m.groups()
        else:
            m1, d1, y1, m2, d2, y2 = m.groups()
        y2v = y2 or y1 or year_hint or str(_year_for(_month(m2), int(d2), ref.date(), None))
        y1v = y1 or (str(int(y2v) - 1) if y2v and _month(m1) > _month(m2) else y2v) if y2v else None
        start = _safe(_year_for(_month(m1), int(d1), ref.date(), y1v), _month(m1), int(d1))
        end = _safe(_year_for(_month(m2), int(d2), ref.date(), y2v), _month(m2), int(d2))
        if start and end and end < start and not y2:
            end = _safe(end.year + 1, end.month, end.day)
        return start, end
    if m := _DMY_SAME_MONTH.search(s) or _RANGE_SAME_MONTH.search(s):
        if m.re is _DMY_SAME_MONTH:
            d1, d2, mo, y = m.groups()
        else:
            mo, d1, d2, y = m.groups()
        yv = _year_for(_month(mo), int(d2), ref.date(), y or year_hint)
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
