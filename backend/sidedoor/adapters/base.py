"""Source adapter contract. An adapter discovers events from one source and returns normalised
Event records with receipts. It must never raise for an ordinary failure: it reports it."""

from __future__ import annotations

import asyncio
import logging
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime

from ..config import Settings
from ..models import Event, Profile, SourceReport, SourceState
from ..tinyfish import Ladder, TinyFishClient, TinyFishError, is_block, looks_blocked
from ..tinyfish.client import Emit

log = logging.getLogger("sidedoor.adapters")


@dataclass
class SearchContext:
    search_id: str
    profile: Profile
    settings: Settings
    client: TinyFishClient
    emit: Emit
    started_at: datetime
    agent_runs: int = 0
    page_texts: dict[str, str] = field(default_factory=dict)  # event id -> page text seen
    # event id -> the same text with its headings and lists kept, for the prep brief. Set only by
    # sources whose text is not already markdown (Unstop's HTML descriptions).
    page_docs: dict[str, str] = field(default_factory=dict)
    # url -> TinyFish Fetch result read live (ttl=0) during THIS search. An event whose page is
    # here has already had its link re-opened, so verification does not fetch it again.
    live_pages: dict[str, dict] = field(default_factory=dict)
    deadline: float | None = None  # time.monotonic() by which every source should have answered

    def time_left(self, margin: float = 0.0) -> float | None:
        """Seconds until the source deadline (minus a margin), or None when there is no deadline."""
        if self.deadline is None:
            return None
        return max(0.0, self.deadline - time.monotonic() - margin)

    def agent_budget_ok(self) -> bool:
        if self.agent_runs >= self.settings.max_agent_runs_per_search:
            return False
        self.agent_runs += 1
        return True

    @property
    def settings_usd_inr(self) -> float:
        return self.settings.usd_inr_rate

    @property
    def ladder(self) -> Ladder:
        return Ladder(self.client, budget=self.agent_budget_ok)


@dataclass
class PageBatch:
    pages: dict[str, dict]  # requested URL -> TinyFish Fetch result
    batches: int = 0
    failed: int = 0
    late: int = 0  # batches still running at the deadline, cancelled so the source can answer
    errors: dict[str, str] = field(default_factory=dict)

    def note(self) -> str | None:
        parts = [f"{self.failed} batch(es) failed" if self.failed else "",
                 f"{self.late} batch(es) cut at the time limit" if self.late else "",
                 f"{len(self.errors)} page(s) not read ({', '.join(sorted(set(self.errors.values())))[:120]})"
                 if self.errors else ""]
        return ", ".join(p for p in parts if p) or None

    def state(self, *, events: int) -> SourceState:
        """What reading these pages amounts to: a source with nothing read has failed or was blocked,
        never merely empty."""
        if not self.pages and self.errors and not (self.failed or self.late) and all(map(is_block, self.errors.values())):
            return SourceState.blocked
        if not self.pages:
            return SourceState.failed
        return SourceState.partial if self.late or self.failed or self.errors or not events else SourceState.ok


def unread(data: dict) -> tuple[SourceState, str] | None:
    """For a source read from one page or feed: the state and reason when nothing usable came back,
    None when a page did."""
    errors = [str(e.get("error") or "fetch_error") for e in data.get("errors") or []]
    pages = [r for r in data.get("results") or [] if r.get("text")]
    readable = [r for r in pages if not looks_blocked(r["text"])]
    if readable:
        return None
    if pages:
        return SourceState.blocked, "bot_check_seen"
    refused = next((e for e in errors if is_block(e)), None)
    return (SourceState.blocked, refused) if refused else (SourceState.failed, errors[0] if errors else "empty page")


def search_errors(results: list) -> str | None:
    """Why TinySearch calls gathered with `return_exceptions` failed, or None when all answered."""
    failed = [r for r in results if isinstance(r, BaseException)]
    if not failed:
        return None
    codes = dict.fromkeys(e.code if isinstance(e, TinyFishError) else type(e).__name__ for e in failed)
    return f"{len(failed)} of {len(results)} searches failed ({', '.join(codes)})"


async def fetch_pages(ctx: SearchContext, urls: list[str], *, source: str, batch: int = 10,
                      per_url_timeout_ms: int = 45000, margin_s: float = 4.0, live: bool = True, **kw) -> PageBatch:
    """Reads many pages with TinyFish Fetch: batches of 10 run in parallel (the client bounds total
    concurrency and per-site politeness). Whatever has not answered by the source deadline is
    cancelled, so a source returns what it has instead of timing out with nothing.

    With `live` (the default) pages are read with ttl=0 and remembered in `ctx.live_pages`, so the
    same read also serves as the event's live link check."""
    if live:
        kw.setdefault("ttl", 0)
    urls = list(dict.fromkeys(urls))
    out = PageBatch(pages={})
    if not urls:
        return out
    chunks = [urls[i:i + batch] for i in range(0, len(urls), batch)]
    out.batches = len(chunks)
    tasks = [asyncio.create_task(ctx.client.fetch(c, search_id=ctx.search_id, source=source,
                                                  per_url_timeout_ms=per_url_timeout_ms, **kw)) for c in chunks]
    done, pending = await asyncio.wait(tasks, timeout=ctx.time_left(margin_s))
    for t in pending:
        t.cancel()
    out.late = len(pending)
    if pending:
        await asyncio.gather(*pending, return_exceptions=True)
        log.warning("%s: %d page batch(es) cut at the time limit", source, len(pending))
    for t in done:
        exc = t.exception()
        if exc is not None:
            out.failed += 1
            if not isinstance(exc, TinyFishError):
                log.error("%s: page batch crashed", source, exc_info=exc)
            continue
        data = t.result()
        for r in data.get("results", []):
            if looks_blocked(r.get("text")):
                out.errors[r.get("url")] = "bot_check_seen"
            else:
                out.pages[r.get("url")] = r
            if live and r.get("text"):
                ctx.live_pages[r.get("url")] = r
        for e in data.get("errors", []):
            out.errors[e.get("url")] = str(e.get("error"))
    return out


@dataclass
class AdapterResult:
    events: list[Event]
    report: SourceReport


class Adapter(ABC):
    name: str = "source"
    kind: str = "platform"  # platform | community | college
    home_url: str = ""

    @abstractmethod
    async def collect(self, ctx: SearchContext) -> AdapterResult: ...

    def report(self, state: SourceState, *, method: str = "", events: int = 0, reason: str | None = None,
               url: str | None = None, duration_s: float | None = None) -> SourceReport:
        return SourceReport(source=self.name, state=state, method=method, events=events, reason=reason,
                            url=url or self.home_url, duration_s=duration_s)
