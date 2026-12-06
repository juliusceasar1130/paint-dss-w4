import asyncio
from contextlib import closing
from dataclasses import replace
from datetime import datetime, timedelta
import json
import os
import sqlite3

from httpx import ASGITransport, AsyncClient
from psycopg2 import OperationalError
import pytest

from spike_w6.line_mode_config import RobotModeConfig, load_robot_mode_config
from spike_w6.line_mode_robot import (
    NON_PRODUCTION, PRODUCTION, PROVISIONAL, SHANGHAI, RobotJob, build_robot_timeline,
    robot_day_references, robot_production_snapshot,
)
from spike_w6.monitor_collector import collect_once, load_coverage_proofs
from spike_w6 import monitor_config
from spike_w6.monitor_config import MonitorConfig, load_monitor_config, monitor_settings
from spike_w6.monitor_store import MonitorStore
from spike_w6.monitor_summary import Coverage, CoverageProof, allocate_batches, shift_for_date, summarize_shift
from spike_w6.monitor_web import create_app

CFG = RobotModeConfig()
DAY = datetime(2026, 11, 27, 6, tzinfo=SHANGHAI)
MID = DAY.replace(hour=17)
MINUTE = timedelta(minutes=1)


def job(fid, completed, *, body=None, consumption=100.0, code_b="0", seconds=60, closed=True):
    return RobotJob(fid, f"78202{fid if body is None else body:09d}", completed - timedelta(seconds=seconds),
                    completed if closed else None, f"00:{seconds // 60:02d}:{seconds % 60:02d}",
                    consumption, "MEB", "Blue", code_b)


def group(completions, first_id=1):
    return [job(first_id + index, at) for index, at in enumerate(completions)]


def summarize(at, jobs, kind, coverage, line=1):
    timeline = build_robot_timeline(jobs, at, CFG)
    starts = robot_day_references(timeline, CFG)
    shift = shift_for_date(DAY.date(), kind, CFG, starts)
    allocations = allocate_batches(timeline, coverage, CFG, starts)
    settle = 30 * MINUTE if kind == "mid" else 90 * MINUTE
    return summarize_shift(line, shift, timeline, allocations, coverage, CFG, settle)


@pytest.fixture
def result_store(tmp_path):
    config = MonitorConfig(tmp_path / "results.sqlite3")
    store = MonitorStore(config.db_path)
    store.initialize()
    return config, store


def test_collector_keeps_shift_output_through_stop_and_read_failure(result_store):
    config, store = result_store
    started = DAY.replace(hour=11)
    jobs = group([started + index * MINUTE for index in range(1, 4)])
    jobs.append(job(20, started + 4 * MINUTE, code_b="2", consumption=1, seconds=35))
    attempted = []

    def load(at, _cfg):
        attempted.append(at)
        return {1: jobs}, {1: at, 3: at}

    at = started + 5 * MINUTE
    snapshot = collect_once(store, config, CFG, at, load=load)
    live = snapshot["lines"]
    assert attempted == [at]
    assert live[0]["production_status"] == robot_production_snapshot(build_robot_timeline(jobs, at, CFG), at, CFG)["production_status"]
    assert live[0]["production_status"] == PRODUCTION
    assert live[0]["shift_summary"]["confirmed_bodies"] == 4
    assert live[0]["shift_summary"]["reason"] == "CONFIRMED_BATCH"
    assert live[1]["reason"] == "ROBOT_SYNC_UNKNOWN"
    assert live[2]["production_status"] == NON_PRODUCTION

    pause = started + 34 * MINUTE
    live = collect_once(store, config, CFG, pause, load=load)["lines"][0]
    assert live["production_status"] == NON_PRODUCTION
    assert live["shift_summary"]["shift_production_status"] == PRODUCTION
    assert live["shift_summary"]["confirmed_bodies"] == 4

    def failed(_at, _cfg):
        raise OperationalError("fixture unavailable")

    outage = collect_once(store, config, CFG, pause + MINUTE, load=failed)
    assert [line["reason"] for line in outage["lines"]] == ["ROBOT_READ_ERROR"] * 3
    assert outage["lines"][0]["shift_summary"]["confirmed_bodies"] == 4
    assert outage["lines"][0]["last_trusted"]["production_status"] == NON_PRODUCTION

    jobs.extend([job(5, pause + 2 * MINUTE, body=1), job(6, pause + 3 * MINUTE), job(7, pause + 4 * MINUTE)])
    resumed = collect_once(MonitorStore(config.db_path), config, CFG, pause + 5 * MINUTE, load=load)["lines"][0]
    assert resumed["production_status"] == PRODUCTION
    assert resumed["shift_summary"]["confirmed_bodies"] == 6
    assert resumed["shift_summary"]["batch_count"] == 2


