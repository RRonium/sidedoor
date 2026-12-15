"""Prep brief: what an event's own page says about what to build, how it is judged, how it runs and
what to submit, plus earlier editions of the same hackathon on Devpost.

Everything here is extraction, in the page's own words. Nothing is summarised, scored or guessed:
a section is listed only when the page has a heading for it, and a part the page does not state is
reported as not stated."""

from __future__ import annotations

import html
import json
import re
from urllib.parse import quote_plus

from .text import clean, name_key

# ---------------------------------------------------------------------- page text with structure

_BLOCK = re.compile(r"<\s*(/?)\s*(p|div|li|ul|ol|h[1-6]|br|tr|td|th|table|section|blockquote)\b[^>]*>", re.I)
_BOLD_ONLY = re.compile(r"^\s*<(strong|b)>(.*?)</\1>\s*:?\s*$", re.I | re.S)
_TAG = re.compile(r"<[^>]+>")
_WS = re.compile(r"[ \t ]+")


def html_to_doc(raw: str | None) -> str:
    """Organiser-written HTML (an Unstop description) as lines that keep their structure: a
    paragraph that is entirely bold, or an h1-h6, becomes a `## heading`; a list item becomes
    `- item`; a table row becomes one line. This is the same shape as the markdown TinyFish Fetch
    returns for a page."""
    if not raw:
        return ""
    out: list[str] = []
    row: list[str] | None = None  # cells of the table row being read
    pos, kind = 0, "p"
    for m in _BLOCK.finditer(raw):
        _emit(out if row is None else row, raw[pos:m.start()], "cell" if row is not None else kind)
        closing, tag = m.group(1), m.group(2).lower()
        if tag == "tr":
            if row:
                out.append("- " + " – ".join(row))
            row = None if closing else []
        elif tag == "table" and closing and row:
            out.append("- " + " – ".join(row))
            row = None
        if not closing:
            kind = "li" if tag == "li" else ("h" if tag[0] == "h" and len(tag) == 2 else "p")
        else:
            kind = "p"
        pos = m.end()
    _emit(out if row is None else row, raw[pos:], "cell" if row is not None else kind)
    if row:
        out.append("- " + " – ".join(row))
    return "\n".join(out)


def _emit(out: list[str], chunk: str, kind: str) -> None:
    if not chunk.strip():
        return
    bold = _BOLD_ONLY.match(chunk.strip())
    text = re.sub(r"\s+", " ", html.unescape(_TAG.sub(" ", chunk))).strip()
    if not text:
        return
    if kind == "cell":
        out.append(text)
    elif kind == "h" or (bold and kind == "p" and len(text) <= 120):
        out.append(f"## {text.rstrip(':').strip()}")
    elif kind == "li":
        out.append(f"- {text}")
    else:
        out.append(text)


# ------------------------------------------------------------------------------------ sections

# What a heading has to say for its section to be listed, most specific first. A heading is
# matched on its own words only; body text never decides what a section is.
SECTIONS: list[tuple[str, str, re.Pattern[str]]] = [
    ("team", "Who can enter and team rules",
     re.compile(r"\beligibility\b|who (?:can|may|should) (?:participate|apply|join|register|take part|enter)|who is eligible"
                r"|participation criteria"
                r"|team (?:size|composition|formation|structure|rules)", re.I)),
    ("judging", "How it is judged",
     re.compile(r"\bjudg(?:ing|ed|e?ment)\b|evaluat|assessment criteria|selection criteria|scoring|marking scheme"
                r"|\bcriteria\b|\brubric\b", re.I)),
    ("submission", "What to submit",
     re.compile(r"submission|what to submit|how to submit|deliverable|what to build|\brequirements?\b", re.I)),
    ("problem", "Problem statements and themes",
     re.compile(r"problem statement|problem track|\bthemes?\b|\btracks?\b(?!\s+record)|\bdomains?\b|focus areas?"
                r"|innovation areas?|challenge (?:areas?|statements?|tracks?|themes?)|\bcategories\b|use cases?", re.I)),
    ("rounds", "Rounds and timeline",
     re.compile(r"\brounds?\b|\bstages?\b|\bphases?\b|timeline|schedule|event flow|event structure|hackathon structure"
                r"|\bformat\b|important dates|key dates|\bagenda\b|itinerary|\bprocess\b|how it works", re.I)),
    ("rules", "Rules",
     re.compile(r"\brules?\b|guidelines?|terms (?:and|&) conditions|code of conduct|instructions|regulations"
                r"|do'?s (?:and|&) don'?ts|important notes?", re.I)),
]
# "Round 1: Idea submission", "Stage 2 – Prototype": a named step, whatever else its name says.
_STEP = re.compile(r"^(?:round|stage|phase|level|step|day)\s*[-#]?\s*(?:\d+|one|two|three|four|five|i{1,3}|iv|v)\b", re.I)
ORDER = ["problem", "judging", "rounds", "submission", "team", "rules"]
TITLES = {key: title for key, title, _ in SECTIONS}

