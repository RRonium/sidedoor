"""Opportunities: internships and entry-level roles matched to the student's own tags.

The student's skills and interests become search tags. For those tags SideDoor reads, live:

  unstop       Unstop's public internship search (JSON)       1 TinyFetch call for every tag at once
  internshala  Internshala's listing page per tag             1 TinyFetch call, scoped to the cards
  careers      Company careers boards (Greenhouse, Lever,     TinySearch finds boards for the tags,
               Ashby) that list intern roles                  1 TinyFetch call reads their job feeds

All three run in parallel and every call is on TinyFish's free tiers, so a search costs nothing and
takes a few seconds. A role is kept only if it matches at least one of the student's tags; each
card says which tags matched, and why it ranks where it does. Nothing is applied to or submitted:
SideDoor reads the listing and links to it."""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import re
import time
import uuid
from collections import OrderedDict
from collections.abc import AsyncIterator
from datetime import datetime
from typing import Literal
from urllib.parse import quote_plus

from pydantic import BaseModel, Field, field_validator

from .config import Settings
from .obs import search_id_var
from .pipeline.dates import days_until, now_ist, parse_deadline, states_time
from .pipeline.export import csv_safe
from .pipeline.rank import INTEREST_SYNONYMS
from .pipeline.sponsors import board_api, parse_roles
from .pipeline.text import clean, name_key, stable_id, strip_html
from .resilience import Lease, SearchGate
from .tinyfish import TinyFishClient, TinyFishError, is_block, looks_blocked

log = logging.getLogger("sidedoor.opps")

Kind = Literal["internship", "job"]
WorkMode = Literal["remote", "on-site", "hybrid", "not stated"]

UNSTOP_SEARCH = ("https://unstop.com/api/public/opportunity/search-result?opportunity={kind}"
                 "&per_page=30&oppstatus=open&searchTerm={term}&page=1")
INTERNSHALA_LIST = "https://internshala.com/internships/{slug}-internship/"
INTERNSHALA_CARD = ".individual_internship"
ATS_DOMAINS = "boards.greenhouse.io,job-boards.greenhouse.io,jobs.lever.co,jobs.ashbyhq.com"
MAX_TAGS_SEARCHED = 4
KEEP_RESULTS = 50
_TOO_BROAD = {"agent", "green", "energy", "trading", "privacy", "finance", "health"}  # words that match unrelated roles

_ENTRY_LEVEL = re.compile(r"\b(intern(ship)?s?|trainee|apprentice|graduate|new grad|fresher|campus|"
                          r"entry[- ]level|working student|co-?op)\b", re.I)
_POSTED = re.compile(r"^(just now|today|yesterday|few hours ago|\d+\s+(?:hour|day|week|month)s?\s+ago)$", re.I)
_DURATION = re.compile(r"^\d+\s+(?:day|week|month|year)s?$", re.I)
_STIPEND = re.compile(r"₹|unpaid|performance based|stipend", re.I)
_MONEY = re.compile(r"(\d[\d,]*)")
_PERKS = ("job offer", "part time", "be an early applicant", "actively hiring")
_GH = re.compile(r"(?:boards|job-boards)\.greenhouse\.io/(?:embed/job_board\?for=)?([A-Za-z0-9_-]+)", re.I)
_LEVER = re.compile(r"jobs\.lever\.co/([A-Za-z0-9_.-]+)", re.I)
_ASHBY = re.compile(r"jobs\.ashbyhq\.com/([A-Za-z0-9_.%-]+)", re.I)
_SLUG_WORDS = {"c++": "c-plus-plus", "c#": "c-sharp", ".net": "dot-net", "node.js": "node-js", "ui/ux": "ui-ux-design"}
_ELSEWHERE = re.compile(r"\b(us|usa|united states|emea|europe|uk|canada|latam|americas|apac(?!.*india))\b", re.I)
_INDIA = re.compile(r"\b(india|bengaluru|bangalore|mumbai|delhi|ncr|gurgaon|gurugram|noida|hyderabad|chennai|"
                    r"pune|kolkata|ahmedabad|jaipur|kochi|coimbatore|vellore|remote)\b", re.I)


_REMOTE_FILLER = re.compile(r"\b(remote|work from home|wfh|anywhere|global|worldwide|hybrid|fully|first|friendly|only|"
                            r"based|position|role|asia|ist)\b|[^a-z]+", re.I)


