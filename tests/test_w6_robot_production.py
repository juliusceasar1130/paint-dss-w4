"""Robot-only W6 production, shift boundaries and shadow wiring."""

from dataclasses import replace
from datetime import datetime, timedelta

import pytest
from psycopg2 import OperationalError

from spike_w6 import line_mode_detector, line_mode_robot_source
from spike_w6.line_mode_config import ModeConfig, RobotModeConfig, load_robot_mode_config
from spike_w6.line_mode_robot import (
    NON_PRODUCTION, PRODUCTION, PROVISIONAL, RobotJob, attribute_robot_batch,
    build_robot_timeline, is_valid_spray, robot_production_snapshot, robot_shift, robot_window_status,
)

CFG = RobotModeConfig()
DAY = datetime.fromisoformat("2026-11-11T06:00:00+08:00")
MID = DAY + timedelta(hours=11)


def job(fid, completion, *, body=None, seconds=72, dose=530, code="0", open_job=False):
    return RobotJob(fid, f"78202{fid:09}" if body is None else body,
                    completion - timedelta(seconds=seconds), None if open_job else completion,
                    f"00:{seconds // 60:02}:{seconds % 60:02}", dose, "DT11", "AB12", code)


def shifted(minutes):
    return MID + timedelta(minutes=minutes)


def test_vehicle_and_code_specific_qualification():
    roof = job(1, MID, seconds=30, dose=1, code="2")
    assert is_valid_spray(roof, CFG)
    assert not is_valid_spray(replace(roof, code_b="0"), CFG)
    assert not is_valid_spray(replace(roof, consumption=0), CFG)
    assert not is_valid_spray(replace(roof, completed_at=None), CFG)
    assert not is_valid_spray(replace(roof, color_type=" - "), CFG)
    assert not is_valid_spray(replace(roof, consumption=float("inf")), CFG)
    assert not is_valid_spray(replace(roof, duration="00:00:32"), CFG)
    assert not is_valid_spray(replace(roof, body="78202000000001 other"), CFG)


def test_confirmation_counts_distinct_bodies_and_excludes_future_records():
    first = job(1, shifted(-10))
    same_body = job(2, shifted(-7), body=first.body)
    second = job(3, shifted(-3))
    third = job(4, shifted(1))
    jobs = [third, second, first, same_body, first]
    current = build_robot_timeline(jobs, MID, CFG)
    assert len(current.jobs) == 3
    assert not current.batches
    assert robot_production_snapshot(current, MID, CFG)["production_status"] == PROVISIONAL
    next_snapshot = build_robot_timeline(jobs, shifted(1), CFG)
    batch, = next_snapshot.batches
    assert batch.confirmed_at == shifted(1)
    assert robot_window_status(next_snapshot, DAY, MID, CFG)[0] == PRODUCTION
    assert robot_production_snapshot(next_snapshot, MID, CFG)["production_status"] == PRODUCTION


def test_gap_boundary_and_window_expiration():
    timeline = build_robot_timeline([job(i, shifted(minute)) for i, minute in enumerate((-35, -30, -5), 1)], MID, CFG)
    assert not timeline.batches  # The first VIN is exactly 30 minutes outside the candidate window.
    jobs = [job(i, shifted(minute)) for i, minute in enumerate((-34, -32, -30, 0, 1, 2), 1)]
    at_end = build_robot_timeline(jobs, shifted(32), CFG)
    assert len(at_end.batches) == 2  # The exact 30-minute gap splits batches.
    assert robot_production_snapshot(at_end, shifted(32), CFG)["production_status"] == NON_PRODUCTION


def test_live_stop_window_does_not_split_a_batch():
    config = load_robot_mode_config(force_enabled=True, settings={"DSS_W6_ROBOT_LIVE_STOP_MINUTES": "8"})
    starts = [job(i, shifted(i)) for i in (1, 2, 3)]
    paused = build_robot_timeline(starts, shifted(11), config)
    assert robot_production_snapshot(paused, shifted(11), config)["production_status"] == NON_PRODUCTION
    resumed = build_robot_timeline([*starts, job(4, shifted(12))], shifted(12), config)
    assert robot_production_snapshot(resumed, shifted(12), config)["production_status"] == PRODUCTION
    assert [len(batch.jobs) for batch in resumed.batches] == [4]


def test_zeros_unclosed_and_isolated_spray_do_not_start_production():
    zeros = [job(i, shifted(-i), dose=0) for i in range(1, 6)]
    open_job = job(7, shifted(-3), open_job=True)
    stale_completion = replace(job(8, shifted(-2)), entered_at=DAY - timedelta(days=90))
    timeline = build_robot_timeline([open_job, stale_completion, *zeros], MID, CFG)
    assert robot_window_status(timeline, DAY, MID, CFG) == (NON_PRODUCTION, "NO_USABLE_POSITIVE_COMPLETION")
    isolated = build_robot_timeline([job(6, shifted(-1)), *zeros], MID, CFG)
    assert robot_window_status(isolated, DAY, MID, CFG) == (NON_PRODUCTION, "ISOLATED_VALID_SPRAY")


