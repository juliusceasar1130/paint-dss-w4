from datetime import date, datetime
import json

from w5_dashboard.accuracy import accuracy_report
from w5_dashboard.config import RunConfig, load_config
from w5_dashboard.production import overview, trend
from w5_dashboard.records import SHANGHAI, ShiftKey, timestamp
from w5_dashboard.sources.acceptance import AcceptanceFile
from w5_dashboard.sources.snapshots import SnapshotFiles

DAY = date(2026, 11, 18)
NOW = datetime(2026, 11, 20, tzinfo=SHANGHAI)


def write_frame(directory, instant, kind, actual=100, pred=150, shadow=140, status="NORMAL"):
    at = timestamp(instant)
    shift = {"shift_sid": f"{DAY}_{kind}", "kind": kind, "type": "11h", "A": actual,
             "pred": pred, "target": 155, "plan_source": "plan_anchor_gated", "gated": True}
    if shadow is not None:
        shift["pred_by_vehicle"] = shadow
    raw = {
        "ts": instant, "pred": {"shift": shift, "day_total": {"A_all": 999, "target": 999, "pred": 999}},
        "guard": {"status": status}, "data": {"max_ts": instant}, "alerts": [],
    }
    path = directory / f"snap_{at:%Y%m%dT%H%M%S}.json"
    path.write_text(json.dumps(raw), encoding="utf-8")
    return path


def report(directory, source, reason="gated"):
    path = directory / "acceptance.json"
    anchor = "2026-11-18T21:30:00+08:00" if reason == "gated" else "missing"
    raw = {"snap_dirs": [source], "tol": 0.1, "results": [
        {"date": str(DAY), "kind": "mid", "anchor_ts": anchor, "reason": reason,
         "actual": 150 if reason == "gated" else None, "pred": 150 if reason == "gated" else None,
         "delta_actual": 0 if reason == "gated" else None, "pass": True if reason == "gated" else None},
    ]}
    path.write_text(json.dumps(raw), encoding="utf-8")
    return path, raw


def test_midnight_anchor_and_independent_denominators(tmp_path):
    write_frame(tmp_path, "2026-11-18T21:30:00+08:00", "mid")
    write_frame(tmp_path, "2026-11-19T00:29:00+08:00", "mid", pred=165)
    write_frame(tmp_path, "2026-11-19T00:31:00+08:00", "mid", pred=149, shadow=130)
    write_frame(tmp_path, "2026-11-18T13:00:00+08:00", "day", status="STALE")
    snapshots = SnapshotFiles(tmp_path).refresh(NOW)
    path, _ = report(tmp_path, "D:/dss/other-name")
    acceptance = AcceptanceFile(RunConfig("demo", "Demo", "archive", tmp_path, path, ("D:/dss/other-name",), True))
    acceptance.refresh()
    result = accuracy_report(snapshots.frames, acceptance.rows, DAY, DAY, None, NOW, True)
    mid = result["rows"][1]["anchors"]
    assert mid["5"]["prediction"] == 150
    assert mid["8"]["frame_at"] == timestamp("2026-11-19T00:31:00+08:00")
    assert mid["8"]["prediction"] == 149
    assert result["summary"]["8"]["excluded"] == {"stale": 1}
    assert result["summary"]["5"]["paired"] == result["summary"]["8"]["paired"] == 1
    assert result["summary"]["5"]["legacy_hits"] == 1
    assert result["summary"]["8"]["legacy_hits"] == 0
    open_shift = timestamp("2026-11-19T00:40:00+08:00")
    before_end = accuracy_report(snapshots.frames, acceptance.rows, DAY, DAY, "mid", open_shift, True)
    assert before_end["rows"] == []


def test_stale_first_frame_kept_and_cross_midnight_total_guarded(tmp_path):
    write_frame(tmp_path, "2026-11-18T20:00:00+08:00", "mid", actual=90)
    write_frame(tmp_path, "2026-11-19T00:30:00+08:00", "mid", status="STALE", shadow=None)
    write_frame(tmp_path, "2026-11-19T00:32:00+08:00", "mid")
    view = SnapshotFiles(tmp_path).refresh(NOW)
    data = trend(view, {}, DAY, "mid", NOW, False)
    assert data["anchors"][1]["status"] == "stale"
    assert data["anchors"][1]["frame_at"].minute == 30
    state = overview(view, {}, None, NOW, True, 660, False)
    assert state["production_date"] == DAY
    assert state["stopped"]
    assert state["rows"][2]["target"] == 999
    assert state["rows"][2]["actual"] is None
    assert state["rows"][2]["prediction"] is None


def test_cache_keeps_valid_index_on_corrupt_replacement(tmp_path):
    path = write_frame(tmp_path, "2026-11-18T13:00:00+08:00", "day", actual=37, shadow=None)
    source = SnapshotFiles(tmp_path)
    valid = source.refresh(NOW)
    assert valid.frames[0].shift.actual == 37
    assert valid.frames[0].shift.shadow is None
    path.write_text("{", encoding="utf-8")
    recovered = source.refresh(NOW)
    assert recovered.issue == "snapshot_read_failed"
    assert recovered.frames == valid.frames
    write_frame(tmp_path, "2026-11-18T13:00:00+08:00", "day", actual=38)
    assert source.refresh(NOW).frames[0].shift.actual == 38


def test_8h_can_use_official_actual_when_5h_missing(tmp_path):
    write_frame(tmp_path, "2026-11-19T00:30:00+08:00", "mid")
    snapshot = SnapshotFiles(tmp_path).refresh(NOW)
    path, raw = report(tmp_path, "D:/trial", "anchor_missing")
    raw["shift_actuals"] = [{"date": str(DAY), "kind": "mid", "actual": 150}]
    path.write_text(json.dumps(raw), encoding="utf-8")
    acceptance = AcceptanceFile(RunConfig("demo", "Demo", "archive", tmp_path, path, ("D:/trial",), False))
    acceptance.refresh()
    result = accuracy_report(snapshot.frames, acceptance.rows, DAY, DAY, None, NOW, False)
    assert acceptance.rows[ShiftKey(DAY, "mid")].actual == 150
    assert result["summary"]["5"]["excluded"] == {"anchor_missing": 1}
    assert result["summary"]["8"]["hits"] == 1
    assert result["summary"]["8"]["pair_excluded"] == {"shadow_config_unverified": 1}


def test_config_paths_resolve_after_relocation(tmp_path, monkeypatch):
    folder = tmp_path / "data folder"
    folder.mkdir()
    path = folder / "dashboard.json"
    path.write_text(json.dumps({"runs": [{"id": "x", "mode": "archive", "snapshots": "snapshots"}]}), encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    assert load_config(path).runs[0].snapshots == folder / "snapshots"