def _for_india(location: str) -> bool:
    """A board lists the whole world: keep a place in India, or "remote" that names nowhere else."""
    if _ELSEWHERE.search(location) or not _INDIA.search(location):
        return False
    places = [m.group(1).lower() for m in _INDIA.finditer(location)]
    return any(p != "remote" for p in places) or not _REMOTE_FILLER.sub(" ", location).strip()


class OpportunityQuery(BaseModel):
    """What to look for. Tags start as the profile's skills and interests; the student can edit them."""

    tags: list[str] = Field(min_length=1, max_length=12)
    kinds: list[Kind] = Field(default_factory=lambda: ["internship"], min_length=1)
    mode: Literal["any", "remote", "on-site"] = "any"
    paid_only: bool = False
    year_of_study: int | None = Field(default=None, ge=1, le=6)
    limit: int = Field(default=80, ge=1, le=200)

    @field_validator("tags")
    @classmethod
    def _tags(cls, v: list[str]) -> list[str]:
        out: list[str] = []
        for tag in v:
            t = " ".join(str(tag).split())[:40]
            if t and t.lower() not in {x.lower() for x in out}:
                out.append(t)
        if not out:
            raise ValueError("Add at least one skill or interest to search for.")
        return out


class Opportunity(BaseModel):
    id: str
    title: str
    company: str | None = None
    kind: Kind = "internship"
    location: str | None = None
    work_mode: WorkMode = "not stated"
    stipend: str | None = None  # as listed
    stipend_inr_month: int | None = None  # upper figure, only for sorting
    paid: bool | None = None
    duration: str | None = None
    deadline: str | None = None
    deadline_is: str = Field("Applications close", exclude=True)  # what the source says that date is
    deadline_day_only: bool = Field(False, exclude=True)  # the source gave a day and no time
    days_left: int | None = None
    posted: str | None = None
    audience: str | None = None
    applicants: int | None = None
    tags: list[str] = Field(default_factory=list)
    matched: list[str] = Field(default_factory=list)
    perks: list[str] = Field(default_factory=list)
    snippet: str = ""
    url: str
    source: str
    source_url: str
    method: str = "fetch"
    retrieved_at: datetime
    in_title: bool = False  # one of the student's tags is in the role's title
    reasons: list[str] = Field(default_factory=list)


class OppSource(BaseModel):
    source: str
    state: Literal["running", "ok", "partial", "blocked", "failed"] = "running"
    count: int = 0
    kept: int = 0
    method: str = ""
    reason: str | None = None
    duration_s: float | None = None


# --- tags -------------------------------------------------------------------------------------
def tag_terms(tag: str) -> list[str]:
    """Words that count as a match for one tag. A specific skill ("React", "Python") matches
    literally. A broad interest ("AI and machine learning", "Web", "Security") also matches the
    names people use for that field, so "AI" finds "Deep Learning" and "NLP" roles."""
    low = tag.lower().strip()
    parts = [p.strip() for p in re.split(r"\band\b|[/,&]", low) if len(p.strip()) > 1]
    terms = [low, *parts]
    for key, words in INTEREST_SYNONYMS.items():
        if key == "open":
            continue
        broad = {key, *words[:3]}
        heads = {low, *parts, *(p.split()[0] for p in (low, *parts) if " " in p)}
        if heads & broad:
            terms += [w for w in (key, *words) if w not in _TOO_BROAD]
    return list(dict.fromkeys(terms))


def search_terms(tags: list[str]) -> list[str]:
    """The short keyword each source is asked for, one per tag, most specific first."""
    out = []
    for tag in tags:
        low = tag.lower().strip()
        term = low.split(" and ")[-1].strip() if " and " in low else low
        out.append({"ai": "artificial intelligence", "ml": "machine learning", "web": "web development",
                    "mobile": "mobile app development", "security": "cyber security",
                    "design": "ui ux design", "cloud": "cloud computing"}.get(term, term))
    return list(dict.fromkeys(out))[:MAX_TAGS_SEARCHED]


