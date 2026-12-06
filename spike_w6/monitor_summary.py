"""Turn W6 batches and observed source coverage into shift facts."""
from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from datetime import date, datetime, time, timedelta

from .line_mode_config import RobotModeConfig
from .line_mode_robot import (
    NON_PRODUCTION,
    PRODUCTION,
    PROVISIONAL,
    ROBOT_RULE_VERSION,
    SHANGHAI,
    BatchAllocation,
    RobotTimeline,
    ShiftWindow,
    SprayBatch,
    attribute_robot_batch,
    robot_shift,
    robot_window_status,
)
from .monitor_config import LINES

Interval = tuple[datetime, datetime]
AllocatedBatch = tuple[SprayBatch, BatchAllocation]


def _union(intervals: Iterable[Interval]) -> tuple[Interval, ...]:
    merged: list[Interval] = []
    for start, end in sorted(intervals):
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(end, merged[-1][1]))
        else:
            merged.append((start, end))
    return tuple(merged)


def _interval_json(start: datetime, end: datetime) -> dict:
    return {"start_at": start.isoformat(), "end_at": end.isoformat()}


@dataclass(frozen=True)
class CoverageProof:
    """A source reconciliation that certifies an event-time interval for one line."""

    line: int
    start_at: datetime
    end_at: datetime
    source_sync_at: datetime
    reference: str

    def __post_init__(self) -> None:
        if type(self.line) is not int or self.line not in LINES:
            raise ValueError("Coverage evidence must name line 1, 2 or 3")
        times = (self.start_at, self.end_at, self.source_sync_at)
        if any(at.utcoffset() is None for at in times) or not self.start_at < self.end_at <= self.source_sync_at:
            raise ValueError("Coverage evidence requires start < end <= source sync, with time zones")
        if not isinstance(self.reference, str) or not self.reference.strip():
            raise ValueError("Coverage evidence requires a source reference")
        for field in ("start_at", "end_at", "source_sync_at"):
            object.__setattr__(self, field, getattr(self, field).astimezone(SHANGHAI))
        object.__setattr__(self, "reference", self.reference.strip())


@dataclass(frozen=True)
class Coverage:
    """Intervals bounded by consecutive healthy observations, plus the last healthy watermark."""

    spans: tuple[Interval, ...] = ()
    watermark: datetime | None = None

    @classmethod
    def from_json(cls, payload: dict) -> Coverage:
        return cls(
            tuple((datetime.fromisoformat(start), datetime.fromisoformat(end))
                  for start, end in payload.get("spans", ())),
            datetime.fromisoformat(payload["watermark"]) if payload.get("watermark") else None,
        )

    def as_json(self) -> dict:
        return {
            "spans": [[start.isoformat(), end.isoformat()] for start, end in self.spans],
            "watermark": self.watermark.isoformat() if self.watermark is not None else None,
        }

    def advance(self, previous_at: datetime | None, as_of: datetime, last_sync: datetime | None,
                *, freshness: timedelta, heartbeat: timedelta, floor: datetime) -> Coverage:
        spans = [(max(start, floor), end) for start, end in self.spans if end >= floor]
        if last_sync is None or last_sync < floor or not timedelta(0) <= as_of - last_sync <= freshness:
            return Coverage(tuple(spans))

        start = last_sync
        if (self.watermark is not None and previous_at is not None
                and timedelta(0) <= as_of - previous_at <= heartbeat
                and timedelta(0) <= last_sync - self.watermark <= freshness):
            start = self.watermark
        elif spans and last_sync <= spans[-1][1]:
            # An unchanged pre-outage watermark cannot start a new observed interval.
            return Coverage(tuple(spans))
        return Coverage(_union([*spans, (max(floor, start), last_sync)]), last_sync)

    def repair(self, start: datetime, end: datetime) -> Coverage:
        """Merge a certified span without advancing the live watermark."""
        return Coverage(_union([*self.spans, (start, end)]), self.watermark)

    def excluding(self, gaps: Iterable[Interval]) -> Coverage:
        """Limit usable evidence without discarding collector continuity or the watermark."""
        spans = []
        missing = _union(gaps)
        for start, end in self.spans:
            for left, right in missing:
                if right <= start:
                    continue
                if left >= end:
                    break
                if start < left:
                    spans.append((start, left))
                start = max(start, right)
            if start < end:
                spans.append((start, end))
        return Coverage(tuple(spans), self.watermark)

    def contains(self, start: datetime, end: datetime) -> bool:
        return any(left <= start and end <= right for left, right in self.spans)

    def intersect(self, start: datetime, end: datetime) -> Iterable[Interval]:
        for left, right in self.spans:
            lower, upper = max(left, start), min(right, end)
            if lower < upper:
                yield lower, upper

    def describe(self, start: datetime, end: datetime) -> dict:
        cursor = start
        gaps = []
        covered = list(self.intersect(start, end)) if end > start else []
        for left, right in covered:
            if cursor < left:
                gaps.append(_interval_json(cursor, left))
            cursor = right
        if cursor < end:
            gaps.append(_interval_json(cursor, end))
        return {**_interval_json(start, end), "complete": self.contains(start, end),
                "observed_from": covered[0][0].isoformat() if covered else None,
                "observed_until": covered[-1][1].isoformat() if covered else None, "gaps": gaps}