# Headings that start a different part of the page. Under "Problem statements" each statement
# often has a heading of its own, so an unknown heading there is kept as a sub-heading; one of
# these ends the section instead.
_OTHER = re.compile(
    r"^(?:about|overview|introduction|description|event (?:details|description|highlights)|highlights|why\b|who\b|how\b"
    r"|what (?:you|we|is|are)\b|perks?|benefits?|rewards?|prizes?|awards?|certificat|contact|faq|frequently|regist"
    r"|sponsors?|partners?|organi[sz]|venue|location|dates?\b|fees?\b|note\b|important\b|join\b|follow\b|social"
    r"|key features|opportunit|outcomes?|mentors?|judges\b|jury|speakers?|resources|support|queries|disclaimer"
    r"|accommodation|travel|food|contact us|reach us|get in touch|connect with)", re.I)

# Words that mark a part of the page a brief does not copy, wherever they sit in the heading
# ("Bonus Prizes", "Our Judges").
_OTHER_ANY = re.compile(r"\bprizes?\b|\bawards?\b|\brewards?\b|\bbonus\b|\bsponsors?\b|\bjudges\b|\bjury\b|\bmentors?\b"
                        r"|\bfaqs?\b|\bcontact\b", re.I)
_HEADING = re.compile(r"^\s{0,3}(#{1,6})\s+(.+?)\s*#*\s*$")
_BOLD_LINE = re.compile(r"^\s*(?:[-*]\s+)?(?:\*\*|__)(.+?)(?:\*\*|__)\s*:?\s*$")
_BULLET = re.compile(r"^\s*(?:[-*+•▪◦‣·]|\d{1,2}[.)])\s+(.*)$")
_LINK = re.compile(r"!?\[([^\]]*)\]\([^)]*\)")
_EMPH = re.compile(r"(\*\*|__|\*|`)")
_INLINE_LABEL = re.compile(r"^\s*(?:[-*]\s+)?(?:\*\*|__)([^*_]{3,60}?):?(?:\*\*|__)\s*:?\s*(\S.*)$")
_PLAIN_LABEL = re.compile(r"^\s*(?:[-*]\s+)?([A-Za-z][A-Za-z &/'-]{2,40}?)\s*:\s+(\S.*)$")

MAX_ITEMS, MAX_ITEM_CHARS, MAX_SECTION_CHARS = 40, 420, 4200


def _heading(line: str) -> tuple[str, int | None] | None:
    """A heading's text and its depth (1 to 6). A line that is only bold counts as a heading whose
    depth is not known."""
    m = _HEADING.match(line)
    if m:
        return _plain(m.group(2)), len(m.group(1))
    m = _BOLD_LINE.match(line)
    if m and len(m.group(1)) <= 120:
        return _plain(m.group(1)), None
    return None


def _plain(text: str) -> str:
    text = _LINK.sub(lambda m: m.group(1), text)
    return clean(_EMPH.sub("", text)).strip(" :-–—")


def classify(heading: str) -> str | None:
    """The section a heading starts, or None. Long headings are sentences, not section names."""
    if len(heading) > 90:
        return None
    if _STEP.match(heading):
        return "rounds"
    for key, _title, pattern in SECTIONS:
        if pattern.search(heading):
            return key
    return None