def _term_rx(term: str) -> str:
    """Whole-token match. "+" and "#" on the right belong to the token, so "C" is not "C++" or
    "C#"; a term that starts with a dot (".NET") may follow a letter ("ASP.NET")."""
    left = "" if term.startswith(".") else r"(?<![a-z0-9])"
    right = r"(?![a-z0-9+#])"
    if term in ("c", "r", "go"):  # so short that "C-Suite", "R&D" and "Go-To-Market" would match
        left, right = r"(?<![a-z0-9&])(?<![a-z]-)", r"(?![a-z0-9+#&]|-[a-z]|[ -]to[ -]market)"
    return rf"{left}{re.escape(term)}{right}"


def match_tags(tags: list[str], *texts: str | None) -> list[str]:
    hay = " ".join(t for t in texts if t).lower()
    hit = []
    for tag in tags:
        if any(re.search(_term_rx(term), hay) for term in tag_terms(tag)):
            hit.append(tag)
    return hit


# --- parsers ------------------------------------------------------------------------------------
def _stipend_number(text: str | None) -> int | None:
    if not text or "unpaid" in text.lower():
        return None
    nums = [int(n.replace(",", "")) for n in _MONEY.findall(text) if n.replace(",", "").isdigit()]
    nums = [n for n in nums if n >= 500]
    return max(nums) if nums else None


def _num(v) -> int | None:
    """A salary figure as an int, whatever shape the feed sends ("15000", 15000.0, None, "")."""
    try:
        n = int(float(str(v).replace(",", "")))
    except (TypeError, ValueError):
        return None
    return n if n > 0 else None


def parse_unstop(text: str, api_url: str, now: datetime, kind: Kind = "internship") -> list[Opportunity]:
    """One malformed row never costs the rest of the feed: each row is parsed on its own."""
    try:
        rows = json.loads(text)["data"]["data"]
    except (ValueError, KeyError, TypeError):
        return []
    if not isinstance(rows, list):
        return []
    out = []
    for o in rows:
        try:
            op = _unstop_row(o, api_url, now, kind)
        except (ValueError, TypeError, AttributeError, KeyError):
            continue
        if op:
            out.append(op)
    return out


def _unstop_row(o, api_url: str, now: datetime, kind: Kind) -> Opportunity | None:
    if not isinstance(o, dict) or not o.get("title"):
        return None
    job = o.get("jobDetail") if isinstance(o.get("jobDetail"), dict) else {}
    regn = o.get("regnRequirements") if isinstance(o.get("regnRequirements"), dict) else {}
    if kind == "job" and (_num(job.get("min_experience")) or 0) > 1:
        return None  # entry-level roles only
    lo, hi = _num(job.get("min_salary")), _num(job.get("max_salary"))
    paid = {"paid": True, "unpaid": False}.get(str(job.get("paid_unpaid") or "").lower())
    if job.get("not_disclosed") or not job.get("show_salary", 1):
        stipend = "Stipend not disclosed" if paid else None
    elif paid is False:
        stipend = "Unpaid"
    elif lo or hi:
        per = {"monthly": "month", "yearly": "year", "weekly": "week"}.get(str(job.get("pay_in") or ""), "month")
        rng = f"₹{(lo or hi):,}" if not (lo and hi) or lo == hi else f"₹{lo:,} to ₹{hi:,}"
        stipend = f"{rng} a {per}"
    else:
        stipend = None
    monthly = (hi or lo) if (hi or lo) and str(job.get("pay_in") or "monthly") == "monthly" else None
    raw_places = job.get("locations")
    places = [p for p in (raw_places if isinstance(raw_places, list) else [raw_places]) if isinstance(p, str) and p]
    mode: WorkMode = {"wfh": "remote", "in_office": "on-site", "hybrid": "hybrid"}.get(str(job.get("type") or ""), "not stated")
    deadline = parse_deadline(regn.get("end_regn_dt") or o.get("end_date"))
    url = o.get("seo_url") or ("https://unstop.com/" + str(o.get("public_url") or "").lstrip("/"))
    skills = [clean(s.get("skill") or s.get("skill_name")) for s in (o.get("required_skills") or []) if isinstance(s, dict)]
    funcs = [clean(w.get("name")) for w in (o.get("workfunction") or []) if isinstance(w, dict)]
    audience = ", ".join(f.get("name") for f in (o.get("filters") or [])[:3] if isinstance(f, dict) and f.get("name")) or None
    return Opportunity(
        id=stable_id("unstop", str(o.get("id") or url)), title=clean(o["title"]),
        company=clean((o.get("organisation") or {}).get("name")) or None, kind=kind,
        location=", ".join(places[:3]) or ("Work from home" if mode == "remote" else None), work_mode=mode,
        stipend=stipend, stipend_inr_month=monthly, paid=paid,
        deadline=deadline.isoformat() if deadline else None,
        deadline_is="Applications close" if regn.get("end_regn_dt") else "Listing ends",
        deadline_day_only=not states_time(str(regn.get("end_regn_dt") or o.get("end_date") or "")),
        days_left=days_until(deadline, ref=now) if deadline else None,
        audience=audience, applicants=o.get("registerCount") if isinstance(o.get("registerCount"), int) else None,
        tags=[t for t in dict.fromkeys(skills + funcs) if t][:10],
        snippet=clean(strip_html(o.get("details")))[:280], url=url, source="unstop", source_url=api_url,
        retrieved_at=now,
    )