def test_coverage_does_not_invent_history_from_the_latest_watermark():
    before = DAY + 20 * MINUTE
    after = DAY + 40 * MINUTE
    coverage = Coverage(((DAY, before),), before)
    resumed = coverage.advance(before, after, after, freshness=6 * MINUTE, heartbeat=3 * MINUTE, floor=DAY)
    through = resumed.advance(after, after + MINUTE, after + MINUTE,
                              freshness=6 * MINUTE, heartbeat=3 * MINUTE, floor=DAY)
    assert through.contains(after, after + MINUTE)
    assert not through.contains(DAY, after)
    assert through.describe(DAY, after + MINUTE)["gaps"] == [{"start_at": before.isoformat(), "end_at": after.isoformat()}]
    partly_repaired = through.repair(before, before + MINUTE)
    assert not partly_repaired.contains(DAY, after)
    assert partly_repaired.watermark == through.watermark


def test_recovery_with_an_unchanged_watermark_does_not_bridge_a_failed_poll():
    def observe(coverage, before, at, watermark):
        return coverage.advance(before, at, watermark, freshness=6 * MINUTE, heartbeat=3 * MINUTE, floor=DAY)

    before = DAY + 20 * MINUTE
    coverage = Coverage(((DAY, before),), before)
    failed = observe(coverage, before, before + MINUTE, None)
    recovered = observe(failed, before + MINUTE, before + 2 * MINUTE, before)
    new_watermark = before + 3 * MINUTE
    advanced = observe(recovered, before + 2 * MINUTE, new_watermark, new_watermark)
    assert not advanced.contains(DAY, new_watermark)


def test_shift_preview_and_final_require_watermark_through_the_observation_period():
    zeros = [job(1, DAY + MINUTE, consumption=0), job(2, DAY + 2 * MINUTE, closed=False)]
    preview_at = MID + MINUTE
    cutoff = MID + 90 * MINUTE
    preview = summarize(preview_at, zeros, "day", Coverage(((DAY, preview_at),), preview_at))
    assert preview["summary_stage"] == "PREVIEW"
    archive_missing = summarize(cutoff, zeros, "day", Coverage(((DAY, cutoff - MINUTE),), cutoff - MINUTE))
    assert archive_missing["summary_stage"] == "PENDING"
    assert archive_missing["confirmed_bodies"] is None
    archived = summarize(cutoff, zeros, "day", Coverage(((DAY, cutoff),), cutoff))
    assert archived["summary_stage"] == "FINAL"
    assert archived["shift_production_status"] == NON_PRODUCTION
    assert archived["confirmed_bodies"] == 0


def test_read_failure_across_shift_end_preserves_production_and_expired_preview_becomes_pending(result_store):
    config, store = result_store
    jobs = group([MID - offset * MINUTE for offset in (130, 129, 128)])
    jobs.extend(group([MID - offset * MINUTE for offset in (20, 10, 3)], first_id=20))
    collect_once(store, config, CFG, MID - MINUTE, load=lambda at, cfg: ({1: jobs}, {1: at}))

    def failed(_at, _cfg):
        raise OperationalError("fixture unavailable")

    collect_once(store, config, CFG, MID, load=failed)
    preview = store.read_shift(DAY.date().isoformat(), "day")[0]
    assert preview["summary_stage"] == "PREVIEW" and preview["confirmed_bodies"] == 3
    assert preview["reason"] == "SHIFT_ATTRIBUTION_PENDING"
    collect_once(store, config, CFG, MID + 91 * MINUTE, load=failed)
    row = store.read_shift(DAY.date().isoformat(), "day")[0]
    assert row["summary_stage"] == "PENDING" and row["confirmed_bodies"] == 3
    assert row["reason"] == "SHIFT_ATTRIBUTION_PENDING" and row["confirmed_bodies_observed"]
    assert row["coverage"]["observation_gaps"]


