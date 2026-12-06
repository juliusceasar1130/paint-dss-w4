"""Configuration shared by the W6 collector and its read-only web process."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
import os
from pathlib import Path

from dotenv import dotenv_values

from .line_mode_config import RobotModeConfig

_ROOT = Path(__file__).resolve().parent.parent
LINES = (1, 2, 3)


@dataclass(frozen=True)
class MonitorConfig:
    db_path: Path
    collect_interval_seconds: int = 60
    browser_poll_seconds: int = 15
    heartbeat_timeout_seconds: int = 180
    day_settle_minutes: int = 90
    mid_settle_minutes: int = 30

    def __post_init__(self) -> None:
        if min(self.collect_interval_seconds, self.browser_poll_seconds) <= 0:
            raise ValueError("W6 monitor poll intervals must be positive")
        if self.heartbeat_timeout_seconds <= self.collect_interval_seconds:
            raise ValueError("W6 monitor heartbeat timeout must exceed the collection interval")
        if min(self.day_settle_minutes, self.mid_settle_minutes) < 0:
            raise ValueError("W6 monitor shift observation periods must be nonnegative")

    def settle_period(self, kind: str) -> timedelta:
        return timedelta(minutes=self.mid_settle_minutes if kind == "mid" else self.day_settle_minutes)


def monitor_rule_values(robot: RobotModeConfig, monitor: MonitorConfig) -> dict:
    """The public calculation parameters, excluding process and database settings."""
    keys = (
        "body_prefix", "standard_dose_floor", "roof_dose_floor", "standard_min_seconds", "roof_min_seconds",
        "max_duration_seconds", "duration_tolerance_seconds", "batch_gap_minutes", "batch_window_minutes", "live_stop_minutes",
        "batch_min_bodies", "isolated_min_zero_bodies", "freshness_seconds", "early_lookback_minutes",
        "early_min_after_minutes", "early_after_check_minutes", "early_min_bodies", "tail_max_minutes", "tail_max_bodies",
    )
    return {
        **{key: getattr(robot, key) for key in keys},
        **{key: getattr(robot, key).isoformat() for key in ("day_start", "early_day_start", "middle_start", "middle_end")},
        "day_settle_minutes": monitor.day_settle_minutes,
        "mid_settle_minutes": monitor.mid_settle_minutes,
        "heartbeat_timeout_seconds": monitor.heartbeat_timeout_seconds,
    }


def monitor_settings() -> dict[str, str]:
    """Select monitor settings without exporting other .env values into the web process."""
    prefixes = ("DSS_W6_MONITOR_", "DSS_W6_ROBOT_")
    from_file = {key: value for key, value in dotenv_values(_ROOT / ".env").items()
                 if key.startswith(prefixes) and value is not None}
    return {**from_file, **{key: value for key, value in os.environ.items() if key.startswith(prefixes)}}


def load_monitor_config(settings: dict[str, str] | None = None) -> MonitorConfig:
    settings = monitor_settings() if settings is None else settings
    db_path = settings.get("DSS_W6_MONITOR_DB_PATH", "").strip()
    if not db_path:
        raise ValueError("Set DSS_W6_MONITOR_DB_PATH to a local SQLite file")
    return MonitorConfig(
        db_path=(_ROOT / Path(db_path).expanduser()).resolve(),
        collect_interval_seconds=int(settings.get("DSS_W6_MONITOR_COLLECT_INTERVAL_SECONDS", "60")),
        browser_poll_seconds=int(settings.get("DSS_W6_MONITOR_BROWSER_POLL_SECONDS", "15")),
        heartbeat_timeout_seconds=int(settings.get("DSS_W6_MONITOR_HEARTBEAT_TIMEOUT_SECONDS", "180")),
        day_settle_minutes=int(settings.get("DSS_W6_MONITOR_DAY_SETTLE_MINUTES", "90")),
        mid_settle_minutes=int(settings.get("DSS_W6_MONITOR_MID_SETTLE_MINUTES", "30")),
    )