def parse_internshala(text: str, links: list[str] | None, page_url: str, now: datetime) -> list[Opportunity]:
    """Cards come as markdown blocks: '## Title', company, [Actively hiring], location, stipend,
    duration, a line of description, skill and category lines, then when it was posted and perks."""
    blocks = [b for b in re.split(r"^##\s+", text or "", flags=re.M) if b.strip()]
    detail = [u for u in (links or []) if "/internship/detail/" in u or "/job/detail/" in u]
    aligned = len(detail) == len(blocks)
    out = []
    taken: set[str] = set()
    for i, block in enumerate(blocks):
        lines = [clean(ln) for ln in block.splitlines() if clean(ln)]
        if len(lines) < 4:
            continue
        title, company, rest = lines[0], lines[1], lines[2:]
        perks = [ln for ln in rest if ln.lower().startswith(_PERKS)]
        rest = [ln for ln in rest if ln not in perks]
        posted = next((ln for ln in rest if _POSTED.match(ln)), None)
        stipend_i = next((k for k, ln in enumerate(rest) if _STIPEND.search(ln) and len(ln) < 60), None)
        if stipend_i is None or stipend_i == 0:
            continue  # not a listing card
        location, stipend = rest[stipend_i - 1], rest[stipend_i]
        duration = rest[stipend_i + 1] if stipend_i + 1 < len(rest) and _DURATION.match(rest[stipend_i + 1]) else None
        body = rest[stipend_i + (2 if duration else 1):]
        snippet = next((ln for ln in body if len(ln) > 60), "")
        tags = [ln for ln in body if ln != snippet and ln != posted and len(ln) <= 48
                and not re.match(r"^\+\d+ more$", ln) and not re.match(r"^\d+\.", ln)]
        low = location.lower()
        mode: WorkMode = "remote" if "work from home" in low else "hybrid" if "hybrid" in low else "on-site"
        if aligned:
            url = detail[i]
        else:  # the one unused link naming this company (and, if it has several, this title)
            slug = re.sub(r"[^a-z0-9]+", "-", company.lower()).strip("-")
            named = [u for u in detail if slug and slug in u and u not in taken]
            if len(named) > 1:
                role = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")
                named = [u for u in named if role and f"/{role}-" in u]
            url = named[0] if len(named) == 1 else page_url
            taken.add(url)
        unpaid = "unpaid" in stipend.lower()
        out.append(Opportunity(
            id=stable_id("internshala", url if url != page_url else f"{title}|{company}|{location}|{stipend}"),
            title=f"{title} Internship" if "intern" not in title.lower() else title, company=company,
            location=location, work_mode=mode,
            stipend="Unpaid" if unpaid else stipend.replace("₹ ", "₹").replace(" - ", " to ₹").replace(" /", " a "),
            stipend_inr_month=_stipend_number(stipend) if "/month" in stipend else None,
            paid=not unpaid, duration=duration, posted=posted, tags=list(dict.fromkeys(tags))[:10],
            perks=[p for p in perks if not p.lower().startswith("be an early")],
            snippet=snippet[:280], url=url, source="internshala", source_url=page_url, retrieved_at=now,
        ))
    return out


def boards_in(urls: list[str]) -> list[tuple[str, str]]:
    found: list[tuple[str, str]] = []
    for u in urls:
        for ats, rx in (("greenhouse", _GH), ("lever", _LEVER), ("ashby", _ASHBY)):
            if (m := rx.search(u or "")) and m.group(1).lower() not in ("embed", "jobs", "job_board"):
                found.append((ats, m.group(1)))
    return list(dict.fromkeys(found))


