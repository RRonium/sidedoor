"""The escalation ladder: read with the cheapest TinyFish tier that works, remember what worked.

    playbook hit -> TinyFetch (free) -> TinyAgent lite -> TinyAgent stealth + IN proxy

The ladder climbs because a page needs more of a browser, never because a site refused. A bot check,
CAPTCHA or login wall ends the climb at that tier and the source is reported as blocked.

A tier "works" when it returns usable items and no block markers. The winning tier is saved per
domain, so the next run starts there: run 2 is cheaper and faster than run 1. A source that stays
blocked is reported as blocked. Nothing here retries a CAPTCHA or a login wall."""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlparse

from .client import Emit, TinyFishClient, TinyFishError, is_block, looks_blocked

TIERS = ("fetch", "agent_lite", "agent_stealth")


@dataclass
class LadderResult:
    items: list[Any]
    tier: str | None
    tried: list[str] = field(default_factory=list)
    error: str | None = None
    blocked: bool = False
    raw_text: str | None = None
    final_url: str | None = None
    duration_s: float = 0.0
    from_playbook: bool = False
    reused_age_s: float | None = None  # set when an agent result from earlier in this session was reused

    @property
    def ok(self) -> bool:
        return bool(self.items)


class Ladder:
    def __init__(self, client: TinyFishClient, *, budget: Callable[[], bool] | None = None):
        self.client = client
        self.store = client.store
        self._budget = budget or (lambda: True)

    @staticmethod
    def domain(url: str) -> str:
        return urlparse(url).netloc.lower()

    async def read(
        self,
        url: str,
        *,
        source: str,
        search_id: str,
        parse_text: Callable[[str, dict], list[Any]] | None,
        goal: str | None = None,
        output_schema: dict | None = None,
        parse_agent: Callable[[Any], list[Any]] | None = None,
        fetch_kwargs: dict | None = None,
        emit: Emit | None = None,
        tiers: tuple[str, ...] = TIERS,
        label: str | None = None,
    ) -> LadderResult:
        started = time.time()
        dom = self.domain(url)
        pb = self.store.get_playbook(dom)
        order = list(tiers)
        from_pb = False
        # A remembered stealth tier is not a shortcut: starting there could skip past a refusal.
        if pb and pb["tier"] in order and pb["tier"] != "agent_stealth":
            order.remove(pb["tier"])
            order.insert(0, pb["tier"])
            from_pb = True
        res = LadderResult(items=[], tier=None, from_playbook=from_pb)
        for tier in order:
            if tier == "fetch" and parse_text is None:
                continue
            if tier.startswith("agent"):
                if goal is None:
                    continue
                # An agent run costs money and about a minute, so its result is reused for a short
                # while (CACHE_TTL_S); every page it lists is still re-opened live afterwards.
                # A reused result is not a run: it does not count against the search's run limit.
                agent_key = self.client._key("agent", url, goal, tier == "agent_stealth")
                reused = self.client.cache.get(agent_key)
                if reused is None and not self._budget():
                    res.error = res.error or "agent_budget_reached"
                    continue
            res.tried.append(tier)
            if emit:
                await emit("ladder_step", {"source": source, "tier": tier, "url": url,
                                           "from_playbook": from_pb and tier == order[0]})
            try:
                if tier == "fetch":
                    data = await self.client.fetch([url], search_id=search_id, source=source,
                                                   **(fetch_kwargs or {}))
                    if not data["errors"] and not data["results"]:
                        res.error = "empty_answer"
                        continue
                    if data["errors"]:
                        err = data["errors"][0].get("error", "fetch_error")
                        res.error = err
                        res.blocked = is_block(err)
                        if res.blocked or err == "site_paused":  # paused for refusing or failing repeatedly
                            break
                        continue
                    r = data["results"][0]
                    text = r.get("text") or ""
                    res.raw_text, res.final_url = text, r.get("final_url")
                    if looks_blocked(text):
                        res.blocked, res.error = True, "bot_check_seen"
                        break
                    items = parse_text(text, r) if parse_text else []
                else:
                    stealth = tier == "agent_stealth"
                    key = agent_key
                    if reused is not None:
                        at, cached = reused
                        if items := (parse_agent(cached) if parse_agent else [cached]):
                            res.items, res.tier, res.error, res.blocked = items, tier, None, False
                            res.reused_age_s = round(time.time() - at, 1)
                            self.client._log(search_id, "cache", source, 1, True, "agent result reused")
                            if emit:
                                await emit("ladder_step", {"source": source, "tier": tier, "url": url, "reused": True,
                                                           "age_s": res.reused_age_s, "from_playbook": True})
                            break
                    out = await self.client.agent(url, goal or "", search_id=search_id, source=source,
                                                  output_schema=output_schema, stealth=stealth,
                                                  proxy=stealth, emit=emit, label=label)
                    if not out.ok:
                        res.error = out.error or out.status
                        # A run that completed with a result that is not usable reported a refusal.
                        if is_block(out.error) or (out.status == "COMPLETED" and out.result is not None):
                            said = out.result.get("reason") if isinstance(out.result, dict) else None
                            res.blocked = True
                            res.error = out.error or (said.strip()[:160] if isinstance(said, str) and said.strip()
                                                      else "bot_check_seen")
                            break
                        continue
                    items = parse_agent(out.result) if parse_agent else [out.result]
                    if items:
                        self.client.cache.put(key, (time.time(), out.result))
            except TinyFishError as exc:
                res.error = exc.code
                if exc.code == "missing_api_key" or exc.status == 401:  # no tier works without a valid key
                    break
                continue
            if items:
                res.items, res.tier, res.error, res.blocked = items, tier, None, False
                self.store.save_playbook(dom, tier, {"source": source})
                break
            res.error = res.error or "no_items_found"
        if not res.ok and pb:
            self.store.record_playbook_failure(dom)
        res.duration_s = round(time.time() - started, 1)
        return res
