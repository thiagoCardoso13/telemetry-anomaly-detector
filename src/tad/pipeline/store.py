"""SQLite store for anomaly events. One row per event id; updates never go backwards."""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS events (
    id          TEXT PRIMARY KEY,
    bench       TEXT NOT NULL,
    channel     TEXT NOT NULL,
    start       INTEGER NOT NULL,
    end_t       INTEGER NOT NULL,
    detectors   TEXT NOT NULL,
    severity    REAL NOT NULL,
    status      TEXT NOT NULL CHECK (status IN ('open', 'closed')),
    kind_guess  TEXT NOT NULL,
    bias        REAL NOT NULL DEFAULT 0,
    onset_spike INTEGER NOT NULL DEFAULT 0,
    first_seen  REAL NOT NULL,
    updated_at  REAL NOT NULL,
    updates     INTEGER NOT NULL DEFAULT 1
);
CREATE INDEX IF NOT EXISTS events_bench_start ON events (bench, start);
CREATE INDEX IF NOT EXISTS events_status ON events (status);
"""


class EventStore:
    def __init__(self, path: str | Path = ":memory:"):
        self._db = sqlite3.connect(str(path), check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._lock = threading.Lock()
        with self._lock:
            self._db.executescript(SCHEMA)

    def upsert(self, raw: dict) -> str:
        """Store an event message. Returns 'new', 'updated' or 'ignored'.

        A duplicate (same id, same status) and a stale 'open' arriving after 'closed' are ignored,
        so redelivery by Kafka cannot change the result.
        """
        now = time.time()
        with self._lock, self._db:
            row = self._db.execute(
                "SELECT status, severity FROM events WHERE id = ?", (raw["id"],)
            ).fetchone()
            if row is None:
                self._db.execute(
                    "INSERT INTO events (id, bench, channel, start, end_t, detectors, severity,"
                    " status,"
                    " kind_guess, bias, onset_spike, first_seen, updated_at)"
                    " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (
                        raw["id"], raw["bench"], raw["channel"], raw["start"], raw["end"],
                        json.dumps(raw["detectors"]), raw["severity"], raw["status"],
                        raw["kind_guess"], raw.get("bias", 0.0), int(raw.get("onset_spike", False)),
                        now, now,
                    ),
                )  # fmt: skip
                return "new"
            if row["status"] == "closed":
                return "ignored"  # closed is final; this is a redelivered 'open' or 'closed'
            self._db.execute(
                "UPDATE events SET end_t=?, detectors=?, severity=?, status=?, kind_guess=?,"
                " bias=?, onset_spike=?, updated_at=?, updates=updates+1 WHERE id=?",
                (
                    raw["end"], json.dumps(raw["detectors"]), max(row["severity"], raw["severity"]),
                    raw["status"], raw["kind_guess"], raw.get("bias", 0.0),
                    int(raw.get("onset_spike", False)), now, raw["id"],
                ),
            )  # fmt: skip
            return "updated"

    def get(self, event_id: str) -> dict | None:
        with self._lock:
            row = self._db.execute("SELECT * FROM events WHERE id = ?", (event_id,)).fetchone()
        return _to_dict(row) if row else None

    def list(
        self, bench: str | None = None, status: str | None = None, channel: str | None = None,
        limit: int = 100, offset: int = 0,
    ) -> list[dict]:  # fmt: skip
        clauses, args = [], []
        for column, value in (("bench", bench), ("status", status), ("channel", channel)):
            if value is not None:
                clauses.append(f"{column} = ?")
                args.append(value)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        with self._lock:
            rows = self._db.execute(
                f"SELECT * FROM events {where} ORDER BY bench, start DESC LIMIT ? OFFSET ?",
                (*args, limit, offset),
            ).fetchall()
        return [_to_dict(r) for r in rows]

    def counts(self) -> dict:
        with self._lock:
            rows = self._db.execute(
                "SELECT status, COUNT(*) AS n FROM events GROUP BY status"
            ).fetchall()
        by_status = {r["status"]: r["n"] for r in rows}
        return {"open": by_status.get("open", 0), "closed": by_status.get("closed", 0)}

    def close(self) -> None:
        with self._lock:
            self._db.close()


def _to_dict(row: sqlite3.Row) -> dict:
    out = dict(row)
    out["end"] = out.pop("end_t")
    out["detectors"] = json.loads(out["detectors"])
    out["onset_spike"] = bool(out["onset_spike"])
    return out