def shift_for_date(day: date, kind: str, cfg: RobotModeConfig,
                   day_starts: Mapping[date, time] | None = None) -> ShiftWindow:
    start = cfg.middle_start if kind == "mid" else (day_starts or {}).get(day, cfg.day_start)
    return robot_shift(datetime.combine(day, start, SHANGHAI), cfg, day_starts)


def latest_ended_shift(as_of: datetime, cfg: RobotModeConfig) -> ShiftWindow:
    current = robot_shift(as_of, cfg)
    previous = robot_shift(current.start - timedelta(microseconds=1), cfg)
    if previous.kind == "between":
        previous = robot_shift(previous.start - timedelta(microseconds=1), cfg)
    return previous


def allocate_batches(timeline: RobotTimeline, coverage: Coverage, cfg: RobotModeConfig,
                     day_starts: Mapping[date, time]) -> tuple[AllocatedBatch, ...]:
    allocations = []
    for batch in timeline.batches:
        settle_at = batch.last_completion + timedelta(minutes=cfg.batch_gap_minutes)
        settled = coverage.contains(batch.last_completion, settle_at)
        parts = attribute_robot_batch(batch, timeline.as_of, cfg, source_fresh=settled, day_starts=day_starts)
        if not settled and len(parts) > 1 and parts[-1].reason == "CROSS_SHIFT_CONTINUATION":
            # A short cross-shift segment can still become a tail. Hold it out of the new shift
            # while we wait for observed coverage through the W6 batch gap.
            after_gap = attribute_robot_batch(batch, max(timeline.as_of, settle_at), cfg, day_starts=day_starts)
            if after_gap[-1].reason == "PREVIOUS_BATCH_TAIL":
                parts = (*parts[:-1], replace(parts[-1], owner=None, reason="TAIL_ATTRIBUTION_PENDING"))
        allocations.extend((batch, part) for part in parts)
    return tuple(allocations)


def _allocation_json(batch: SprayBatch, part: BatchAllocation) -> dict:
    first = min(job.entered_at for job in part.jobs)
    last = max(job.event_at for job in part.jobs)
    return {**part.as_dict(), "batch_id": batch.id, "confirmed_at": batch.confirmed_at.isoformat(),
            **_interval_json(first, last)}


def _unassigned_for(shift: ShiftWindow, part: BatchAllocation) -> bool:
    if part.owner is not None:
        return False
    if part.window == shift:
        return True
    if part.reason == "TAIL_ATTRIBUTION_PENDING":
        return shift.kind == "day" and part.window.start == shift.end
    return part.window.end == shift.start and (
        part.window.kind == "between" or part.reason == "EARLY_ATTRIBUTION_PENDING")


def _stops(shift: ShiftWindow, owned: list[AllocatedBatch], coverage: Coverage,
           gap: timedelta) -> list[dict]:
    active = _union((min(job.entered_at for job in part.jobs), part.jobs[-1].event_at)
                    for _, part in owned)
    result = []
    for (_, previous_end), (next_start, _) in zip(active, active[1:]):
        start = max(previous_end, shift.start)
        end = min(next_start, shift.end)
        if end - start >= gap:
            result.extend(_interval_json(left, right) for left, right in coverage.intersect(start, end))
    return result


def mark_count_quality(summary: dict, *, source_stale: bool = False) -> dict:
    """Use the same count marker for new results and previously stored revisions."""
    incomplete = (source_stale or not summary["coverage"]["complete"]
                  or summary["summary_stage"] in ("PREVIEW", "PENDING")
                  or any(part["reason"].endswith("_PENDING") for part in summary["unassigned"]))
    return {**summary, "confirmed_bodies_observed": bool(summary["confirmed_bodies"]) and incomplete}


