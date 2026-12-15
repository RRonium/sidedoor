"""Sponsor hiring check: turns an organiser's name into its open intern roles, read live.

1. TinySearch finds the company's careers board.
2. If it is Greenhouse, Lever or Ashby, TinyFetch reads the public JSON board (free).
3. Roles whose titles say intern, trainee, apprentice or graduate are counted and matched to the
   student's skills. Other careers sites are linked but not counted: SideDoor never guesses.

Live on 14 Dec 2026, Airbnb's Greenhouse board returned 178 jobs in one free call. Matching
hackathon organisers to Unstop internships by organisation id found zero overlaps, which is why
this check reads each company's own board instead."""

from __future__ import annotations

import asyncio
import json
import re

from rapidfuzz import fuzz

from ..models import Event, Profile, Sponsor
from ..tinyfish import TinyFishClient, TinyFishError
from .dates import now_ist

INTERN = re.compile(r"\b(intern(ship)?s?|trainee|apprentice(ship)?|graduate|new grad|campus)\b", re.I)
NOT_COMPANY = re.compile(r"\b(college|university|institute|iit|nit|iiit|school|club|chapter|gdg|community|"
                         r"society|council|foundation|student|students|association|bits|vit|srm|amity)\b", re.I)
SKILL_WORDS = ["python", "java", "javascript", "typescript", "react", "node", "go", "rust", "c++", "sql",
               "machine learning", "ml", "ai", "data", "android", "ios", "flutter", "cloud", "aws", "devops",
               "security", "frontend", "backend", "full stack", "design", "product", "embedded", "hardware"]

_GH = re.compile(r"(?:boards|job-boards)\.greenhouse\.io/(?:embed/job_board\?for=)?([A-Za-z0-9_-]+)")
_LEVER = re.compile(r"jobs\.lever\.co/([A-Za-z0-9_-]+)")
_ASHBY = re.compile(r"jobs\.ashbyhq\.com/([A-Za-z0-9_.-]+)")


def is_company(name: str | None) -> bool:
    return bool(name) and len(name) >= 2 and not NOT_COMPANY.search(name or "")


def detect_board(urls: list[str]) -> tuple[str | None, str | None, str | None]:
    """Returns (ats, token, careers_url) from search result URLs."""
    careers = None
    for u in urls:
        if m := _GH.search(u):
            return "greenhouse", m.group(1), u
        if m := _LEVER.search(u):
            return "lever", m.group(1), u
        if m := _ASHBY.search(u):
            return "ashby", m.group(1), u
        if careers is None and re.search(r"/(careers?|jobs)(/|$)|careers\.", u, re.I):
            careers = u
    return None, None, careers