def extract(doc: str | None) -> list[dict]:
    """Sections found in a page, in a fixed order, each with the page's own heading and lines.

    Returns `[{key, title, heading, items: [{text, sub}], truncated}]`. `sub` marks a line that
    was a sub-heading on the page (a named problem statement, a round's name)."""
    found: dict[str, dict] = {}
    current: dict | None = None
    skip_below: int | None = None  # depth of a part being passed over ("Prizes"); its sub-headings go with it

    def section(key: str, heading: str) -> dict:
        sec = found.get(key)
        if sec is None:
            sec = found[key] = {"key": key, "title": TITLES[key], "heading": heading, "items": [], "truncated": False,
                                "_chars": 0}
        return sec

    for raw in (doc or "").splitlines():
        line = raw.rstrip()
        if not line.strip():
            continue
        heading = _heading(line)
        if heading:
            head, depth = heading
            if skip_below is not None and depth is not None and depth > skip_below:
                continue  # "Track 1: 1st place" under "Prizes" is a prize, not a track
            label, _, value = head.partition(":")
            if _STEP.match(head):  # a named step is listed under rounds, with its own name
                current = section("rounds", head)
                _add(current, head, sub=True)
            elif value.strip() and classify(label.strip()):  # "Theme: Smartify the physical world"
                current = section(classify(label.strip()), label.strip())
                _add(current, value.strip())
            elif classify(head):
                first = classify(head) not in found
                current = section(classify(head), head)
                if not first:
                    _add(current, head, sub=True)  # the page has this section in two places
            elif (current is not None and current["key"] in ("problem", "rounds") and len(head) <= 80
                  and head[-1:] not in ".!?" and not _OTHER.match(head) and not _OTHER_ANY.search(head)):
                _add(current, head, sub=True)  # a named problem statement or step
            else:
                current, skip_below = None, depth
                continue
            skip_below = None
            continue
        if current is None:
            # "Tracks: agriculture, healthcare" on one line is a section of its own.
            m = _INLINE_LABEL.match(line) or _PLAIN_LABEL.match(line)
            label = _plain(m.group(1)) if m else ""
            if m and classify(label) and classify(label) not in found:
                _add(section(classify(label), label), _plain(m.group(2)))
            continue
        b = _BULLET.match(line)
        _add(current, _plain(b.group(1) if b else line))
    out = []
    for key in ORDER:
        sec = found.get(key)
        if sec and sec["items"]:
            sec.pop("_chars", None)
            out.append(sec)
    return out


def _add(sec: dict, text: str, *, sub: bool = False) -> None:
    if not text or sec["truncated"]:
        return
    if len(sec["items"]) >= MAX_ITEMS or sec["_chars"] + len(text) > MAX_SECTION_CHARS:
        sec["truncated"] = True
        return
    if len(text) > MAX_ITEM_CHARS:
        text = text[:MAX_ITEM_CHARS].rsplit(" ", 1)[0] + " …"
    if sec["items"] and sec["items"][-1]["text"] == text:
        return
    sec["items"].append({"text": text, "sub": sub})
    sec["_chars"] += len(text)


def missing(sections: list[dict]) -> list[str]:
    """Titles of the parts the page has no heading for."""
    have = {s["key"] for s in sections}
    return [TITLES[k] for k in ("problem", "judging", "rounds", "submission") if k not in have]


# ----------------------------------------------------------------------- earlier editions (Devpost)

DEVPOST_SEARCH = "https://devpost.com/api/hackathons?search={q}&status[]=ended"
_YEAR = re.compile(r"\b(?:19|20)\d{2}\b")
_EDITION = re.compile(r"\b(?:[vs]\d+(?:\.\d+)?|\d+(?:\.\d+)?|\d+(?:st|nd|rd|th)|season|edition|vol(?:ume)?|chapter"
                      r"|ii|iii|iv|vi|vii|viii|ix)\b", re.I)
_EVENT_WORDS = {"hackathon", "hackathons", "challenge", "edition", "finale", "fest", "competition", "contest"}
_GENERIC = {"hackathon", "hackathons", "hack", "hacks", "challenge", "global", "national", "international", "the", "a",
            "an", "of", "for", "and", "with", "by", "at", "in", "on", "online", "virtual", "annual", "level", "open",
            "x", "india", "world", "grand", "finale", "fest", "edition"}
_SUBTITLE = re.compile(r"\s*(?::|\s[-–—|]\s)\s*")


def series_name(event_name: str) -> str:
    """The part of a name that stays the same from year to year: "Buildfest 2026: Ship it"
    -> "Buildfest". Empty when nothing distinctive is left."""
    head = _SUBTITLE.split(event_name.strip(), maxsplit=1)[0]
    head = _EDITION.sub(" ", _YEAR.sub(" ", head))
    words = [w for w in re.split(r"\s+", clean(head)) if w]
    while words and name_key(words[-1]) in _EVENT_WORDS:
        words.pop()
    while words and name_key(words[0]) in {"the", "a", "an"}:
        words.pop(0)
    name = " ".join(words).strip(" -–—:|")
    return name if len(name_key(name).replace(" ", "")) >= 3 else ""


def _tokens(name: str) -> set[str]:
    return {t for t in name_key(_YEAR.sub(" ", name)).split() if t not in _GENERIC and len(t) >= 2}


def _org_key(name: str | None) -> str:
    return name_key(name) if name and name.strip() else ""  # name_key("") is a placeholder, not a name


def _same_org(a: str, b: str) -> bool:
    """Two organiser names are the same when one's words are all in the other's
    ("Acme" and "Acme Pty Ltd")."""
    ta, tb = set(a.split()), set(b.split())
    return bool(ta) and bool(tb) and (ta <= tb or tb <= ta)


