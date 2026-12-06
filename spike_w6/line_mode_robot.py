"""Robot spray production and shift attribution without a production calendar."""
from __future__ import annotations

from bisect import bisect_left
from collections import Counter, deque
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from itertools import groupby
from math import isfinite
import re
from zoneinfo import ZoneInfo

from .line_mode_config import RobotModeConfig

SHANGHAI = ZoneInfo("Asia/Shanghai")
ROBOT_RULE_VERSION = "w6-robot-production-20261206.1"
PRODUCTION, NON_PRODUCTION, PROVISIONAL = "PRODUCTION", "NON_PRODUCTION", "PROVISIONAL"
_DURATION = re.compile(r"([0-9]{1,3}):([0-5][0-9]):([0-5][0-9](?:\.[0-9]+)?)")


@dataclass(frozen=True)
class RobotJob:
    fid: int
    body: str | None
    entered_at: datetime
    completed_at: datetime | None
    duration: str | None
    consumption: float | None
    car_type: str | None
    color_type: str | None
    code_b: str | None

    @property
    def elapsed(self) -> float:
        return (self.completed_at - self.entered_at).total_seconds() if self.completed_at is not None else 0

    @property
    def event_at(self) -> datetime:
        return self.completed_at if self.elapsed > 0 else self.entered_at

    @property
    def seconds(self) -> float | None:
        match = _DURATION.fullmatch((self.duration or "").strip())
        if match is None:
            return None
        hours, minutes, seconds = match.groups()
        return int(hours) * 3600 + int(minutes) * 60 + float(seconds)

    @property
    def vin(self) -> str:
        return (self.body or "").strip()


def _valid_vin(job: RobotJob, cfg: RobotModeConfig) -> bool:
    vin = job.vin
    return len(vin) == 14 and vin.startswith(cfg.body_prefix) and vin.isascii() and vin.isdigit()


def _usable_positive(job: RobotJob, cfg: RobotModeConfig) -> bool:
    elapsed = job.elapsed
    if job.consumption is None or not isfinite(job.consumption) or job.consumption <= 0 or elapsed <= 0:
        return False
    if elapsed < cfg.inconsistent_close_min_seconds:
        return True
    seconds = job.seconds
    return seconds is None or abs(elapsed - seconds) <= cfg.duration_tolerance_seconds


def is_valid_spray(job: RobotJob, cfg: RobotModeConfig) -> bool:
    if job.code_b not in ("0", "1", "2") or not _valid_vin(job, cfg) or not _usable_positive(job, cfg):
        return False
    if any(not (code or "").strip().replace("-", "").strip() for code in (job.car_type, job.color_type)):
        return False
    seconds = job.seconds
    roof = job.code_b == "2"
    minimum = cfg.roof_min_seconds if roof else cfg.standard_min_seconds
    dose_floor = cfg.roof_dose_floor if roof else cfg.standard_dose_floor
    return (seconds is not None and minimum <= seconds <= cfg.max_duration_seconds
            and abs(job.elapsed - seconds) <= cfg.duration_tolerance_seconds and job.consumption > dose_floor)


@dataclass(frozen=True)
class SprayBatch:
    jobs: tuple[RobotJob, ...]
    confirmed_at: datetime

    @property
    def id(self) -> int:
        return self.jobs[0].fid

    @property
    def started_at(self) -> datetime:
        return self.jobs[0].entered_at

    @property
    def last_completion(self) -> datetime:
        return self.jobs[-1].event_at


def _confirmed_batch(group: list[RobotJob], cfg: RobotModeConfig) -> SprayBatch | None:
    window = deque()
    bodies = Counter()
    width = timedelta(minutes=cfg.batch_window_minutes)
    for position, job in enumerate(group):
        while window and job.event_at - group[window[0]].event_at >= width:
            old = group[window.popleft()].vin
            bodies[old] -= 1
            if not bodies[old]:
                del bodies[old]
        window.append(position)
        bodies[job.vin] += 1
        if len(bodies) >= cfg.batch_min_bodies:
            return SprayBatch(tuple(group[window[0]:]), job.event_at)
    return None


