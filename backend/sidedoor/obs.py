"""Observability: structured logs that carry the request and search ids, plus in-process metrics.

Every log line written while a search runs carries its `search_id`, and every line written while a
request is handled carries its `request_id`, so one grep follows a search across the API, the
orchestrator, the adapters and the TinyFish client. LOG_FORMAT=json emits one JSON object per
line; the default text format is for a terminal. No profile fields are ever logged."""

from __future__ import annotations

import json
import logging
import sys
import time
from collections import Counter
from contextvars import ContextVar
from typing import Any

search_id_var: ContextVar[str | None] = ContextVar("search_id", default=None)
request_id_var: ContextVar[str | None] = ContextVar("request_id", default=None)

_STD = set(logging.LogRecord("x", 0, "x", 0, "x", None, None).__dict__) | {"message", "asctime", "taskName"}


class ContextFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        record.search_id = getattr(record, "search_id", None) or search_id_var.get()
        record.request_id = getattr(record, "request_id", None) or request_id_var.get()
        return True


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        out: dict[str, Any] = {
            "ts": time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(record.created)) + f".{int(record.msecs):03d}Z",
            "level": record.levelname.lower(), "logger": record.name, "msg": record.getMessage(),
        }
        for key in ("search_id", "request_id"):
            if getattr(record, key, None):
                out[key] = getattr(record, key)
        for key, value in record.__dict__.items():
            if key not in _STD and key not in out and not key.startswith("_"):
                out[key] = value
        if record.exc_info:
            out["exc"] = self.formatException(record.exc_info)
        return json.dumps(out, default=str)


class TextFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        ids = " ".join(f"{k[0]}={getattr(record, k)}" for k in ("search_id", "request_id") if getattr(record, k, None))
        extra = " ".join(f"{k}={v}" for k, v in record.__dict__.items()
                         if k not in _STD and k not in ("search_id", "request_id") and not k.startswith("_"))
        base = f"{time.strftime('%H:%M:%S', time.localtime(record.created))} {record.levelname[:4]} {record.name}: {record.getMessage()}"
        line = " ".join(p for p in (base, ids and f"[{ids}]", extra) if p)
        if record.exc_info:
            line += "\n" + self.formatException(record.exc_info)
        return line


_configured = False


def setup_logging(level: str = "INFO", fmt: str = "text", *, stream=None, force: bool = False) -> None:
    """Idempotent. Configures the `sidedoor` logger tree only; third-party loggers keep theirs."""
    global _configured
    root = logging.getLogger("sidedoor")
    if _configured and not force:
        root.setLevel(level)
        return
    for h in list(root.handlers):
        root.removeHandler(h)
    handler = logging.StreamHandler(stream or sys.stderr)
    handler.setFormatter(JsonFormatter() if fmt == "json" else TextFormatter())
    handler.addFilter(ContextFilter())
    root.addHandler(handler)
    root.setLevel(level)
    root.propagate = False
    _configured = True


class Metrics:
    """Counters and recent durations, served at /api/metrics. In-process; resets on restart."""

    def __init__(self) -> None:
        self.started_at = time.time()
        self.counters: Counter[str] = Counter()
        self.durations: dict[str, list[float]] = {}

    def inc(self, name: str, n: int = 1) -> None:
        self.counters[name] += n

    def observe(self, name: str, seconds: float, *, keep: int = 50) -> None:
        series = self.durations.setdefault(name, [])
        series.append(round(seconds, 3))
        del series[:-keep]

    def snapshot(self) -> dict[str, Any]:
        def stats(xs: list[float]) -> dict[str, float]:
            ordered = sorted(xs)
            p95 = ordered[min(len(ordered) - 1, round(0.95 * (len(ordered) - 1)))]
            return {"count": len(xs), "avg_s": round(sum(xs) / len(xs), 2), "p95_s": p95, "last_s": xs[-1]}
        return {"uptime_s": round(time.time() - self.started_at, 1), "counters": dict(sorted(self.counters.items())),
                "durations": {k: stats(v) for k, v in sorted(self.durations.items()) if v}}