def parse_board(ats: str, token: str, text: str, api_url: str, now: datetime) -> list[Opportunity]:
    out = []
    for r in parse_roles(ats, text):
        title = clean(r.get("title"))
        if not _ENTRY_LEVEL.search(title):
            continue
        loc = r.get("location")
        loc = clean(loc if isinstance(loc, str) else (loc or {}).get("name") if isinstance(loc, dict) else None) or None
        low = (loc or "").lower()
        mode: WorkMode = "remote" if "remote" in low else "hybrid" if "hybrid" in low else "on-site" if loc else "not stated"
        url = r.get("url") or api_url
        out.append(Opportunity(
            id=stable_id("careers", url) if r.get("url") else stable_id("careers", url, title, loc), title=title, company=token.replace("-", " ").replace("_", " ").title(),
            kind="internship" if re.search(r"intern|trainee|apprentice|co-?op|working student", title, re.I) else "job",
            location=loc, work_mode=mode, url=url, source="careers", source_url=api_url, retrieved_at=now,
            perks=[f"On the company's own {ats.title()} careers board"],
        ))
    return out


# --- order ----------------------------------------------------------------------------------------
def describe(op: Opportunity, q: OpportunityQuery) -> None:
    """Plain facts about a role, for the card. There is no score: roles are ordered by how many of
    the student's tags they match, then by whether the title itself matches, pay and closing date."""
    reasons = [f"Matches {len(op.matched)} of your {len(q.tags)} tag{'s' if len(q.tags) != 1 else ''}: {', '.join(op.matched)}"]
    if op.paid is False:
        reasons.append("Unpaid")
    elif op.stipend:
        reasons.append(f"Pays {op.stipend}")
    if op.days_left is not None and op.days_left >= 0:
        reasons.append("Closes today" if op.days_left == 0 else f"Closes in {op.days_left} day{'s' if op.days_left != 1 else ''}")
    elif op.posted:
        reasons.append(f"Posted {op.posted.lower()}")
    if any("job offer" in p.lower() for p in op.perks):
        reasons.append("A job offer is possible after the internship")
    if op.source == "careers":
        reasons.append("Listed on the company's own careers board")
    op.in_title = bool(match_tags(q.tags, op.title))
    op.reasons = reasons


def order_key(op: Opportunity, q: OpportunityQuery) -> tuple:
    wrong_mode = not (q.mode == "any" or op.work_mode == q.mode or (q.mode == "on-site" and op.work_mode == "hybrid"))
    return (-len(op.matched), not op.in_title, wrong_mode, op.paid is False, -(op.stipend_inr_month or 0),
            op.days_left if op.days_left is not None else 999, op.title.lower())


def refine(items: list[Opportunity], q: OpportunityQuery) -> list[Opportunity]:
    """Keep what matches the student's tags, drop duplicates and closed listings, rank."""
    seen: set[tuple[str, str]] = set()
    out = []
    for op in items:
        if op.kind not in q.kinds:
            continue
        if op.days_left is not None and op.days_left < 0:
            continue
        if q.paid_only and op.paid is False:
            continue
        op.matched = match_tags(q.tags, op.title, " ".join(op.tags), op.snippet)
        if not op.matched:
            continue
        key = (name_key(op.title), name_key(op.company or ""))
        if key in seen:
            continue
        seen.add(key)
        describe(op, q)
        out.append(op)
    out.sort(key=lambda o: order_key(o, q))
    return out[: q.limit]


def _unread(data: dict, asked: int) -> str | None:
    """Why some pages are missing, for the source's report. Raises when none could be read, so a
    source that failed or was blocked is never reported as having nothing to list."""
    errors = [str(e.get("error") or "fetch_error") for e in data["errors"]]
    errors += ["bot_blocked" for r in data["results"] if looks_blocked(r.get("text"))]
    if not errors:
        return None
    codes = ", ".join(dict.fromkeys(errors))
    if len(errors) >= asked or not data["results"]:
        raise TinyFishError("fetch", errors[0] if is_block(errors[0]) else codes)
    return f"{len(errors)} of {asked} pages not read ({codes})"


