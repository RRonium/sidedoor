"""HTTP API. Server-Sent Events for anything that takes time, JSON for everything else.
Every error has one shape (see errors.py); every response carries an X-Request-ID.

  GET  /api/health                      liveness, configuration and version
  GET  /api/ready                       readiness: database, API key, TinyFish breakers, budget
  GET  /api/metrics                     counters, durations, cache, breakers, budget, running searches
  POST /api/search                      Profile -> SSE stream (sources, agent wall, stages, results)
  POST /api/rerank/{search_id}          Profile -> the list in its default order, no new TinyFish calls
  GET  /api/searches/{search_id}        stored summary
  GET  /api/export/{search_id}.{fmt}    csv | json | ics
  POST /api/prove-it/{search_id}        SSE stream of acceptance checks
  GET  /api/ledger                      TinyFish usage and estimated cost (?search_id=)
  GET  /api/playbooks                   what the ladder has learned per domain
  GET  /api/ordering                    how the list is ordered (there is no score), in words
  POST /api/receipts/{search_id}/{id}   TinyBrowser screenshot of one event page
  POST /api/watch                       TinyMonitor on Unstop's hiring-challenge feed
  POST /api/opportunities               tags -> SSE stream of matched internships and entry-level roles
  GET  /api/opportunities/export.csv    one opportunity list as a spreadsheet (?search_id=, from its summary)
  *    /api/calendar/...                optional Google Calendar reminders (see calendar.py)
"""

from __future__ import annotations

import asyncio
import contextlib
import importlib.util
import json
import logging
import time
from collections import deque
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict

from .. import __version__, brief, programmes
from ..config import Settings, get_settings
from ..google_calendar import GoogleCalendar
from ..models import Profile
from ..obs import Metrics, setup_logging
from ..opportunities import OpportunityFinder, OpportunityQuery
from ..opportunities import to_csv as opps_csv
from ..orchestrator import Orchestrator
from ..pipeline import eligibility, export, rank, reminders
from ..prove_it import run as prove_run
from ..store import Store
from ..tinyfish import TinyFishClient
from ..tinyfish.browser_receipts import ReceiptsUnavailable, screenshot
from . import calendar, errors
from .errors import ApiError
from .middleware import RequestContext

log = logging.getLogger("sidedoor.api")
WEB_DIST = Path(__file__).resolve().parents[3] / "web" / "dist"


# "Watch" makes one paid TinyMonitor for the whole server, on this schedule. Alerts go to the address
# the server's owner configured, never to one sent in a request.
WATCH_NAME = "SideDoor: new hiring challenges"
WATCH_CRON = "CRON_TZ=Asia/Kolkata 17 9 * * *"
WATCH_ATTEMPTS, WATCH_WINDOW_S = 3, 3600.0
WATCH_TRUST_S = 600.0  # a monitor seen this recently is not looked up again
SHUTDOWN_GRACE_S = 5


class WatchBody(BaseModel):
    """Nothing to choose: a schedule or a webhook in the request is refused."""

    model_config = ConfigDict(extra="forbid")


class ImmutableStatic(StaticFiles):
    """Vite puts a content hash in every asset name, so an asset can be cached for good."""

    async def get_response(self, path: str, scope):
        resp = await super().get_response(path, scope)
        if resp.status_code == 200:
            resp.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        return resp


