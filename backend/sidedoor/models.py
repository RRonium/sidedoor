"""Typed records shared by every stage. Field names follow the bounty's output schema."""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Literal

from pydantic import BaseModel, Field, computed_field, field_validator

Method = Literal["search", "fetch", "agent", "browser", "derived"]


class Receipt(BaseModel):
    """Where a field came from. Every displayed fact must have one."""

    field: str
    url: str
    method: Method
    snippet: str = ""
    at: datetime


class DateOrigin(BaseModel):
    """Which receipt supplied one of an event's dates, and what the source says that date is."""

    receipt: Receipt
    label: str
    day_only: bool = False  # the source gave a day and no time; the stored time is a filler
    approximate: bool = False  # worked out by SideDoor (from a countdown), not stated as a time


# The dates each kind of receipt covers. "dates" is a source's own start-to-end period, so its end is
# not called a registration deadline unless the adapter says what it is.
_DATES_COVERED = {"registration_deadline": ("registration_deadline",), "start_date": ("start_date",),
                  "end_date": ("end_date",), "event_dates": ("start_date", "end_date"),
                  "dates": ("start_date", "end_date", "registration_deadline")}


class EligibilityLabel(str, Enum):
    eligible = "eligible"
    likely = "likely eligible"
    not_eligible = "not eligible"
    unclear = "unclear"


class Status(str, Enum):
    open = "open"
    closed = "closed"
    cancelled = "cancelled"
    unverified = "unverified"


class Mode(str, Enum):
    online = "online"
    hybrid = "hybrid"
    onsite = "on-site"
    unknown = "not stated"


class Sponsor(BaseModel):
    name: str
    careers_url: str | None = None
    ats: str | None = None
    open_intern_roles: int | None = None
    matched_roles: list[dict] = Field(default_factory=list)
    checked_at: datetime | None = None
    note: str | None = None


class Door(BaseModel):
    """Career signal. Level 0 to 5; any level above 0 must carry a verbatim quote."""

    level: int = 0
    label: str = "No career signal found"
    quote: str | None = None
    source_url: str | None = None
    sponsors: list[Sponsor] = Field(default_factory=list)


class Fit(BaseModel):
    """Where an event sits for this student, and why. Facts only: there is no score.

    The default order is a plain rule (see pipeline/rank.py): can you enter, is it on your topics,
    is it in the format you asked for, then whatever closes sooner. `order_all` and `order_hired`
    are the event's place under that rule; the interface can sort by any real column instead."""

    # "match" (a theme or the name matches the student's interests), "open" (a hackathon that takes
    # any idea, or states no theme), "off" (a case study, quiz or other contest about something else).
    topic: Literal["match", "open", "off"] = "open"
    matched: list[str] = Field(default_factory=list)  # the interest words found in the event
    reasons: list[str] = Field(default_factory=list)  # plain sentences, each one a fact
    order_all: int = 0  # place in the All hackathons order, 1 first
    order_hired: int | None = None  # place in the Get hired order; None when it has no path to a job


