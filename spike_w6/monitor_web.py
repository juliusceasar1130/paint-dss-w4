"""Read-only W6 dashboard and JSON endpoints. Run with Uvicorn's --factory option."""
from __future__ import annotations

from collections.abc import Callable
from datetime import date, datetime, timedelta
from json import JSONDecodeError
from pathlib import Path
import sqlite3
from typing import Annotated, Literal

from fastapi import FastAPI, HTTPException, Path as PathParam, Query
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from .line_mode_config import RobotModeConfig, load_robot_mode_config
from .line_mode_robot import PROVISIONAL, ROBOT_RULE_VERSION, SHANGHAI, robot_shift
from .monitor_config import LINES, MonitorConfig, load_monitor_config, monitor_rule_values, monitor_settings
from .monitor_store import MonitorStore
from .monitor_summary import latest_ended_shift, mark_count_quality, shift_for_date, unavailable_summary

_STATIC = Path(__file__).with_name("monitor_static")
ShiftKind = Literal["day", "mid"]


def _summary_view(summary: dict, *, source_stale: bool = False) -> dict:
    result = mark_count_quality(summary, source_stale=source_stale)
    # Revisions written by the first version predate these presentation fields.
    if result["shift"]["kind"] == "day" and "day_reference" not in result:
        start = datetime.fromisoformat(result["shift"]["start_at"]).astimezone(SHANGHAI)
        result["day_reference"] = {"start": start.strftime("%H:%M"), "reason": "RULE_WINDOW"}
    coverage = result["coverage"]
    if "observed_from" not in coverage:
        first = coverage["start_at"] if coverage["observed_until"] else None
        if first and coverage["gaps"] and coverage["gaps"][0]["start_at"] == first:
            first = coverage["gaps"][0]["end_at"]
        result["coverage"] = {**coverage, "observed_from": first}
    return result