def test_reporting_does_not_turn_an_unfinished_empty_window_into_non_production():
    snapshot = build_robot_timeline([], MID, CFG)
    assert robot_window_status(snapshot, MID, shifted(10), CFG) == (PROVISIONAL, "WINDOW_NOT_COMPLETE")


@pytest.mark.parametrize("age,expected", [(0, NON_PRODUCTION), (360, NON_PRODUCTION), (361, PROVISIONAL), (-1, PROVISIONAL)])
def test_success_watermark_distinguishes_no_jobs_from_an_outage(age, expected):
    timeline = build_robot_timeline([], MID, CFG)
    snapshot = robot_production_snapshot(timeline, MID - timedelta(seconds=age), CFG)
    assert snapshot["production_status"] == expected
    assert robot_production_snapshot(timeline, None, CFG)["production_status"] == PROVISIONAL


def test_day_tail_and_independent_mid_short_batch_keep_their_owners():
    tail_jobs = [job(i, shifted(minute)) for i, minute in enumerate((-20, -18, -16, 1, 2), 1)]
    next_jobs = [job(i, shifted(minute)) for i, minute in enumerate((35, 37, 39), 6)]
    first, second = build_robot_timeline(tail_jobs + next_jobs, shifted(75), CFG).batches
    first_parts = attribute_robot_batch(first, shifted(75), CFG)
    assert first_parts[-1].reason == "PREVIOUS_BATCH_TAIL"
    assert first_parts[-1].owner.kind == "day"
    assert attribute_robot_batch(first, shifted(75), CFG, source_fresh=False)[-1].reason != "PREVIOUS_BATCH_TAIL"
    part, = attribute_robot_batch(second, shifted(75), CFG)
    assert part.reason == "OPENED_HERE" and part.owner.kind == "mid"


def test_both_shift_boundaries_support_early_start_after_seeing_continuation():
    for boundary, owner in [(MID, "mid"), (DAY, "day")]:
        jobs = [job(i, boundary + timedelta(minutes=minute))
                for i, minute in enumerate(range(-42, 63, 4), 1)]
        t_early = boundary + timedelta(minutes=20)
        early_batch, = build_robot_timeline(jobs, t_early, CFG).batches
        assert attribute_robot_batch(early_batch, t_early, CFG)[0].owner is None
        t_late = boundary + timedelta(minutes=70)
        batch, = build_robot_timeline(jobs, t_late, CFG).batches
        early, regular = attribute_robot_batch(batch, t_late, CFG)
        assert early.reason == "EARLY_START" and regular.reason == "OPENED_EARLY"
        assert early.owner == regular.owner and early.owner.kind == owner
        assert len(early.jobs) + len(regular.jobs) == len(jobs)


def test_dawn_batch_without_continuation_is_not_automatically_reassigned():
    before_dawn = [job(i, DAY + timedelta(minutes=m)) for i, m in enumerate((-39, -37, -35), 1)]
    after_dawn = [job(i, DAY + timedelta(minutes=m)) for i, m in enumerate((75, 77, 79), 4)]
    as_of = DAY + timedelta(hours=2)
    prior, next_batch = build_robot_timeline(before_dawn + after_dawn, as_of, CFG).batches
    pending, = attribute_robot_batch(prior, as_of, CFG)
    assert pending.reason == "EARLY_ATTRIBUTION_PENDING"
    assert pending.window.kind == "between" and pending.owner is None
    assert attribute_robot_batch(next_batch, as_of, CFG)[0].owner.kind == "day"


def test_reviewed_early_start_only_bypasses_continuation_duration():
    jobs = [job(i, DAY + timedelta(minutes=m)) for i, m in enumerate(range(-20, 42, 3), 1)]
    as_of = DAY + timedelta(hours=2)
    batch, = build_robot_timeline(jobs, as_of, CFG).batches
    assert attribute_robot_batch(batch, as_of, CFG)[0].owner is None
    assert attribute_robot_batch(batch, as_of, CFG, reviewed_early_start=True)[0].owner.kind == "day"


def test_shadow_reports_three_lines_even_if_query_fails(monkeypatch):
    def failed(*args):
        raise OperationalError("unavailable")

    monkeypatch.setattr(line_mode_robot_source, "load_robot_observations", failed)
    results = line_mode_robot_source.detect_robot_shadow(MID, CFG)
    assert set(results) == {1, 2, 3}
    assert all(x["production_status"] == PROVISIONAL and x["reason"] == "ROBOT_READ_ERROR" for x in results.values())


