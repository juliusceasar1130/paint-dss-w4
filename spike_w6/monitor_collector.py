"""Single-writer W6 monitor. Run with python -m spike_w6.monitor_collector."""
from __future__ import annotations

import argparse
from collections.abc import Callable, Sequence
from datetime import date, datetime, time, timedelta
import json
import logging
from pathlib import Path
import sqlite3
from time import monotonic, sleep

from psycopg2 import Error as PostgresError

from .line_mode_config import RobotModeConfig, load_robot_mode_config
from .line_mode_robot import (
    NON_PRODUCTION,
    PRODUCTION,
    PROVISIONAL,
    ROBOT_RULE_VERSION,
    SHANGHAI,
    RobotTimeline,
    ShiftWindow,
    build_robot_timeline,
    robot_day_references,
    robot_production_snapshot,
    robot_shift,
)
from .line_mode_robot_source import load_robot_observations
from .monitor_config import LINES, MonitorConfig, load_monitor_config, monitor_rule_values
from .monitor_store import MonitorStore
from .monitor_summary import (
    Coverage,
    CoverageProof,
    Interval,
    allocate_batches,
    mark_count_quality,
    shift_for_date,
    summarize_shift,
    unavailable_summary,
)

_LOG = logging.getLogger(__name__)


def _carry_summary(old: dict, shift: ShiftWindow, coverage: Coverage, as_of: datetime,
                   config: MonitorConfig) -> dict:
    stage = "OPEN"
    cutoff = shift.end + config.settle_period(shift.kind)
    span = coverage.describe(shift.start, min(as_of, shift.end))
    if as_of >= shift.end:
        stage = "PENDING" if as_of >= cutoff else "PREVIEW"
        if stage == "PENDING":
            span["observation_gaps"] = coverage.describe(shift.end, cutoff)["gaps"]
    attribution_pending = (old["reason"] == "SHIFT_ATTRIBUTION_PENDING"
                           or any(part["reason"].endswith("_PENDING") for part in old["unassigned"]))
    reason = "SHIFT_ATTRIBUTION_PENDING" if attribution_pending else "SHIFT_COVERAGE_INCOMPLETE"
    if old["reason"] == "ROBOT_HISTORY_INCOMPLETE":
        reason = old["reason"]
        span["complete"] = False
    return mark_count_quality({**old, "summary_stage": stage, "reason": reason, "coverage": span}, source_stale=True)


def _window(label: dict) -> ShiftWindow:
    return ShiftWindow(date.fromisoformat(label["day"]), label["kind"], datetime.fromisoformat(label["start_at"]),
                       datetime.fromisoformat(label["end_at"]))


def _stale_shift(as_of: datetime, old: dict, cfg: RobotModeConfig) -> ShiftWindow:
    previous_shift = old.get("shift", {})
    day = as_of.date()
    day_starts = {}
    if previous_shift.get("day") == day.isoformat() and old.get("day_reference"):
        day_starts[day] = time.fromisoformat(old["day_reference"]["start"])
    return robot_shift(as_of, cfg, day_starts)


def load_coverage_proofs(path: Path) -> tuple[CoverageProof, ...]:
    """Read explicit line-and-interval attestations from a source reconciliation."""
    records = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(records, list) or not records:
        raise ValueError("Coverage evidence file must contain a nonempty JSON array")
    return tuple(CoverageProof(
        line=record["line"],
        start_at=datetime.fromisoformat(record["start_at"]),
        end_at=datetime.fromisoformat(record["end_at"]),
        source_sync_at=datetime.fromisoformat(record["source_sync_at"]),
        reference=record["reference"],
    ) for record in records)


def _repair_coverage(coverage: Coverage, proofs: Sequence[CoverageProof], last_sync: datetime | None,
                     floor: datetime, as_of: datetime) -> tuple[Coverage, list[CoverageProof], int]:
    applied = []
    unavailable = 0
    for proof in proofs:
        if proof.start_at < floor or last_sync is None or not proof.source_sync_at <= last_sync <= as_of:
            unavailable += 1
        elif not coverage.contains(proof.start_at, proof.end_at):
            coverage = coverage.repair(proof.start_at, proof.end_at)
            applied.append(proof)
    return coverage, applied, unavailable