class SSEResponse(StreamingResponse):
    """Streams Server-Sent Events and watches for the client leaving.

    Starlette only notices a vanished client when a write fails, which for a quiet stream can be
    many seconds later, and it never closes the generator. Here a watcher reads `http.disconnect`
    the moment it arrives, cancels the pump, and the generator is always closed, so the search's
    own clean-up runs at once: its pipeline and agent runs are cancelled and the search lock freed."""

    async def __call__(self, scope, receive, send) -> None:
        await send({"type": "http.response.start", "status": self.status_code, "headers": self.raw_headers})

        async def pump() -> None:
            async for chunk in self.body_iterator:
                data = chunk if isinstance(chunk, bytes | memoryview) else chunk.encode(self.charset)
                await send({"type": "http.response.body", "body": bytes(data), "more_body": True})
            await send({"type": "http.response.body", "body": b"", "more_body": False})

        async def watch() -> None:
            while (await receive())["type"] != "http.disconnect":
                pass

        pump_t, watch_t = asyncio.create_task(pump()), asyncio.create_task(watch())
        try:
            done, pending = await asyncio.wait({pump_t, watch_t}, return_when=asyncio.FIRST_COMPLETED)
            for t in pending:
                t.cancel()
            await asyncio.gather(*pending, return_exceptions=True)
            if pump_t in done and (exc := pump_t.exception()) and not isinstance(exc, OSError):
                raise exc
            if watch_t in done:
                log.info("client left the stream; stopping its work")
        finally:
            for t in (pump_t, watch_t):
                if not t.done():
                    t.cancel()
            aclose = getattr(self.body_iterator, "aclose", None)
            if aclose:
                with contextlib.suppress(Exception):
                    await aclose()


