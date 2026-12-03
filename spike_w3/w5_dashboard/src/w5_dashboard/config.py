"""Deployment settings resolved relative to the configuration file."""
from dataclasses import dataclass
import json
import os
from pathlib import Path
import re

from dotenv import load_dotenv


@dataclass(frozen=True)
class RunConfig:
    id: str
    label: str
    mode: str
    snapshots: Path
    acceptance: Path | None = None
    report_snapshot_dirs: tuple[str, ...] = ()
    shadow_is_legacy: bool = False
    additive_actuals_verified: bool = False


@dataclass(frozen=True)
class Config:
    runs: tuple[RunConfig, ...]
    poll_seconds: int = 30
    stale_seconds: int = 660
    refresh_seconds: int = 5


def load_config(path: Path | None = None) -> Config:
    if path is None:
        load_dotenv(Path.cwd() / ".env")
        path = Path(os.getenv("DSS_W5_DASHBOARD_CONFIG", "") or "w5-dashboard.json")
    path = path.resolve()
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    runs = []
    for entry in data["runs"]:
        id_ = entry["id"]
        mode = entry["mode"]
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", id_) or mode not in {"live", "archive"}:
            raise ValueError("invalid run id or mode")
        acceptance = entry.get("acceptance")
        runs.append(RunConfig(
            id_, entry.get("label") or id_, mode, (path.parent / entry["snapshots"]).resolve(),
            (path.parent / acceptance).resolve() if acceptance else None,
            tuple(entry.get("report_snapshot_dirs", ())),
            entry.get("shadow_is_legacy") is True,
            entry.get("additive_actuals_verified") is True,
        ))
    if not runs or len({run.id for run in runs}) != len(runs):
        raise ValueError("configure at least one run with a unique id")
    settings = {key: data[key] for key in ("poll_seconds", "stale_seconds", "refresh_seconds") if key in data}
    if any(type(value) is not int or value <= 0 for value in settings.values()):
        raise ValueError("timing settings must be positive integers")
    return Config(tuple(runs), **settings)