def _check_robot_history(timeline: RobotTimeline, previous: dict, floor: datetime,
                         proofs: Sequence[CoverageProof], last_sync: datetime | None
                         ) -> tuple[dict, list[Interval], list[CoverageProof]]:
    """Keep recently confirmed work even when the mirror stops returning its job keys."""
    visible = {job.fid: job for job in timeline.jobs}
    history = {}
    missing = []
    reconciled = []
    for key, record in previous.items():
        start = datetime.fromisoformat(record["start_at"])
        if start < floor:
            continue
        if int(key) in visible:
            history[key] = {"start_at": record["start_at"], "end_at": record["end_at"]}
            continue
        end = datetime.fromisoformat(record["end_at"])
        missing_since = record.get("missing_since", timeline.as_of.isoformat())
        matching = next((proof for proof in proofs if last_sync is not None
                         and floor <= proof.start_at <= start and end <= proof.end_at
                         and datetime.fromisoformat(missing_since) <= proof.source_sync_at <= last_sync <= timeline.as_of), None)
        if matching is not None:
            reconciled.append(matching)
        else:
            history[key] = {**record, "missing_since": missing_since}
            missing.append((start, end))
    for batch in timeline.batches:
        for job in batch.jobs:
            history[str(job.fid)] = {"start_at": job.entered_at.isoformat(), "end_at": job.event_at.isoformat()}
    return history, missing, reconciled


def _legacy_job_evidence(store: MonitorStore, line: int, days: list[date], old: dict) -> dict:
    """Recover batch anchor keys available in SQLite snapshots predating per-job evidence."""
    previous = [old["shift_summary"]] if old.get("shift_summary") else []
    for day in days:
        for kind in ("day", "mid"):
            previous.extend(row for row in store.read_shift(day.isoformat(), kind) if row["line"] == line)
    return {str(part["batch_id"]): {"start_at": part["start_at"], "end_at": part["end_at"]}
            for row in previous for part in (*row.get("batches", ()), *row.get("unassigned", ()))
            if part["reason"] in ("OPENED_HERE", "EARLY_START", "EARLY_ATTRIBUTION_PENDING")}


def _protect_shift_history(summary: dict, previous: dict, missing: Sequence[Interval]) -> dict:
    window = _window(summary["shift"])
    spans = [(window.start, window.end)]
    spans.extend((datetime.fromisoformat(part["start_at"]), datetime.fromisoformat(part["end_at"]))
                 for part in (*previous.get("batches", ()), *summary["batches"]))
    count = sum(any(a < end and start < b for a, b in spans) for start, end in missing)
    if not count:
        return summary
    base = summary
    if (previous.get("confirmed_bodies") or 0) > (summary["confirmed_bodies"] or 0):
        base = {key: value for key, value in previous.items() if key not in {"revision", "computed_at"}}
    timed = max((summary["spray_in_window"], previous.get("spray_in_window") or {}),
                key=lambda observation: observation.get("confirmed_bodies") or 0)
    return mark_count_quality({**base,
                               "shift_production_status": PRODUCTION if base["confirmed_bodies"] else PROVISIONAL,
                               "reason": "ROBOT_HISTORY_INCOMPLETE",
                               "confirmed_bodies": base["confirmed_bodies"] or None,
                               "spray_in_window": {**timed, "confirmed_bodies": timed["confirmed_bodies"] or None},
                               "summary_stage": "PENDING" if summary["summary_stage"] == "FINAL" else summary["summary_stage"],
                               "rule_version": summary["rule_version"],
                               "coverage": {**summary["coverage"], "complete": False},
                               "mirror_missing_jobs": count})