def test_detector_opt_in_keeps_legacy_output(monkeypatch):
    monkeypatch.setattr(line_mode_detector, "load_mode_events", lambda *args: [])
    monkeypatch.setattr(line_mode_detector, "load_single_hop_dwells_bulk", lambda *args: {})
    monkeypatch.setattr(line_mode_detector, "build_unit_features", lambda *args, **kwargs: None)
    monkeypatch.setattr(line_mode_detector, "classify_unit", lambda *args, **kwargs: None)
    monkeypatch.setattr(line_mode_detector, "project_line", lambda _units, line, **kwargs: line)
    observed = {1: {"production_status": PRODUCTION}}
    monkeypatch.setattr(line_mode_detector, "detect_robot_shadow", lambda *args: observed)
    cfg = ModeConfig()
    off = line_mode_detector.detect(None, MID, cfg=cfg, calendar={}, robot_cfg=CFG)
    on = line_mode_detector.detect(None, MID, cfg=cfg, calendar={}, robot_cfg=replace(CFG, enabled=True))
    assert "robot_shadow" not in off
    assert on.pop("robot_shadow") == observed
    assert on == off


def test_shadow_config_accepts_environment_overrides(monkeypatch):
    monkeypatch.setenv("DSS_W6_ROBOT_SHADOW_ENABLED", "1")
    monkeypatch.setenv("DSS_W6_ROBOT_ROOF_DOSE_FLOOR", "1")
    monkeypatch.setenv("DSS_W6_ROBOT_MIDDLE_START", "17:30")
    monkeypatch.setenv("DSS_W6_ROBOT_MIDDLE_END", "03:00")
    loaded = load_robot_mode_config()
    assert loaded.enabled and loaded.roof_dose_floor == 1
    assert loaded.middle_start.isoformat() == "17:30:00"
    assert loaded.middle_end.isoformat() == "03:00:00"


def test_middle_shift_ends_at_four_independent_of_day_start():
    four = DAY - timedelta(hours=2)
    assert robot_shift(four - timedelta(seconds=1), CFG).end == four
    assert robot_shift(four - timedelta(seconds=1), CFG).kind == "mid"
    between = robot_shift(four, CFG)
    assert between.label() == {"day": DAY.date().isoformat(), "kind": "between",
                                "start_at": four.isoformat(), "end_at": DAY.isoformat()}
    assert robot_shift(DAY, CFG).kind == "day"
    with pytest.raises(ValueError, match="cannot end after 04:00"):
        replace(CFG, middle_end=DAY.time())


def test_spray_after_four_cannot_be_counted_as_middle_tail():
    four = DAY - timedelta(hours=2)
    jobs = [job(i, four + timedelta(minutes=m)) for i, m in enumerate((-9, -6, -3, 1, 3), 1)]
    now = four + timedelta(minutes=42)
    batch, = build_robot_timeline(jobs, now, CFG).batches
    middle, gap = attribute_robot_batch(batch, now, CFG)
    assert middle.owner.kind == "mid" and len(middle.jobs) == 3
    assert gap.window.kind == "between" and gap.owner is None and len(gap.jobs) == 2
    live = build_robot_timeline(jobs, four + timedelta(minutes=5), CFG)
    assert robot_production_snapshot(live, live.as_of, CFG)["production_status"] == PRODUCTION


@pytest.mark.parametrize("first_minute,expected_start", [(-72, "05:00:00"), (-45, "05:00:00"), (-22, "06:00:00")])
def test_day_start_has_two_references_based_on_confirmed_continuation(first_minute, expected_start):
    jobs = [job(i, DAY + timedelta(minutes=minute))
            for i, minute in enumerate(range(first_minute, 75, 4), 1)]
    at = DAY + timedelta(minutes=75)
    result = robot_production_snapshot(build_robot_timeline(jobs, at, CFG), at, CFG)
    assert result["production_status"] == PRODUCTION
    assert result["day_reference"]["start"] == expected_start
    assert result["shift"]["start_at"].endswith(f"T{expected_start}+08:00")


def test_day_reference_does_not_use_unseen_continuation_or_short_dawn_batches():
    jobs = [job(i, DAY + timedelta(minutes=minute)) for i, minute in enumerate(range(-62, 71, 4), 1)]
    before_day = DAY - timedelta(minutes=28)
    recent = build_robot_timeline(jobs, before_day, CFG)
    active = robot_production_snapshot(recent, before_day, CFG)
    assert active["production_status"] == PRODUCTION
    assert active["shift"]["kind"] == "between"
    assert active["day_reference"]["reason"] == "DEFAULT_WINDOW"
    later = DAY + timedelta(hours=2)
    short = robot_production_snapshot(build_robot_timeline(recent.jobs, later, CFG), later, CFG)
    assert short["day_reference"]["start"] == "06:00:00"
    assert short["batches"][0]["allocations"][0]["owner"] is None