def summarize_shift(line: int, shift: ShiftWindow, timeline: RobotTimeline,
                    allocations: tuple[AllocatedBatch, ...], coverage: Coverage,
                    cfg: RobotModeConfig, settle_period: timedelta) -> dict:
    as_of = timeline.as_of
    owned = [(batch, part) for batch, part in allocations if part.owner == shift]
    unassigned = [(batch, part) for batch, part in allocations if _unassigned_for(shift, part)]
    pending = any(part.reason.endswith("_PENDING") for _, part in unassigned)
    bodies = {job.vin for _, part in owned for job in part.jobs}
    owned_jobs = [job for _, part in owned for job in part.jobs]
    timed_jobs = [job for _, part in allocations if part.window == shift for job in part.jobs]
    batch_spans = [(min(job.entered_at for job in part.jobs), part.jobs[-1].event_at) for _, part in owned]
    observed_spray = _union([
        *[segment for start, end in batch_spans for segment in coverage.intersect(start, end)],
        *[(job.entered_at, job.event_at) for job in owned_jobs],
    ])

    cutoff = shift.end + settle_period
    report_end = min(shift.end, as_of)
    if as_of < shift.end and coverage.watermark is not None:
        report_end = min(report_end, coverage.watermark)
    data_coverage = coverage.describe(shift.start, max(shift.start, report_end))
    if shift.kind != "between" and as_of >= cutoff:
        data_coverage["observation_gaps"] = coverage.describe(shift.end, cutoff)["gaps"]
    stage = "OPEN"
    reason = "CONFIRMED_BATCH" if bodies else "SHIFT_IN_PROGRESS"
    status = PRODUCTION if bodies else PROVISIONAL
    if shift.kind == "between":
        reason = "BETWEEN_SHIFTS"
    elif as_of >= shift.end:
        stage, reason = "PREVIEW", "AWAITING_SHIFT_OBSERVATION"
        if as_of >= cutoff:
            stage, reason = "PENDING", "SHIFT_COVERAGE_INCOMPLETE"
            if pending:
                reason = "SHIFT_ATTRIBUTION_PENDING"
            elif coverage.contains(shift.start, cutoff):
                if bodies:
                    status, reason = PRODUCTION, "CONFIRMED_BATCH"
                else:
                    confirmed_ids = {job.fid for batch in timeline.batches for job in batch.jobs}
                    remaining = RobotTimeline(tuple(job for job in timeline.jobs if job.fid not in confirmed_ids), (), as_of)
                    status, reason = robot_window_status(remaining, shift.start, shift.end, cfg)
                    if reason == "NO_ROBOT_JOBS" and any(part.window == shift for _, part in allocations):
                        reason = "BATCHES_ATTRIBUTED_OTHER_SHIFT"
                if status != PROVISIONAL:
                    stage = "FINAL"
    elif not bodies and (not data_coverage["complete"] or coverage.watermark is None):
        reason = "SHIFT_COVERAGE_INCOMPLETE"

    confirmed_bodies = len(bodies) if bodies or status == NON_PRODUCTION else None
    return mark_count_quality({
        "line": line,
        "shift": shift.label(),
        "day_reference": {"start": shift.start.strftime("%H:%M"), "reason": "RULE_WINDOW"}
        if shift.kind == "day" else None,
        "shift_production_status": status,
        "reason": reason,
        "summary_stage": stage,
        "confirmed_bodies": confirmed_bodies,
        "batch_count": len({batch.id for batch, _ in owned}),
        "first_started_at": min(job.entered_at for job in owned_jobs).isoformat() if owned_jobs else None,
        "last_completed_at": max(job.event_at for job in owned_jobs).isoformat() if owned_jobs else None,
        "spray_in_window": {
            "confirmed_bodies": len({job.vin for job in timed_jobs}) if timed_jobs else 0 if status == NON_PRODUCTION else None,
            "first_started_at": min(job.entered_at for job in timed_jobs).isoformat() if timed_jobs else None,
            "last_completed_at": max(job.event_at for job in timed_jobs).isoformat() if timed_jobs else None,
        },
        "observed_spray_seconds": sum((end - start).total_seconds() for start, end in observed_spray),
        "coverage": data_coverage,
        "batches": [_allocation_json(batch, part) for batch, part in owned],
        "unassigned": [_allocation_json(batch, part) for batch, part in unassigned],
        "stops": _stops(shift, owned, coverage, timedelta(minutes=cfg.batch_gap_minutes)),
        "rule_version": ROBOT_RULE_VERSION,
    })


def unavailable_summary(line: int, shift: ShiftWindow, as_of: datetime,
                        cfg: RobotModeConfig, settle_period: timedelta) -> dict:
    summary = summarize_shift(line, shift, RobotTimeline((), (), as_of), (), Coverage(), cfg, settle_period)
    if summary["day_reference"] is not None:
        summary["day_reference"]["reason"] = "REFERENCE_UNVERIFIED"
    return summary
