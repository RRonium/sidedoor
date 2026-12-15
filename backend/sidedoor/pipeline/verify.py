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

_CLOSED = re.compile(r"\b(registrations? (?:are |is )?closed|applications? (?:are |is )?closed|"
                     r"registration has ended|submissions? closed|event has ended|this event has ended|"
                     r"no longer accepting)\b", re.I)
_CANCELLED = re.compile(r"\b(event (?:has been |is )?cancell?ed|hackathon (?:has been |is )?cancell?ed)\b", re.I)
_POSTPONED = re.compile(r"\b(postponed|rescheduled)\b", re.I)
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
    if _CANCELLED.search(head):
        return Status.cancelled, "The page says the event is cancelled."
    if _CLOSED.search(head):
        return Status.closed, "The page says registration is closed."
    if _POSTPONED.search(head):
        return Status.unverified, "The page says the event is postponed."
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