def test_restart_beyond_history_window_keeps_prior_observed_production(result_store):
    config, store = result_store
    jobs = group([DAY + offset * MINUTE for offset in (2, 3, 4)])
    collect_once(store, config, CFG, DAY + 5 * MINUTE, load=lambda at, cfg: ({3: jobs}, {1: at, 3: at}))
    restarted = MonitorStore(config.db_path)
    collect_once(restarted, config, CFG, DAY + timedelta(days=3), load=lambda at, cfg: ({}, {1: at, 3: at}))
    _, _, line3 = restarted.read_shift(DAY.date().isoformat(), "day")
    assert line3["line"] == 3 and line3["shift_production_status"] == PRODUCTION
    assert line3["summary_stage"] == "PENDING" and line3["confirmed_bodies"] == 3


def test_short_tail_never_opens_the_middle_shift_and_independent_batch_does():
    jobs = group([MID + offset * MINUTE for offset in (-14, -7, -2, 1, 2)])
    at = MID + 4 * MINUTE
    pending = summarize(at, jobs, "mid", Coverage(((DAY, at),), at))
    assert pending["shift_production_status"] == PROVISIONAL
    assert any(part["reason"] == "TAIL_ATTRIBUTION_PENDING" for part in pending["unassigned"])

    # Relative timing in the 09-26 case: an independent 11-body batch after the tail.
    jobs.extend(group([MID + offset * MINUTE for offset in range(35, 46)], first_id=20))
    settled_at = MID + 91 * MINUTE
    coverage = Coverage(((DAY, settled_at),), settled_at)
    day = summarize(settled_at, jobs, "day", coverage)
    mid = summarize(settled_at, jobs, "mid", coverage)
    assert day["confirmed_bodies"] == 5
    assert day["batches"][-1]["reason"] == "PREVIOUS_BATCH_TAIL"
    assert mid["confirmed_bodies"] == 11
    assert mid["batch_count"] == 1
    assert mid["stops"] == []


def test_pending_cross_shift_ownership_keeps_timed_spray_evidence():
    jobs = group([MID + offset * MINUTE for offset in (-40, -32, -25, -17, -9, -1, 7, 15, 23, 31, 35)])
    at = MID + 150 * MINUTE
    summary = summarize(at, jobs, "day", Coverage(((DAY, at),), at))
    assert summary["reason"] == "SHIFT_ATTRIBUTION_PENDING"
    assert summary["confirmed_bodies"] is None
    assert summary["spray_in_window"] == {
        "confirmed_bodies": 6,
        "first_started_at": (MID - 41 * MINUTE).isoformat(),
        "last_completed_at": (MID - MINUTE).isoformat(),
    }


def test_early_start_moves_deduplicated_production_to_middle():
    # A continuous early batch crosses 17:00 and meets the observed continuation rule.
    jobs = group([MID + offset * MINUTE for offset in (-20, -10, -1, 2, 9, 15, 35, 60)])
    jobs.append(job(9, MID + 61 * MINUTE, body=1))
    at = MID + 91 * MINUTE
    coverage = Coverage(((DAY, at),), at)
    day = summarize(at, jobs, "day", coverage, line=2)
    mid = summarize(at, jobs, "mid", coverage, line=2)
    assert (day["shift_production_status"], day["reason"]) == (NON_PRODUCTION, "BATCHES_ATTRIBUTED_OTHER_SHIFT")
    assert mid["confirmed_bodies"] == 8
    assert mid["batch_count"] == 1
    assert [part["reason"] for part in mid["batches"]] == ["EARLY_START", "OPENED_EARLY"]


def test_middle_stops_at_four_and_day_reference_comes_from_robot_jobs():
    cutoff = DAY.replace(hour=4) + timedelta(days=1)
    unfinished = group([cutoff - 2 * MINUTE, cutoff - MINUTE, cutoff, cutoff + MINUTE])
    at = cutoff + 31 * MINUTE
    mid = summarize(at, unfinished, "mid", Coverage(((MID, at),), at))
    assert mid["shift"]["end_at"] == cutoff.isoformat()
    assert mid["confirmed_bodies"] == 2

    early = DAY.replace(hour=5)
    jobs = group([early + offset * MINUTE for offset in (1, 5, 10, 28, 49, 60)])
    at = DAY + MINUTE
    timeline = build_robot_timeline(jobs, at, CFG)
    assert robot_day_references(timeline, CFG)[DAY.date()] == early.time()