def _spray_batches(jobs: tuple[RobotJob, ...], cfg: RobotModeConfig) -> tuple[SprayBatch, ...]:
    gap = timedelta(minutes=cfg.batch_gap_minutes)
    batches = []
    group = []
    for job in jobs:
        if not is_valid_spray(job, cfg):
            continue
        if group and job.event_at - group[-1].event_at >= gap:
            batch = _confirmed_batch(group, cfg)
            if batch is not None:
                batches.append(batch)
            group = []
        group.append(job)
    if group:
        batch = _confirmed_batch(group, cfg)
        if batch is not None:
            batches.append(batch)
    return tuple(batches)


@dataclass(frozen=True)
class ShiftWindow:
    day: date
    kind: str
    start: datetime
    end: datetime

    def label(self) -> dict:
        return {"day": self.day.isoformat(), "kind": self.kind,
                "start_at": self.start.isoformat(), "end_at": self.end.isoformat()}


def robot_shift(at: datetime, cfg: RobotModeConfig, day_starts: Mapping[date, time] | None = None) -> ShiftWindow:
    if at.utcoffset() is None:
        raise ValueError("Robot shift timestamps must have a time zone")
    local = at.astimezone(SHANGHAI)
    day = local.date()
    day_start = cfg.day_start if day_starts is None else day_starts.get(day, cfg.day_start)
    morning = datetime.combine(day, day_start, SHANGHAI)
    middle = datetime.combine(day, cfg.middle_start, SHANGHAI)
    middle_end = datetime.combine(day, cfg.middle_end, SHANGHAI)
    yesterday = timedelta(days=1)
    if local < middle_end:
        return ShiftWindow(day - yesterday, "mid", middle - yesterday, middle_end)
    if local < morning:
        return ShiftWindow(day, "between", middle_end, morning)
    if local < middle:
        return ShiftWindow(day, "day", morning, middle)
    return ShiftWindow(day, "mid", middle, middle_end + yesterday)


@dataclass(frozen=True)
class BatchAllocation:
    window: ShiftWindow
    owner: ShiftWindow | None
    reason: str
    jobs: tuple[RobotJob, ...]

    def as_dict(self) -> dict:
        return {"window": self.window.label(), "owner": None if self.owner is None else self.owner.label(),
                "reason": self.reason, "completed_jobs": len(self.jobs),
                "distinct_bodies": len({job.vin for job in self.jobs})}


