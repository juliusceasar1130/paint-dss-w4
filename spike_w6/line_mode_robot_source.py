"""Read-only PostgreSQL adapter and runnable W6 robot shadow snapshot."""
from __future__ import annotations

from collections import defaultdict
from contextlib import closing
from datetime import datetime, timedelta
import json
import logging

from psycopg2 import Error

from spike_w3.common import connect

from .line_mode_config import RobotModeConfig, load_robot_mode_config
from .line_mode_robot import SHANGHAI, RobotJob, build_robot_timeline, robot_production_snapshot

_LOGGER = logging.getLogger(__name__)
_LINE_BY_BOOTH = {"booth1": 1, "booth2": 2, "booth3": 3}
_WATERMARKS = {f"ext.paint_robot.{booth}.last_sync_at": line for booth, line in _LINE_BY_BOOTH.items()}

_JOBS_SQL = """
SELECT booth_line, fid, fcarvin, fentertime, fouttime, fduration, fconsumption, fcartype, fcolortype, code_b_paint_mode
FROM ext.paint_robot_production_log
WHERE booth_line = ANY(%s) AND fentertime >= %s AND fentertime <= %s
  AND (fouttime IS NULL OR fouttime <= %s) AND synced_at <= %s
"""
_SYNC_SQL = """
SELECT source_name, watermark_value
FROM meta.refresh_watermark
WHERE source_name = ANY(%s) AND updated_at <= %s
"""


def load_robot_observations(as_of: datetime, cfg: RobotModeConfig) -> tuple[dict, dict]:
    """Read robot jobs and success watermarks using a dedicated read-only snapshot."""
    start = as_of - timedelta(hours=cfg.history_hours)
    jobs = defaultdict(list)
    watermarks = {}
    with closing(connect()) as conn:
        conn.set_session(readonly=True, isolation_level="REPEATABLE READ", autocommit=False)
        with conn.cursor() as cur:
            cur.execute("SET LOCAL ROLE agent_ro")
            cur.execute(_SYNC_SQL, (list(_WATERMARKS), as_of))
            for name, value in cur.fetchall():
                try:
                    stamp = datetime.fromisoformat(value)
                except (TypeError, ValueError):
                    continue
                if stamp.utcoffset() is not None:
                    watermarks[_WATERMARKS[name]] = stamp
            cur.execute(_JOBS_SQL, (list(_LINE_BY_BOOTH), start, as_of, as_of, as_of))
            for booth, *values in cur.fetchall():
                jobs[_LINE_BY_BOOTH[booth]].append(RobotJob(*values))
    return jobs, watermarks


def detect_robot_shadow(as_of: datetime, cfg: RobotModeConfig) -> dict[int, dict]:
    if as_of.utcoffset() is None:
        raise ValueError("Robot snapshots must have a time zone")
    read_failed = False
    try:
        jobs, watermarks = load_robot_observations(as_of, cfg)
    except Error as exc:
        _LOGGER.warning("W6 robot shadow source unavailable (%s)", exc.pgcode or type(exc).__name__)
        jobs, watermarks = {}, {}
        read_failed = True
    lines = {}
    for line in _LINE_BY_BOOTH.values():
        timeline = build_robot_timeline(jobs.get(line, ()), as_of, cfg)
        result = robot_production_snapshot(timeline, watermarks.get(line), cfg)
        if read_failed:
            result["reason"] = "ROBOT_READ_ERROR"
        lines[line] = result
    return lines


if __name__ == "__main__":
    now = datetime.now(SHANGHAI)
    print(json.dumps({"as_of": now.isoformat(), "robot_shadow": detect_robot_shadow(now, load_robot_mode_config())},
                     ensure_ascii=False, indent=2))
