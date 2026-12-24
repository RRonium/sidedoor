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
_NAMED = r"(?:[\w,&/-]+ ){0,6}?students? (?:of|from|at) (?P<inst>[A-Z][\w .,&()'’-]{1,80})"
_ONLY_INST = re.compile(rf"\b(?:only|exclusively|restricted to|limited to) (?:(?:for|open to|to) )?(?:the )?(?:current )?{_NAMED}", re.I)
_INST_ONLY = re.compile(r"\bstudents? (?:of|from|at) (?P<inst>[A-Z][\w .,&()'’-]{1,80}?) only\b", re.I)
_SOME_INST = re.compile(rf"\b(?:open to|for) (?:all )?(?:the )?{_NAMED}", re.I)
_NOT_OPEN = re.compile(r"\bnot open (?:to|for) (?:all|everyone)\b", re.I)

# Years of study. A year rule is a list of years ("1st, 2nd and 3rd year", "2nd to 4th year", "year 2
# or 3") and what the sentence does with it: limits entry to them, leaves them out, or only mentions them.
_ORDINAL = r"(?:first|second|third|fourth|fifth|1st|2nd|3rd|4th|5th|pre[- ]?final|penultimate|final|last)"
_JOIN = r"(?:\s*(?:,\s*and|,\s*or|,|/|&|\+|and|or|to|through|-|–)\s*)"
_YEAR_LIST = re.compile(rf"\b{_ORDINAL}(?:[- ]years?)?(?:{_JOIN}{_ORDINAL}(?:[- ]years?)?)*(?<=year|ears)\b"
                        rf"|\byears? [1-5](?:{_JOIN}(?:year )?[1-5])*\b(?!\s*(?:years?|%|\+))", re.I)
_YEAR_ITEM = re.compile(rf"{_ORDINAL}|\b[1-5]\b", re.I)
_YEAR_WORDS = {"first": 1, "1st": 1, "second": 2, "2nd": 2, "third": 3, "3rd": 3, "fourth": 4, "4th": 4,
               "fifth": 5, "5th": 5}
_OTHER_YEAR_RULE = re.compile(r"\b(?:passing[- ]?out|pass[- ]?outs?|batch(?:es)? of|graduating in|graduation year|"
                              r"20\d\d (?:batch|graduates?|pass)|(?:I{1,3}|IV)(?:\s*(?:,|/|&|and|to|-)\s*(?:I{1,3}|IV))* years?)\b", re.I)
_YEAR_NOT_STUDY = re.compile(r"^\W*(?:projects?|editions?|running|in a row|anniversary|of (?:the )?(?:event|hackathon|college))\b", re.I)
_LEFT_OUT_BEFORE = re.compile(r"\b(?:except(?:ing|\s+for)?|excluding|excludes?|other than|apart from|barring|but not|"
                              r"not (?:open |eligible |meant )?(?:to|for)|no|not)\s+(?:the |any |for )?$", re.I)
_LEFT_OUT_AFTER = re.compile(r"^\s*(?:\w+\s+){0,2}?(?:(?:are|is) (?:not|excluded|ineligible)|cannot|can ?not|can['’]t|may not|"
                             r"will not|not (?:eligible|allowed|permitted))\b", re.I)
_MENTION_BEFORE = re.compile(r"\b(?:including|especially|even|also|particularly|preferably|encourage[sd]?|welcomes?)\s+(?:the |our )?$", re.I)
_MENTION_AFTER = re.compile(r"^[^.;\n]{0,40}\b(?:welcome|encouraged|preferred|preference|too|as well|also|can (?:also )?(?:apply|join|participate))\b", re.I)
_QUOTA = re.compile(r"\b(?:at least|at most|atleast|minimum|maximum|one|two|1|2|each team|per team|every team|"
                    r"team leader|leader|captain)\b[^.;\n]{0,40}$", re.I)
_ALL_YEARS = re.compile(r"\b(?:all|any) (?:academic )?years?\b|\bstudents? (?:of|from|in) (?:all|any) (?:the )?years?\b", re.I)


_STOP = {"of", "the", "and", "for", "in", "at", "a", "an"}
_GENERIC = _STOP | {
    "university", "universities", "college", "colleges", "institute", "institutes", "institution",
    "institutions", "school", "schools", "technology", "technological", "engineering", "science",
    "sciences", "management", "studies", "national", "indian", "international", "campus", "deemed",
    "academy", "polytechnic", "education", "research", "student", "students", "department",
}


# Words of `_GENERIC` that still separate two institutions named after one place.
_KINDS = {"technology": "technology", "technological": "technology", "engineering": "engineering", "science": "science",
          "sciences": "science", "management": "management", "national": "national", "indian": "indian",
          "international": "international", "polytechnic": "polytechnic", "research": "research", "education": "education"}
_ANY_INST = re.compile(r"^(?:any|all|india|across|around|every|a|an|each|other|recogni[sz]ed|accredited|various|different|colleges?|universities|"
                       r"(?:engineering|indian|technical|management) (?:colleges|universities|institutes|institutions))\b", re.I)


