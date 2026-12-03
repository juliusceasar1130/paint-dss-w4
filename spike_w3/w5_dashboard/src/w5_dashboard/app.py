"""Composition root and read-only HTTP interface."""
from datetime import date, datetime, timedelta
from pathlib import Path
from threading import Lock
from time import monotonic
from typing import Literal

from fastapi import FastAPI, HTTPException, Response
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from .accuracy import accuracy_report
from .config import Config, load_config
from .production import overview, trend
from .records import SHANGHAI
from .sources.acceptance import AcceptanceFile
from .sources.snapshots import SnapshotFiles

STATIC = Path(__file__).with_name("static")


def create_app(config: Config | None = None, clock=None):
    config = config or load_config()
    clock = clock or (lambda: datetime.now(SHANGHAI))
    app = FastAPI(title="W5 班次产量与预测")
    slots = {item.id: (item, SnapshotFiles(item.snapshots), AcceptanceFile(item)) for item in config.runs}
    checked = {}
    lock = Lock()
    app.mount("/static", StaticFiles(directory=STATIC), name="w5-static")

    def state(run: str, now: datetime):
        if run not in slots:
            raise HTTPException(404, "unknown_run")
        item, snapshots, acceptance = slots[run]
        with lock:
            if run not in checked or monotonic() - checked[run] >= config.refresh_seconds:
                snapshots.refresh(now)
                acceptance.refresh()
                checked[run] = monotonic()
            return item, snapshots.view, acceptance.rows, acceptance.issue

    def ready(run, response):
        now = clock().astimezone(SHANGHAI)
        item, view, actuals, issue = state(run, now)
        if view.issue and view.last_success_at is None:
            raise HTTPException(503, view.issue)
        response.headers["Cache-Control"] = "no-store"
        return item, view, actuals, now, {
            "snapshot_issue": view.issue, "last_success_at": view.last_success_at,
            "acceptance_issue": issue, "shadow_is_legacy": item.shadow_is_legacy,
        }

    @app.get("/", include_in_schema=False)
    def overview_page():
        return FileResponse(STATIC / "overview.html")

    @app.get("/accuracy", include_in_schema=False)
    def accuracy_page():
        return FileResponse(STATIC / "accuracy.html")

    @app.get("/favicon.ico", include_in_schema=False)
    def favicon():
        return Response(status_code=204)

    @app.get("/api/v1/runs")
    def runs(response: Response):
        response.headers["Cache-Control"] = "no-store"
        now = clock().astimezone(SHANGHAI)
        return {"poll_seconds": config.poll_seconds, "runs": [
            {"id": item.id, "label": item.label, "mode": item.mode,
             "dates": state(item.id, now)[1].dates} for item in config.runs
        ]}

    @app.get("/api/v1/overview")
    def get_overview(response: Response, run: str, production_date: date | None = None,
                     at: datetime | None = None):
        item, view, actuals, now, status = ready(run, response)
        if at is not None and at.tzinfo is None:
            raise HTTPException(422, "timestamp_offset_required")
        as_of = at.astimezone(SHANGHAI) if at else now
        if item.mode == "archive" and at is None and view.frames:
            as_of = view.frames[-1].at
        return {**overview(view, actuals, production_date, as_of, item.mode == "live" and at is None,
                           config.stale_seconds, item.additive_actuals_verified), **status}

    @app.get("/api/v1/trend")
    def get_trend(response: Response, run: str, production_date: date, kind: Literal["day", "mid", "total"],
                  at: datetime | None = None):
        item, view, actuals, now, status = ready(run, response)
        if at is not None and at.tzinfo is None:
            raise HTTPException(422, "timestamp_offset_required")
        as_of = at.astimezone(SHANGHAI) if at else now
        if item.mode == "archive" and at is None and view.frames:
            as_of = view.frames[-1].at
        return {**trend(view, actuals, production_date, kind, as_of, item.additive_actuals_verified), **status}

    @app.get("/api/v1/accuracy")
    def get_accuracy(response: Response, run: str, start: date, end: date,
                     kind: Literal["day", "mid"] | None = None):
        if not timedelta(0) <= end - start <= timedelta(days=365):
            raise HTTPException(422, "invalid_date_range")
        item, view, actuals, now, status = ready(run, response)
        return {**accuracy_report(view.frames, actuals, start, end, kind, now, item.shadow_is_legacy), **status}

    return app
