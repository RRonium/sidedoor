"""Run-time verification (FR-3.4, FR-3.6). Re-opens registration or event links with a live
TinyFetch (ttl=0) and decides open / closed / cancelled / unverified. An event is shown as open
only when its link loaded live and nothing on the page or in the dates says otherwise."""

from __future__ import annotations

import asyncio
import re
from collections.abc import Awaitable, Callable
from functools import lru_cache

from rapidfuzz import fuzz

from ..models import Event, Status
from ..resilience import interleave_by_site
from ..tinyfish import TinyFishClient, TinyFishError, looks_blocked
from .dates import now_ist, parse_datetime
from .text import name_key, plain

_THING = r"(?:event|hackathon|competition|challenge|contest|ideathon|buildathon)"
_CLOSED = re.compile(
    r"\b(?:registrations?|applications?|submissions?|sign[- ]?ups?|rsvps?|entries)"
    r"(?: (?:for|to) [^.!?\n]{1,60}?)?(?: (?:is|are|has|have|was|were))?(?: (?:now|already|officially|currently))?"
    r"(?: been)? (?:closed|ended)\b"
    r"|\b(?:registrations?|applications?|submissions?) (?:is|are) (?:now |already )?over\b(?! \d)"
    rf"|\b{_THING} (?:has |is )?(?:already |now )?(?:ended|over|concluded)\b(?! \d)"
    r"|\b(?:can )?no longer (?:accepting|taking|open|register|apply)\b"
    r"|\b(?:not|isn['’]?t|aren['’]?t|stopped) (?:currently |presently )?(?:accepting|taking)"
    r"(?: (?:any|new|more|further))* (?:registrations?|applications?|submissions?|entries|sign[- ]?ups?|rsvps?)\b"
    r"|^\W*(?:past event|sold out|closed)\W*$", re.I | re.M)
_CANCELLED = re.compile(
    rf"\b{_THING}\b(?: [^.!?\n]{{1,60}}?)?(?: (?:has|have|had|is|was|stands))?(?: (?:now|been|unfortunately|sadly|officially))*"
    r" (?:cancell?ed|called off)\b"
    rf"|\b{_THING} will (?:not|no longer) (?:be )?(?:tak(?:e|ing) place|held|happen(?:ing)?)\b"
    r"|^\W*cancell?ed\b", re.I | re.M)
_POSTPONED = re.compile(r"\b(postponed|rescheduled)\b", re.I)
# What makes such words say nothing about the event as a whole: they are about one ticket type or
# stage, or about what would happen ("if the event is cancelled", "after submissions closed").
_ONE_PART = re.compile(r"\b(?:early[- ]?birds?|phase|round|stage|batch|wave|tier|workshops?|pre[- ]?(?:event|registration)|"
                       r"volunteers?|mentors?|judges?|sponsors?|speakers?|accommodation|last year|previous|past (?:edition|event)s)\b", re.I)
_SUPPOSED = re.compile(r"\b(?:if|when|once|after|until|till|unless|before|whether|in case|in the event|should|may (?:be|get|have)|might|"
                       r"can(?! no longer)|could|cannot be|reserves?|as soon as|what happens)\b", re.I)


def _says(rx: re.Pattern[str], text: str) -> bool:
    """True when a sentence states it of the event itself, now."""
    for m in rx.finditer(text):
        begin = max(text.rfind(c, 0, m.start()) for c in ("\n", ". ", "! ", "? ")) + 1
        ends = [i for c in ("\n", ".", "!", "?") if (i := text.find(c, m.end())) >= 0]
        end = min(ends, default=len(text))
        before = text[begin:m.start()]
        if text[end:end + 1] == "?" or _ONE_PART.search(before + m.group(0)) \
                or _SUPPOSED.search(before + m.group(0)):
            continue
        return True
    return False


_NOT_FOUND = re.compile(r"(page[- ]not[- ]found|404|it seems you have taken a wrong turn)", re.I)


@lru_cache(maxsize=32)
def _plain_page(text: str) -> str:
    """A listing page in comparable form. Many events share one listing page, so it is done once."""
    return plain(text)


def status_from_dates(ev: Event) -> Status | None:
    now = now_ist()
    if ev.registration_deadline:
        dl = parse_datetime(ev.registration_deadline)
        if dl and dl < now:
            return Status.closed
    if ev.end_date:
        end = parse_datetime(ev.end_date)
        if end and end.date() < now.date():
            return Status.closed
    return None


