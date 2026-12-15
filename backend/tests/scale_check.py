"""Timing check at live-like scale. Not a unit test: run it by hand.

    python -m tests.scale_check

Replays the recorded responses with about 220 Unstop listings and realistic latency (Search 0.7 s,
Fetch about 2 s a batch, an agent run about 17 s), runs the search twice and prints the timeline a
user would see: when the first rows appear, how many links are checked, when the list is final."""

from __future__ import annotations

import asyncio
import copy
import hashlib
import json
import tempfile
import time

from sidedoor.config import Settings
from sidedoor.models import Profile
from sidedoor.orchestrator import Orchestrator
from sidedoor.pipeline import dates
from sidedoor.store import Store
from sidedoor.tinyfish import TinyFishClient
from tests.conftest import FROZEN, ReplayTinyFish


class Big(ReplayTinyFish):
    """Thirteen copies of every recorded Unstop row, each with its own id, name and organiser."""

    def _unstop_feed(self, url: str) -> str:
        data = json.loads(super()._unstop_feed(url))
        rows = data["data"]["data"]
        out = []
        for k in range(13 if rows else 0):
            for o in rows:
                c = copy.deepcopy(o)
                if k:
                    h = hashlib.md5(f"{o['id']}-{k}".encode()).hexdigest()
                    c["id"], c["title"] = int(h[:7], 16), f"{h[:8]} {h[8:16]}"
                    c["public_url"] = f"hackathons/{h[:12]}"
                    c["organisation"] = {**(c.get("organisation") or {}), "name": f"Org {h[16:22]}"}
                out.append(c)
        data["data"]["data"] = out
        return json.dumps(data)


async def main() -> None:
    dates.freeze(FROZEN)
    transport = Big(latency={"search": 0.7, "fetch": 2.2, "agent_step": 1.3})
    settings = Settings(tinyfish_api_key="replay-only", data_dir=tempfile.mkdtemp())
    client = TinyFishClient(settings, Store(":memory:"), transport=transport)
    orch = Orchestrator(settings, client.store, client)
    profile = Profile(institution="Any College", year_of_study=3, team_size=3, interests=["AI and machine learning"])
    for run in (1, 2):
        t0, first, before = time.monotonic(), None, len(transport.fetched)
        async for m in orch.run(profile):
            dt = time.monotonic() - t0
            if m["type"] == "partial_results":
                first = first or dt
                print(f"  {dt:5.1f}s preview  {m['total']:3d} found · {m['verified_open']:3d} checked open · "
                      f"{m['checking']:3d} checking · sources {m['sources_done']}/{m['sources_total']}")
            elif m["type"] == "source_done":
                print(f"  {dt:5.1f}s source   {m['source']:9s} {m['events']:3d}  {m['method']}")
            elif m["type"] == "results":
                sm = m["summary"]
                print(f"  {dt:5.1f}s FINAL    {sm['events']} hackathons · {sm['open']} checked open "
                      f"({sm['open_by_feed']} by live feed, {sm['open_by_page']} by re-opening the page) · "
                      f"${m['ledger']['total_cost_usd']} · {m['ledger']['calls']} TinyFish calls")
        print(f"run {run}: first rows {first:.1f}s, final {time.monotonic() - t0:.1f}s, "
              f"{len(transport.fetched) - before} pages read, agent runs so far {transport.calls['agent']}\n")
    await client.aclose()


if __name__ == "__main__":
    asyncio.run(main())
