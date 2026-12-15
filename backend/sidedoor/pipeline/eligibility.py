"""Eligibility reasoning against the student's profile (FR-3.3). Rules first, always with the
reason; 'unclear' whenever the text does not settle it. Never guesses."""

from __future__ import annotations

import re

from ..models import EligibilityLabel, Event, Profile

_OPEN = re.compile(r"\b(open to all|everyone can apply|anyone can|all students|no restrictions?|"
                   r"open for all|open to everyone|all are welcome|^all$)\b", re.I | re.M)
_COLLEGE = re.compile(r"\b(engineering students?|undergraduates?|college students?|university students?|"
                      r"b\.?tech|be students|students across india|ug students?)\b", re.I)
_PG = re.compile(r"\b(postgraduates?|pg students?|m\.?tech|mba)\b", re.I)
_SCHOOL_ONLY = re.compile(r"\b(high school|school students only|class (9|10|11|12)|k-12)\b", re.I)
_PROFESSIONAL_ONLY = re.compile(r"\b(working professionals? only|professionals only|experienced professionals)\b", re.I)
_WOMEN = re.compile(r"\b(women only|only women|female (participants|students) only|all[- ]women|"
                    r"women in tech only|for women)\b", re.I)
_INVITE = re.compile(r"\binvite[- ]only\b", re.I)
_ONLY_INST = re.compile(r"\b(?:only|exclusively) (?:for|open to) (?:the )?students? of ([A-Z][\w .,&()-]{2,60})", re.I)
_INST_ONLY = re.compile(r"\bstudents? of ([A-Z][\w .,&()-]{2,60}?) only\b", re.I)
_YEAR = re.compile(r"\b(first|second|third|fourth|final|1st|2nd|3rd|4th)[- ]year\b", re.I)
_YEAR_WORDS = {"first": 1, "1st": 1, "second": 2, "2nd": 2, "third": 3, "3rd": 3, "fourth": 4, "4th": 4}


_STOP = {"of", "the", "and", "for", "in", "at", "a", "an"}
_GENERIC = _STOP | {
    "university", "universities", "college", "colleges", "institute", "institutes", "institution",
    "institutions", "school", "schools", "technology", "technological", "engineering", "science",
    "sciences", "management", "studies", "national", "indian", "international", "campus", "deemed",
    "academy", "polytechnic", "education", "research", "student", "students", "department",
}


def _inst_tokens(name: str) -> tuple[set[str], str]:
    """(distinctive words, acronym) of an institution name. Words every college shares
    ("university", "institute", "technology") identify nothing and are left out."""
    words = [w[:-1] if re.fullmatch(r"[A-Z]{2,}s", w) else w for w in re.findall(r"[A-Za-z0-9]+", name)]
    words = [w.lower() for w in words]
    distinct = {w for w in words if w not in _GENERIC and len(w) > 1}
    acronym = "".join(w[0] for w in words if w not in _STOP)
    return distinct, acronym


def same_institution(mine: str, named: str) -> str | None:
    """Is the institution a restriction names the student's own? "yes", "partly" (one name is a
    shorter form of the other, such as "VIT" and "VIT Vellore"), "no", or None when the names
    give nothing to compare."""
    a, a_acr = _inst_tokens(mine)
    b, b_acr = _inst_tokens(named)
    if (len(a_acr) >= 2 and a_acr in b) or (len(b_acr) >= 2 and b_acr in a):
        return "yes"  # "Vellore Institute of Technology" and "VIT"
    if not a or not b:
        return None
    if a == b:
        return "yes"
    small, large = (a, b) if len(a) <= len(b) else (b, a)

    def hit(t: str) -> bool:
        return any(t == u or (min(len(t), len(u)) >= 3 and (t.startswith(u) or u.startswith(t))) for u in large)

    return "partly" if all(hit(t) for t in small) else "no"


def _years_allowed(text: str, profile: Profile) -> tuple[bool, list[int]]:
    found = []
    for m in _YEAR.finditer(text):
        w = m.group(1).lower()
        found.append(4 if w == "final" else _YEAR_WORDS.get(w, 0))
    return bool(found), [f for f in found if f]


def assess(event: Event, profile: Profile) -> tuple[EligibilityLabel, str]:
    text = (event.eligibility_text or "").strip()

    if event.type == "invite-only" or _INVITE.search(text):
        return EligibilityLabel.not_eligible, "The source says this event is invite-only."
    if not text:
        return EligibilityLabel.unclear, "The source gives no eligibility text."

    for rx in (_ONLY_INST, _INST_ONLY):
        if m := rx.search(text):
            named = m.group(1).strip(" .,")
            same = same_institution(profile.institution, named)
            if same == "yes":
                return EligibilityLabel.eligible, f"Restricted to students of {named}, which matches your institution."
            if same == "partly":
                return EligibilityLabel.likely, (f"Restricted to students of {named}, which looks like your "
                                                 f"institution ({profile.institution}); confirm on the page.")
            if same is None:
                return EligibilityLabel.unclear, f"Restricted to students of {named}; check whether that is your institution."
            return EligibilityLabel.not_eligible, f"Restricted to students of {named}."

    if _WOMEN.search(text):
        g = (profile.gender or "").lower()
        if g in {"female", "woman", "women", "f"}:
            return EligibilityLabel.eligible, "Open to women, which matches your profile."
        if g in {"male", "man", "m"}:
            return EligibilityLabel.not_eligible, "The source restricts this event to women."
        return EligibilityLabel.unclear, "The source restricts this event to women; your profile does not say."

    if _SCHOOL_ONLY.search(text) and not _COLLEGE.search(text):
        return EligibilityLabel.not_eligible, "The source limits this event to school students."
    if _PROFESSIONAL_ONLY.search(text) and not _COLLEGE.search(text):
        return EligibilityLabel.not_eligible, "The source limits this event to working professionals."

    mentions_year, years = _years_allowed(text, profile)
    if mentions_year and years:
        if profile.year_of_study in years or (4 in years and profile.year_of_study >= 4):
            return EligibilityLabel.eligible, f"Open to year {profile.year_of_study} students, per the source."
        return EligibilityLabel.not_eligible, f"The source limits entry to year {', '.join(map(str, sorted(set(years))))} students."

    team_note = _team_note(event, profile)

    if _OPEN.search(text):
        return EligibilityLabel.eligible, "The source says it is open to all." + team_note
    if _COLLEGE.search(text):
        return EligibilityLabel.eligible, "Open to college or engineering students, which includes you." + team_note
    if _PG.search(text) and not _COLLEGE.search(text):
        return EligibilityLabel.unclear, "The source mentions postgraduates; undergraduate entry is not stated."
    return EligibilityLabel.unclear, f'The eligibility text ("{text[:90]}") does not settle it.'


def _team_note(event: Event, profile: Profile) -> str:
    if not event.team_size:
        return ""
    m = re.search(r"(\d+)\s*(?:-|–|to)\s*(\d+)", event.team_size)
    if not m:
        return ""
    lo, hi = int(m.group(1)), int(m.group(2))
    if not lo <= profile.team_size <= hi:
        return f" Teams must have {lo} to {hi} members; yours has {profile.team_size}."
    return ""


def apply(events: list[Event], profile: Profile) -> None:
    for ev in events:
        label, reason = assess(ev, profile)
        if label is EligibilityLabel.eligible and "Teams must have" in reason:
            label = EligibilityLabel.likely
        ev.eligibility_label, ev.eligibility_reason = label, reason
