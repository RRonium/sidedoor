"""Pipeline stages: dedupe, eligibility, door, bait, rank, verify, export."""

from datetime import datetime

import pytest

from sidedoor.models import EligibilityLabel, Event, Mode, Profile, Sponsor, Status
from sidedoor.pipeline import bait, dedupe, door, eligibility, export, rank, verify
from sidedoor.pipeline.dates import IST, now_ist


def ev(name="Test Hack", source="unstop", **kw) -> Event:
    base = dict(id=f"{source}-{name}".lower().replace(" ", "-"), event_name=name, event_url=f"https://{source}.example/{name}",
                sources=[source], retrieved_at=now_ist())
    base.update(kw)
    return Event(**base)


# ---- dedupe --------------------------------------------------------------------------
def test_same_event_on_two_platforms_merges_and_keeps_both_links():
    a = ev("Techacks 5.0", "devfolio", start_date="2027-01-15", end_date="2027-01-15", team_size="2-4")
    b = ev("Techacks 5.0", "mlh", start_date="2027-01-15", end_date="2027-01-16", venue="Rajpura, Punjab, IN")
    out, merged = dedupe.dedupe([b, a])
    assert merged == 1 and len(out) == 1
    m = out[0]
    assert m.sources == ["devfolio", "mlh"]
    assert set(m.source_urls) >= {a.event_url, b.event_url}
    assert m.venue == "Rajpura, Punjab, IN" and m.team_size == "2-4"


def test_editions_a_year_apart_do_not_merge():
    a = ev("HackX 2026", start_date="2026-12-20")
    b = ev("HackX 2027", "devfolio", start_date="2027-12-20")
    assert len(dedupe.dedupe([a, b])[0]) == 2


def test_generic_names_from_different_organisers_do_not_merge():
    a = ev("Ideathon", organiser="IIT Madras")
    b = ev("Ideathon", "devpost", organiser="Some Startup")
    assert len(dedupe.dedupe([a, b])[0]) == 2


def test_slightly_different_names_merge():
    a = ev("Innerve 11.0", "devfolio", start_date="2027-01-29")
    b = ev("Innerve 11 Hackathon", "unstop", start_date="2027-01-30")
    assert len(dedupe.dedupe([a, b])[0]) == 1


# ---- eligibility ------------------------------------------------------------------------
P = Profile(institution="VIT Vellore", year_of_study=3, team_size=3, interests=["AI and machine learning"])
P0 = P.model_copy(update={"hiring_weight": 0.0})  # the plain bounty radar


@pytest.mark.parametrize(
    ("text", "label"),
    [
        ("All", EligibilityLabel.eligible),
        ("Engineering Students; Postgraduate; Undergraduate", EligibilityLabel.eligible),
        ("Open only for students of IIT Bombay", EligibilityLabel.not_eligible),
        ("Only for students of VIT Vellore", EligibilityLabel.eligible),
        ("Final year students only", EligibilityLabel.unclear),  # year 3 is the final year of a three-year degree
        ("4th year students only", EligibilityLabel.not_eligible),
        ("Open to 2nd year and 3rd year students", EligibilityLabel.eligible),
        ("Women only hackathon", EligibilityLabel.unclear),
        ("High school students only", EligibilityLabel.not_eligible),
        ("Participants must bring a laptop", EligibilityLabel.unclear),
        (None, EligibilityLabel.unclear),
    ],
)
def test_eligibility_labels(text, label):
    got, reason = eligibility.assess(ev(eligibility_text=text), P)
    assert got is label
    assert reason and len(reason) < 200


def test_team_size_outside_range_downgrades_to_likely():
    e = ev(eligibility_text="All", team_size="4-6")
    eligibility.apply([e], P)
    assert e.eligibility_label is EligibilityLabel.likely
    assert "Teams must have 4 to 6" in e.eligibility_reason


def test_women_only_with_gender_given():
    assert eligibility.assess(ev(eligibility_text="Women only"), P.model_copy(update={"gender": "female"}))[0] is EligibilityLabel.eligible


def test_invite_only_is_not_eligible():
    assert eligibility.assess(ev(type="invite-only", eligibility_text="x"), P)[0] is EligibilityLabel.not_eligible


# ---- door -------------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("fields", "level"),
    [
        ({"prize_lines": ["1st Rank: ₹50,000 [pre-placement opportunity flagged by Unstop]"]}, 5),
        ({"prize_lines": ["Winner: PPI at Razorpay"]}, 5),
        ({"is_hiring_challenge": True, "organiser": "EY"}, 4),
        ({"prize_lines": ["1st Rank: 50,000 Rs Prize pool and Paid Internship opportunities"]}, 3),
        ({"career_lines": ["Recruiters from top startups will judge."]}, 1),
        ({}, 0),
    ],
)
def test_door_levels_always_quote(fields, level):
    e = ev(**fields)
    d = door.assess(e)
    assert d.level == level
    assert (d.quote is not None) == (level > 0)