def past_queries(event_name: str, organiser: str | None) -> list[tuple[str, str]]:
    """Devpost searches to run: `[(kind, url)]` with kind "series" or "organiser"."""
    out: list[tuple[str, str]] = []
    series = series_name(event_name)
    if series:
        out.append(("series", DEVPOST_SEARCH.format(q=quote_plus(series))))
    org = clean(organiser or "")
    if len(org) >= 3 and _org_key(org) != _org_key(series):
        out.append(("organiser", DEVPOST_SEARCH.format(q=quote_plus(org))))
    return out


def past_editions(event_name: str, organiser: str | None, event_url: str, bodies: dict[str, str],
                  *, limit: int = 6) -> list[dict]:
    """Ended hackathons on Devpost that belong with this event. `bodies` maps "series" and
    "organiser" to the JSON text of that search.

    Same series: every distinctive word of the series name is in the earlier title, and either the
    organiser is the same, or the name is distinctive enough on its own (two words, or one long
    one). Same organiser: Devpost's own organiser field is equal. Anything else is left out."""
    want = _tokens(series_name(event_name))
    org = _org_key(organiser)
    here = event_url.rstrip("/").lower()
    seen: set[str] = set()
    rows: list[dict] = []
    for kind in ("series", "organiser"):
        try:
            body = json.loads(bodies.get(kind) or "{}")
        except ValueError:
            continue
        items = body.get("hackathons") if isinstance(body, dict) else None
        for h in items if isinstance(items, list) else []:
            if not isinstance(h, dict):
                continue
            title, url = clean(h.get("title") or ""), (h.get("url") or "").strip()
            if not title or not url.startswith("http") or url.rstrip("/").lower() in seen | {here}:
                continue
            if h.get("open_state") != "ended":
                continue
            their_org = _org_key(h.get("organization_name"))
            same_org = _same_org(org, their_org)
            distinctive = len(want) >= 2 or any(len(t) >= 6 for t in want)
            # A name alone is enough only when one side does not say who organised it.
            in_series = bool(want) and want <= _tokens(title) and (same_org or (distinctive and not (org and their_org)))
            if kind == "series" and not in_series:
                continue
            if kind == "organiser" and not same_org:
                continue
            seen.add(url.rstrip("/").lower())
            prize = clean(html.unescape(_TAG.sub("", h.get("prize_amount") or "")))
            regs = h.get("registrations_count")
            rows.append({
                "title": title, "url": url, "relation": "same series" if in_series else "same organiser",
                "dates": clean(h.get("submission_period_dates") or "") or None,
                "organiser": clean(h.get("organization_name") or "") or None,
                "registrations": regs if isinstance(regs, int) else None,
                "prize": prize if prize and prize not in ("$0", "$") else None,
                "winners_announced": h.get("winners_announced") is True,
                "gallery_url": (h.get("submission_gallery_url") or "").strip() or None,
                "_year": max((int(y) for y in _YEAR.findall(h.get("submission_period_dates") or "")), default=0),
            })
    rows.sort(key=lambda r: (r["relation"] != "same series", -r["_year"], r["title"]))
    for r in rows:
        r.pop("_year")
    return rows[:limit]


# ------------------------------------------------------------------- projects in a Devpost gallery

_CARD = re.compile(r'<div class="[^"]*\bgallery-item\b.*?(?=<div class="[^"]*\bgallery-item\b|\Z)', re.S)
_CARD_URL = re.compile(r'<a[^>]*\blink-to-software\b[^>]*href="([^"]+)"|<a[^>]*href="([^"]+)"[^>]*\blink-to-software\b')
_CARD_TITLE = re.compile(r"<h5[^>]*>(.*?)</h5>", re.S)
_CARD_TAGLINE = re.compile(r'<p[^>]*\btagline\b[^>]*>(.*?)</p>', re.S)
_CARD_WINNER = re.compile(r'<img[^>]*\bclass="[^"]*\bwinner\b')


def gallery_projects(html_text: str | None) -> list[dict]:
    """Projects on one page of a Devpost project gallery, in the page's order:
    `[{title, tagline, url, winner}]`. `winner` is Devpost's own "Winner" ribbon on the card.
    People's names on the cards are not read."""
    out = []
    for card in _CARD.findall(html_text or ""):
        url = _CARD_URL.search(card)
        title = _CARD_TITLE.search(card)
        if not url or not title:
            continue
        tagline = _CARD_TAGLINE.search(card)
        text = lambda m: clean(html.unescape(_TAG.sub(" ", m.group(1)))) if m else ""  # noqa: E731
        link = html.unescape(url.group(1) or url.group(2))
        if not text(title) or not link.startswith("https://devpost.com/"):
            continue
        out.append({"title": text(title), "tagline": text(tagline) or None, "url": link,
                    "winner": bool(_CARD_WINNER.search(card))})
    return out
