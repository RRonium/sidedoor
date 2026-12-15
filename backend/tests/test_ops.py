"""Operations: error envelope, request ids, headers, body cap, 429 when busy, health, readiness,
metrics, structured logs with the search id, and configuration validation."""

import io
import json
import logging

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from sidedoor.api.main import create_app
from sidedoor.config import Settings
from sidedoor.models import Profile
from sidedoor.obs import setup_logging
from sidedoor.orchestrator import Orchestrator

PROFILE = Profile(institution="VIT Vellore", year_of_study=3, team_size=3, interests=["AI and machine learning"])


@pytest.fixture
def http(settings, client):
    with TestClient(create_app(settings, client=client), raise_server_exceptions=False) as h:
        yield h


def test_errors_share_one_envelope(http):
    r = http.get("/api/searches/nope")
    body = r.json()
    assert r.status_code == 404 and body["error"]["code"] == "not_found"
    assert body["error"]["request_id"] == r.headers["x-request-id"] and body["detail"] == body["error"]["message"]


def test_validation_errors_name_the_field(http):
    r = http.post("/api/search", json={**PROFILE.model_dump(), "interests": []})
    err = r.json()["error"]
    assert r.status_code == 422 and err["code"] == "invalid_input"
    assert err["fields"][0]["field"] == "interests" and "interest" in err["message"].lower()


def test_request_ids_and_security_headers(http):
    r = http.get("/api/health", headers={"X-Request-ID": "demo-123"})
    assert r.headers["x-request-id"] == "demo-123"
    assert r.headers["x-content-type-options"] == "nosniff" and r.headers["cache-control"] == "no-store"
    bad = http.get("/api/health", headers={"X-Request-ID": "x" * 200 + "<script>"})
    assert bad.headers["x-request-id"] != "x" * 200 and len(bad.headers["x-request-id"]) == 16


def test_large_bodies_are_refused(http):
    r = http.post("/api/search", content=b"{" + b" " * 70000 + b"}", headers={"content-type": "application/json"})
    assert r.status_code == 413 and r.json()["error"]["code"] == "payload_too_large"


def test_second_search_gets_429_with_retry_after(http):
    lease = http.app.state.orch.gate.try_acquire()
    r = http.post("/api/search", json=PROFILE.model_dump())
    assert r.status_code == 429 and r.json()["error"]["code"] == "search_busy"
    assert int(r.headers["retry-after"]) >= 5
    lease.release()
    assert http.post("/api/search", json=PROFILE.model_dump()).status_code == 200


def test_unhandled_errors_do_not_leak_internals(http, monkeypatch):
    def boom(_sid):
        raise RuntimeError("secret internals")

    monkeypatch.setattr(http.app.state.orch.results, "get", boom)
    r = http.get("/api/searches/x")
    assert r.status_code == 500 and r.json()["error"]["code"] == "internal_error"
    assert "secret" not in r.text


def test_health_ready_and_metrics(http):
    h = http.get("/api/health").json()
    assert h["ok"] and not h["busy"] and h["budget"]["agent_allowed"] and h["problems"] == []
    ready = http.get("/api/ready")
    assert ready.status_code == 200 and ready.json()["ready"]
    assert set(ready.json()["checks"]) >= {"database", "tinyfish_key", "tinyfish_fetch", "budget"}
    http.post("/api/search", json=PROFILE.model_dump())
    m = http.get("/api/metrics").json()
    assert m["counters"]["searches_ok"] == 1 and m["counters"]["http_2xx"] >= 2
    assert m["durations"]["search"]["count"] == 1 and "stage_verify" in m["durations"]
    assert m["tinyfish"]["cache"]["items"] > 0 and m["searches"]["active"] == 0


def test_not_ready_without_a_key(tmp_path):
    with TestClient(create_app(Settings(tinyfish_api_key="", data_dir=tmp_path))) as h:
        r = h.get("/api/ready")
        assert r.status_code == 503 and not r.json()["checks"]["tinyfish_key"]["ok"]
        assert r.json()["problems"][0]["code"] == "missing_api_key"
        s = h.post("/api/search", json=PROFILE.model_dump())
        assert s.status_code == 503 and s.json()["error"]["code"] == "missing_api_key"


def test_search_stream_carries_partial_results_and_no_heartbeat_data(http):
    r = http.post("/api/search", json=PROFILE.model_dump())
    msgs = [json.loads(line[6:]) for line in r.text.splitlines() if line.startswith("data: ")]
    kinds = [m["type"] for m in msgs]
    assert "partial_results" in kinds and kinds[-1] == "done" and "heartbeat" not in kinds


async def test_logs_are_json_and_carry_the_search_id(settings, client):
    buf = io.StringIO()
    setup_logging("INFO", "json", stream=buf, force=True)
    try:
        orch = Orchestrator(settings, client.store, client)
        msgs = [m async for m in orch.run(PROFILE)]
        sid = msgs[0]["search_id"]
    finally:
        setup_logging("INFO", "text", force=True)
    lines = [json.loads(x) for x in buf.getvalue().splitlines() if x.strip()]
    mine = [x for x in lines if x.get("search_id") == sid]
    msgs_logged = {x["msg"] for x in mine}
    assert {"search started", "source done", "results ready", "search finished"} <= msgs_logged
    src = next(x for x in mine if x["msg"] == "source done")
    assert {"source", "state", "events", "duration_s"} <= set(src)
    assert not any("VIT Vellore" in json.dumps(x) for x in lines)  # no profile data in logs


def test_config_is_validated():
    with pytest.raises(ValidationError):
        Settings(proxy_country="India")
    with pytest.raises(ValidationError):
        Settings(tinyfish_fetch_url="http://api.fetch.tinyfish.ai/")
    with pytest.raises(ValidationError):
        Settings(source_timeout_s=500, search_deadline_s=480)
    with pytest.raises(ValidationError):
        Settings(agent_max_duration_s=120)  # TinyFish minimum is 300
    s = Settings(tinyfish_api_key="k", daily_budget_usd=0, log_level="debug")
    assert s.log_level == "DEBUG" and [p["code"] for p in s.problems()] == ["agent_disabled"]


def test_logging_setup_is_idempotent():
    setup_logging("INFO", "text", force=True)
    setup_logging("INFO", "text")
    assert len(logging.getLogger("sidedoor").handlers) == 1


async def test_client_leaving_mid_stream_stops_the_search_at_once():
    """A watcher sees http.disconnect immediately; the search's clean-up runs and frees the lock."""
    import asyncio

    from sidedoor.api.main import sse

    cleaned = asyncio.Event()

    async def search():
        try:
            yield {"type": "search_started"}
            await asyncio.sleep(3600)  # a long, quiet stage
            yield {"type": "done"}
        finally:
            cleaned.set()

    sent: list[dict] = []
    gone = asyncio.Event()

    async def receive():
        await gone.wait()
        return {"type": "http.disconnect"}

    async def send(message):
        sent.append(message)

    resp = sse(search())
    task = asyncio.create_task(resp({"type": "http"}, receive, send))
    await asyncio.sleep(0.05)
    assert b"search_started" in sent[1]["body"]
    gone.set()  # the browser tab closes
    await asyncio.wait_for(task, 1)
    assert cleaned.is_set()


def test_the_student_profile_is_required_first(http):
    r = http.post("/api/search", json={"institution": "VIT Vellore"})
    fields = {f["field"] for f in r.json()["error"]["fields"]}
    assert r.status_code == 422 and {"year_of_study", "team_size", "interests"} <= fields