def test_shift_stops_only_include_observed_time():
    at = DAY + 180 * MINUTE
    jobs = group([DAY + offset * MINUTE for offset in (1, 2, 3, 72, 73, 74)])
    coverage = Coverage(((DAY, DAY + 20 * MINUTE), (DAY + 40 * MINUTE, at)), at)
    summary = summarize(at, jobs, "day", coverage)
    assert summary["batch_count"] == 2
    assert len(summary["stops"]) == 2
    assert summary["stops"][0]["end_at"] == (DAY + 20 * MINUTE).isoformat()
    assert summary["stops"][1]["start_at"] == (DAY + 40 * MINUTE).isoformat()
    assert not summary["coverage"]["complete"]


def test_revisions_avoid_duplicates_and_keep_a_prior_summary_when_rows_are_backfilled(result_store):
    config, store = result_store
    at = MID + 100 * MINUTE
    visible = {1: group([DAY + index * MINUTE for index in range(1, 4)])}

    def load(as_of, _cfg):
        return visible, {1: as_of, 2: as_of, 3: as_of}

    collect_once(store, config, CFG, at, load=load)
    first, history = store.read_shift_detail(DAY.date().isoformat(), "day", 1)
    assert first["confirmed_bodies"] == 3
    collect_once(store, config, CFG, at + MINUTE, load=load)
    assert store.read_shift_detail(DAY.date().isoformat(), "day", 1)[1] == history

    visible[1].append(job(4, DAY + 4 * MINUTE))
    collect_once(MonitorStore(config.db_path), config, CFG, at + 2 * MINUTE, load=load)
    latest, history = store.read_shift_detail(DAY.date().isoformat(), "day", 1)
    assert latest["confirmed_bodies"] == 4
    assert [item["revision"] for item in history] == [2, 1]
    assert store.read_shift_detail(DAY.date().isoformat(), "day", 1, 1)[0] == first


def test_fresh_watermark_with_disappearing_jobs_preserves_confirmed_history(result_store):
    config, store = result_store
    at = MID + 90 * MINUTE
    before = at - MINUTE
    covered = Coverage(((DAY, before),), before)
    store.publish({"as_of": before.isoformat(), "lines": [],
                   "observations": {str(line): covered.as_json() for line in (1, 2)}}, [])
    rows = group([DAY + i * MINUTE for i in (60, 61, 62)])

    def load(now, _cfg):
        return {1: rows, 2: rows}, {1: now, 2: now}

    collect_once(store, config, CFG, at, load=load)
    key = DAY.date().isoformat(), "day"
    assert store.read_shift(*key)[0]["summary_stage"] == "FINAL"

    def missing(now, _cfg):
        return {1: rows[:1], 2: rows}, {1: now, 2: now}

    restarted = MonitorStore(config.db_path)
    collect_once(restarted, config, CFG, at + MINUTE, load=missing)
    first, second, _ = restarted.read_shift(*key)
    assert (first["summary_stage"], first["shift_production_status"], first["reason"]) == (
        "PENDING", PRODUCTION, "ROBOT_HISTORY_INCOMPLETE",
    )
    assert first["confirmed_bodies"] == 3 and first["confirmed_bodies_observed"]
    assert first["mirror_missing_jobs"] == 2 and not first["coverage"]["complete"]
    assert second["summary_stage"] == "FINAL" and second["confirmed_bodies"] == 3

    collect_once(restarted, config, CFG, at + 2 * MINUTE, load=load)
    restored = restarted.read_shift(*key)[0]
    assert (restored["summary_stage"], restored["confirmed_bodies"]) == ("FINAL", 3)