def _squash(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", text.lower())


def board_belongs_to(name: str, token: str, title: str | None = None) -> bool:
    """Is the job board `token` this company's own? A search for "Acme careers" can return another
    employer's board first, and counting that employer's roles as Acme's would be a false claim.
    The board's handle must resemble the company name, or the result's title must name it."""
    n, t = _squash(name), _squash(token)
    if not n or not t:
        return False
    if (len(t) >= 3 and t in n) or (len(n) >= 3 and n in t) or fuzz.ratio(n, t) >= 80:
        return True
    initials = "".join(w[0] for w in re.findall(r"[a-z0-9]+", name.lower()))
    if len(initials) >= 2 and initials == t:
        return True
    return bool(title) and re.search(rf"(?<![a-z0-9]){re.escape(name.lower())}(?![a-z0-9])", title.lower()) is not None


def board_api(ats: str, token: str) -> str:
    return {
        "greenhouse": f"https://boards-api.greenhouse.io/v1/boards/{token}/jobs",
        "lever": f"https://api.lever.co/v0/postings/{token}?mode=json",
        "ashby": f"https://api.ashbyhq.com/posting-api/job-board/{token}",
    }[ats]


def parse_roles(ats: str, text: str) -> list[dict]:
    try:
        data = json.loads(text)
    except ValueError:
        return []
    if ats == "lever":
        rows = data if isinstance(data, list) else []
    else:
        rows = (data.get("jobs") if isinstance(data, dict) else None) or []
    rows = [j for j in rows if isinstance(j, dict)]
    if ats == "greenhouse":
        jobs = [{"title": j.get("title"), "url": j.get("absolute_url"),
                 "location": (j.get("location") or {}).get("name") if isinstance(j.get("location"), dict) else j.get("location")}
                for j in rows]
    elif ats == "lever":
        jobs = [{"title": j.get("text"), "url": j.get("hostedUrl"),
                 "location": (j.get("categories") or {}).get("location") if isinstance(j.get("categories"), dict) else None}
                for j in rows]
    else:
        jobs = [{"title": j.get("title"), "url": j.get("jobUrl"), "location": j.get("location")} for j in rows]
    return [j for j in jobs if j.get("title")]


def skills_in(title: str) -> list[str]:
    low = title.lower()
    return [w for w in SKILL_WORDS if re.search(rf"(?<![a-z]){re.escape(w)}(?![a-z])", low)]


async def check_company(client: TinyFishClient, name: str, profile: Profile, search_id: str) -> Sponsor:
    sponsor = Sponsor(name=name, checked_at=now_ist())
    try:
        results = await client.search(f"{name} careers internship", search_id=search_id, source="sponsors",
                                      purpose=f"Find the official careers or job board of {name}")
    except TinyFishError as exc:
        sponsor.note = f"Search failed ({exc.code})."
        return sponsor
    top = [r for r in results[:8] if r.get("url")]
    ats, token, careers = detect_board([r["url"] for r in top])
    if ats and token:
        title = next((r.get("title") for r in top if r["url"] == careers), None)
        if not board_belongs_to(name, token, title):  # another employer's board: never counted as theirs
            ats = token = None
            careers = detect_board([r["url"] for r in top if not (_GH.search(r["url"]) or _LEVER.search(r["url"])
                                                                  or _ASHBY.search(r["url"]))])[2]
    sponsor.careers_url, sponsor.ats = careers, ats
    if not ats or not token:
        sponsor.note = "Careers page found; its roles are not machine-readable, so none are counted." if careers \
            else "No careers board found."
        return sponsor
    try:
        data = await client.fetch([board_api(ats, token)], search_id=search_id, source="sponsors", fmt="markdown")
    except TinyFishError as exc:
        sponsor.note = f"Board could not be read ({exc.code})."
        return sponsor
    if not data["results"]:
        sponsor.note = "Board could not be read."
        return sponsor
    roles = parse_roles(ats, data["results"][0].get("text") or "")
    interns = [r for r in roles if INTERN.search(r["title"] or "")]
    sponsor.open_intern_roles = len(interns)
    mine = {s.lower() for s in profile.skills}
    for r in interns[:12]:
        sk = skills_in(r["title"])
        r["skills"] = sk
        r["match"] = sorted(mine & set(sk))
    sponsor.matched_roles = sorted(interns[:12], key=lambda r: len(r.get("match", [])), reverse=True)
    sponsor.note = f"{len(roles)} open roles on {ats.title()}, {len(interns)} for interns or graduates."
    return sponsor


async def check(events: list[Event], client: TinyFishClient, profile: Profile, *, search_id: str,
                limit: int = 6, budget_s: float | None = None) -> int:
    """Checks the organisers of the most promising events, all at once, within `budget_s`.
    A company whose board has not answered in time is simply not shown as checked.
    Returns the number of companies checked."""
    wanted: dict[str, list[Event]] = {}
    for ev in sorted(events, key=lambda e: (e.door.level, e.register_count or 0), reverse=True):
        org = (ev.organiser or "").strip()
        if not is_company(org) or "." in org:  # skip colleges, clubs and bare domains
            continue
        if ev.door.level >= 1 or ev.is_hiring_challenge or "devpost" in ev.sources:
            wanted.setdefault(org, []).append(ev)
        if len(wanted) >= limit:
            break
    if not wanted:
        return 0
    tasks = [asyncio.create_task(check_company(client, name, profile, search_id)) for name in wanted]
    done, pending = await asyncio.wait(tasks, timeout=budget_s)
    for t in pending:
        t.cancel()
    if pending:
        await asyncio.gather(*pending, return_exceptions=True)
    sponsors = [t.result() for t in tasks if t in done and t.exception() is None]
    for sponsor in sponsors:
        for ev in wanted[sponsor.name]:
            ev.door.sponsors = [*ev.door.sponsors, sponsor]
            if sponsor.careers_url:
                ev.add_receipt("sponsor", sponsor.careers_url, "search", sponsor.note or "", now_ist())
    return len(sponsors)