def _head(name: str) -> tuple[str, set[str]]:
    """The acronym of a name up to its last generic word, and the distinctive words after it, which
    name the campus: "Vellore Institute of Technology Chennai" gives "vit" and {"chennai"}."""
    words = [w.lower() for w in re.findall(r"[A-Za-z0-9]+", name)]
    last = max((i for i, w in enumerate(words) if w in _GENERIC and w not in _STOP), default=-1)
    return "".join(w[0] for w in words[:last + 1] if w not in _STOP), {w for w in words[last + 1:] if w not in _GENERIC}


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
    do not settle it: nothing to compare, the same institution but perhaps another campus, or two
    kinds of institution named after one place."""
    a, a_acr = _inst_tokens(mine)
    b, b_acr = _inst_tokens(named)
    for acr, short, full in ((a_acr, b, a), (b_acr, a, b)):
        if len(acr) >= 2 and acr in short:  # "Vellore Institute of Technology" and "VIT"
            return "yes" if short - {acr} <= full else None  # ... and "VIT Bhopal": a campus we cannot place
    for x, short in ((mine, b), (named, a)):  # "Indian Institute of Technology Bombay" and "IIT Bombay"
        acr, campus = _head(x)
        if len(acr) >= 2 and campus and acr in short:
            rest = short - {acr}
            return "partly" if not rest or rest == campus else "no"
    if not a or not b:
        return None
    if a == b:
        kinds = [{_KINDS[w] for w in re.findall(r"[a-z]+", n.lower()) if w in _KINDS} for n in (mine, named)]
        return "yes" if kinds[0] == kinds[1] else None  # a university and a technology institute of one city
    small, large = (a, b) if len(a) <= len(b) else (b, a)

    def hit(t: str, others: set[str]) -> bool:
        return any(t == u or (min(len(t), len(u)) >= 3 and abs(len(t) - len(u)) <= 3
                              and (t.startswith(u) or u.startswith(t))) for u in others)

    if not all(hit(t, large) for t in small):
        return "no"
    longer = mine if large is a else named
    first = next((w for w in re.findall(r"[a-z0-9]+", longer.lower()) if w in large), "")
    # What the shorter name lacks must be a campus at the end. If it lacks the first word ("IIT Delhi"
    # against "University of Delhi"), the two only share a place.
    return "partly" if hit(first, small) else None


def _match_named(mine: str, named: str) -> str | None:
    """`same_institution`, for a restriction that may name several ("VIT and SRM")."""
    whole = same_institution(mine, named)
    parts = [p.strip() for p in re.split(r",|/|&|\band\b|\bor\b", named) if _inst_tokens(p)[0]]
    if whole == "yes" or len(parts) < 2:
        return whole
    each = [same_institution(mine, p) for p in parts]
    return next((v for v in ("yes", "partly") if v in each), whole if whole != "no" or None not in each else None)


def _restriction(text: str) -> tuple[str, bool] | None:
    """The institution a restriction names, and whether the text says "only"."""
    for rx, only in ((_ONLY_INST, True), (_INST_ONLY, True), (_SOME_INST, False)):
        if m := rx.search(text):
            named = re.split(r"\. |\b(?:who|with|which|that|can|may|are|is|in their|only)\b", m.group("inst"))[0].strip(" .,(")
            if named:
                return named, only
    return None


# How long the student's own course is, when the profile says which degree it is. Checked in this order.
_COURSES = ((5, r"b\.?\s?arch|integrated|dual degree|mbbs|ll\.?b.*(?:ba|bba)|(?:ba|bba).*ll\.?b"),
            (4, r"b\.?\s?tech|b\.?\s?e\b|b\.?\s?pharm|bachelor of (?:technology|engineering)|b\.?\s?des"),
            (2, r"m\.?\s?tech|m\.?\s?sc|m\.?\s?e\b|mba|mca|m\.?\s?com|m\.?\s?a\b|master"))


def _course_years(degree: str | None) -> int | None:
    """None when it is not known. A BSc, BCA, BBA or BA is three or four years, by university."""
    return next((n for n, rx in _COURSES if re.search(rf"\b(?:{rx})", degree or "", re.I)), None)


def _years_in(listed: str, final: int = 4) -> set[int]:
    out: set[int] = set()
    prev = end = 0
    for m in _YEAR_ITEM.finditer(listed):
        w = m.group(0).lower()
        n = final - 1 if w.startswith(("pre", "penultimate")) else final if w in ("final", "last") else \
            _YEAR_WORDS.get(w) or int(w)
        if prev and re.fullmatch(r"(?:[- ]years?)?\s*(?:to|through|-|–)\s*(?:year\s*)?", listed[end:m.start()], re.I):
            out |= set(range(min(prev, n), max(prev, n) + 1))
        out.add(n)
        prev, end = n, m.end()
    return out


def _year_rule(text: str, year: int, course: int | None = None) -> tuple[EligibilityLabel, str] | None:
    """What the text says about the student's year, or None when it sets no year rule. "Not eligible"
    only when the text limits entry to other years or leaves this one out in so many words."""
    limited: set[int] = set()
    left_out: set[int] = set()
    mentioned: set[int] = set()
    unsure = bool(_OTHER_YEAR_RULE.search(text))
    pre_final = final_limits = final_left_out = False
    for m in _YEAR_LIST.finditer(text):
        before = re.split(r"[.;\n]", text[:m.start()])[-1]
        after = re.split(r"[.;\n]", text[m.end():])[0]
        if _YEAR_NOT_STUDY.search(after):
            continue
        years = _years_in(m.group(0), course or 4)
        final = bool(re.search(r"(?<!pre-)(?<!pre )(?<!pre)\b(?:final|last)\b", m.group(0), re.I))
        if _LEFT_OUT_BEFORE.search(before) or _LEFT_OUT_AFTER.search(after):
            left_out |= years
            final_left_out |= final
        elif _QUOTA.search(before):
            unsure = True
        elif _MENTION_BEFORE.search(before) or _MENTION_AFTER.search(after):
            mentioned |= years
        else:
            limited |= years
            final_limits |= final
            pre_final |= bool(re.search(r"pre[- ]?final|penultimate", m.group(0), re.I))
    if not (limited or left_out or mentioned or unsure):
        return None
    unclear = EligibilityLabel.unclear, "The source has a rule about year of study that SideDoor could not settle; check the page."
    # Unless the profile names the degree, "final" is year 4 of a four-year degree, year 3 of a three-year one
    # and later in a longer one.
    three_year = course is None and year == 3
    if year in left_out or (course is None and 4 in left_out and year > 4):
        return EligibilityLabel.not_eligible, f"The source leaves out year {', '.join(map(str, sorted(left_out)))} students."
    if year in limited or (course is None and 4 in limited and year > 4):
        return EligibilityLabel.eligible, f"Open to year {year} students, per the source."
    if three_year and (final_limits or final_left_out):
        return EligibilityLabel.unclear, "The source has a rule about final-year students; it applies to you if your degree is three years long."
    open_to_all = bool(_OPEN.search(text) or _ALL_YEARS.search(text))
    if limited:
        # Two statements that disagree, or "pre-final", which is another year in a longer or shorter degree.
        if unsure or mentioned or (open_to_all and not re.search(r"\bonly\b|\ball students (?:of|in|from)\b", text, re.I)) \
                or (pre_final and course is None and year in (2, 4)):
            return unclear
        return EligibilityLabel.not_eligible, f"The source limits entry to year {', '.join(map(str, sorted(limited)))} students."
    if unsure:
        return unclear
    if open_to_all or (left_out and _COLLEGE.search(text)):
        return EligibilityLabel.eligible, f"Open to students of every year{' but ' + ', '.join(map(str, sorted(left_out))) if left_out else ''}, per the source."
    if year in mentioned:
        return EligibilityLabel.eligible, f"Open to year {year} students, per the source."
    return unclear


def assess(event: Event, profile: Profile) -> tuple[EligibilityLabel, str]:
    text = (event.eligibility_text or "").strip()

    if event.type == "invite-only" or _INVITE.search(text):
        return EligibilityLabel.not_eligible, "The source says this event is invite-only."
    if not text:
        return EligibilityLabel.unclear, "The source gives no eligibility text."

    mine: tuple[EligibilityLabel, str] | None = None  # the verdict of a college restriction that lets the student in
    any_college = False
    if found := _restriction(text):
        named, only = found
        if _ANY_INST.search(named):
            # "Any recognised university" is every student; "any college in Kerala" is a rule about a place.
            if re.search(r"\b(?:in|within|from|across|near|under|affiliated)\b(?!\s+(?:the )?(?:india|country|world|globe)\b)", named, re.I):
                return EligibilityLabel.unclear, f"Open to students of {named}; check whether that includes your institution."
            any_college = True
        else:
            same = _match_named(profile.institution, named)
            if same == "yes":
                mine = EligibilityLabel.eligible, f"Restricted to students of {named}, which matches your institution."
            elif same == "partly":
                mine = EligibilityLabel.likely, (f"Restricted to students of {named}, which looks like your "
                                                 f"institution ({profile.institution}); confirm on the page.")
            elif same == "no" and only:
                return EligibilityLabel.not_eligible, f"Restricted to students of {named}."
            elif only:
                return EligibilityLabel.unclear, f"Restricted to students of {named}; check whether that is your institution."
            elif re.search(r"[A-Z]", named):
                return EligibilityLabel.unclear, f"The source names students of {named}; it does not say whether others can enter."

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

    team_note = _team_note(event, profile)
    by_year = _year_rule(text, profile.year_of_study, _course_years(profile.degree))
    if by_year and not (mine and by_year[0] is EligibilityLabel.eligible):
        return by_year[0], by_year[1] + (team_note if by_year[0] is EligibilityLabel.eligible else "")
    if mine:
        return mine[0], mine[1] + (team_note if mine[0] is EligibilityLabel.eligible else "")
    if any_college:
        return EligibilityLabel.eligible, "Open to students of any institution, which includes you." + team_note

    if (_OPEN.search(text) or _ALL_YEARS.search(text)) and not _NOT_OPEN.search(text):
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
