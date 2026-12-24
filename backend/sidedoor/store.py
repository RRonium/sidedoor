"""SQLite persistence for playbooks and the cost ledger. Small, synchronous, thread-safe enough
for one process. Personal data is never written here: profiles live only in the request."""

from __future__ import annotations

import json
import logging
import sqlite3
import threading
import time
from pathlib import Path

log = logging.getLogger("sidedoor.store")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS playbooks (
  domain TEXT PRIMARY KEY,
  tier TEXT NOT NULL,
  hints TEXT NOT NULL DEFAULT '{}',
  successes INTEGER NOT NULL DEFAULT 0,
  failures INTEGER NOT NULL DEFAULT 0,
  updated_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS ledger (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  search_id TEXT,
  product TEXT NOT NULL,
  source TEXT,
  units REAL NOT NULL DEFAULT 1,
  cost_usd REAL NOT NULL DEFAULT 0,
  ok INTEGER NOT NULL DEFAULT 1,
  note TEXT,
  at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS monitors (
  name TEXT PRIMARY KEY,
  monitor_id TEXT,
  created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS ledger_search ON ledger(search_id);
CREATE INDEX IF NOT EXISTS ledger_at ON ledger(at);
"""


class Store:
    def __init__(self, path: Path | str = ":memory:") -> None:
        self._lock = threading.Lock()
        self._db = sqlite3.connect(str(path), check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        with self._lock:
            if str(path) != ":memory:":
                self._db.execute("PRAGMA journal_mode=WAL")  # readers never block the writer
                self._db.execute("PRAGMA synchronous=NORMAL")
            self._db.execute("PRAGMA busy_timeout=5000")
            self._db.executescript(_SCHEMA)
            self._db.commit()
            self._forget_tags()

    def _forget_tags(self) -> None:
        """Until version 1 of the database the ledger kept each search query and address, and those
        hold a student's interests and skills. They are cleared once, and the file is rewritten so the
        old text does not stay in its free pages. If another process holds the file, the next start
        tries again."""
        if self._db.execute("PRAGMA user_version").fetchone()[0] >= 1:
            return
        try:
            cleared = self._db.execute("UPDATE ledger SET note = NULL WHERE product IN ('search', 'fetch') "
                                       "AND note IS NOT NULL").rowcount
            self._db.commit()
            if cleared:
                self._db.execute("VACUUM")
                self._db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            self._db.execute("PRAGMA user_version = 1")
            self._db.commit()
        except sqlite3.OperationalError as exc:
            self._db.rollback()
            log.warning("old ledger notes not cleared yet: %s", exc)

    # --- monitors ------------------------------------------------------------------
    def get_monitor(self, name: str) -> dict | None:
        with self._lock:
            row = self._db.execute("SELECT * FROM monitors WHERE name = ?", (name,)).fetchone()
        return {"id": row["monitor_id"], "name": row["name"], "created_at": row["created_at"]} if row else None

    def save_monitor(self, name: str, monitor_id: str | None) -> None:
        with self._lock:
            self._db.execute("INSERT OR REPLACE INTO monitors(name, monitor_id, created_at) VALUES(?, ?, ?)",
                             (name, monitor_id, time.time()))
            self._db.commit()

    # --- playbooks -----------------------------------------------------------------
    def get_playbook(self, domain: str) -> dict | None:
        with self._lock:
            row = self._db.execute("SELECT * FROM playbooks WHERE domain = ?", (domain,)).fetchone()
        if not row:
            return None
        return {
            "domain": row["domain"],
            "tier": row["tier"],
            "hints": json.loads(row["hints"] or "{}"),
            "successes": row["successes"],
            "failures": row["failures"],
            "updated_at": row["updated_at"],
        }

    def save_playbook(self, domain: str, tier: str, hints: dict | None = None) -> None:
        with self._lock:
            self._db.execute(
                """INSERT INTO playbooks(domain, tier, hints, successes, failures, updated_at)
                   VALUES(?, ?, ?, 1, 0, ?)
                   ON CONFLICT(domain) DO UPDATE SET tier = excluded.tier,
                     hints = excluded.hints, successes = successes + 1,
                     updated_at = excluded.updated_at""",
                (domain, tier, json.dumps(hints or {}), time.time()),
            )
            self._db.commit()

    def record_playbook_failure(self, domain: str) -> None:
        with self._lock:
            self._db.execute(
                "UPDATE playbooks SET failures = failures + 1, updated_at = ? WHERE domain = ?",
                (time.time(), domain),
            )
            self._db.commit()

    def all_playbooks(self) -> list[dict]:
        with self._lock:
            rows = self._db.execute("SELECT * FROM playbooks ORDER BY updated_at DESC").fetchall()
        return [dict(r) | {"hints": json.loads(r["hints"] or "{}")} for r in rows]

    # --- ledger --------------------------------------------------------------------
    def log(self, *, search_id: str | None, product: str, source: str | None, units: float,
            cost_usd: float, ok: bool, note: str | None = None) -> None:
        with self._lock:
            self._db.execute(
                "INSERT INTO ledger(search_id, product, source, units, cost_usd, ok, note, at) "
                "VALUES(?, ?, ?, ?, ?, ?, ?, ?)",
                (search_id, product, source, units, cost_usd, int(ok), note, time.time()),
            )
            self._db.commit()

    def spend_since(self, since_epoch: float, product: str | None = None) -> float:
        """Estimated USD spent since a moment (for the daily budget), on one product or on all."""
        with self._lock:
            row = self._db.execute("SELECT COALESCE(SUM(cost_usd), 0) FROM ledger WHERE at >= ? "
                                   "AND (? IS NULL OR product = ?)", (since_epoch, product, product)).fetchone()
        return float(row[0] or 0)

    def ping(self) -> bool:
        """Readiness: the database answers and accepts writes."""
        with self._lock:
            self._db.execute("CREATE TABLE IF NOT EXISTS _ping (at REAL)")
            self._db.execute("DELETE FROM _ping")
            self._db.execute("INSERT INTO _ping VALUES (?)", (time.time(),))
            self._db.commit()
        return True

    def ledger_summary(self, search_id: str | None = None) -> dict:
        q = "SELECT product, COUNT(*) AS calls, SUM(units) AS units, SUM(cost_usd) AS cost, " \
            "SUM(CASE WHEN ok = 0 THEN 1 ELSE 0 END) AS failed FROM ledger"
        args: tuple = ()
        if search_id:
            q += " WHERE search_id = ?"
            args = (search_id,)
        q += " GROUP BY product"
        with self._lock:
            rows = self._db.execute(q, args).fetchall()
        products = {
            r["product"]: {
                "calls": r["calls"], "units": r["units"] or 0, "cost_usd": round(r["cost"] or 0, 4),
                "failed": r["failed"] or 0,
            }
            for r in rows
        }
        total_cost = round(sum(p["cost_usd"] for p in products.values()), 4)
        calls = sum(p["calls"] for p in products.values())
        free = sum(products.get(k, {}).get("calls", 0) for k in ("search", "fetch", "cache"))
        return {
            "products": products,
            "total_cost_usd": total_cost,
            "calls": calls,
            "free_share": round(free / calls, 3) if calls else None,
            "cache_hits": products.get("cache", {}).get("calls", 0),
        }