def attribute_robot_batch(batch: SprayBatch, as_of: datetime, cfg: RobotModeConfig,
                          *, reviewed_early_start: bool = False, source_fresh: bool = True,
                          day_starts: Mapping[date, time] | None = None) -> tuple[BatchAllocation, ...]:
    """Return one allocation per event-time shift segment. An unknown owner stays explicit."""
    if batch.confirmed_at > as_of or batch.last_completion > as_of:
        raise ValueError("Batch has completions newer than the attribution snapshot")
    parts = [(window, tuple(jobs))
             for window, jobs in groupby(batch.jobs, key=lambda j: robot_shift(j.event_at, cfg, day_starts))]
    allocations = []
    for i, (window, jobs) in enumerate(parts):
        if window.kind == "between":
            allocations.append(BatchAllocation(window, None, "OUTSIDE_SHIFT", jobs))
        else:
            reason = "OPENED_HERE" if i == 0 else "CROSS_SHIFT_CONTINUATION"
            allocations.append(BatchAllocation(window, window, reason, jobs))
    first, first_jobs = parts[0]
    upcoming = robot_shift(first.end, cfg, day_starts)
    early_window = first.end - timedelta(minutes=cfg.early_lookback_minutes) <= batch.started_at < first.end
    if early_window and upcoming.kind != "between":
        if len(parts) > 1:
            next_window, following = parts[1]
            check_until = first.end + timedelta(minutes=cfg.early_after_check_minutes)
            enough_bodies = len({job.vin for job in following if job.event_at < check_until}) >= cfg.early_min_bodies
            enough_time = batch.last_completion >= first.end + timedelta(minutes=cfg.early_min_after_minutes)
            if next_window == upcoming and enough_bodies and (enough_time or reviewed_early_start):
                allocations[0] = BatchAllocation(first, next_window, "EARLY_START", first_jobs)
                allocations[1] = BatchAllocation(next_window, next_window, "OPENED_EARLY", following)
            else:
                allocations[0] = BatchAllocation(first, None, "EARLY_ATTRIBUTION_PENDING", first_jobs)
        elif first.kind == "between" or as_of < first.end:
            allocations[0] = BatchAllocation(first, None, "EARLY_ATTRIBUTION_PENDING", first_jobs)

    if len(parts) > 1:
        window, latest = parts[-1]
        previous = allocations[-2]
        settled = source_fresh and as_of - batch.last_completion >= timedelta(minutes=cfg.batch_gap_minutes)
        short_tail = (batch.last_completion <= window.start + timedelta(minutes=cfg.tail_max_minutes)
                      and len({job.vin for job in latest}) <= cfg.tail_max_bodies)
        day_to_mid = previous.window.kind == "day" and window.kind == "mid" and previous.window.end == window.start
        if day_to_mid and settled and short_tail and allocations[-1].reason != "OPENED_EARLY":
            if previous.owner is None:
                previous = BatchAllocation(previous.window, previous.window, "OPENED_HERE", previous.jobs)
                allocations[-2] = previous
            allocations[-1] = BatchAllocation(window, previous.owner, "PREVIOUS_BATCH_TAIL", latest)
    return tuple(allocations)


@dataclass(frozen=True)
class RobotTimeline:
    jobs: tuple[RobotJob, ...]
    batches: tuple[SprayBatch, ...]
    as_of: datetime


def robot_day_references(timeline: RobotTimeline, cfg: RobotModeConfig) -> dict[date, time]:
    """Select the early day reference only with a confirmed morning batch and observed continuation."""
    selected = {}
    if cfg.early_day_start == cfg.day_start:
        return selected
    for batch in timeline.batches:
        start = batch.started_at.astimezone(SHANGHAI)
        day = start.date()
        early = datetime.combine(day, cfg.early_day_start, SHANGHAI)
        regular = datetime.combine(day, cfg.day_start, SHANGHAI)
        cutoff = datetime.combine(day, cfg.middle_end, SHANGHAI)
        midpoint = early + (regular - early) / 2
        if not max(cutoff, early - timedelta(minutes=cfg.early_lookback_minutes)) <= start < midpoint:
            continue
        if batch.last_completion < max(regular, early + timedelta(minutes=cfg.early_min_after_minutes)):
            continue
        check_until = early + timedelta(minutes=cfg.early_after_check_minutes)
        bodies = {job.vin for job in batch.jobs if early <= job.event_at < check_until}
        if len(bodies) >= cfg.early_min_bodies:
            selected[day] = cfg.early_day_start
    return selected


def build_robot_timeline(jobs: Iterable[RobotJob], as_of: datetime, cfg: RobotModeConfig) -> RobotTimeline:
    if as_of.utcoffset() is None:
        raise ValueError("Robot snapshots must have a time zone")
    # The adapter returns one version per (line, fid) from the same database snapshot.
    visible = {job.fid: job for job in jobs if job.entered_at <= as_of
               and (job.completed_at is None or job.completed_at <= as_of)}
    ordered = tuple(sorted(visible.values(), key=lambda j: (j.event_at, j.entered_at, j.fid)))
    return RobotTimeline(ordered, _spray_batches(ordered, cfg), as_of)


