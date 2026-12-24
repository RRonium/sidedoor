"""Shared test setup.

`ReplayTinyFish` is an httpx transport that answers like the TinyFish APIs, using responses
recorded from the live web on 14 Dec 2026 (tests/fixtures). It lets the whole pipeline run end to
end, offline and deterministically. It exists only in the test suite and is never used at run time:
the app refuses to search without a real TINYFISH_API_KEY.
"""

from __future__ import annotations

import asyncio
import json
from datetime import datetime
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import httpx
import pytest

from sidedoor.config import Settings
from sidedoor.pipeline import dates
from sidedoor.store import Store
from sidedoor.tinyfish import TinyFishClient

FIX = Path(__file__).parent / "fixtures"
FROZEN = datetime(2026, 12, 14, 12, 0, tzinfo=dates.IST)


def load(name: str):
    p = FIX / name
    return json.loads(p.read_text()) if p.suffix == ".json" else p.read_text()


@pytest.fixture(autouse=True)
def frozen_clock():
    dates.freeze(FROZEN)
    yield
    dates.freeze(None)


@pytest.fixture
def settings(tmp_path) -> Settings:
    return Settings(tinyfish_api_key="test-key", data_dir=tmp_path, agent_max_duration_s=300,
                    enable_college_sites=True, max_agent_runs_per_search=6,
                    retry_base_s=0.001, retry_cap_s=0.01, site_min_interval_s=0.0,
                    preview_min_interval_s=0.0)  # pacing has its own test