# --- sources --------------------------------------------------------------------------------------
async def from_unstop(client: TinyFishClient, q: OpportunityQuery, sid: str, now: datetime) -> tuple[list[Opportunity], str, str | None]:
    kinds = [("internships", "internship")] + ([("jobs", "job")] if "job" in q.kinds else [])
    urls = {UNSTOP_SEARCH.format(kind=feed, term=quote_plus(term)): kind
            for term in search_terms(q.tags) for feed, kind in kinds}
    data = await client.fetch(list(urls)[:10], search_id=sid, source="opps:unstop", per_url_timeout_ms=30000,
                              purpose="Read Unstop's public internship search for a student's skills")
    items = [op for r in data["results"] for op in parse_unstop(r.get("text") or "", r["url"], now, urls.get(r["url"], "internship"))]
    return items, f"fetch (JSON) · {len(data['results'])} searches", _unread(data, len(urls))


async def from_internshala(client: TinyFishClient, q: OpportunityQuery, sid: str, now: datetime) -> tuple[list[Opportunity], str, str | None]:
    slugs = [_SLUG_WORDS.get(t) or re.sub(r"[^a-z0-9]+", "-", t).strip("-") for t in search_terms(q.tags)]
    urls = list(dict.fromkeys(INTERNSHALA_LIST.format(slug=s) for s in slugs if s))[:3]
    if not urls:
        return [], "no listing page for these tags", None
    data = await client.fetch(urls, search_id=sid, source="opps:internshala", links=True, per_url_timeout_ms=40000,
                              include_selectors=[INTERNSHALA_CARD],
                              purpose="Read public internship listing cards for a student's skills")
    items = [op for r in data["results"] for op in parse_internshala(r.get("text") or "", r.get("links"), r["url"], now)]
    return items, f"fetch · {len(data['results'])} of {len(urls)} listing pages", _unread(data, len(urls))


async def from_careers(client: TinyFishClient, q: OpportunityQuery, sid: str, now: datetime) -> tuple[list[Opportunity], str, str | None]:
    terms = search_terms(q.tags)[:2]
    found = await asyncio.gather(*(
        client.search(f"{term} intern India", search_id=sid, source="opps:careers", include_domains=ATS_DOMAINS,
                      location="IN", purpose="Find company careers boards with internship roles for a student")
        for term in terms), return_exceptions=True)
    failed = [res for res in found if isinstance(res, BaseException)]
    if len(failed) == len(found):
        raise failed[0]
    problem = f"{len(failed)} of {len(found)} searches failed" if failed else None
    hits = [r.get("url", "") for res in found if not isinstance(res, BaseException) for r in res]
    boards = boards_in(hits)[:8]
    if not boards:
        return [], "search · no careers boards found for these tags", problem
    apis = {board_api(ats, token): (ats, token) for ats, token in boards}
    data = await client.fetch(list(apis), search_id=sid, source="opps:careers", per_url_timeout_ms=30000)
    items = []
    for r in data["results"]:
        if r["url"] in apis:
            ats, token = apis[r["url"]]
            roles = parse_board(ats, token, r.get("text") or "", r["url"], now)
            # A board lists every team worldwide: keep roles in India or remote. The tag match
            # (in refine) then runs on the title alone, because these feeds carry no skill list.
            items += [op for op in roles if not op.location or _for_india(op.location)]
    problem = "; ".join(p for p in (problem, _unread(data, len(apis))) if p) or None
    return items, f"search + fetch · {len(boards)} careers boards", problem


SOURCES = {"unstop": from_unstop, "internshala": from_internshala, "careers": from_careers}
SOURCE_LABELS = {"unstop": "Unstop", "internshala": "Internshala", "careers": "Company careers boards"}