def sse(stream: AsyncIterator[dict]) -> StreamingResponse:
    async def body():
        try:
            async for msg in stream:
                if msg.get("type") == "heartbeat":  # a comment line: keeps proxies from timing out
                    yield f": keep-alive {msg.get('elapsed_s', '')}\n\n"
                    continue
                yield f"event: {msg.get('type', 'message')}\ndata: {json.dumps(msg, default=str)}\n\n"
        except Exception:  # surface, never hang the client
            log.exception("stream failed")
            err = {"type": "error", "code": "stream_failed", "message": "The stream failed on our side."}
            yield f"event: error\ndata: {json.dumps(err)}\n\n"
            yield 'event: done\ndata: {"type": "done", "ok": false}\n\n'
        finally:
            aclose = getattr(stream, "aclose", None)
            if aclose:  # leaving `async for` early does not close the inner generator by itself
                await aclose()
    return SSEResponse(body(), media_type="text/event-stream",
                       headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


def create_app(settings: Settings | None = None, *, client: TinyFishClient | None = None,
               orchestrator: Orchestrator | None = None, google: GoogleCalendar | None = None) -> FastAPI:
    settings = settings or get_settings()
    setup_logging(settings.log_level, settings.log_format)
    store = Store(settings.db_path if settings.data_dir else ":memory:")
    client = client or TinyFishClient(settings, store)
    metrics = orchestrator.metrics if orchestrator else Metrics()
    orch = orchestrator or Orchestrator(settings, client.store, client, metrics=metrics)

    google = google or GoogleCalendar(settings)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        for p in settings.problems():
            log.log(logging.ERROR if p["level"] == "error" else logging.WARNING, p["message"],
                    extra={"code": p["code"]})
        log.info("SideDoor %s ready", __version__, extra={"sources": len(orch.adapters),
                                                           "daily_budget_usd": settings.daily_budget_usd})
        yield
        await client.aclose()
        await google.aclose()

    finder = OpportunityFinder(settings, client)
    app = FastAPI(title="SideDoor", version=__version__, lifespan=lifespan)
    app.state.settings, app.state.client, app.state.orch, app.state.finder = settings, client, orch, finder
    app.add_middleware(errors.CrashGuard)  # innermost: a 500 still passes through CORS and request ids
    app.add_middleware(CORSMiddleware, allow_origins=settings.cors_list, allow_methods=["GET", "POST"],
                       allow_headers=["content-type", "x-request-id"], expose_headers=["x-request-id", "retry-after"])
    app.add_middleware(RequestContext, metrics=metrics)
    errors.install(app)

    def problems() -> list[dict[str, str]]:
        rejected = [{"level": "error", "code": "api_key_rejected",
                     "message": "TinyFish refused TINYFISH_API_KEY as invalid or expired. Set a working key and "
                                "restart."}] if client.key_rejected else []
        return rejected + settings.problems()

    @app.get("/api/health")
    async def health():
        return {"ok": True, "version": __version__, "tinyfish_configured": settings.has_tinyfish,
                "agent_concurrency": settings.agent_concurrency,
                "sources": [a.name for a in orch.adapters], "usd_inr_rate": settings.usd_inr_rate,
                "busy": orch.gate.active >= orch.gate.limit, "budget": client.guard.status(),
                "receipts_available": settings.enable_browser_receipts
                and importlib.util.find_spec("playwright") is not None,
                "problems": problems()}

    @app.get("/api/ready")
    async def ready():
        checks: dict[str, dict] = {}
        try:
            checks["database"] = {"ok": client.store.ping()}
        except Exception as exc:  # report, do not crash the probe
            checks["database"] = {"ok": False, "error": type(exc).__name__}
        checks["tinyfish_key"] = {"ok": settings.has_tinyfish and not client.key_rejected}
        for product in ("search", "fetch", "agent"):
            b = client.breakers.get(product).snapshot()
            checks[f"tinyfish_{product}"] = {"ok": b["state"] != "open", **b}
        checks["budget"] = {"ok": True, **client.guard.status()}  # informational: free tiers still run
        checks["web"] = {"ok": True, "built": WEB_DIST.exists()}
        required = ("database", "tinyfish_key", "tinyfish_search", "tinyfish_fetch")
        is_ready = all(checks[k]["ok"] for k in required)
        return JSONResponse({"ready": is_ready, "checks": checks, "problems": problems()},
                            status_code=200 if is_ready else 503)

    @app.get("/api/metrics")
    async def metrics_view():
        now = time.monotonic()
        return {**metrics.snapshot(), "tinyfish": client.stats(),
                "searches": {"active": orch.gate.active, "limit": orch.gate.limit, "rejected": orch.gate.rejected,
                             # no ids: a search id is enough to read that search's results
                             "running": [{"stage": r.get("stage"), "elapsed_s": round(now - r["started"], 1)}
                                         for r in orch.running.values()],
                             "stored": len(orch.results._items)}}

    @app.post("/api/search")
    async def search(profile: Profile, fresh: bool = False):
        if not settings.has_tinyfish:
            raise ApiError(503, "missing_api_key", "TINYFISH_API_KEY is not set. SideDoor only shows live data, "
                                                   "so it will not run without it.")
        lease = orch.gate.try_acquire()
        if lease is None:
            metrics.inc("searches_rejected_busy")
            wait = orch.gate.retry_after_s()
            raise ApiError(429, "search_busy", "Another search is running. Try again when it finishes.",
                           retry_after=wait, retry_after_s=wait)
        if fresh:  # "search again" from the UI: read everything anew, reuse nothing
            client.cache.clear()
        return sse(orch.run(profile, lease=lease))

    @app.post("/api/rerank/{search_id}")
    async def rerank(search_id: str, profile: Profile):
        result = orch.results.get(search_id)
        if not result:
            raise HTTPException(404, "Search not found or expired. Run a new search.")
        # Copies: eligibility and order depend on the profile asking, and must not rewrite the stored search.
        events = [e.model_copy(deep=True) for e in result.events]
        eligibility.apply(events, profile)
        ranked = rank.rank(events, profile)
        return {"search_id": search_id, "lane": profile.lane, "events": [e.model_dump(mode="json") for e in ranked],
                "summary": result.summary()}

    @app.get("/api/searches/{search_id}")
    async def get_search(search_id: str):
        result = orch.results.get(search_id)
        if not result:
            raise HTTPException(404, "Search not found or expired.")
        return {"summary": result.summary(), "sources": [s.model_dump() for s in result.sources]}

    @app.get("/api/export/{search_id}.{fmt}")
    async def export_file(search_id: str, fmt: str, lane: str = "all"):
        result = orch.results.get(search_id)
        if not result:
            raise HTTPException(404, "Search not found or expired.")
        events = result.ranked(result.profile.model_copy(update={"lane": lane if lane in ("all", "hired") else "all"}))
        name = f"sidedoor-{search_id}"
        if fmt == "csv":
            return PlainTextResponse(export.to_csv(events), media_type="text/csv",
                                     headers={"Content-Disposition": f'attachment; filename="{name}.csv"'})
        if fmt == "json":
            return PlainTextResponse(export.to_json(events, result.summary()), media_type="application/json",
                                     headers={"Content-Disposition": f'attachment; filename="{name}.json"'})
        if fmt == "txt":
            return PlainTextResponse(export.to_digest(events), media_type="text/plain")
        if fmt == "ics":
            return PlainTextResponse(export.to_ics(events), media_type="text/calendar",
                                     headers={"Content-Disposition": f'attachment; filename="{name}.ics"'})
        raise HTTPException(400, "Format must be csv, json, ics or txt.")

    @app.post("/api/prove-it/{search_id}")
    async def prove(search_id: str):
        result = orch.results.get(search_id)
        if not result:
            raise HTTPException(404, "Search not found or expired.")
        return sse(prove_run(result, client))

    @app.get("/api/ledger")
    async def ledger(search_id: str | None = None):
        return {"search": client.store.ledger_summary(search_id) if search_id else None,
                "lifetime": client.store.ledger_summary(None),
                "rates": {"agent_step": settings.rate_agent_step, "browser_minute": settings.rate_browser_minute,
                          "monitor_run": settings.rate_monitor_run, "search": settings.rate_search,
                          "fetch": settings.rate_fetch}}

    @app.get("/api/ordering")
    async def ordering():
        """How the list is ordered, in words, built from the rules the ranking itself applies."""
        return rank.explain()

    @app.get("/api/playbooks")
    async def playbooks():
        return {"playbooks": client.store.all_playbooks()}

    @app.post("/api/receipts/{search_id}/{event_id}")
    async def receipt(search_id: str, event_id: str):
        result = orch.results.get(search_id)
        ev = next((e for e in (result.events if result else []) if e.id == event_id), None)
        if not ev:
            raise HTTPException(404, "Event not found.")
        if not settings.enable_browser_receipts:
            raise HTTPException(501, "Screenshot receipts are off. Set ENABLE_BROWSER_RECEIPTS=true to use them.")
        try:
            path = await screenshot(client, ev.registration_url or ev.event_url, settings.data_dir / "receipts",
                                    event_id, search_id=search_id)
        except ReceiptsUnavailable as exc:
            raise HTTPException(501, str(exc)) from exc
        return {"url": f"/api/receipts/file/{path.name}", "page": ev.registration_url or ev.event_url}

    @app.get("/api/programmes")
    async def open_source_programmes():
        """Open-source programmes, each read from its own page: what it is, and its dated timeline
        when the page has one."""
        return await programmes.read(client)

    @app.post("/api/prep/{search_id}/{event_id}")
    async def prep_brief(search_id: str, event_id: str):
        """What the event's own page says about problem statements, judging, rounds and submission,
        and earlier editions on Devpost. Built on first request, then served from memory."""
        result = orch.results.get(search_id)
        ev = next((e for e in (result.events if result else []) if e.id == event_id), None)
        if not result or not ev:
            raise HTTPException(404, "Event not found, or the search has expired. Run the search again.")
        return await brief.build(result, ev, client)

    @app.get("/api/receipts/file/{name}")
    async def receipt_file(name: str):
        path = (settings.data_dir / "receipts" / Path(name).name).resolve()
        if not path.exists() or path.suffix != ".png":
            raise HTTPException(404)
        return FileResponse(path, media_type="image/png")

    watch_lock = asyncio.Lock()
    watch_attempts: deque[float] = deque(maxlen=WATCH_ATTEMPTS)

    @app.post("/api/watch")
    async def watch(body: WatchBody | None = None):
        # The lock makes simultaneous clicks one monitor. Across restarts TinyFish's own list decides: the
        # database can be wiped (a host with a temporary disk), and a monitor can be deleted by its owner.
        async with watch_lock:
            known = client.store.get_monitor(WATCH_NAME)
            if known and 0 <= time.time() - known["created_at"] < WATCH_TRUST_S:
                return {"monitor": {"id": known["id"]}, "existing": True}
            now = time.monotonic()
            if len(watch_attempts) == WATCH_ATTEMPTS and (wait := WATCH_WINDOW_S - (now - watch_attempts[0])) > 0:
                raise ApiError(429, "watch_rate_limited", "The monitor could not be created several times in a row. "
                                                          "Try again later.", retry_after=int(wait) + 1)
            watch_attempts.append(now)
            # If the list cannot be read this raises, and nothing is created: better no monitor than two.
            if found := await client.find_monitor(WATCH_NAME):
                watch_attempts.clear()
                client.store.save_monitor(WATCH_NAME, found)
                return {"monitor": {"id": found}, "existing": True}
            return await create_watch()

    async def create_watch() -> dict:
        hook = settings.telegram_webhook_url.strip() or None
        if hook and not (hook.startswith("https://") and len(hook) <= 500):
            raise ApiError(503, "invalid_webhook", "TELEGRAM_WEBHOOK_URL on the server must be an https:// address.")
        url = "https://unstop.com/api/public/opportunity/search-result?opportunity=hiring-challenges&per_page=50&oppstatus=open&page=1"
        created = await client.create_monitor(
            kind="fetch", config={"url": url, "format": "json"}, cron=WATCH_CRON,
            name=WATCH_NAME, webhook_url=hook,
            purpose="A new hackathon or competition appears that offers an internship, PPI or job interview.")
        monitor = created.get("monitor") if isinstance(created.get("monitor"), dict) else created
        monitor_id = str(monitor.get("id") or "") or None
        client.store.save_monitor(WATCH_NAME, monitor_id)
        return {"monitor": {"id": monitor_id}, "existing": False}  # not the whole answer: it can echo the webhook

    @app.post("/api/opportunities")
    async def opportunities(query: OpportunityQuery):
        if not settings.has_tinyfish:
            raise ApiError(503, "missing_api_key", "TINYFISH_API_KEY is not set. SideDoor only shows live data, "
                                                   "so it will not run without it.")
        lease = finder.gate.try_acquire()
        if lease is None:
            raise ApiError(429, "search_busy", "An opportunity search is already running. Try again in a moment.",
                           retry_after=3, retry_after_s=3)
        metrics.inc("opportunity_searches")
        return sse(finder.run(query, lease=lease))

    @app.get("/api/opportunities/export.csv")
    async def opportunities_export(search_id: str = ""):
        items = finder.results.get(search_id)
        if items is None:  # never somebody else's list: the id is known only to whoever ran the search
            raise HTTPException(404, "Search not found or expired. Run the search again, then export it.")
        return PlainTextResponse(opps_csv(items), media_type="text/csv",
                                 headers={"Content-Disposition": 'attachment; filename="sidedoor-opportunities.csv"'})

    def reminder_subject(kind: str, item_id: str, search_id: str | None) -> reminders.Subject | None:
        """What a reminder is about, from this server's own results."""
        if kind == "internship":
            op = finder.recent.get(item_id)
            return reminders.from_opportunity(op) if op else None
        result = orch.results.get(search_id or "")
        ev = next((e for e in (result.events if result else []) if e.id == item_id), None)
        return reminders.from_event(ev) if ev else None

    app.include_router(calendar.router(settings, google, reminder_subject, metrics))

    if WEB_DIST.exists():
        dist = WEB_DIST.resolve()
        app.mount("/assets", ImmutableStatic(directory=dist / "assets"), name="assets")

        @app.get("/{path:path}", include_in_schema=False)
        async def spa(path: str):
            """Serves the built web app. Only files inside web/dist are ever served: the path is
            resolved first, so `..` (however it is encoded) cannot reach the rest of the disk."""
            if path == "api" or path.startswith("api/"):
                raise HTTPException(404, "Not found.")
            try:
                target = (dist / path).resolve()
                found = bool(path) and target.is_relative_to(dist) and target.is_file()
            except (OSError, ValueError):  # e.g. a name too long for the file system
                raise HTTPException(404, "Not found.") from None
            if found:
                return FileResponse(target)
            return FileResponse(dist / "index.html", headers={"Cache-Control": "no-cache"})

    return app


app = create_app()


def run() -> None:
    import uvicorn

    s = get_settings()
    # A search in progress holds its stream open. Without a limit the server would wait for it until the
    # host kills the process, and the paid agent run behind it would never be cancelled.
    uvicorn.run("sidedoor.api.main:app", host=s.host, port=s.port, reload=False,
                timeout_graceful_shutdown=SHUTDOWN_GRACE_S)