def classify(ev: Event, page_text: str | None, final_url: str | None) -> tuple[Status, str]:
    if (s := status_from_dates(ev)) is not None:
        return s, "The registration deadline or end date has passed."
    if page_text is None:
        return Status.unverified, "The link could not be re-opened just now."
    if ev.registration_url is None:
        # Only the source's listing page is known. Its text covers many events, so its
        # "closed" words say nothing about this one: check that the event is still listed.
        listed = fuzz.partial_ratio(name_key(ev.event_name), _plain_page(page_text[:60000])) >= 90
        if listed:
            return Status.open, "Still listed as open on the source's listing page; no direct registration link was found."
        return Status.unverified, "No longer found on the source's listing page."
    head = page_text[:6000]
    if (final_url and "page-not-found" in final_url) or (_NOT_FOUND.search(head[:400]) and len(head) < 2500):
        return Status.unverified, "The link now returns a not-found page."
    if looks_blocked(head):
        return Status.unverified, "The site showed a bot check; SideDoor does not bypass these."
    if _says(_CANCELLED, head):
        return Status.cancelled, "The page says the event is cancelled."
    if _says(_CLOSED, head):
        return Status.closed, "The page says registration is closed or the event is over."
    if _says(_POSTPONED, head):
        return Status.unverified, "The page says the event is postponed."
    if set(ev.sources) == {"luma"} and not (ev.start_date or ev.end_date or ev.registration_deadline):
        # Found by a web search, which returns past events too, and Luma keeps their pages up.
        return Status.unverified, "The page gives no date SideDoor could read, so it may be over."
    return Status.open, "The link loaded live and shows no sign of closing."


def _url(ev: Event) -> str:
    return ev.registration_url or ev.event_url


def resolve(ev: Event, live_pages: dict[str, dict]) -> tuple[Status, str] | None:
    """Decides an event's status from evidence this search already holds, without a network call:
    its dates, its page if that was read live in this search, or its source's live feed.
    Returns None when the page still has to be re-opened."""
    if (s := status_from_dates(ev)) is not None:
        return s, "The registration deadline or end date has passed."
    page = live_pages.get(_url(ev))
    if page is not None and page.get("text"):
        return classify(ev, page.get("text"), page.get("final_url"))
    if ev.feed_open:
        return Status.open, ev.feed_note or "The source's live feed lists registration as open."
    return None


async def fetch_live(urls: list[str], client: TinyFishClient, live_pages: dict[str, dict], *, search_id: str,
                     on_batch: Callable[[], Awaitable[None]] | None = None) -> None:
    """Re-opens pages live (ttl=0) in parallel batches of 10, interleaved across sites, and stores
    each answer in `live_pages`. Safe to cancel at any point."""
    order = interleave_by_site(dict.fromkeys(urls))
    batches = [order[i:i + 10] for i in range(0, len(order), 10)]

    async def run(batch: list[str]) -> None:
        try:
            data = await client.fetch(batch, search_id=search_id, source="verify", ttl=0, per_url_timeout_ms=45000)
        except TinyFishError:
            return
        for r in data.get("results", []):
            if r.get("url"):
                live_pages[r["url"]] = r
        if on_batch:
            await on_batch()

    if batches:
        await asyncio.gather(*(run(b) for b in batches))


async def verify(events: list[Event], client: TinyFishClient, *, search_id: str,
                 on_progress: Callable[[int, int], Awaitable[None]] | None = None,
                 page_texts: dict[str, str] | None = None, budget_s: float | None = None,
                 live_pages: dict[str, dict] | None = None) -> dict[str, str]:
    """Gives every event a status backed by a live read from this search.

    Evidence, strongest first: the event's own page re-opened live (ttl=0), by a source adapter
    or here; otherwise the source's live feed stating that registration is open. Only events with
    neither are fetched now, in parallel. Whatever has not answered within `budget_s` is marked
    unverified ("confirm on the official page"), never open. Returns id -> page text."""
    page_texts = page_texts if page_texts is not None else {}
    live_pages = live_pages if live_pages is not None else {}
    pending = [e for e in events if resolve(e, live_pages) is None]
    done = len(events) - len(pending)
    if on_progress:
        await on_progress(done, len(events))

    async def tick() -> None:
        if on_progress:
            left = sum(1 for e in pending if resolve(e, live_pages) is None)
            await on_progress(len(events) - left, len(events))

    cut_short = False
    if pending:
        task = asyncio.create_task(fetch_live([_url(e) for e in pending], client, live_pages,
                                              search_id=search_id, on_batch=tick))
        _, late = await asyncio.wait({task}, timeout=budget_s)
        cut_short = bool(late)
        for t in late:
            t.cancel()
        if late:
            await asyncio.gather(*late, return_exceptions=True)

    for ev in events:
        url = _url(ev)
        found = resolve(ev, live_pages)
        if found is None:
            status = Status.unverified
            note = "Not re-checked within the time limit; confirm on the official page." if cut_short \
                else "The link could not be re-opened just now; confirm on the official page."
        else:
            status, note = found
        ev.status = status
        text = (live_pages.get(url) or {}).get("text")
        if text:
            page_texts[ev.id] = page_texts.get(ev.id, "") + "\n" + text[:20000]
        ev.add_receipt("status", url, "fetch", note, now_ist())
    return page_texts
