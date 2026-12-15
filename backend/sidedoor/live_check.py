"""Checks SideDoor against the real web, through TinyFish, and prints what it found.

    python -m sidedoor.live_check            # free: TinySearch and TinyFetch only
    python -m sidedoor.live_check --agent    # also runs one TinyAgent on Devfolio (about $0.03 to $0.30)

The test suite proves the code with recorded pages. This proves it today: every source is read
live, its rows are parsed, a few registration links are re-opened, a prep brief is built for one
Unstop and one Devpost event, and the internship sources are read. Each line is a fact from this run (a count, a method, an error), never an assumption.
Screenshots (TinyBrowser) and the morning watch (TinyMonitor) are not run here because each one
creates a paid session or a standing monitor: try them once from the interface instead."""

from __future__ import annotations

import argparse
import asyncio
import sys
import time
from dataclasses import dataclass

from . import brief, programmes
from .adapters import SearchContext, default_adapters
from .config import Settings, get_settings
from .models import Profile, SourceState
from .opportunities import OpportunityFinder, OpportunityQuery
from .orchestrator import SearchResult
from .pipeline import verify
from .pipeline.dates import now_ist
from .store import Store
from .tinyfish import TinyFishClient, TinyFishError

REQUIRED = {"key", "search", "unstop", "devpost", "links"}  # without these the product does not work
PROFILE = Profile(institution="Test College", year_of_study=3, team_size=3, interests=["AI and machine learning"])


@dataclass
class Check:
    key: str
    title: str
    ok: bool
    detail: str
    seconds: float = 0.0


async def run_checks(settings: Settings, client: TinyFishClient, *, agent: bool = False) -> list[Check]:
    out: list[Check] = []

    def add(key: str, title: str, ok: bool, detail: str, t0: float) -> None:
        out.append(Check(key, title, bool(ok), detail, round(time.monotonic() - t0, 1)))

    t0 = time.monotonic()
    add("key", "TinyFish key is set", settings.has_tinyfish, "TINYFISH_API_KEY found" if settings.has_tinyfish
        else "TINYFISH_API_KEY is missing: add it to .env", t0)
    if not settings.has_tinyfish:
        return out

    t0 = time.monotonic()
    try:
        hits = await client.search("student hackathon India registration open", search_id="live-check", source="check")
        add("search", "TinySearch answers", bool(hits), f"{len(hits)} results" + (f", first: {hits[0].get('url')}" if hits else ""), t0)
    except TinyFishError as exc:
        add("search", "TinySearch answers", False, f"{exc.code}: {exc.message}"[:160], t0)

    async def emit(*_a) -> None:
        return None

    events = []
    docs: dict[str, str] = {}
    for adapter in default_adapters(settings):
        paid = adapter.name == "devfolio"  # its listing needs a TinyAgent
        if paid and not agent:
            out.append(Check(adapter.name, f"Source: {adapter.name}", True, "not run (uses a paid TinyAgent; add --agent to include it)"))
            continue
        t0 = time.monotonic()
        ctx = SearchContext(search_id="live-check", profile=PROFILE, settings=settings, client=client, emit=emit,
                            started_at=now_ist(), deadline=time.monotonic() + 150)
        try:
            res = await asyncio.wait_for(adapter.collect(ctx), timeout=170)
        except Exception as exc:  # a check reports; it never crashes the run
            add(adapter.name, f"Source: {adapter.name}", False, f"{type(exc).__name__}: {exc}"[:160], t0)
            continue
        # HackerEarth's feed lists only what is running, so "nothing listed" is a true answer from it.
        answered = res.report.state in (SourceState.ok, SourceState.partial)
        good = answered and (bool(res.events) or adapter.name == "hackerearth")
        docs.update({k: v for k, v in {**ctx.page_texts, **ctx.page_docs}.items() if v})
        dated = sum(1 for e in res.events if e.registration_deadline or e.start_date)
        detail = (f"{len(res.events)} events ({dated} with a date) via {res.report.method or 'n/a'}"
                  + (f"; note: {res.report.reason}" if res.report.reason else "")) if res.events else \
            f"{res.report.state.value}: {res.report.reason or 'no events parsed'}"
        add(adapter.name, f"Source: {adapter.name}", good, detail, t0)
        events.extend(res.events)

    t0 = time.monotonic()
    sample = [e for e in events if not e.feed_open][:6] or events[:6]
    pages: dict[str, dict] = {}
    if sample:
        await verify.fetch_live([verify._url(e) for e in sample], client, pages, search_id="live-check")
        decided = [verify.resolve(e, pages) for e in sample]
        read = sum(1 for e in sample if (pages.get(verify._url(e)) or {}).get("text"))
        statuses = ", ".join(sorted({d[0].value for d in decided if d}))
        add("links", "Registration links re-open live", read > 0,
            f"{read} of {len(sample)} pages re-opened just now; statuses: {statuses or 'none decided'}", t0)
    else:
        add("links", "Registration links re-open live", False, "no events to check", t0)

    t0 = time.monotonic()
    result = SearchResult(search_id="live-check", profile=PROFILE, events=events, sources=[],
                          started_at=now_ist().isoformat(), docs=docs)
    picks = [next((e for e in events if "unstop" in e.sources and docs.get(e.id)), None),
             next((e for e in events if "devpost" in e.sources), None)]
    lines, clean_reads = [], 0
    for ev in [p for p in picks if p]:
        try:
            b = await brief.build(result, ev, client)
        except Exception as exc:
            lines.append(f"{ev.sources[0]}: {type(exc).__name__}: {exc}"[:120])
            continue
        found = ", ".join(f"{sec['key']} {len(sec['items'])}" for sec in b["sections"]) or "no headings found"
        page = b["page"]["read"] + (f" ({b['page']['error']})" if b["page"]["error"] else "")
        past = f"{len(b['past']['editions'])} earlier on Devpost" + (f" ({b['past']['error']})" if b["past"]["error"] else "")
        lines.append(f"{ev.sources[0]} \"{ev.event_name[:30]}\": page read {page}; lines per section: {found}; {past}")
        clean_reads += b["page"]["error"] is None and b["past"]["error"] is None
    add("prep", "Prep brief reads the page and looks for earlier editions", bool(lines) and clean_reads == len(lines),
        " | ".join(lines) or "no event to try it on", t0)

    t0 = time.monotonic()
    try:
        cards = (await programmes.read(client))["programmes"]
        said = "; ".join(f"{c['name']}: " + (c["error"] or (f"next {c['next']['when']}" if c["next"] else f"{len(c['timeline'])} dates"))
                         for c in cards)
        add("programmes", "Open-source programme pages", all(c["error"] is None and c["about"] for c in cards), said, t0)
    except Exception as exc:
        add("programmes", "Open-source programme pages", False, f"{type(exc).__name__}: {exc}"[:160], t0)

    t0 = time.monotonic()
    finder = OpportunityFinder(settings, client)
    final: dict = {}
    try:
        async for msg in finder.run(OpportunityQuery(tags=["Python", "Machine learning"])):
            if msg.get("type") == "opp_results":
                final = msg
        per = ", ".join(f"{s['source']}: {s.get('kept', 0)} of {s.get('count', 0)} read" for s in final.get("sources", []))
        add("internships", "Internships are read and matched", bool(final.get("items")),
            f"{len(final.get('items', []))} roles matched ({per})" if final else "no result message", t0)
    except Exception as exc:
        add("internships", "Internships are read and matched", False, f"{type(exc).__name__}: {exc}"[:160], t0)
    return out