def test_door_level_two_from_sponsor_roles():
    e = ev(organiser="Acme")
    e.door.sponsors = [Sponsor(name="Acme", careers_url="https://boards.greenhouse.io/acme", open_intern_roles=4)]
    d = door.assess(e)
    assert d.level == 2 and "4 open intern role" in d.quote


# ---- bait -------------------------------------------------------------------------------
def test_bait_flags_are_neutral_facts():
    events = [ev(f"Hack {i}", organiser="BuildX", is_hiring_challenge=True,
                 prize_lines=["1st Rank: Paid Internship opportunities"]) for i in range(4)]
    door.apply(events)
    bait.apply(events, all_text={events[0].id: "This event has been postponed."})
    flags = events[0].bait_flags
    assert "The promise names no employer or role." in flags
    assert "This organiser has 4 open hiring challenges right now." in flags
    assert any("postponed" in f for f in flags)
    assert not any("scam" in f.lower() for f in flags)


# ---- rank -------------------------------------------------------------------------------
def _ranked_set():
    a = ev("AI Agents Hackathon", themes=["AI"], mode=Mode.online, days_left=5, prize_pool_inr=100000,
           eligibility_label=EligibilityLabel.eligible, status=Status.open)
    b = ev("IoT Hardware Sprint", themes=["IoT", "hardware"], mode=Mode.onsite, region="India", days_left=20,
           prize_pool_inr=50000, eligibility_label=EligibilityLabel.eligible, status=Status.open,
           prize_lines=["Winner: PPI at Acme"])
    c = ev("Closed Hack", themes=["AI"], status=Status.closed, eligibility_label=EligibilityLabel.eligible)
    for e in (a, b, c):
        e.door = door.assess(e)
    return [a, b, c]


def test_closed_events_never_listed_and_reasons_present():
    out = rank.rank(_ranked_set(), P0)
    assert [e.event_name for e in out] == ["AI Agents Hackathon", "IoT Hardware Sprint"]
    assert out[0].fit.reasons[0] == "You can enter." and "Matches your interests" in out[0].fit.reasons[1]
    assert [e.fit.order_all for e in out] == [1, 2] and not hasattr(out[0], "score")


def test_two_profiles_rank_differently():
    ai = rank.rank(_ranked_set(), P0)
    hw = rank.rank(_ranked_set(), P0.model_copy(update={"interests": ["hardware"]}))
    assert [e.id for e in ai] != [e.id for e in hw]


def test_the_order_is_a_rule_and_the_get_hired_lane_leads_with_evidence():
    """No number anywhere: on-topic comes before open-theme, and the Get hired lane puts the
    strongest evidence of a path to a job first and lists nothing without one."""
    out = rank.rank(_ranked_set(), P)
    assert [e.event_name for e in out] == ["AI Agents Hackathon", "IoT Hardware Sprint"]  # P asked for AI
    hired = rank.rank(_ranked_set(), P.model_copy(update={"lane": "hired"}))
    assert [e.event_name for e in hired] == ["IoT Hardware Sprint"]
    assert hired[0].fit.order_hired == 1 and hired[0].fit.order_all == 2
    assert any(r.startswith("Path to a job: named offer") for r in hired[0].fit.reasons)


def test_each_step_of_the_order_only_separates_events_level_on_the_steps_before():
    def one(name, **kw):
        base = {"themes": ["AI"], "mode": Mode.online, "days_left": 10, "prize_pool_inr": 1000,
                "eligibility_label": EligibilityLabel.eligible, "status": Status.open}
        return ev(name, **(base | kw))

    events = [
        one("f bigger prize, same day", prize_pool_inr=90000),
        one("e closes later", days_left=30),
        one("g no deadline", days_left=None),
        one("d wrong format", mode=Mode.onsite, region="India", days_left=1),
        one("c open theme, closes tomorrow", themes=["Open Innovation"], days_left=1),
        one("b unclear, closes today", eligibility_label=EligibilityLabel.unclear, days_left=0),
        one("a cannot enter", eligibility_label=EligibilityLabel.not_eligible, days_left=0, prize_pool_inr=10**7),
        one("h plain"),
    ]
    out = [e.event_name[0] for e in rank.rank(events, P.model_copy(update={"mode": "online"}))]
    #        eligible+match+online: by closing (f and h level at 10 days -> prize), e, g | wrong format | open | unclear | cannot
    assert out == ["f", "h", "e", "g", "d", "c", "b", "a"]


