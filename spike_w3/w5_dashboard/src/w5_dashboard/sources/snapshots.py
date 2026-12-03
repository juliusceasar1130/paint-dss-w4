"""Read atomic W5 snapshots and publish a consistent, ordered view."""
from dataclasses import dataclass
from datetime import date, datetime
import json
import logging
from pathlib import Path

from ..records import DAY_STARTS, Frame, ShiftKey, ShiftReading, number, timestamp

logger = logging.getLogger(__name__)


def read_frame(path: Path) -> Frame:
    raw = json.loads(path.read_text(encoding="utf-8-sig"))
    prediction = raw["pred"]
    shift = prediction.get("shift")
    reading = None
    if shift is not None:
        day, kind = shift["shift_sid"].rsplit("_", 1)
        if kind not in {"day", "mid"} or shift["type"] not in DAY_STARTS or shift.get("kind") != kind:
            raise ValueError("unknown shift kind/type")
        reading = ShiftReading(
            ShiftKey(date.fromisoformat(day), kind), shift["type"],
            number(shift.get("actual_so_far", shift.get("A"))), number(shift.get("target")),
            number(shift.get("pred")), number(shift.get("pred_by_vehicle")), shift.get("plan_source"),
            shift.get("gated") is True, shift.get("grade"),
        )
    guard = raw["guard"]
    if guard["status"] not in {"NORMAL", "STALE", "RECOVERY"}:
        raise ValueError("unknown guard status")
    source_at = (raw.get("data") or {}).get("max_ts")
    total = prediction.get("day_total") or {}
    alerts = tuple(
        {key: alert[key] for key in ("t", "scope", "level", "delta", "gap_n") if key in alert}
        for alert in raw.get("alerts", ()) if isinstance(alert, dict)
    )
    next_shift = raw.get("next_shift")
    if next_shift is not None:
        next_shift = {key: next_shift[key] for key in ("kind", "attr_hm") if key in next_shift}
    return Frame(
        timestamp(raw["ts"]), timestamp(source_at) if source_at else None, guard["status"],
        number(guard.get("lag_min")), reading, number(total.get("A_all")), number(total.get("target")),
        number(total.get("pred")), alerts, next_shift,
    )


@dataclass(frozen=True)
class SnapshotView:
    frames: tuple[Frame, ...] = ()
    last_success_at: datetime | None = None
    issue: str | None = None

    @property
    def dates(self):
        return sorted({frame.production_date for frame in self.frames}, reverse=True)


class SnapshotFiles:
    def __init__(self, directory: Path):
        self.directory = directory
        self._files = {}
        self.view = SnapshotView()

    def refresh(self, now: datetime) -> SnapshotView:
        try:
            # iterdir surfaces missing/unreadable directories.
            paths = sorted(path for path in self.directory.iterdir()
                           if path.match("snap_*.json"))
        except OSError:
            return self._failed("snapshot_directory_unavailable")
        updated = {}
        try:
            for path in paths:
                stat = path.stat()
                stamp = (stat.st_mtime_ns, stat.st_ctime_ns, stat.st_size)
                cached = self._files.get(path)
                updated[path] = cached if cached and cached[0] == stamp else (stamp, read_frame(path))
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return self._failed("snapshot_read_failed")
        unique = {frame.at: frame for _, frame in updated.values()}
        self._files = updated
        self.view = SnapshotView(tuple(unique[at] for at in sorted(unique)), now)
        return self.view

    def _failed(self, issue):
        if self.view.issue != issue:
            logger.warning("W5 snapshot refresh failed for %s (%s)", self.directory, issue, exc_info=True)
        self.view = SnapshotView(self.view.frames, self.view.last_success_at, issue)
        return self.view