class Event(BaseModel):
    """One hackathon or tech event, normalised. Unknown values stay None, shown as 'not stated'."""

    id: str
    event_name: str
    organiser: str | None = None
    type: str = "hackathon"
    start_date: str | None = None  # ISO date, IST
    end_date: str | None = None
    registration_deadline: str | None = None  # ISO datetime, IST
    mode: Mode = Mode.unknown
    venue: str | None = None
    region: str | None = None
    eligibility_text: str | None = None
    eligibility_label: EligibilityLabel = EligibilityLabel.unclear
    eligibility_reason: str = "No eligibility text was found on the source."
    team_size: str | None = None
    fee: str | None = None
    prize_pool: str | None = None
    prize_pool_inr: float | None = None
    prize_lines: list[str] = Field(default_factory=list)
    career_lines: list[str] = Field(default_factory=list)
    themes: list[str] = Field(default_factory=list)
    event_url: str
    registration_url: str | None = None
    sources: list[str] = Field(default_factory=list)
    source_urls: list[str] = Field(default_factory=list)
    retrieved_at: datetime
    status: Status = Status.unverified
    # Set by sources whose live feed states registration status (Unstop, Devpost). Read during
    # this search, so it counts as a live check without re-opening the page.
    feed_open: bool | None = None
    feed_note: str | None = None
    days_left: int | None = None
    register_count: int | None = None
    is_hiring_challenge: bool = False
    is_paid: bool | None = None
    door: Door = Field(default_factory=Door)
    bait_flags: list[str] = Field(default_factory=list)
    fit: Fit = Field(default_factory=Fit)
    receipts: list[Receipt] = Field(default_factory=list)
    # Kept through a merge with the value itself, so a date is only ever credited to the source that
    # stated it. Internal: not part of any answer or export.
    date_origins: dict[str, DateOrigin] = Field(default_factory=dict, exclude=True)
    # Ids of the listings merged into this one, so the text read for them is not lost.
    merged_ids: list[str] = Field(default_factory=list, exclude=True)

    # What the source calls the date in `registration_deadline`, so that nothing shows a submission or
    # end date as "Registration closes", or a time worked out from a countdown as a stated one.
    @computed_field
    @property
    def deadline_label(self) -> str | None:
        """"Registration closes", "Applications close", "Submissions close", "Challenge ends" or "Ends"."""
        if not self.registration_deadline:
            return None
        origin = self.date_origins.get("registration_deadline")
        return origin.label if origin else "Deadline"

    @computed_field
    @property
    def deadline_day_only(self) -> bool:
        """The source gave a day and no time: show no clock time."""
        origin = self.date_origins.get("registration_deadline")
        return bool(self.registration_deadline and origin and origin.day_only)

    @computed_field
    @property
    def deadline_approximate(self) -> bool:
        """The time was worked out from a countdown: show it with "about"."""
        origin = self.date_origins.get("registration_deadline")
        return bool(self.registration_deadline and origin and origin.approximate)

    def add_receipt(self, field: str, url: str, method: Method, snippet: str, at: datetime, *,
                    deadline_is: str | None = None, day_only: bool = False,
                    approximate: bool = False) -> None:
        """`deadline_is` says what the deadline really is when it is not registration closing, and
        `day_only` that the source gave no time of day; `approximate` that the time was worked out."""
        receipt = Receipt(field=field, url=url, method=method, snippet=snippet[:400], at=at)
        self.receipts.append(receipt)
        for attr in _DATES_COVERED.get(field, ()):
            if getattr(self, attr):
                label = "Event starts" if attr == "start_date" else "Event ends" if attr == "end_date" \
                    else deadline_is or ("Registration closes" if field == "registration_deadline" else "Ends")
                self.date_origins[attr] = DateOrigin(receipt=receipt, label=label, day_only=day_only,
                                                     approximate=approximate)


class Profile(BaseModel):
    """The Hackathon Radar inputs from the bounty, captured before any search runs.

    Required by the bounty: time window (default 60 days), interests, and the student profile
    (institution, year of study, team size). Optional: mode and location. Sources: Devfolio,
    Unstop and Luma plus at least three college or community sites. Nothing else about the
    student is collected, and the profile is never written to disk."""

    # Student profile (required)
    institution: str = Field(min_length=2, max_length=120)
    year_of_study: int = Field(ge=1, le=6)
    team_size: int = Field(ge=1, le=10)
    # Interests (required) and skills (optional, used for the sponsor skill bridge)
    interests: list[str] = Field(min_length=1, max_length=12)
    skills: list[str] = Field(default_factory=list, max_length=30)
    # Time window (required, default 60 days)
    window_days: int = Field(default=60, ge=1, le=365)
    # Mode and location (optional)
    mode: Literal["any", "online", "hybrid", "on-site"] = "any"
    region: str = "India"
    # Optional details that only refine eligibility; never stored
    degree: str | None = None
    branch: str | None = None
    gender: str | None = None
    # Sources (None means all enabled sources)
    sources: list[str] | None = None
    # SideDoor's own controls
    lane: Literal["all", "hired"] = "all"

    @field_validator("interests", "skills")
    @classmethod
    def _clean_tags(cls, v: list[str]) -> list[str]:
        out = []
        for tag in v:
            t = " ".join(str(tag).split())[:60]
            if t and t.lower() not in {x.lower() for x in out}:
                out.append(t)
        return out

    @field_validator("interests")
    @classmethod
    def _need_interest(cls, v: list[str]) -> list[str]:
        if not v:
            raise ValueError("Add at least one interest.")
        return v


class SourceState(str, Enum):
    queued = "queued"
    running = "running"
    ok = "ok"
    partial = "partial"
    blocked = "blocked"
    failed = "failed"
    skipped = "skipped"


class SourceReport(BaseModel):
    source: str
    state: SourceState
    method: str = ""
    events: int = 0
    reason: str | None = None
    url: str | None = None
    duration_s: float | None = None