def _without_batch(jobs: tuple[RobotJob, ...] | list[RobotJob], cfg: RobotModeConfig) -> tuple[str, str]:
    if not jobs:
        return NON_PRODUCTION, "NO_ROBOT_JOBS"
    positives = [job for job in jobs if _usable_positive(job, cfg)]
    if not positives:
        return NON_PRODUCTION, "NO_USABLE_POSITIVE_COMPLETION"
    if len(positives) == 1 and is_valid_spray(positives[0], cfg):
        zeros = {job.vin for job in jobs if job.consumption == 0 and job.elapsed > 0 and _valid_vin(job, cfg)}
        if len(zeros) >= cfg.isolated_min_zero_bodies:
            return NON_PRODUCTION, "ISOLATED_VALID_SPRAY"
    return PROVISIONAL, "POSITIVE_COMPLETIONS_WITHOUT_BATCH"


def robot_window_status(timeline: RobotTimeline, start: datetime, end: datetime,
                        cfg: RobotModeConfig) -> tuple[str, str]:
    """Event-time window result. A confirmed batch can include earlier completions."""
    if start >= end:
        raise ValueError("Robot reporting window must have a positive duration")
    for batch in timeline.batches:
        if batch.last_completion >= start and batch.jobs[0].event_at < end:
            if any(start <= job.event_at < end for job in batch.jobs):
                return PRODUCTION, "CONFIRMED_BATCH"
    if end > timeline.as_of:
        return PROVISIONAL, "WINDOW_NOT_COMPLETE"
    lo = bisect_left(timeline.jobs, start, key=lambda job: job.event_at)
    hi = bisect_left(timeline.jobs, end, lo=lo, key=lambda job: job.event_at)
    return _without_batch(timeline.jobs[lo:hi], cfg)


def robot_production_snapshot(timeline: RobotTimeline, last_sync: datetime | None, cfg: RobotModeConfig) -> dict:
    as_of = timeline.as_of
    recent = as_of - timedelta(minutes=cfg.live_stop_minutes)
    latest = timeline.batches[-1] if timeline.batches else None
    fresh = last_sync is not None and 0 <= (as_of - last_sync).total_seconds() <= cfg.freshness_seconds
    if not fresh:
        state, reason = PROVISIONAL, "ROBOT_SYNC_UNKNOWN" if last_sync is None else "ROBOT_SYNC_STALE"
    elif latest is not None and latest.last_completion > recent:
        state, reason = PRODUCTION, "CONFIRMED_BATCH"
    else:
        state, reason = _without_batch([job for job in timeline.jobs if job.event_at > recent], cfg)
    day_starts = robot_day_references(timeline, cfg)
    shift = robot_shift(as_of, cfg, day_starts)
    previous = robot_shift(shift.start - timedelta(microseconds=1), cfg, day_starts)
    if previous.kind == "between":
        previous = robot_shift(previous.start - timedelta(microseconds=1), cfg, day_starts)
    batches = []
    for batch in timeline.batches:
        if batch.last_completion >= previous.start:
            batches.append({"id": batch.id, "started_at": batch.started_at.isoformat(),
                            "confirmed_at": batch.confirmed_at.isoformat(),
                            "last_completion": batch.last_completion.isoformat(),
                            "allocations": [part.as_dict() for part in attribute_robot_batch(
                                batch, as_of, cfg, source_fresh=fresh, day_starts=day_starts)]})
    day_reference = {"start": day_starts.get(shift.day, cfg.day_start).isoformat(),
                     "reason": "BATCH_CONTINUITY" if shift.day in day_starts else "DEFAULT_WINDOW"}
    return {"production_status": state, "reason": reason,
            "last_sync_at": last_sync.astimezone(SHANGHAI).isoformat() if last_sync else None, "shift": shift.label(),
            "day_reference": day_reference, "batches": batches, "rule_version": ROBOT_RULE_VERSION}