def report(checks: list[Check], cost: dict) -> int:
    width = max(len(c.title) for c in checks)
    for c in checks:
        print(f"{'PASS' if c.ok else 'FAIL'}  {c.title.ljust(width)}  {c.detail}" + (f"  [{c.seconds}s]" if c.seconds else ""))
    failed = [c for c in checks if not c.ok]
    broken = [c for c in failed if c.key in REQUIRED]
    print(f"\n{len(checks) - len(failed)} of {len(checks)} checks passed. "
          f"TinyFish calls: {cost.get('calls', 0)}, estimated cost ${cost.get('total_cost_usd', 0):.3f}.")
    if broken:
        print("Not ready to demo: " + ", ".join(c.title for c in broken) + ".")
    elif failed:
        print("Usable, with gaps: " + ", ".join(c.title for c in failed) + ". The app reports these sources as failed; it does not hide them.")
    else:
        print("Everything checked here works against the live web right now.")
    return 1 if broken else 0


async def _main(agent: bool) -> int:
    settings = get_settings()
    store = Store(":memory:")
    client = TinyFishClient(settings, store)
    try:
        checks = await run_checks(settings, client, agent=agent)
    finally:
        await client.aclose()
    return report(checks, store.ledger_summary("live-check"))


def main() -> None:
    parser = argparse.ArgumentParser(description="Check SideDoor against the live web through TinyFish.")
    parser.add_argument("--agent", action="store_true", help="also run one paid TinyAgent on Devfolio")
    sys.exit(asyncio.run(_main(parser.parse_args().agent)))


if __name__ == "__main__":
    main()