class OpportunityFinder:
    def __init__(self, settings: Settings, client: TinyFishClient, *, source_timeout_s: float = 50.0) -> None:
        self.s, self.client, self.source_timeout_s = settings, client, source_timeout_s
        self.gate = SearchGate(limit=1, max_hold_s=180)
        # Recent lists by search id, for the export. The id is random and only the browser that ran the
        # search is told it, so nobody can download another student's matches.
        self.results: OrderedDict[str, list[Opportunity]] = OrderedDict()
        # Roles recently shown to anyone, so a reminder can be made from what was read rather than
        # from what a browser sends.
        self.recent: OrderedDict[str, Opportunity] = OrderedDict()

    def _remember(self, items: list[Opportunity], keep: int = 2000) -> None:
        for o in items:
            self.recent[o.id] = o
            self.recent.move_to_end(o.id)
        while len(self.recent) > keep:
            self.recent.popitem(last=False)

    async def run(self, q: OpportunityQuery, *, lease: Lease | None = None) -> AsyncIterator[dict]:
        lease = lease or self.gate.try_acquire()
        if lease is None:
            yield {"type": "error", "code": "search_busy", "message": "An opportunity search is already running."}
            yield {"type": "done", "ok": False}
            return
        sid = "opp-" + uuid.uuid4().hex
        token = search_id_var.set(sid)
        t0 = time.monotonic()
        now = now_ist()
        queue: asyncio.Queue[dict | None] = asyncio.Queue()
        collected: list[Opportunity] = []
        reports: dict[str, OppSource] = {name: OppSource(source=name) for name in SOURCES}
        log.info("opportunity search started", extra={"tags": len(q.tags), "kinds": ",".join(q.kinds)})

        async def one(name: str) -> None:
            started = time.monotonic()
            rep = reports[name]
            try:
                items, method, problem = await asyncio.wait_for(SOURCES[name](self.client, q, sid, now), self.source_timeout_s)
                collected.extend(items)
                kept = len(refine([i.model_copy() for i in items], q))
                rep.count, rep.kept, rep.method = len(items), kept, method
                rep.state = "ok" if items and not problem else "partial"
                rep.reason = problem or (None if items else "nothing listed for these tags right now")
            except TimeoutError:
                rep.state, rep.reason = "failed", "timed out"
            except TinyFishError as exc:
                rep.state, rep.reason = "blocked" if is_block(exc.code) else "failed", exc.code
            except Exception as exc:  # one source must never take the search down
                log.exception("opportunity source %s failed", name)
                rep.state, rep.reason = "failed", f"error: {type(exc).__name__}"
            rep.duration_s = round(time.monotonic() - started, 1)
            await queue.put({"type": "opp_source", **rep.model_dump()})
            if collected:
                ranked = refine([i.model_copy() for i in collected], q)
                self._remember(ranked)
                await queue.put({"type": "opp_partial", "items": [o.model_dump(mode="json") for o in ranked]})

        async def all_sources() -> None:
            try:
                await asyncio.gather(*(one(name) for name in SOURCES))
            finally:
                await queue.put(None)

        task = asyncio.create_task(all_sources())
        try:
            yield {"type": "opp_started", "search_id": sid, "tags": q.tags, "terms": search_terms(q.tags),
                   "sources": [{"source": n, "label": SOURCE_LABELS[n]} for n in SOURCES]}
            while (msg := await queue.get()) is not None:
                yield msg
            ranked = refine(collected, q)
            summary = {
                "search_id": sid, "found": len(collected), "shown": len(ranked),
                "paid": sum(1 for o in ranked if o.paid), "remote": sum(1 for o in ranked if o.work_mode == "remote"),
                "job_offer": sum(1 for o in ranked if any("job offer" in p.lower() for p in o.perks)),
                "duration_s": round(time.monotonic() - t0, 1), "retrieved_at": now.isoformat(),
            }
            self._remember(ranked)
            self.results[sid] = ranked
            while len(self.results) > KEEP_RESULTS:
                self.results.popitem(last=False)
            log.info("opportunity search finished", extra={"found": len(collected), "shown": len(ranked),
                                                           "duration_s": summary["duration_s"]})
            yield {"type": "opp_results", "items": [o.model_dump(mode="json") for o in ranked], "summary": summary,
                   "sources": [r.model_dump() for r in reports.values()],
                   "ledger": self.client.store.ledger_summary(sid)}
            yield {"type": "done", "ok": True}
        finally:
            if not task.done():
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
            lease.release()
            with contextlib.suppress(ValueError):
                search_id_var.reset(token)


def to_csv(items: list[Opportunity]) -> str:
    import csv
    import io

    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["title", "company", "kind", "location", "work_mode", "stipend", "duration", "deadline", "posted",
                "matched_tags", "tags_matched", "source", "url", "retrieved_at"])
    for o in items:
        w.writerow([csv_safe(v) for v in (
            o.title, o.company or "", o.kind, o.location or "", o.work_mode, o.stipend or "", o.duration or "",
            (o.deadline or "")[:10], o.posted or "", "; ".join(o.matched), len(o.matched), o.source, o.url,
            o.retrieved_at.isoformat())])
    return buf.getvalue()