def test_source_reconciliation_can_authorize_a_correction_to_confirmed_history(result_store):
    config, store = result_store
    at = MID + 90 * MINUTE
    covered = Coverage(((DAY, at - MINUTE),), at - MINUTE)
    store.publish({"as_of": (at - MINUTE).isoformat(), "lines": [],
                   "observations": {"1": covered.as_json()}}, [])
    rows = group([DAY + i * MINUTE for i in (60, 61, 62)])
    collect_once(store, config, CFG, at, load=lambda now, _: ({1: rows}, {1: now}))
    gone = lambda now, _: ({}, {1: now})
    collect_once(store, config, CFG, at + MINUTE, load=gone)

    early = CoverageProof(1, DAY, MID, at, "before-disappearance")
    collect_once(store, config, CFG, at + 2 * MINUTE, load=gone, coverage_proofs=(early,))
    key = DAY.date().isoformat(), "day"
    assert store.read_shift(*key)[0]["reason"] == "ROBOT_HISTORY_INCOMPLETE"

    reconciled = CoverageProof(1, DAY, MID, at + 3 * MINUTE, "verified-source-correction")
    collect_once(store, config, CFG, at + 3 * MINUTE, load=gone, coverage_proofs=(reconciled,))
    corrected = store.read_shift(*key)[0]
    assert (corrected["summary_stage"], corrected["shift_production_status"], corrected["confirmed_bodies"]) == (
        "FINAL", NON_PRODUCTION, 0,
    )


def test_certified_coverage_repairs_only_the_named_line_and_keeps_revision_history(result_store):
    config, store = result_store
    at = MID + 91 * MINUTE
    first_missing, last_missing = DAY + timedelta(hours=4), DAY + timedelta(hours=5)
    previous_at = at - MINUTE
    split_coverage = Coverage(((DAY, first_missing), (last_missing, previous_at)), previous_at)
    store.publish({"as_of": previous_at.isoformat(), "source_read_ok": True, "lines": [],
                   "observations": {str(line): split_coverage.as_json() for line in (1, 2)}}, [])
    jobs = group([DAY + index * MINUTE for index in range(1, 4)])

    def load(as_of, _cfg):
        return {1: jobs, 2: jobs}, {1: as_of, 2: as_of, 3: as_of}

    day = DAY.date().isoformat()
    proof = CoverageProof(1, first_missing, last_missing, at + MINUTE, "fixture/full-check/1")
    pending = collect_once(store, config, CFG, at, load=load, coverage_proofs=(proof,))
    assert pending["coverage_proofs_unavailable"] == 1
    old = store.read_shift(day, "day")[0]
    assert old["summary_stage"] == "PENDING" and old["confirmed_bodies_observed"]

    repaired = collect_once(store, config, CFG, at + MINUTE, load=load, coverage_proofs=(proof,))
    assert repaired["coverage_proofs_unavailable"] == 0
    line1, line2, _ = store.read_shift(day, "day")
    assert (line1["summary_stage"], line1["confirmed_bodies"], line1["confirmed_bodies_observed"]) == ("FINAL", 3, False)
    assert line2["summary_stage"] == "PENDING" and line2["confirmed_bodies_observed"]
    assert store.read_shift_detail(day, "day", 1, old["revision"])[0] == old

    restarted = MonitorStore(config.db_path)
    collect_once(restarted, config, CFG, at + 2 * MINUTE, load=load, coverage_proofs=(proof,))
    assert restarted.read_shift(day, "day")[0] == line1
    with closing(sqlite3.connect(config.db_path.as_uri() + "?mode=ro", uri=True)) as conn:
        assert conn.execute("SELECT line, reference FROM coverage_repair").fetchall() == [(1, "fixture/full-check/1")]


def test_coverage_proof_file_requires_an_interval_reference_and_aware_source_time(tmp_path):
    path = tmp_path / "evidence.json"
    record = {"line": 2, "start_at": "2026-11-27T02:00:00Z", "end_at": "2026-11-27T03:00:00Z",
              "source_sync_at": "2026-11-27T03:04:00Z", "reference": "full-check-2"}
    path.write_text(json.dumps([record]), encoding="utf-8")
    assert load_coverage_proofs(path)[0].start_at.isoformat() == "2026-11-27T10:00:00+08:00"
    path.write_text(json.dumps([{**record, "source_sync_at": "2026-11-27T03:04:00"}]), encoding="utf-8")
    with pytest.raises(ValueError, match="time zones"):
        load_coverage_proofs(path)
    path.write_text(json.dumps([{**record, "reference": " "}]), encoding="utf-8")
    with pytest.raises(ValueError, match="source reference"):
        load_coverage_proofs(path)


def test_store_rolls_back_snapshot_and_summary_when_publication_is_interrupted(result_store):
    config, store = result_store
    original = collect_once(store, config, CFG, MID, load=lambda at, cfg: ({}, {1: at}))
    summary = store.read_shift(DAY.date().isoformat(), "day")[0]
    # An exception after the first summary insert must roll back the entire publish.
    changed = {k: v for k, v in summary.items() if k not in {"revision", "computed_at"}}
    changed["reason"] = "BROKEN_TEST_PAYLOAD"
    updated = {**original, "as_of": (MID + MINUTE).isoformat()}
    with pytest.raises(KeyError):
        store.publish(updated, [changed, {}])
    assert store.read_live() == original
    assert store.read_shift(DAY.date().isoformat(), "day")[0] == summary


