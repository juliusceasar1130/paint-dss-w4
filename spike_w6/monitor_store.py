"""Atomic SQLite publication for the W6 collector and read-only queries for the UI."""
from __future__ import annotations

from collections.abc import Iterable
from contextlib import closing
from datetime import datetime
import json
from pathlib import Path
import sqlite3
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .monitor_summary import CoverageProof

_SCHEMA = """
CREATE TABLE IF NOT EXISTS live_snapshot (
    singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
    payload TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS line_state_change (
    as_of TEXT NOT NULL,
    line INTEGER NOT NULL,
    status TEXT NOT NULL,
    reason TEXT NOT NULL,
    last_sync_at TEXT,
    PRIMARY KEY (as_of, line)
);
CREATE TABLE IF NOT EXISTS shift_summary (
    shift_date TEXT NOT NULL,
    shift_kind TEXT NOT NULL,
    line INTEGER NOT NULL,
    revision INTEGER NOT NULL,
    computed_at TEXT NOT NULL,
    payload TEXT NOT NULL,
    PRIMARY KEY (shift_date, shift_kind, line, revision)
);
CREATE TABLE IF NOT EXISTS coverage_repair (
    line INTEGER NOT NULL,
    start_at TEXT NOT NULL,
    end_at TEXT NOT NULL,
    source_sync_at TEXT NOT NULL,
    reference TEXT NOT NULL,
    applied_at TEXT NOT NULL,
    PRIMARY KEY (line, start_at, end_at, source_sync_at, reference)
);
"""


def _json(payload: dict) -> str:
    return json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _summary(row: sqlite3.Row) -> dict:
    return {**json.loads(row["payload"]), "revision": row["revision"], "computed_at": row["computed_at"]}


class MonitorStore:
    def __init__(self, db_path: Path):
        self.path = db_path.resolve()

    def _connect(self, *, read_only: bool) -> sqlite3.Connection:
        if read_only:
            connection = sqlite3.connect(self.path.as_uri() + "?mode=ro", uri=True)
        else:
            connection = sqlite3.connect(self.path)
        connection.row_factory = sqlite3.Row
        return connection

    def initialize(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._connect(read_only=False)) as connection:
            connection.executescript(_SCHEMA)

    @staticmethod
    def _live(connection: sqlite3.Connection) -> dict | None:
        row = connection.execute("SELECT payload FROM live_snapshot WHERE singleton = 1").fetchone()
        return json.loads(row["payload"]) if row else None

    def read_live(self) -> dict | None:
        if not self.path.exists():
            return None
        with closing(self._connect(read_only=True)) as connection:
            return self._live(connection)

    def publish(self, snapshot: dict, summaries: Iterable[dict], *,
                repairs: Iterable[CoverageProof] = ()) -> list[dict]:
        """Commit snapshot, transitions and changed summaries together. Reject older observations."""
        as_of = snapshot["as_of"]
        changed = []
        with closing(self._connect(read_only=False)) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            previous = self._live(connection)
            if previous and datetime.fromisoformat(as_of) < datetime.fromisoformat(previous["as_of"]):
                return changed

            old_lines = {line["line"]: line for line in previous["lines"]} if previous else {}
            for line in snapshot["lines"]:
                old = old_lines.get(line["line"], {})
                status, reason = line["production_status"], line["reason"]
                if (status, reason) != (old.get("production_status"), old.get("reason")):
                    connection.execute(
                        """INSERT INTO line_state_change VALUES (?, ?, ?, ?, ?)
                           ON CONFLICT (as_of, line) DO UPDATE SET status=excluded.status,
                           reason=excluded.reason, last_sync_at=excluded.last_sync_at""",
                        (as_of, line["line"], status, reason, line["last_sync_at"]),
                    )

            for summary in summaries:
                shift = summary["shift"]
                key = (shift["day"], shift["kind"], summary["line"])
                previous_summary = connection.execute(
                    """SELECT revision, payload FROM shift_summary
                       WHERE shift_date = ? AND shift_kind = ? AND line = ?
                       ORDER BY revision DESC LIMIT 1""", key,
                ).fetchone()
                payload = _json(summary)
                if previous_summary and payload == previous_summary["payload"]:
                    continue
                revision = previous_summary["revision"] + 1 if previous_summary else 1
                connection.execute("INSERT INTO shift_summary VALUES (?, ?, ?, ?, ?, ?)",
                                   (*key, revision, as_of, payload))
                changed.append({"shift": shift, "line": summary["line"], "revision": revision,
                                "stage": summary["summary_stage"]})

            for proof in repairs:
                connection.execute("INSERT INTO coverage_repair VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT DO NOTHING",
                                   (proof.line, proof.start_at.isoformat(), proof.end_at.isoformat(),
                                    proof.source_sync_at.isoformat(), proof.reference, as_of))

            connection.execute(
                """INSERT INTO live_snapshot VALUES (1, ?)
                   ON CONFLICT (singleton) DO UPDATE SET payload=excluded.payload""", (_json(snapshot),),
            )
        return changed

    def read_shift(self, day: str, kind: str) -> list[dict]:
        if not self.path.exists():
            return []
        with closing(self._connect(read_only=True)) as connection:
            rows = connection.execute(
                """SELECT latest.* FROM shift_summary AS latest
                   WHERE shift_date = ? AND shift_kind = ? AND revision = (
                       SELECT MAX(revision) FROM shift_summary AS history
                       WHERE history.shift_date = latest.shift_date AND history.shift_kind = latest.shift_kind
                         AND history.line = latest.line
                   ) ORDER BY line""", (day, kind),
            )
            return [_summary(row) for row in rows]

    def read_shift_detail(self, day: str, kind: str, line: int,
                          revision: int | None = None) -> tuple[dict | None, list[dict]]:
        if not self.path.exists():
            return None, []
        with closing(self._connect(read_only=True)) as connection:
            rows = connection.execute(
                """SELECT revision, computed_at, payload FROM shift_summary
                   WHERE shift_date = ? AND shift_kind = ? AND line = ? ORDER BY revision DESC""",
                (day, kind, line),
            ).fetchall()
            revisions = [{"revision": row["revision"], "computed_at": row["computed_at"]} for row in rows]
            for row in rows:
                if revision is None or row["revision"] == revision:
                    return _summary(row), revisions
            return None, revisions
