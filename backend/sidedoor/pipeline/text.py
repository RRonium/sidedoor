"""Text helpers shared by adapters and pipeline stages. Pure functions, no I/O."""

from __future__ import annotations

import hashlib
import html
import re
import unicodedata
from functools import lru_cache

_TAG = re.compile(r"<[^>]+>")
_WS = re.compile(r"[ \t ]+")
_SENT_SPLIT = re.compile(r"(?<=[.!?])\s+|\n+")

# Words that signal a career path. Kept deliberately specific; "hiring" alone is common in
# sponsor blurbs, so it only counts as a weak signal (door level 1).
CAREER_STRONG = re.compile(
    r"\b(PPIs?|PPOs?|pre[- ]?placement(?:\s+(?:offers?|interviews?|opportunit(?:y|ies)))?|"
    r"job offers?|full[- ]time (?:offers?|roles?|positions?)|"
    r"internship offers?|paid internships?|internships?(?: opportunit(?:y|ies))?|"
    r"interview(?:s)? (?:with|at|opportunit(?:y|ies))|fast[- ]track(?:ed)? interviews?)\b",
    re.I,
)
CAREER_WEAK = re.compile(
    r"\b(hiring partners?|recruiters?|recruitment|hiring|placement|career opportunit(?:y|ies)|"
    r"job opportunit(?:y|ies))\b",
    re.I,
)
# An offer "at", "with" or "from" somebody. The offer words match in any case; the employer must be
# capitalised, and words that name nobody ("with Stipend", "from Top companies") do not count.
NAMED_OFFER = re.compile(
    r"\b(?i:PPIs?|PPOs?|pre[- ]?placement(?:\s+(?:offers?|interviews?|opportunit(?:y|ies)))?|job offers?|"
    r"internships?|interviews?|full[- ]time (?:offers?|roles?))(?:\s+(?i:offers?|opportunit(?:y|ies)))?"
    r"\s+(?i:at|with|from)\s+"
    r"(?!(?i:stipend|certificates?|top|leading|our|sponsors?|partners?|various|multiple|select(?:ed)?|companies)\b)"
    r"[A-Z0-9][\w&.\-]+",
)
# "No PPO or job offers", "does not guarantee an internship", "a PPO is not provided".
_NEGATED_BEFORE = re.compile(r"\b(?:no|not(?! only)|without|never|neither)\b(?:[ \t]+(?!miss\b)[\w-]+){0,3}[ \t]*$", re.I)
_NEGATED_AFTER = re.compile(r"^(?:[ \t]+[\w-]+){0,3}?[ \t]+(?:is|are|will|shall)[ \t]+not[ \t]+(?:be[ \t]+)?"
                            r"(?:provided|offered|guaranteed|included|given|available)\b", re.I)


def affirmed(rx: re.Pattern[str], line: str) -> bool:
    """True when the line says it, rather than saying there is none."""
    return any(not _NEGATED_BEFORE.search(line[:m.start()]) and not _NEGATED_AFTER.search(line[m.end():])
               for m in rx.finditer(line))


def strip_html(raw: str | None) -> str:
    if not raw:
        return ""
    text = html.unescape(_TAG.sub(" ", raw.replace("<br", "\n<br").replace("</p>", "</p>\n")))
    lines = [_WS.sub(" ", ln).strip() for ln in text.splitlines()]
    return "\n".join(ln for ln in lines if ln)


def clean(text: str | None) -> str:
    if not text:
        return ""
    return _WS.sub(" ", unicodedata.normalize("NFKC", text)).strip()


def sentences(text: str) -> list[str]:
    parts = [clean(p) for p in _SENT_SPLIT.split(text or "")]
    return [p for p in parts if 3 <= len(p) <= 500]


def career_sentences(text: str, *, strong_only: bool = False) -> list[str]:
    out: list[str] = []
    for s in sentences(text):
        strong = CAREER_STRONG.search(s) or (not strong_only and CAREER_WEAK.search(s))
        if strong and s not in out:
            out.append(s)
    return out[:8]


def slug(text: str) -> str:
    t = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "-", t).strip("-")[:80] or "event"


def stable_id(*parts: str | None) -> str:
    raw = "|".join(p or "" for p in parts)
    return hashlib.sha1(raw.encode()).hexdigest()[:12]


_EDITION = re.compile(r"\b(\d+(\.\d+)?|[ivx]+|20\d\d|2k\d\d|s\d+|season \d+|edition|hackathon|hack)\b", re.I)


@lru_cache(maxsize=8192)
def name_key(name: str) -> str:
    """Comparable form of an event name for de-duplication (at most 80 characters: names only)."""
    t = slug(name).replace("-", " ")
    return re.sub(r"\s+", " ", t).strip()