def test_live_web_startup_stale_and_history(result_store):
    config, store = result_store
    now = [MID + 30 * MINUTE]

    def load(at, _cfg):
        return {1: group([MID + offset * MINUTE for offset in (23, 24, 25)])}, {1: at, 2: at, 3: at}

    async def verify():
        transport = ASGITransport(app=create_app(config, CFG, lambda: now[0]))
        async with AsyncClient(transport=transport, base_url="http://testserver") as browser:
            assert (await browser.get("/")).status_code == 200
            assert (await browser.get("/shifts")).status_code == 200
            assert (await browser.get("/static/w6/live.js")).status_code == 200
            response = await browser.get("/api/w6/live")
            assert response.headers["cache-control"] == "no-store"
            assert response.json()["collector_status"] == "WAITING"

            collect_once(store, config, CFG, now[0], load=load)
            payload = (await browser.get("/api/w6/live")).json()
            assert payload["collector_status"] == "RUNNING"
            assert "observations" not in payload
            assert payload["lines"][0]["production_status"] == PRODUCTION
            now[0] += 4 * MINUTE
            payload = (await browser.get("/api/w6/live")).json()
            assert payload["collector_status"] == "STALE"
            assert all(line["reason"] == "COLLECTOR_STALE" for line in payload["lines"])
            assert payload["lines"][0]["shift_summary"]["confirmed_bodies"] == 3

            rows = (await browser.get("/api/w6/shifts")).json()
            assert rows["shift"]["kind"] == "day"
            assert len(rows["lines"]) == 3
            detail = (await browser.get("/api/w6/shifts/2026-11-27/day/1?revision=1")).json()
            assert detail["summary"]["summary_stage"] == "PREVIEW"
            assert detail["revisions"][0]["revision"] == 1
            assert (await browser.get("/api/w6/shifts?shift=day")).status_code == 422
            assert (await browser.get("/api/w6/shifts/2026-11-27/day/4")).status_code == 422
            assert (await browser.get("/api/w6/shifts/2026-11-27/day/1?revision=99")).status_code == 404

    asyncio.run(verify())


def test_history_keeps_each_lines_reference_and_labels_legacy_observation_count(result_store):
    config, store = result_store
    at = MID + 91 * MINUTE
    day_jobs = group([DAY + offset * MINUTE for offset in (1, 2, 3)])
    legacy = summarize(at, day_jobs, "day", Coverage(((DAY, MID),), MID))
    assert legacy["summary_stage"] == "PENDING" and legacy["coverage"]["complete"]
    assert legacy["confirmed_bodies_observed"]
    legacy.pop("confirmed_bodies_observed")
    legacy.pop("day_reference")
    legacy["coverage"].pop("observed_from")
    early = DAY.replace(hour=5)
    early_jobs = group([early + offset * MINUTE for offset in (1, 5, 10, 28, 49, 60)])
    line2 = summarize(at, early_jobs, "day", Coverage(((early, at),), at), line=2)
    assert not line2["confirmed_bodies_observed"]
    store.publish({"as_of": at.isoformat(), "lines": [], "source_read_ok": True}, [legacy, line2])

    async def verify():
        transport = ASGITransport(app=create_app(config, CFG, lambda: at))
        async with AsyncClient(transport=transport, base_url="http://testserver") as browser:
            response = (await browser.get("/api/w6/shifts?date=2026-11-27&shift=day")).json()
            assert response["shift"] == {"day": "2026-11-27", "kind": "day"}
            saved_1, saved_2, missing = response["lines"]
            assert saved_1["day_reference"] == {"start": "06:00", "reason": "RULE_WINDOW"}
            assert saved_1["confirmed_bodies_observed"] and saved_1["coverage"]["observed_from"] == DAY.isoformat()
            assert saved_2["day_reference"]["start"] == "05:00"
            assert missing["day_reference"]["reason"] == "REFERENCE_UNVERIFIED"
            for line in (1, 2, 3):
                detail = (await browser.get(f"/api/w6/shifts/2026-11-27/day/{line}")).json()["summary"]
                assert detail == response["lines"][line - 1]

    asyncio.run(verify())


