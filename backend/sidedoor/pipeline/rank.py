"""The default order of the list. A rule you can say in one breath, not a score.

SideDoor used to blend interest, urgency, prize, effort and Door Strength into a number out of 100.
The weights were guesses that were never checked against outcomes, missing data moved the number
for reasons that had nothing to do with quality, and two events a point apart were not different
in any way a student could act on. So the number is gone.

What is left is an order built only from facts, compared one at a time:

    All hackathons   can you enter -> on your topics -> in the format you asked for
                     -> closes sooner -> bigger prize
    Get hired        can you enter -> stronger evidence of a path to a job -> on your topics
                     -> closes sooner -> bigger prize

Every event carries the plain reasons behind its place, and the interface can sort by any real
column instead (closing date, prize, registrations, path to a job)."""

from __future__ import annotations

import re
from functools import lru_cache

from ..models import EligibilityLabel, Event, Profile, Status

ELIGIBILITY_ORDER = {
    EligibilityLabel.eligible: 0,
    EligibilityLabel.likely: 1,
    EligibilityLabel.unclear: 2,
    EligibilityLabel.not_eligible: 3,
}
TOPIC_ORDER = {"match": 0, "open": 1, "off": 2}

INTEREST_SYNONYMS: dict[str, list[str]] = {
    "ai": ["ai", "artificial intelligence", "machine learning", "ml", "llm", "genai", "gen ai", "agent",
           "deep learning", "data science", "nlp", "computer vision", "applied ai", "generative ai"],
    "web": ["web", "frontend", "front-end", "full stack", "fullstack", "react", "next.js", "javascript", "html", "css"],
    "web3": ["web3", "blockchain", "crypto", "ethereum", "solana", "defi", "nft"],
    "security": ["security", "cyber", "ctf", "infosec", "privacy", "cybersecurity"],
    "design": ["design", "ui", "ux", "figma", "product design", "designer"],
    "hardware": ["hardware", "iot", "embedded", "robotics", "electronics", "drone", "arduino"],
    "fintech": ["fintech", "finance", "payments", "banking", "trading", "financial"],
    "health": ["health", "healthtech", "medical", "biotech", "longevity", "healthcare"],
    "climate": ["climate", "sustainability", "energy", "green", "agri", "agriculture", "agritech"],
    "mobile": ["mobile", "android", "ios", "flutter", "app development"],
    "cloud": ["cloud", "devops", "kubernetes", "aws", "gcp", "azure"],
    "open": ["open innovation", "no restrictions", "open theme", "any domain"],
}


def _interest_terms(interests: list[str]) -> list[str]:
    terms: list[str] = []
    for raw in interests:
        low = raw.lower()
        matched = False
        for key, syns in INTEREST_SYNONYMS.items():
            # Whole words: "Blockchain" is not about AI because "ai" is inside it. "Open source" is
            # not an open theme, so that group needs one of its own phrases.
            if low == key or any(_contains(low, s) for s in syns) or (key != "open" and _contains(low, key)):
                terms.extend(syns)
                matched = True
        if not matched:
            terms.append(low)
    return sorted(set(terms), key=len, reverse=True)


@lru_cache(maxsize=256)
def _terms_for(interests: tuple[str, ...]) -> tuple[str, ...]:
    return tuple(_interest_terms(list(interests)))


@lru_cache(maxsize=2048)
def _word(term: str) -> re.Pattern[str]:
    plural = "(?:e?s)?" if len(term) > 3 else ""
    return re.compile(rf"(?<![a-z0-9]){re.escape(term)}{plural}(?![a-z0-9])")


def _contains(hay: str, term: str) -> bool:
    """Whole words only, plurals allowed: "ai" is not in "blockchain", nor "react" in "reactor"."""
    return _word(term).search(hay) is not None




def interest_match(ev: Event, terms: list[str] | tuple[str, ...]) -> tuple[list[str], str]:
    """Returns (matched words, topic). A hackathon is never "off": if it names no matching theme
    it still takes any builder. Case studies, quizzes and other contests are "off" unless their
    name or themes match the student's interests."""
    hay = " ".join([ev.event_name, " ".join(ev.themes), " ".join(ev.prize_lines[:3])]).lower()
    hits = [t for t in terms if _contains(hay, t)]
    if hits:
        return hits[:3], "match"
    if any(_contains(hay, t) for t in INTEREST_SYNONYMS["open"]):
        return [], "open"
    return [], "open" if ev.type == "hackathon" else "off"


def wrong_format(ev: Event, profile: Profile) -> bool:
    """True when the student asked for one format and the event states another."""
    return profile.mode != "any" and ev.mode.value not in (profile.mode, "not stated")