class ReplayTinyFish(httpx.AsyncBaseTransport):
    """Routes requests to recorded fixtures. Counts calls per product for assertions."""

    def __init__(self, *, agent_blocked: bool = False, fail_fetch_once: bool = False,
                 latency: dict[str, float] | None = None, chaos: set[str] | None = None) -> None:
        self.calls: dict[str, int] = {"search": 0, "fetch": 0, "agent": 0, "runs": 0, "monitor": 0}
        self.monitors: list[dict] = []  # what the account holds, whatever this server remembers
        self.fetched: list[str] = []
        self.agent_blocked = agent_blocked
        self.fail_fetch_once = fail_fetch_once
        # Optional, for the UI harness only: seconds of delay per product ("search", "fetch",
        # "agent_step") and named failures ("mlh_down", "devpost_blocked", "luma_empty").
        self.latency = latency or {}
        self.chaos = chaos or set()
        self.pages = self._pages()

    # ---- recorded pages ----------------------------------------------------------------
    def _pages(self) -> dict[str, dict]:
        pages: dict[str, dict] = {}
        for kind in ("hackathons", "hiring_challenges", "internships"):
            data = load(f"unstop_{kind}.json")
            for o in data["data"]["data"]:
                url = "https://unstop.com/" + o["public_url"]
                pages[url] = {"title": o["title"], "text": f"# {o['title']}\n\nRegister now."}
        dev = load("devpost_api.json")
        for h in dev["hackathons"]:
            pages[h["url"]] = {"title": h["title"], "text": f"# {h['title']}\n\nJoin hackathon"}
        run = load("devfolio_agent_run.json")
        for h in run["result"]["hackathons"]:
            pages[h["hackathon_url"]] = {"title": f"{h['name']} | Devfolio", "text": f"# {h['name']}\n\nApply now"}
        from urllib.parse import parse_qs as _pq
        for link in load("mlh_2027.json")["links"]:
            q = _pq(urlparse(link).query)
            if "utm_content" in q:
                name = q["utm_content"][0]
                pages[link.split("?")[0]] = {"title": name, "text": f"# {name}\n\nApply to hack"}
        from sidedoor.adapters import hack2skill as _h2s
        listing = load("hack2skill_listing.json")
        for row in _h2s.parse(listing["text"], listing["links"])[0]:
            pages[row["url"]] = {"title": row["name"], "text": f"# {row['name']}\n\nRegister Now"}
        for row in load("hackerearth_events.json")["response"]:
            pages[row["url"]] = {"title": row["title"], "text": f"# {row['title']}\n\nRegister"}
        from sidedoor.adapters import reskilll as _rk
        rk = load("reskilll_allhacks.json")
        for row in _rk.parse(rk["text"], rk["links"]):
            if row["url"]:
                pages[row["url"]] = {"title": row["name"], "text": f"# {row['name']}\n\nRegister Now"}
        pages["https://innerve-11.devfolio.co/"] = {"title": "Innerve 11.0 | Devfolio", "text": load("devfolio_event_innerve.md")}
        pages["https://hack-with-gdg-s4.devfolio.co/"] = {"title": "HACK WITH GDG S4 | Devfolio", "text": load("devfolio_event_gdg.md")}
        return pages

    async def _delay(self, product: str, scale: float = 1.0) -> None:
        if (base := self.latency.get(product, 0)) > 0:
            await asyncio.sleep(base * scale)

    def _unstop_feed(self, url: str) -> str:
        kind = parse_qs(urlparse(url).query)["opportunity"][0].replace("-", "_")
        page = int(parse_qs(urlparse(url).query).get("page", ["1"])[0])
        data = load(f"unstop_{kind}.json")
        if page > 1:
            data = {"data": {"data": [], "total": 0}}
        return json.dumps(data)

    def _fetch_one(self, url: str) -> dict | None:
        self.fetched.append(url)
        if url.startswith("https://unstop.com/api/public/opportunity/search-result"):
            return {"url": url, "final_url": url, "title": None, "text": self._unstop_feed(url)}
        if url.startswith("https://devpost.com/api/hackathons") and "status[]=ended" in url:
            # Devpost's search of ended hackathons: the real answer for "Codegeist" (trimmed to four
            # rows), and the real shape of an empty answer for anything else.
            q = parse_qs(urlparse(url).query).get("search", [""])[0].lower()
            text = ((FIX / "devpost_ended_codegeist.json").read_text() if q in ("codegeist", "atlassian")
                    else json.dumps({"hackathons": [], "meta": {"total_count": 0, "per_page": 9, "fuzzy": False}}))
            return {"url": url, "final_url": url, "title": None, "text": text}
        if url.startswith("https://codegeist.devpost.com/project-gallery"):
            return {"url": url, "final_url": url, "title": "Codegeist 2024", "text": (FIX / "devpost_gallery_codegeist.html").read_text()}
        if url in ("https://twilio.devpost.com/", "https://codegeist2026.devpost.com/"):  # the real pages, as read
            name, title = (("devpost_event_twilio.md", "Twilio Voice AI Hackathon") if "twilio" in url else
                           ("devpost_event_codegeist2026.md", "Codegeist 2026: Build with context. Ship with confidence."))
            return {"url": url, "final_url": url, "title": title, "text": (FIX / name).read_text()}
        if url.startswith("https://hack2skill.com/hackathons-listing"):
            page = load("hack2skill_listing.json")
            return {"url": url, "final_url": url, "title": "Hack2skill", "text": page["text"], "links": page["links"]}
        for start, name in (("https://developers.google.com/open-source/gsoc/timeline", "programme_gsoc_timeline.md"),
                            ("https://www.outreachy.org/apply", "programme_outreachy.md"),
                            ("https://fellowship.mlh.io", "programme_mlh_fellowship.md")):
            if url.startswith(start):
                return {"url": url, "final_url": url, "title": None, "text": (FIX / name).read_text()}
        if url.startswith("https://www.hackerearth.com/chrome-extension/events"):
            return {"url": url, "final_url": url, "title": None, "text": (FIX / "hackerearth_events.json").read_text()}
        if url.startswith("https://devpost.com/api/hackathons"):
            page = int(parse_qs(urlparse(url).query).get("page", ["1"])[0])
            text = (FIX / "devpost_api.json").read_text() if page == 1 else json.dumps({"hackathons": []})
            return {"url": url, "final_url": url, "title": None, "text": text}
        if "mlh.io/seasons" in url:
            d = load("mlh_2027.json")
            return {"url": url, "final_url": url, "title": "MLH", "text": d["text"], "links": d["links"]}
        if "reskilll.com/allHacks" in url:
            d = load("reskilll_allhacks.json")
            return {"url": url, "final_url": url, "title": "Reskilll", "text": d["text"], "links": d["links"]}
        if url == "https://devfolio.co/hackathons/open":
            return {"url": url, "final_url": url, "title": "Open Hackathons | Devfolio",
                    "text": "Skip to content\nHome\nBlog\nJoin Devfolio\nSign in\nBack to all hackathons\nApplications open"}
        if "internshala.com/internships/" in url:
            d = load("internshala_python.json")
            return {"url": url, "final_url": url, "title": d["title"], "text": d["text"], "links": d["links"]}
        if "boards-api.greenhouse.io" in url:
            return {"url": url, "final_url": url, "title": None, "text": (FIX / "greenhouse_jobs.json").read_text()}
        if "api.lever.co" in url:
            return {"url": url, "final_url": url, "title": None, "text": (FIX / "lever_postings.json").read_text()}
        if url in self.pages:
            p = self.pages[url]
            return {"url": url, "final_url": url, "title": p["title"], "text": p["text"]}
        if "luma.com/" in url:
            slug = url.rsplit("/", 1)[-1]
            return {"url": url, "final_url": url, "title": f"Build Night Hackathon {slug} · Luma",
                    "text": f"# Build Night Hackathon {slug}\nHosted by Community\nJan\n16\nSaturday, January 16, 2027\n"
                            "10:00 AM - Jan 17, 1:00 PM GMT+5:30\nBengaluru, Karnataka\n\nPrizes worth ₹50,000. Top teams get internship interviews."}
        if "techfest.example.edu" in url:
            return {"url": url, "final_url": url, "title": "TechFest Hackathon 2027 | Example College",
                    "text": "# TechFest Hackathon 2027\n\nLast date to register: 10 January 2027\n\nEvent date: Jan 20 - 21, 2027\n\n"
                            "Eligibility: open to all engineering students across India.\nTeam size of 2 - 4.\nPrize pool ₹1,00,000."}
        return {"url": url, "final_url": url, "title": url, "text": "Generic page with no event."}

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        host, path = request.url.host, request.url.path
        if host == "api.search.tinyfish.ai":
            self.calls["search"] += 1
            await self._delay("search")
            q = request.url.params.get("query", "")
            inc = request.url.params.get("include_domains", "")
            if "luma" in inc and "luma_empty" in self.chaos:
                return httpx.Response(200, json={"query": q, "results": [], "total_results": 0, "page": 0})
            if "greenhouse" in inc:
                results = [{"position": 1, "site_name": "greenhouse", "title": "Jobs at Example", "snippet": "",
                            "url": "https://boards.greenhouse.io/examplecorp/jobs/123"},
                           {"position": 2, "site_name": "lever", "title": "Example Labs", "snippet": "",
                            "url": "https://jobs.lever.co/examplelabs"}]
            elif "luma" in inc:
                results = [{"position": 1, "site_name": "luma.com", "title": "Build Night Hackathon · Luma",
                            "snippet": "", "url": "https://luma.com/dz50bvgp"},
                           {"position": 2, "site_name": "luma.com", "title": "Discover", "snippet": "",
                            "url": "https://luma.com/discover"}]
            elif "careers" in q:
                company = q.replace(" careers internship", "").lower().replace(" ", "")
                results = [{"position": 1, "site_name": "greenhouse", "title": f"{company} jobs", "snippet": "",
                            "url": f"https://boards.greenhouse.io/{company}"}]
            else:
                results = [{"position": 1, "site_name": "techfest.example.edu", "title": "TechFest Hackathon 2027",
                            "snippet": "", "url": "https://techfest.example.edu/hackathon"},
                           {"position": 2, "site_name": "instagram.com", "title": "reel", "snippet": "",
                            "url": "https://www.instagram.com/reel/x"},
                           {"position": 3, "site_name": "unstop.com", "title": "covered", "snippet": "",
                            "url": "https://unstop.com/hackathons/x"}]
            return httpx.Response(200, json={"query": q, "results": results, "total_results": len(results), "page": 0})

        if host == "api.fetch.tinyfish.ai":
            self.calls["fetch"] += 1
            if self.fail_fetch_once:
                self.fail_fetch_once = False
                return httpx.Response(503, json={"error": {"code": "unavailable", "message": "try again"}})
            body = json.loads(request.content)
            await self._delay("fetch", scale=0.6 + 0.08 * len(body["urls"]) + (hash(body["urls"][0]) % 7) / 10)
            if "mlh_down" in self.chaos and any("mlh.io" in u for u in body["urls"]):
                return httpx.Response(500, json={"error": {"code": "upstream_down", "message": "mlh"}})
            results, errors = [], []
            for u in body["urls"]:
                if "devpost_blocked" in self.chaos and "devpost.com" in u:
                    errors.append({"url": u, "error": "bot_blocked"})
                    continue
                r = self._fetch_one(u)
                (results.append(r) if r else errors.append({"url": u, "error": "page_not_found"}))
            return httpx.Response(200, json={"results": results, "errors": errors})

        if host == "agent.tinyfish.ai" and path == "/v1/automation/run-sse":
            self.calls["agent"] += 1
            body = json.loads(request.content)
            run = load("devfolio_agent_run.json")
            result = {"blocked": True, "reason": "captcha", "hackathons": []} if self.agent_blocked else run["result"]
            status = "COMPLETED"
            lines = [
                {"type": "STARTED", "run_id": "run_test", "timestamp": "t"},
                {"type": "STREAMING_URL", "run_id": "run_test", "streaming_url": "https://stream.tinyfish.example/run_test", "timestamp": "t"},
                {"type": "HEARTBEAT", "timestamp": "t"},
                {"type": "PROGRESS", "run_id": "run_test", "purpose": "Scrolling to load more hackathon cards", "timestamp": "t"},
                {"type": "PROGRESS", "run_id": "run_test", "purpose": f"Reading cards on {body['url']}", "timestamp": "t"},
                {"type": "COMPLETE", "run_id": "run_test", "status": status, "result": result, "timestamp": "t"},
            ]
            step = self.latency.get("agent_step", 0)
            if step:  # stream like the real thing: more steps, spaced out
                extra = ["Opening the open hackathons page", "Waiting for the cards to render",
                         "Scrolling to load more hackathon cards", "Reading card titles and dates",
                         "Scrolling to load more hackathon cards", "Collecting links to each hackathon",
                         "Checking for a 'load more' button", "Building the structured result"]
                lines = lines[:3] + [{"type": "PROGRESS", "run_id": "run_test", "purpose": x, "timestamp": "t"}
                                      for x in extra] + lines[-1:]

                class Stream(httpx.AsyncByteStream):
                    async def __aiter__(self_inner):
                        for x in lines:
                            yield f"data: {json.dumps(x)}\n\n".encode()
                            await asyncio.sleep(step)

                return httpx.Response(200, headers={"content-type": "text/event-stream"}, stream=Stream())
            sse = "".join(f"data: {json.dumps(x)}\n\n" for x in lines)
            return httpx.Response(200, headers={"content-type": "text/event-stream"}, content=sse.encode())

        if host == "agent.tinyfish.ai" and path.startswith("/v1/runs/"):
            self.calls["runs"] += 1
            return httpx.Response(200, json={"run_id": path.rsplit("/", 1)[-1], "status": "COMPLETED",
                                             "num_of_steps": 13, "result": None})
        if host == "agent.tinyfish.ai" and path == "/v1/runs":
            return httpx.Response(200, json={"data": [], "pagination": {"total": 0, "next_cursor": None, "has_more": False}})
        if host == "agent.tinyfish.ai" and path == "/v1/monitors":
            if request.method == "GET":
                return httpx.Response(200, json={"monitors": self.monitors})
            self.calls["monitor"] += 1
            self.monitors.append({"id": "mon_test", "name": json.loads(request.content)["name"], "status": "active"})
            return httpx.Response(201, json={"monitor": {"id": "mon_test"}, "run": {"status": "completed"}})
        return httpx.Response(404, json={"error": {"code": "not_found", "message": str(request.url)}})


@pytest.fixture
def replay() -> ReplayTinyFish:
    return ReplayTinyFish()


@pytest.fixture
def client(settings, replay) -> TinyFishClient:
    return TinyFishClient(settings, Store(":memory:"), transport=replay)
