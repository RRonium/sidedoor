"""Door Strength: how real an event's path to an internship, PPI or job is, on a 0-5 scale.
Every level above 0 carries the verbatim line that earned it. No quote, no level.

  5  Named offer: a PPI/PPO/job offer/internship/interview with a named employer, in the prize list
     (or Unstop's structured pre-placement flag on a prize)
  4  Hiring challenge: listed in Unstop's hiring-challenge category, run by the organiser
  3  Internship promised: an internship, PPI, PPO or job offer appears in the prize list, no employer named
  2  Sponsor is hiring: nothing promised, but a sponsor has open intern roles right now
  1  Mentioned: career words appear only in the description
  0  No career signal found
"""

from __future__ import annotations

import re

from ..models import Door, Event
from .text import CAREER_STRONG, CAREER_WEAK, NAMED_OFFER, affirmed

_OFFER_NOT_INTERNSHIP = re.compile(r"\b(PPIs?|PPOs?|pre[- ]?placement|job offers?|full[- ]time)\b", re.I)

LABELS = {
    5: "Named offer",
    4: "Hiring challenge",
    3: "Internship promised",
    2: "Sponsor is hiring",
    1: "Career mention",
    0: "No career signal found",
}


EARNED_BY = {
    5: "A PPI, PPO, job offer, internship or interview with a named employer in the prize list, or "
       "Unstop's own pre-placement flag on a prize.",
    4: "The platform files it as a hiring challenge: Unstop's hiring-challenge category, or a HackerEarth "
       "challenge under /challenges/hiring/.",
    3: "An internship, PPI, PPO or job offer appears in the prize list, with no employer named.",
    2: "Nothing is promised, but a sponsor has open intern roles on its careers board right now.",
    1: "Career words appear only in the description.",
    0: "No line on any source mentions an internship, a pre-placement offer or a job.",
}


def assess(event: Event) -> Door:
    url = event.event_url
    sponsors = event.door.sponsors
    # Level 5: an explicit pre-placement flag or named offer in the prize list.
    for line in event.prize_lines:
        if affirmed(NAMED_OFFER, line):
            return Door(level=5, label=LABELS[5], quote=line, source_url=url, sponsors=sponsors)
        if "[pre-placement" in line.lower():  # the platform's own flag on this prize
            return Door(level=5, label="Pre-placement offer", quote=line, source_url=url, sponsors=sponsors)
    # Level 4: the source lists it as a hiring challenge.
    if event.is_hiring_challenge:
        quote = next((ln for ln in event.prize_lines if affirmed(CAREER_STRONG, ln)), None)
        platform = "HackerEarth" if "hackerearth" in event.sources and "unstop" not in event.sources else "Unstop"
        quote = quote or f"Listed in {platform}'s hiring-challenge category by {event.organiser or 'the organiser'}."
        return Door(level=4, label=LABELS[4], quote=quote, source_url=url, sponsors=sponsors)
    # Level 3: an internship in the prize list without a named employer.
    for line in event.prize_lines:
        if affirmed(CAREER_STRONG, line):
            offer = _OFFER_NOT_INTERNSHIP.search(line) and "internship" not in line.lower()
            return Door(level=3, label="Offer mentioned" if offer else LABELS[3], quote=line, source_url=url, sponsors=sponsors)
    # Level 2: a sponsor with open intern roles right now (filled by the sponsor check).
    hiring = [s for s in sponsors if (s.open_intern_roles or 0) > 0]
    if hiring:
        s = hiring[0]
        quote = f"{s.name} lists {s.open_intern_roles} open intern role(s) on its careers board."
        return Door(level=2, label=LABELS[2], quote=quote, source_url=s.careers_url or url, sponsors=sponsors)
    # Level 1: career words in the description only.
    for line in event.career_lines:
        if affirmed(CAREER_STRONG, line) or affirmed(CAREER_WEAK, line):
            return Door(level=1, label=LABELS[1], quote=line, source_url=url, sponsors=sponsors)
    return Door(level=0, label=LABELS[0], sponsors=sponsors)


def apply(events: list[Event]) -> None:
    for ev in events:
        ev.door = assess(ev)