def describe(ev: Event, profile: Profile) -> None:
    """Sets the event's topic, matched words and the plain reasons behind its place."""
    hits, topic = interest_match(ev, _terms_for(tuple(profile.interests)))
    reasons: list[str] = []
    label = ev.eligibility_label
    reasons.append({
        EligibilityLabel.eligible: "You can enter.",
        EligibilityLabel.likely: "You can probably enter; one thing to confirm.",
        EligibilityLabel.unclear: "The page does not say whether you can enter.",
        EligibilityLabel.not_eligible: "You cannot enter.",
    }[label])
    if topic == "match":
        reasons.append(f"Matches your interests: {', '.join(hits)}.")
    elif topic == "off":
        reasons.append(f"Outside your interests: this is about {', '.join(ev.themes[:2]) or ev.type}.")
    else:
        reasons.append("Open theme or no theme stated: any idea is welcome.")
    if wrong_format(ev, profile):
        reasons.append(f"It is {ev.mode.value}; you asked for {profile.mode}.")
    if ev.days_left is not None and ev.days_left >= 0:
        what = ev.deadline_label or "Deadline"
        in_days = "today" if ev.days_left == 0 else f"in {ev.days_left} day{'s' if ev.days_left != 1 else ''}"
        reasons.append(f"{what}: {in_days}." if what == "Deadline" else f"{what} {in_days}.")
    else:
        reasons.append("No registration deadline is stated.")
    if ev.door.level:
        reasons.append(f"Path to a job: {ev.door.label.lower()} (level {ev.door.level} of 5).")
    if ev.prize_pool:
        reasons.append(f"Prize: {ev.prize_pool}.")
    ev.fit.topic, ev.fit.matched, ev.fit.reasons = topic, hits, reasons


def _closing(ev: Event) -> tuple[int, int]:
    """Events with a deadline first, the soonest first; those with none stated after."""
    d = ev.days_left
    return (0, d) if d is not None and d >= 0 else (1, 0)


def all_key(ev: Event, profile: Profile) -> tuple:
    return (ELIGIBILITY_ORDER[ev.eligibility_label], TOPIC_ORDER[ev.fit.topic], wrong_format(ev, profile),
            *_closing(ev), -(ev.prize_pool_inr or 0), ev.event_name.lower())


def hired_key(ev: Event, profile: Profile) -> tuple:
    return (ELIGIBILITY_ORDER[ev.eligibility_label], -ev.door.level, TOPIC_ORDER[ev.fit.topic],
            wrong_format(ev, profile), *_closing(ev), -(ev.prize_pool_inr or 0), ev.event_name.lower())


def rank(events: list[Event], profile: Profile) -> list[Event]:
    """Describes every event, records its place in both orders, and returns the list for the
    chosen lane. Closed and cancelled events are left out (FR-3.4)."""
    for ev in events:
        describe(ev, profile)
        ev.fit.order_all, ev.fit.order_hired = 0, None
    visible = [e for e in events if e.status is not Status.closed and e.status is not Status.cancelled]
    in_all = sorted(visible, key=lambda e: all_key(e, profile))
    in_hired = sorted((e for e in visible if e.door.level >= 1), key=lambda e: hired_key(e, profile))
    for i, ev in enumerate(in_all, 1):
        ev.fit.order_all = i
    for i, ev in enumerate(in_hired, 1):
        ev.fit.order_hired = i
    return in_hired if profile.lane == "hired" else in_all


def explain() -> dict:
    """How the list is ordered, in words, built from the rules this module applies. The interface
    shows it to the student as it is."""
    from . import door as door_rules  # local import: door.py does not depend on ranking

    closes = {"rule": "Closes sooner", "detail": "Events with a registration deadline come first, the soonest "
                                                 "first. Those with no deadline stated come after."}
    prize = {"rule": "Bigger prize", "detail": "Only to separate events that are level on everything above."}
    enter = {"rule": "Can you enter?", "detail": "Eligible first, then likely eligible, then unclear. Events you "
                                                 "cannot enter are last, and hidden unless you ask for them."}
    topic = {"rule": "Is it on your topics?", "detail": "A match with your interests first, then open-theme "
                                                        "hackathons, then contests about something else."}
    fmt = {"rule": "Is it in the format you asked for?", "detail": "Only when you chose online, hybrid or on-site."}
    return {
        "summary": "There is no score. The list follows one rule, compared one step at a time: an event is only "
                   "placed by a later step when it is level with another on every step before it.",
        "all": {"title": "All hackathons", "steps": [enter, topic, fmt, closes, prize]},
        "hired": {"title": "Get hired", "steps": [
            enter,
            {"rule": "How strong is the evidence of a path to a job?",
             "detail": "Door Strength, 5 first. The tab only lists events at level 1 or above."},
            topic, fmt, closes, prize]},
        "sorting": "Prefer your own order? Click a column heading to sort by closing date, prize, registrations "
                   "or path to a job. Click it again to reverse.",
        "door": {
            "summary": "Door Strength is a label for what the page promises, from 0 to 5. Every level above 0 "
                       "shows the exact line that earned it. It is evidence of an offer, not a forecast that "
                       "you will be hired.",
            "levels": [{"level": lvl, "label": door_rules.LABELS[lvl], "earned_by": door_rules.EARNED_BY[lvl]}
                       for lvl in (5, 4, 3, 2, 1, 0)],
        },
        "eligibility": {
            "summary": "SideDoor never guesses: when the page does not settle it, the label is “unclear” and the "
                       "reason is shown.",
            "labels": [
                {"label": EligibilityLabel.eligible.value,
                 "when": "The page says it is open to all or to college students, or a restriction matches you."},
                {"label": EligibilityLabel.likely.value,
                 "when": "You fit, with one thing to confirm: your team size, or a college name that only partly matches."},
                {"label": EligibilityLabel.unclear.value,
                 "when": "There is no eligibility text, or it does not settle the question."},
                {"label": EligibilityLabel.not_eligible.value,
                 "when": "Invite-only, another college only, another year only, school-only, professionals-only, "
                         "or women-only when your profile says otherwise."},
            ],
        },
        "limits": [
            "Interests are matched by words, so an event that describes your field in other words can be missed.",
            "A fact is only as good as the page it came from. Confirm on the official page before you register.",
            "Door Strength reads what a page promises. It cannot tell you whether anyone was actually hired.",
        ],
    }