def plain(text: str) -> str:
    """Lower-case ASCII words separated by single spaces, at any length. The same normalisation
    as `name_key`, for searching a name inside a whole page."""
    t = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", " ", t).strip()


@lru_cache(maxsize=8192)
def core_name(name: str) -> str:
    """Name without edition numbers and generic words, used as a secondary dedupe key."""
    t = _EDITION.sub(" ", name_key(name))
    return re.sub(r"\s+", " ", t).strip()


# A unit is a whole word: "$100 merchandise" is a hundred dollars, not a hundred million.
_MONEY_INR = re.compile(r"(?:₹|\brs\.?|\binr)\s*([\d,]+(?:\.\d+)?)(?:\s*(lakhs?|lacs?|l|k|cr|crores?)\b)?", re.I)
_MONEY_USD = re.compile(r"(?:\$|\busd)\s*([\d,]+(?:\.\d+)?)(?:\s*(k|m|million)\b)?", re.I)
_UNITS = {"lakh": 1e5, "lakhs": 1e5, "lac": 1e5, "lacs": 1e5, "l": 1e5, "k": 1e3, "cr": 1e7, "crore": 1e7,
          "crores": 1e7, "m": 1e6, "million": 1e6}

_PRIZE_TOTAL = re.compile(r"\b(?:prize ?(?:pool|money|fund)s?|total (?:prizes?|rewards?)|prizes? (?:worth|of)|(?:in|cash) prizes?)\b", re.I)
_PRIZE_WORD = re.compile(r"\b(?:prizes?|rewards?|bount(?:y|ies)|winn(?:er|ers|ing)|win|award(?:s|ed)?|runners?[- ]?up|"
                         r"(?:1st|2nd|3rd|first|second|third) (?:place|prize|rank))\b", re.I)
_NOT_A_PRIZE = re.compile(r"\b(?:raised|raises|funding|funded|valuation|revenue|last year|previous(?:ly)?|past)\b", re.I)
_OTHER_MONEY = re.compile(r"\b(?:fees?|tickets?|entry|costs?|stipend|salary|ctc|lpa|partners?|referr\w+|merchandise|merch|"
                          r"swag|credits?|kits?)\b", re.I)


def parse_money(text: str | None, usd_inr: float) -> tuple[float | None, str | None]:
    """Largest amount in the text, in INR. Returns (amount_inr, currency_seen)."""
    if not text:
        return None, None
    best: float | None = None
    cur = None
    for m in _MONEY_INR.finditer(text):
        val = _num(m.group(1)) * _UNITS.get((m.group(2) or "").lower(), 1)
        if val and (best is None or val > best):
            best, cur = val, "INR"
    for m in _MONEY_USD.finditer(text):
        val = _num(m.group(1)) * _UNITS.get((m.group(2) or "").lower(), 1) * usd_inr
        if val and (best is None or val > best):
            best, cur = val, "USD"
    return best, cur


def parse_prize(text: str | None, usd_inr: float) -> float | None:
    """The largest prize amount a page states, in INR. A page also mentions fees, funding and
    merchandise, so an amount counts only on a line that speaks of a prize, or in the lines under a
    heading that does; a line stating the prize pool is preferred to any other."""
    total: list[str] = []
    other: list[str] = []
    under = False  # inside a section headed "Prizes"
    for raw in (text or "").splitlines():
        line = raw.strip()
        if not line:
            continue
        has_money = parse_money(line, usd_inr)[0] is not None
        if not has_money:
            if line.startswith("#") or (len(line) <= 40 and _PRIZE_WORD.search(line)):
                under = bool(_PRIZE_WORD.search(line))
            continue
        if _NOT_A_PRIZE.search(line):
            continue
        if _PRIZE_TOTAL.search(line):
            total.append(line)
        elif (under or _PRIZE_WORD.search(line)) and not _OTHER_MONEY.search(line):
            other.append(line)
    return parse_money("\n".join(total or other), usd_inr)[0]


def inr(amount: float | None) -> str | None:
    """Indian digit grouping: 175000 -> '₹1,75,000'."""
    if amount is None:
        return None
    n = round(amount)
    s = str(abs(n))
    head, tail = s[:-3], s[-3:]
    parts = []
    while len(head) > 2:
        parts.insert(0, head[-2:])
        head = head[:-2]
    if head:
        parts.insert(0, head)
    return ("-" if n < 0 else "") + "₹" + ",".join([*parts, tail]) if parts else f"₹{tail}"


def _num(s: str) -> float:
    try:
        return float(s.replace(",", ""))
    except ValueError:
        return 0.0