def create_app(config: MonitorConfig | None = None, robot_config: RobotModeConfig | None = None,
               clock: Callable[[], datetime] | None = None) -> FastAPI:
    settings = monitor_settings() if config is None or robot_config is None else {}
    config = config or load_monitor_config(settings)
    cfg = robot_config or load_robot_mode_config(force_enabled=True, settings=settings)
    now = clock or (lambda: datetime.now(SHANGHAI))
    store = MonitorStore(config.db_path)
    app = FastAPI(title="W6 面漆生产监控")
    app.mount("/static/w6", StaticFiles(directory=_STATIC), name="monitor-static")

    async def unavailable(_request, _exc):
        return JSONResponse({"detail": "W6 monitor storage unavailable"}, status_code=503)

    app.add_exception_handler(sqlite3.Error, unavailable)
    app.add_exception_handler(JSONDecodeError, unavailable)

    @app.get("/", include_in_schema=False)
    def live_page():
        return FileResponse(_STATIC / "live.html", headers={"Cache-Control": "no-cache"})

    @app.get("/shifts", include_in_schema=False)
    def shifts_page():
        return FileResponse(_STATIC / "shifts.html", headers={"Cache-Control": "no-cache"})

    @app.get("/rules", include_in_schema=False)
    def rules_page():
        return FileResponse(_STATIC / "rules.html", headers={"Cache-Control": "no-cache"})

    @app.get("/api/w6/rules")
    def rules():
        snapshot = store.read_live() or {}
        captured = snapshot.get("rules")
        if captured is None:
            payload = {"source": "web_config", "snapshot_at": None, "rule_version": ROBOT_RULE_VERSION,
                       "parameters": monitor_rule_values(cfg, config)}
        else:
            payload = {**captured, "source": "collector_snapshot", "snapshot_at": snapshot["as_of"]}
        return JSONResponse(payload, headers={"Cache-Control": "no-store"})

    @app.get("/api/w6/live")
    def live():
        as_of = now().astimezone(SHANGHAI)
        snapshot = store.read_live()
        if snapshot is None:
            shift = robot_shift(as_of, cfg)
            lines = [{"line": line, "production_status": PROVISIONAL, "reason": "COLLECTOR_STARTING",
                      "last_sync_at": None, "last_trusted": None, "last_confirmed_completion_at": None,
                      "shift": shift.label(), "rule_version": ROBOT_RULE_VERSION,
                      "day_reference": {"start": cfg.day_start.isoformat(), "reason": "REFERENCE_UNVERIFIED"},
                      "shift_summary": unavailable_summary(line, shift, as_of, cfg, config.settle_period(shift.kind))}
                     for line in LINES]
            response = {"as_of": None, "collector_heartbeat_at": None, "collector_status": "WAITING",
                        "source_read_ok": None, "lines": lines}
        else:
            heartbeat_at = snapshot.get("collector_heartbeat_at", snapshot["as_of"])
            published_at = datetime.fromisoformat(heartbeat_at)
            expired = not timedelta(0) <= as_of - published_at <= timedelta(seconds=config.heartbeat_timeout_seconds)
            lines = []
            for original in snapshot["lines"]:
                line = dict(original)
                if expired:
                    line.update(production_status=PROVISIONAL, reason="COLLECTOR_STALE")
                elif line["last_sync_at"] and snapshot["source_read_ok"]:
                    sync_age = as_of - datetime.fromisoformat(line["last_sync_at"])
                    if not timedelta(0) <= sync_age <= timedelta(seconds=cfg.freshness_seconds):
                        line.update(production_status=PROVISIONAL, reason="ROBOT_SYNC_STALE")
                stale = expired or not snapshot["source_read_ok"] or line["reason"] in ("ROBOT_SYNC_STALE", "ROBOT_SYNC_UNKNOWN")
                line["shift_summary"] = _summary_view(line["shift_summary"], source_stale=stale)
                lines.append(line)
            response = {"as_of": snapshot["as_of"], "collector_status": "STALE" if expired else "RUNNING",
                        "collector_heartbeat_at": heartbeat_at, "source_read_ok": snapshot["source_read_ok"],
                        "lines": lines}
        for line in response["lines"]:
            completed = line.get("last_confirmed_completion_at")
            age = (as_of - datetime.fromisoformat(completed)).total_seconds() if completed else None
            line["last_confirmed_completion_age_seconds"] = int(age) if age is not None and age >= 0 else None
        response["poll_interval_seconds"] = config.browser_poll_seconds
        return JSONResponse(response, headers={"Cache-Control": "no-store"})

    @app.get("/api/w6/shifts")
    def shifts(day: Annotated[date | None, Query(alias="date")] = None, shift: ShiftKind | None = None):
        as_of = now().astimezone(SHANGHAI)
        if (day is None) != (shift is None):
            raise HTTPException(422, "Supply both date and shift")
        window = latest_ended_shift(as_of, cfg) if day is None else shift_for_date(day, shift, cfg)
        summaries = {row["line"]: row for row in store.read_shift(window.day.isoformat(), window.kind)}
        return {
            "shift": {"day": window.day.isoformat(), "kind": window.kind},
            "lines": [_summary_view(summaries.get(line) or unavailable_summary(
                line, window, as_of, cfg, config.settle_period(window.kind))) for line in LINES],
        }

    @app.get("/api/w6/shifts/{day}/{shift}/{line}")
    def shift_detail(day: date, shift: ShiftKind, line: Annotated[int, PathParam(ge=1, le=3)],
                     revision: Annotated[int | None, Query(ge=1)] = None):
        summary, revisions = store.read_shift_detail(day.isoformat(), shift, line, revision)
        if summary is None:
            if revision is not None:
                raise HTTPException(404, "Shift revision not found")
            window = shift_for_date(day, shift, cfg)
            summary = unavailable_summary(line, window, now().astimezone(SHANGHAI), cfg, config.settle_period(shift))
        return {"summary": _summary_view(summary), "revisions": revisions}

    return app
