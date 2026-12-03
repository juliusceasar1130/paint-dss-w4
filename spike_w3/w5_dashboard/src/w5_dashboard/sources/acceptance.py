"""Verify acceptance provenance and expose official shift results."""
from dataclasses import replace
from datetime import date, datetime
import json
import logging
from pathlib import PureWindowsPath

from ..config import RunConfig
from ..records import SHANGHAI, Settlement, ShiftKey, number, timestamp

logger = logging.getLogger(__name__)


class AcceptanceFile:
    def __init__(self, config: RunConfig):
        self.config = config
        self.rows = {}
        self.issue = None
        self._stamp = None

    def refresh(self):
        path = self.config.acceptance
        if path is None:
            return
        try:
            stat = path.stat()
            stamp = (stat.st_mtime_ns, stat.st_ctime_ns, stat.st_size)
            if stamp == self._stamp:
                self.issue = None
                return
            raw = json.loads(path.read_text(encoding="utf-8-sig"))
            self._check_source(raw["snap_dirs"])
            published = datetime.fromtimestamp(stat.st_mtime, SHANGHAI)
            tolerance = number(raw["tol"])
            if tolerance is None or not 0 < tolerance <= 1:
                raise ValueError("invalid tolerance")
            rows = {}
            for row in raw["results"]:
                key = ShiftKey(date.fromisoformat(row["date"]), row["kind"])
                reason = row["reason"]
                if key in rows or key.kind not in {"day", "mid"} or reason not in {
                    "gated", "actual_zero", "stale", "anchor_missing",
                }:
                    raise ValueError("duplicate or invalid settlement")
                actual = number(row.get("actual"))
                predicted = number(row.get("pred"))
                error = number(row.get("delta_actual"))
                passed = row.get("pass")
                if reason == "gated" and (actual is None or actual <= 0 or predicted is None
                                          or error is None or type(passed) is not bool):
                    raise ValueError("incomplete scored settlement")
                at = row.get("anchor_ts")
                rows[key] = Settlement(
                    key, actual, timestamp(at) if at and reason != "anchor_missing" else None,
                    predicted, error, passed, reason, tolerance, published,
                )
            for item in raw.get("shift_actuals", ()):
                key = ShiftKey(date.fromisoformat(item["date"]), item["kind"])
                actual = number(item["actual"])
                official = rows.get(key)
                if key.kind not in {"day", "mid"} or type(actual) is not int or actual < 0:
                    raise ValueError("invalid settled actual")
                if official is not None and official.actual is not None and official.actual != actual:
                    raise ValueError("settled actual disagrees with the acceptance result")
                available_at = timestamp(item["published_at"]) if item.get("published_at") else published
                if official is None:
                    official = Settlement(key, None, None, None, None, None, "anchor_missing", tolerance, published)
                rows[key] = replace(official, actual=actual, actual_published_at=available_at)
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            if not self.issue:
                logger.warning("W5 acceptance refresh failed for %s", self.config.id, exc_info=True)
            self.issue = "acceptance_unavailable"
            return
        self.rows = rows
        self._stamp = stamp
        self.issue = None

    def _check_source(self, values):
        # PureWindowsPath accepts both slash forms even on a Linux deployment host.
        allowed = {PureWindowsPath(value) for value in self.config.report_snapshot_dirs}
        allowed.add(PureWindowsPath(self.config.snapshots))
        if not isinstance(values, list) or not values or any(
            PureWindowsPath(value) not in allowed for value in values
        ):
            raise ValueError("acceptance source is not registered for this run")
