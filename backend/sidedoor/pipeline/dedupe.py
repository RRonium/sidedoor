"""Cross-source de-duplication. Merges the same event listed on several platforms while keeping
every source link (FR-3.2).

Showing one event twice is a small annoyance; merging two hides one of them and mixes their facts.
So two listings merge only when nothing tells them apart: a city, track, audience, edition or year in
one name that the other lacks, different organisers, different places or incompatible dates."""

from __future__ import annotations

import re
import unicodedata
from datetime import date

from rapidfuzz import fuzz

from ..models import Event
from .eligibility import same_institution

# Which source wins when two disagree. An event's own page beats an aggregator.
SOURCE_RANK = ["devfolio", "unstop", "devpost", "hackerearth", "hack2skill", "college", "mlh", "reskilll", "luma"]


def _rank(src: str) -> int:
    return SOURCE_RANK.index(src) if src in SOURCE_RANK else len(SOURCE_RANK)


def _d(s: str | None) -> date | None:
    try:
        return date.fromisoformat(s[:10]) if s else None
    except ValueError:
        return None


# Words that do not tell two events apart, and words so common in names that they identify nothing.
_FILLER = {"hackathon", "hackathons", "hack", "the", "of", "and", "for", "by", "in", "at", "on", "edition", "season",
           "national", "level", "annual", "official"}
_COMMON = {"ai", "ml", "gen", "genai", "code", "coding", "data", "tech", "web", "web3", "sprint", "challenge", "innovation",
           "build", "ideathon", "codeathon", "buildathon", "datathon", "college", "student", "students", "online",
           "smart", "india", "open", "global", "international", "winter", "summer"}
_PLACE_ALIASES = {"bangalore": "bengaluru", "bombay": "mumbai", "gurgaon": "gurugram", "madras": "chennai",
                  "calcutta": "kolkata"}
_PLACE_FILLER = {"india", "in", "usa", "us", "united", "states", "uk", "city", "campus", "university", "college",
                 "institute", "of", "technology", "engineering", "and", "the", "school", "hall", "road", "new", "online",
                 "virtual"}


def _tokens(name: str) -> list[str]:
    s = unicodedata.normalize("NFKC", name).casefold().replace("'", "").replace("’", "")
    s = re.sub(r"(\d)\.0\b", r"\1", s)  # "11.0" and "11" are one edition
    s = re.sub(r"\b2k(\d\d)\b", r"20\1", s)
    s = re.sub(r"\b(\d+)(?:st|nd|rd|th)\b", r"\1", s)
    return re.findall(r"[^\W_]+", s)


def _is_year(t: str) -> bool:
    return re.fullmatch(r"20\d\d", t) is not None


def _same_word(x: str, y: str) -> bool:
    """A spelling slip in a long word. Short words, and anything with a digit, must be equal."""
    return x == y or (min(len(x), len(y)) >= 6 and x.isalpha() and y.isalpha() and fuzz.ratio(x, y) >= 88)


def _names_agree(a: Event, b: Event, dates_match: bool) -> bool:
    ta, tb = _tokens(a.event_name), _tokens(b.event_name)
    years_a, years_b = {t for t in ta if _is_year(t)}, {t for t in tb if _is_year(t)}
    if years_a and years_b and not years_a & years_b:
        return False
    wa, wb = ([t for t in ts if t not in _FILLER and not _is_year(t)] for ts in (ta, tb))
    if not wa or not wb:  # "Hackathon": the name says nothing, so only the organiser can
        return ta == tb
    if "".join(wa) == "".join(wb):  # the same words, spaced differently
        return True
    extra = [t for t in wa if not any(_same_word(t, u) for u in wb)] + \
            [t for t in wb if not any(_same_word(t, u) for u in wa)]
    # An edition number on one side only needs the same dates.
    return not extra or (dates_match and all(t.isdigit() for t in extra) and len(extra) == 1)


def _organisers_agree(a: Event, b: Event) -> bool | None:
    """None when it cannot be told: one is missing, or is a web address rather than a name."""
    oa, ob = (a.organiser or "").strip(), (b.organiser or "").strip()
    if not oa or not ob or any(re.fullmatch(r"[\w-]+(\.[\w-]+)+", o) for o in (oa, ob)):
        return None
    return fuzz.token_set_ratio(oa.lower(), ob.lower()) >= 80 or same_institution(oa, ob) in ("yes", "partly")


def _places(ev: Event) -> set[str]:
    words = re.findall(r"[^\W\d_]+", (ev.venue or "").casefold())
    return {_PLACE_ALIASES.get(w, w) for w in words if len(w) > 2 and w not in _PLACE_FILLER}


def same_event(a: Event, b: Event) -> bool:
    sa, sb = _d(a.start_date), _d(b.start_date)
    dates_match = bool(sa and sb and abs((sa - sb).days) <= 1)
    if not _names_agree(a, b, dates_match):
        return False
    organisers = _organisers_agree(a, b)
    if organisers is False:
        return False
    pa, pb = _places(a), _places(b)
    if pa and pb and not pa & pb:
        return False
    # Different editions share names: require compatible dates when both are known.
    if sa and sb and abs((sa - sb).days) > 4:
        return False
    ea, eb = _d(a.end_date), _d(b.end_date)
    if not (sa and sb) and ea and eb and abs((ea - eb).days) > 7:
        return False
    da, db = _d(a.registration_deadline), _d(b.registration_deadline)
    if da and db and abs((da - db).days) > 60:
        return False
    # "AI Hackathon" could be anybody's: it takes the same organiser, or the same dates, to be one event.
    words = {t for t in _tokens(a.event_name) if t not in _FILLER | _COMMON and not t.isdigit()}
    return bool(words) or organisers is True or dates_match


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
    if a.registration_deadline is None:  # the day count belongs to the deadline just taken from b
        merged.days_left = b.days_left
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
    merged.merged_ids = [*a.merged_ids, b.id, *b.merged_ids]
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