def collect_once(store: MonitorStore, config: MonitorConfig, cfg: RobotModeConfig, as_of: datetime,
                 *, load: Callable = load_robot_observations, coverage_proofs: Sequence[CoverageProof] = (),
                 publish_clock: Callable[[], datetime] | None = None) -> dict:
    """Use one input observation and atomically publish all three lines and affected summaries."""
    if as_of.utcoffset() is None:
        raise ValueError("W6 monitor collection times must include a time zone")
    as_of = as_of.astimezone(SHANGHAI)
    previous = store.read_live() or {}
    previous_at = datetime.fromisoformat(previous["as_of"]) if previous else None
    if previous_at is not None and as_of < previous_at:
        return previous
    previous_lines = {line["line"]: line for line in previous.get("lines", ())}
    _LOG.debug("W6 collection tick at %s", as_of.isoformat())
    read_ok = True
    try:
        jobs, watermarks = load(as_of, cfg)
    except PostgresError as exc:
        _LOG.warning("W6 robot read failed (%s)", exc.pgcode or type(exc).__name__)
        jobs, watermarks = {}, {}
        read_ok = False

    floor = as_of - timedelta(hours=cfg.history_hours)
    history_margin = timedelta(minutes=max(cfg.early_lookback_minutes, cfg.batch_gap_minutes),
                               seconds=cfg.max_duration_seconds)
    freshness = timedelta(seconds=cfg.freshness_seconds)
    heartbeat = timedelta(seconds=config.heartbeat_timeout_seconds)
    days = [floor.date() + timedelta(days=offset) for offset in range((as_of.date() - floor.date()).days + 1)]
    past_jobs = previous.get("confirmed_robot_jobs", {})
    snapshot = {"as_of": as_of.isoformat(), "source_read_ok": read_ok, "lines": [], "observations": {},
                "confirmed_robot_jobs": dict(past_jobs)}
    snapshot["rules"] = {"rule_version": ROBOT_RULE_VERSION, "parameters": monitor_rule_values(cfg, config)}
    summaries = []
    repairs = []
    unavailable_proofs = 0
    for line in LINES:
        last_sync = watermarks.get(line)
        if last_sync is not None:
            last_sync = last_sync.astimezone(SHANGHAI)
        previous_coverage = Coverage.from_json(previous.get("observations", {}).get(str(line), {}))
        coverage = previous_coverage.advance(
            previous_at, as_of, last_sync, freshness=freshness, heartbeat=heartbeat, floor=floor,
        )
        line_proofs = tuple(proof for proof in coverage_proofs if proof.line == line)
        if line_proofs:
            coverage, applied, unavailable = _repair_coverage(coverage, line_proofs, last_sync, floor, as_of)
            repairs.extend(applied)
            unavailable_proofs += unavailable
        snapshot["observations"][str(line)] = coverage.as_json()
        old = previous_lines.get(line, {})
        if read_ok:
            timeline = build_robot_timeline(jobs.get(line, ()), as_of, cfg)
            known_jobs = past_jobs.get(str(line))
            if known_jobs is None:
                known_jobs = _legacy_job_evidence(store, line, days, old)
            evidence, missing, reconciled = _check_robot_history(timeline, known_jobs, floor, line_proofs, last_sync)
            snapshot["confirmed_robot_jobs"][str(line)] = evidence
            for proof in reconciled:
                if proof not in repairs:
                    repairs.append(proof)
            usable_coverage = coverage.excluding(missing) if missing else coverage
            state = robot_production_snapshot(timeline, last_sync, cfg)
            state.pop("batches")
            if (state["production_status"] == NON_PRODUCTION
                    and any(end > as_of - timedelta(minutes=cfg.live_stop_minutes) for _, end in missing)):
                state.update(production_status=PROVISIONAL, reason="ROBOT_HISTORY_INCOMPLETE")
            day_starts = robot_day_references(timeline, cfg)
            shift = robot_shift(as_of, cfg, day_starts)
            allocations = allocate_batches(timeline, usable_coverage, cfg, day_starts)
            current = summarize_shift(line, shift, timeline, allocations, usable_coverage, cfg, config.settle_period(shift.kind))
            completed = timeline.batches[-1].last_completion.isoformat() if timeline.batches else None
            if missing:
                completed = max(filter(None, (completed, old.get("last_confirmed_completion_at"))), default=None)
                old_current = old.get("shift_summary", {})
                old_label = old_current.get("shift", {})
                if (old_label.get("day"), old_label.get("kind")) != (shift.day.isoformat(), shift.kind):
                    old_current = {}
                current = _protect_shift_history(current, old_current, missing)
            for day in days:
                for kind in ("day", "mid"):
                    window = shift_for_date(day, kind, cfg, day_starts)
                    if floor + history_margin <= window.start and window.end <= as_of:
                        summary = summarize_shift(line, window, timeline, allocations, usable_coverage,
                                                  cfg, config.settle_period(kind))
                        if missing:
                            saved = next((row for row in store.read_shift(day.isoformat(), kind) if row["line"] == line), {})
                            summary = _protect_shift_history(summary, saved, missing)
                        summaries.append(summary)
        else:
            shift = _stale_shift(as_of, old, cfg)
            state = {
                "production_status": PROVISIONAL,
                "reason": "ROBOT_READ_ERROR",
                "last_sync_at": old.get("last_sync_at"),
                "shift": shift.label(),
                "day_reference": old.get("day_reference") if old.get("shift", {}).get("day") == shift.day.isoformat()
                else {"start": cfg.day_start.isoformat(), "reason": "REFERENCE_UNVERIFIED"},
                "rule_version": ROBOT_RULE_VERSION,
            }
            current = unavailable_summary(line, shift, as_of, cfg, config.settle_period(shift.kind))
            completed = old.get("last_confirmed_completion_at")

        previous_summary = old.get("shift_summary")
        if previous_summary:
            previous_shift = _window(previous_summary["shift"])
            if (previous_shift == shift and coverage.watermark is None and current["reason"] != "ROBOT_HISTORY_INCOMPLETE"
                    and previous_summary["shift_production_status"] == PRODUCTION):
                current = _carry_summary(previous_summary, shift, coverage, as_of, config)
            elif previous_shift.kind != "between" and previous_shift.end <= as_of:
                recomputed = any(row["line"] == line and row["shift"]["day"] == previous_shift.day.isoformat()
                                 and row["shift"]["kind"] == previous_shift.kind for row in summaries)
                if not recomputed:
                    summaries.append(_carry_summary(previous_summary, previous_shift, previous_coverage, as_of, config))

        trusted = old.get("last_trusted")
        if state["production_status"] != PROVISIONAL:
            trusted = {"production_status": state["production_status"], "reason": state["reason"],
                       "as_of": as_of.isoformat()}
        snapshot["lines"].append({**state, "line": line, "shift_summary": current, "last_trusted": trusted,
                                  "last_confirmed_completion_at": completed})

    if not read_ok:
        # A stored preview must leave its observation stage even if the outage continues.
        for day in days:
            for kind in ("day", "mid"):
                if as_of < shift_for_date(day, kind, cfg).end + config.settle_period(kind):
                    continue
                for row in store.read_shift(day.isoformat(), kind):
                    if row["summary_stage"] == "PREVIEW":
                        summary = {key: value for key, value in row.items() if key not in {"revision", "computed_at"}}
                        coverage = Coverage.from_json(snapshot["observations"][str(row["line"])])
                        summaries.append(_carry_summary(summary, _window(row["shift"]), coverage, as_of, config))

    heartbeat_at = publish_clock() if publish_clock is not None else as_of
    snapshot["collector_heartbeat_at"] = heartbeat_at.astimezone(SHANGHAI).isoformat()
    snapshot["coverage_proofs_unavailable"] = unavailable_proofs
    revisions = store.publish(snapshot, summaries, repairs=repairs)
    if read_ok and previous.get("source_read_ok") is False:
        _LOG.info("W6 robot read recovered at %s", as_of.isoformat())
    if read_ok:
        _LOG.info("W6 snapshot published (as_of=%s, heartbeat=%s)", as_of.isoformat(), snapshot["collector_heartbeat_at"])
    for proof in repairs:
        _LOG.info("W6 coverage repaired line=%s range=%s to %s reference=%s", proof.line,
                  proof.start_at.isoformat(), proof.end_at.isoformat(), proof.reference)
    if unavailable_proofs:
        _LOG.warning("%s W6 coverage proofs are outside the replay window or not visible at the source watermark",
                     unavailable_proofs)
    for item in revisions:
        _LOG.info("W6 summary line=%s shift=%s/%s revision=%s stage=%s", item["line"],
                  item["shift"]["day"], item["shift"]["kind"], item["revision"], item["stage"])
    return snapshot


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--once", action="store_true", help="Collect and publish a single observation")
    parser.add_argument("--debug", action="store_true", help="Log each collection tick")
    parser.add_argument("--coverage-proof", type=Path, help="JSON file of certified robot source coverage intervals")
    args = parser.parse_args()
    try:
        proofs = load_coverage_proofs(args.coverage_proof) if args.coverage_proof else ()
    except (OSError, ValueError, KeyError, TypeError) as exc:
        parser.error(f"Invalid coverage proof file: {type(exc).__name__}")
    logging.basicConfig(level=logging.DEBUG if args.debug else logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    config = load_monitor_config()
    cfg = load_robot_mode_config(force_enabled=True)
    store = MonitorStore(config.db_path)
    store.initialize()
    _LOG.info("W6 collector started (interval=%ss, rules=%s)", config.collect_interval_seconds, ROBOT_RULE_VERSION)
    try:
        while True:
            started = monotonic()
            try:
                snapshot = collect_once(store, config, cfg, datetime.now(SHANGHAI), coverage_proofs=proofs,
                                        publish_clock=lambda: datetime.now(SHANGHAI))
            except sqlite3.Error as exc:
                _LOG.error("W6 publication failed (%s)", type(exc).__name__)
                if args.once:
                    raise SystemExit(1) from None
            else:
                pending_proofs = snapshot.get("coverage_proofs_unavailable", 0)
                if args.once:
                    raise SystemExit(0 if snapshot["source_read_ok"] and not pending_proofs else 1)
                if not pending_proofs:
                    proofs = ()
            sleep(max(0, config.collect_interval_seconds - (monotonic() - started)))
    except KeyboardInterrupt:
        _LOG.info("W6 collector stopped")


if __name__ == "__main__":
    main()