def test_newly_published_slow_observation_has_an_independent_heartbeat(result_store):
    config, store = result_store
    at = MID + MINUTE
    published_at = at + timedelta(seconds=181)
    collect_once(store, config, CFG, at, load=lambda when, cfg: ({}, {1: when}), publish_clock=lambda: published_at)

    async def verify():
        transport = ASGITransport(app=create_app(config, CFG, lambda: published_at))
        async with AsyncClient(transport=transport, base_url="http://testserver") as browser:
            payload = (await browser.get("/api/w6/live")).json()
            assert payload["as_of"] == at.isoformat()
            assert payload["collector_heartbeat_at"] == published_at.isoformat()
            assert payload["collector_status"] == "RUNNING"
            assert payload["lines"][0]["production_status"] == NON_PRODUCTION

    asyncio.run(verify())


def test_rules_page_uses_published_collector_configuration(result_store):
    config, store = result_store
    at = DAY + MINUTE

    async def verify():
        transport = ASGITransport(app=create_app(config, CFG, lambda: at))
        async with AsyncClient(transport=transport, base_url="http://testserver") as browser:
            for path in ("/", "/shifts", "/rules"):
                response = await browser.get(path)
                assert response.status_code == 200 and 'href="/rules"' in response.text
            response = await browser.get("/api/w6/rules")
            assert response.headers["cache-control"] == "no-store"
            assert response.json()["source"] == "web_config"
            assert response.json()["parameters"]["day_start"] == CFG.day_start.isoformat()

            collector_cfg = replace(CFG, day_start=CFG.early_day_start, batch_min_bodies=4)
            collect_once(store, config, collector_cfg, at, load=lambda when, _: ({}, {1: when}))
            captured = (await browser.get("/api/w6/rules")).json()
            assert captured["source"] == "collector_snapshot"
            assert captured["snapshot_at"] == at.isoformat()
            assert captured["parameters"]["day_start"] == collector_cfg.day_start.isoformat()
            assert captured["parameters"]["batch_min_bodies"] == 4
            assert "db_path" not in captured["parameters"]

    asyncio.run(verify())


def test_startup_does_not_create_sqlite_and_corrupt_store_reports_503(tmp_path):
    config = MonitorConfig(tmp_path / "unavailable.sqlite3")

    async def verify():
        transport = ASGITransport(app=create_app(config, CFG, lambda: DAY))
        async with AsyncClient(transport=transport, base_url="http://testserver") as browser:
            assert (await browser.get("/api/w6/live")).status_code == 200
            assert not config.db_path.exists()
            config.db_path.write_bytes(b"invalid sqlite database")
            assert (await browser.get("/api/w6/live")).status_code == 503

    asyncio.run(verify())


def test_monitor_loads_rule_overrides_with_shadow_disabled(monkeypatch):
    monkeypatch.setenv("DSS_W6_ROBOT_SHADOW_ENABLED", "0")
    monkeypatch.setenv("DSS_W6_ROBOT_FRESHNESS_SECONDS", "480")
    assert not load_robot_mode_config().enabled
    assert load_robot_mode_config(force_enabled=True).freshness_seconds == 480


def test_web_settings_pass_only_monitor_and_robot_values(tmp_path, monkeypatch):
    monkeypatch.setattr(monitor_config, "_ROOT", tmp_path)
    monkeypatch.delenv("DSS_W6_MONITOR_DB_PATH", raising=False)
    monkeypatch.delenv("DSS_DB_PASSWORD", raising=False)
    monkeypatch.setenv("DSS_W6_ROBOT_FRESHNESS_SECONDS", "480")
    (tmp_path / ".env").write_text(
        "DSS_W6_MONITOR_DB_PATH=web.sqlite3\nDSS_DB_PASSWORD=local-only\nDSS_W6_ROBOT_FRESHNESS_SECONDS=300\n",
        encoding="utf-8",
    )
    settings = monitor_settings()
    assert "DSS_DB_PASSWORD" not in settings and "DSS_DB_PASSWORD" not in os.environ
    assert load_monitor_config(settings).db_path == tmp_path / "web.sqlite3"
    assert load_robot_mode_config(force_enabled=True, settings=settings).freshness_seconds == 480