def test_an_event_the_student_cannot_enter_is_last_and_says_so():
    e = ev(eligibility_label=EligibilityLabel.not_eligible, status=Status.open)
    ok = ev("Other Hack", eligibility_label=EligibilityLabel.eligible, status=Status.open)
    assert rank.rank([e, ok], P)[-1] is e and e.fit.reasons[0] == "You cannot enter."


# ---- verify -----------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("text", "final_url", "status"),
    [
        ("# Hack\nRegister now", None, Status.open),
        ("Registrations are closed for this hackathon", None, Status.closed),
        ("Due to unforeseen circumstances, the hackathon has been postponed", None, Status.unverified),
        ("The event has been cancelled.", None, Status.cancelled),
        ("It seems you have taken a wrong turn.", "https://unstop.com/page-not-found", Status.unverified),
        ("Please complete the captcha to continue. Are you a robot?", None, Status.unverified),
        (None, None, Status.unverified),
    ],
)
def test_verify_classify(text, final_url, status):
    assert verify.classify(ev(registration_url="https://hack.example/register"), text, final_url)[0] is status


def test_listing_page_fallback_checks_the_event_is_still_listed():
    e = ev("DevQuest 2027")  # no direct registration link known
    listing = "MIT India Hackathon\nRegistration Closed\nDevQuest 2027\nRegister Now"
    assert verify.classify(e, listing, None)[0] is Status.open
    assert verify.classify(e, "Some other hackathon\nRegistration Closed", None)[0] is Status.unverified


def test_past_deadline_is_closed_whatever_the_page_says():
    e = ev(registration_deadline="2026-12-01T23:59+05:30", registration_url="https://hack.example/r")
    assert verify.classify(e, "# Register now", None)[0] is Status.closed


# ---- export -----------------------------------------------------------------------------
def test_exports():
    e = ev("Café Hackathon, Edition 2 — with a very long name that needs folding across lines in ics",
           start_date="2027-01-15", end_date="2027-01-16", registration_deadline="2027-01-10T23:59+05:30",
           status=Status.open, days_left=27)
    csv = export.to_csv([e])
    assert csv.splitlines()[0].startswith("event_name,organiser,type,start_date")
    assert "not stated" in csv
    ics = export.to_ics([e])
    assert ics.count("BEGIN:VEVENT") == 2 and ics.count("END:VEVENT") == 2
    assert all(len(line.encode()) <= 75 for line in ics.split("\r\n"))
    assert "DTSTART;VALUE=DATE:20270115" in ics and "TRIGGER:-P1D" in ics
    js = export.to_json([e], {"n": 1})
    assert '"event_name"' in js
    digest = export.to_digest([e])
    assert "closes in 27 day(s)" in digest and "Confirm on the official page" in digest


def test_datetime_iso_ist():
    assert datetime(2027, 1, 1, tzinfo=IST).isoformat().endswith("+05:30")


def test_topic_keeps_the_list_to_the_point():
    """A hackathon is never off-topic; a case study or quiz is, unless it matches the interests.
    Off-topic contests sort after everything on topic."""
    from sidedoor.adapters.common import make_event
    from sidedoor.pipeline import rank as rk
    from tests.conftest import FROZEN

    terms = rk._interest_terms(["AI and machine learning"])

    def ev(name, type_, themes):
        return make_event(source="t", name=name, url="https://x/" + name.replace(" ", "-"), now=FROZEN,
                          source_url="https://x", method="fetch", type=type_, themes=themes)

    assert rk.interest_match(ev("Vision Hack", "hackathon", ["Computer Vision"]), terms)[1] == "match"
    assert rk.interest_match(ev("Campus Hack", "hackathon", ["Open Innovation"]), terms)[1] == "open"
    assert rk.interest_match(ev("Build Weekend", "hackathon", ["Robotics"]), terms)[1] == "open"
    assert rk.interest_match(ev("Brand Case Study", "competition", ["General Marketing"]), terms)[1] == "off"
    assert rk.interest_match(ev("Applied AI Quiz", "competition", ["Applied AI"]), terms)[1] == "match"

    on, off = ev("Vision Hack", "hackathon", ["Computer Vision"]), ev("Brand Case Study", "competition", ["General Marketing"])
    for e in (on, off):
        e.prize_lines = ["Winner: internship [pre-placement internship flagged by Unstop]"]
    door.apply([on, off])
    ranked = rk.rank([off, on], P)
    assert [e.event_name for e in ranked] == ["Vision Hack", "Brand Case Study"]
    assert ranked[1].fit.topic == "off" and ranked[1].fit.reasons[1].startswith("Outside your interests")
    hired = rk.rank([off, on], P.model_copy(update={"lane": "hired"}))  # same Door Strength: on-topic first
    assert [e.event_name for e in hired] == ["Vision Hack", "Brand Case Study"]
