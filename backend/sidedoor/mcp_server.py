"""SideDoor as an MCP server, so Claude, ChatGPT, Cursor or any MCP host can call it.

    pip install 'sidedoor[mcp]'
    sidedoor-mcp            # stdio transport

Tools:
  find_hackathons  run a live search and return the top results for a lane
  explain_event    the full record, receipts and score breakdown for one event
"""

from __future__ import annotations

from .config import get_settings
from .models import Profile
from .orchestrator import Orchestrator
from .store import Store
from .tinyfish import TinyFishClient


def _brief(e) -> dict:
    return {
        "id": e.id, "name": e.event_name, "organiser": e.organiser, "status": e.status.value,
        "registration_deadline": e.registration_deadline, "days_left": e.days_left, "mode": e.mode.value,
        "eligibility": f"{e.eligibility_label.value}: {e.eligibility_reason}",
        "door_strength": e.door.level, "door": e.door.label, "door_quote": e.door.quote,
        "bait_flags": e.bait_flags, "prize": e.prize_pool, "why": e.fit.reasons,
        "register": e.registration_url or e.event_url, "sources": e.sources,
    }


def build():
    try:
        from mcp.server.fastmcp import FastMCP
    except ImportError as exc:  # optional dependency
        raise SystemExit("Install the MCP extra: pip install 'sidedoor[mcp]'") from exc

    settings = get_settings()
    store = Store(settings.db_path)
    client = TinyFishClient(settings, store)
    orch = Orchestrator(settings, store, client)
    mcp = FastMCP("sidedoor")

    @mcp.tool()
    async def find_hackathons(institution: str, year_of_study: int, team_size: int, interests: list[str],
                              skills: list[str] | None = None, lane: str = "hired",
                              window_days: int = 60, limit: int = 10) -> dict:
        """Live search for upcoming hackathons a student can join. The student profile comes first:
        institution, year of study, team size and interests are required. lane='hired' returns only events
        with a path to an internship, PPI or job, each with the quoted line that proves it."""
        if not settings.has_tinyfish:
            return {"error": "TINYFISH_API_KEY is not set, so no live search can run."}
        if limit < 1:
            return {"error": "limit must be 1 or more."}
        profile = Profile(interests=interests, skills=skills or [], year_of_study=year_of_study,
                          institution=institution, team_size=team_size, window_days=window_days,
                          lane="hired" if lane == "hired" else "all")
        search_id, problem = None, None
        async for msg in orch.run(profile):
            if msg["type"] == "error":
                problem = msg.get("message")
            if msg["type"] == "results":
                search_id = msg["search_id"]
        result = orch.results.get(search_id) if search_id else None
        if not result:
            return {"error": problem or "The search did not finish. Try again."}
        ranked = result.ranked(profile)[:limit]
        return {"search_id": search_id, "summary": result.summary(), "events": [_brief(e) for e in ranked],
                "note": "Live data with retrieval times. Confirm on the official page before acting."}

    @mcp.tool()
    async def explain_event(search_id: str, event_id: str) -> dict:
        """Everything SideDoor knows about one event: fields, receipts, door evidence, score breakdown."""
        result = orch.results.get(search_id)
        ev = next((e for e in (result.events if result else []) if e.id == event_id), None)
        return ev.model_dump(mode="json") if ev else {"error": "Not found; run find_hackathons first."}

    return mcp


def main() -> None:
    build().run()


if __name__ == "__main__":
    main()
