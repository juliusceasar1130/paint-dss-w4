# -*- coding: utf-8 -*-
"""T6.4（docs/07 v1.2 §3）：主循环挂接 —— alert_engine.deb_state() 纯读（拍板⑥）
+ dashboard.make_t6_hook 闭包工厂（帧 ctx → 快照 + 控制台；引擎/α 透传）。

口径：
- deb_state(now) = {scope_key: {current_level, pending_level, pending_min}}，
  纯读（调用前后 _deb 深度不变）。
- hook 每轮：pv 一次（_pool_view 或注入 pv_fn）→ 引擎 evaluate（STALE → []）→
  tracker（on 模式）→ build_frame_ctx → write_snapshot → sink(render_frame)。
"""
from __future__ import annotations

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from spike_w3.alert_engine import AlertEngine, Debouncer
from spike_w3.common import DSSConfig
from spike_w3.dashboard import make_t6_hook, render_frame
from spike_w3.predictor import AlphaTracker
from spike_w3.plan_loader import PlanRow, WeeklyPlan

TZ = ZoneInfo("Asia/Shanghai")
D = date(2026, 9, 9)
CFG = DSSConfig(alpha_mode="off")   # T6 hook 测试钉 α off 分支（生产默认 W5-P2 票1 起为 on；α on 路径见 test_hook_alpha_on_update_called）


def _plan():
    rows = {D: PlanRow(date=D, day_h=11, mid_h=11, total=956, entry=None,
                       note="", source="file", source_file="t.csv")}
    return WeeklyPlan(rows=rows)


def _engine_plan():
    return {D: {"total": 956, "day": "11h", "mid": "11h"}}


class RawGuard:
    """镜像 stream_pipeline.FreshnessGuard 的属性协议（.status 字符串 + diagnose）。"""
    def __init__(self, mode="NORMAL"):
        self.status = mode
        self.label = "数据新鲜"
        self.lag_minutes = 1.0
        self.is_anomaly = False
        self._diag_calls = 0

    def diagnose(self, conn, now):
        self._diag_calls += 1
        return {"s1_sync_job": {"started_at": None, "status": "success", "lag_min": 1.0},
                "s2_watermark": {"etl_max_id": 1, "table_max_id": 1, "gap": 0},
                "s3_max_event_ts": None, "s3_lag_min": 1.0,
                "s4_rb_max_ts": None, "s4_lag_min": 1.0,
                "event_fresh": True, "etl_healthy": True, "verdict": "新鲜"}


def _eng_adapter(g):
    from spike_w3.dashboard import EngineGuardAdapter
    return EngineGuardAdapter(g)


def _pool3(t):
    from spike_w3.stream_pipeline import VehicleState
    def vs(bid, stn, flag):
        return VehicleState(body_type="78202A", station=stn, flag=flag,
                            last_event_ts=t - timedelta(minutes=10),
                            entry_ts=t - timedelta(hours=2),
                            exits_seen=0, loop_count=0)
    class P:
        def snapshot(self):
            return {"78202T1": vs("78202T1", "10IS255", "0"),
                    "78202T2": vs("78202T2", "12IS015", "1")}
    return P()


def _pv_canned():
    def pv_fn(t_):
        return {"by_vehicle": [
            {"body_id": "78202T1", "station": "10IS255", "flag": "0",
             "rem_sec": 1800.0, "stale": False},
            {"body_id": "78202T2", "station": "12IS015", "flag": "1",
             "rem_sec": 86400.0, "stale": False}]}
    return pv_fn


class AConn:
    """a_of SQL 假连接：COUNT → canned A 值。"""
    def __init__(self, a_map):
        self.a_map = a_map
        self.queries = []

    def cursor(self):
        return self

    def execute(self, sql, params=None):
        self.queries.append((sql, params))
        return self

    def fetchall(self):
        if self.queries:
            sql = self.queries[-1][0]
            params = self.queries[-1][1]
            if "COUNT" in sql.upper() and len(params) == 2:
                # a_of(s, t): A(s.attr_start → t) 按 (kind, day) 路由
                for (kind, day), v in self.a_map.items():
                    return [(v,)]
        return [(0,)]


# ---------------------------------------------------------------------------
# deb_state（拍板⑥：纯读 + 零语义变化）
# ---------------------------------------------------------------------------

def test_deb_state_pure_read():
    eng = AlertEngine(_engine_plan(), CFG, {})
    t0 = datetime(2026, 9, 9, 10, 0, tzinfo=TZ)
    deb = Debouncer()
    deb.current = "red"
    deb.pending = "yellow"
    deb.pending_since = t0 - timedelta(minutes=5)
    eng._deb["2026-09-09_day"] = deb
    before = (deb.current, deb.pending, deb.pending_since)
    st = eng.deb_state(t0)
    assert st == {"2026-09-09_day": {"current_level": "red",
                                     "pending_level": "yellow",
                                     "pending_min": pytest.approx(5.0)}}
    assert (deb.current, deb.pending, deb.pending_since) == before   # 零语义变化


def test_deb_state_empty_engine():
    eng = AlertEngine(_engine_plan(), CFG, {})
    t0 = datetime(2026, 9, 9, 10, 0, tzinfo=TZ)
    assert eng.deb_state(t0) == {}


# ---------------------------------------------------------------------------
# make_t6_hook
# ---------------------------------------------------------------------------

def _st(t, pool_size=2):
    return {"now": t, "pool_size": pool_size,
            "max_ts": t - timedelta(minutes=1), "guard_state": "NORMAL",
            "frozen": False, "dead_count": 0}


def test_hook_snapshot_and_frame(tmp_path):
    plan = _plan()
    t = datetime(2026, 9, 9, 5, 0, tzinfo=TZ)
    gf = RawGuard()
    conn = AConn({("day", D): 87, ("mid", D): 0})
    frames = []
    hook = make_t6_hook(plan, CFG, gf, engine=None, mode="replay",
                        run_tag="t6_4", snapshot_dir=tmp_path,
                        sink=frames.append, pv_fn=_pv_canned(),
                        a_map={("day", D): 87, ("mid", D): 0})
    ctx = hook(t, _pool3(t), conn, CFG, _st(t))
    assert ctx["pred"]["shift"]["A"] == 87
    snaps = list((tmp_path / "t6_4").glob("snap_*.json"))
    assert len(snaps) == 1
    import json
    obj = json.loads(snaps[0].read_text(encoding="utf-8"))
    assert obj["run_tag"] == "t6_4" and obj["mode"] == "replay"
    assert len(frames) == 1 and frames[0].startswith("[DSS] ")


def test_hook_engine_debounce_confirm(tmp_path):
    """基线即确认（首档）→ 转红 pending（未确认）→ 10min 持续后确认转换。"""
    plan = _plan()
    gf = RawGuard()
    eng = AlertEngine(_engine_plan(), CFG, {"10IS255": "W53"}, guard=_eng_adapter(gf))
    a_map = {("day", D): 470, ("mid", D): 0}       # 首档 +1.5% → 绿
    conn = AConn(a_map)
    t1 = datetime(2026, 9, 9, 9, 0, tzinfo=TZ)
    hook = make_t6_hook(plan, CFG, gf, engine=eng, mode="replay",
                        run_tag="deb", snapshot_dir=tmp_path, sink=None,
                        pv_fn=_pv_canned(), a_map=a_map)
    ctx1 = hook(t1, _pool3(t1), conn, CFG, _st(t1))
    st1 = ctx1["alert_state"]["2026-09-09_day"]
    assert st1["current_level"] == "green" and st1["pending_level"] is None
    assert len(ctx1["alerts"]) == 1 and ctx1["alerts"][0]["prev_level"] is None  # 基线

    a_map[("day", D)] = 100                         # 转红（101/478 = −79%）
    t2 = t1 + timedelta(minutes=30)
    ctx2 = hook(t2, _pool3(t2), conn, CFG, _st(t2))
    st2 = ctx2["alert_state"]["2026-09-09_day"]
    assert ctx2["alerts"] == []                     # 未满 10min 不确认
    assert st2["current_level"] == "green" and st2["pending_level"] == "red"

    t3 = t2 + timedelta(minutes=10)
    ctx3 = hook(t3, _pool3(t3), conn, CFG, _st(t3))
    st3 = ctx3["alert_state"]["2026-09-09_day"]
    assert st3["current_level"] == "red"            # 10min 满 → 确认转换
    al = ctx3["alerts"][0]
    assert al["level"] == "red" and al["prev_level"] == "green"
    assert al["sid"] == "2026-09-09_day" and al["scope"] == "shift"


def test_hook_stale_guard_no_alerts(tmp_path):
    """STALE 冻结：引擎零告警、去抖不推进。"""
    plan = _plan()
    gf = RawGuard(mode="STALE")
    eng = AlertEngine(_engine_plan(), CFG, {}, guard=_eng_adapter(gf))
    conn = AConn({("day", D): 100})
    t = datetime(2026, 9, 9, 10, 0, tzinfo=TZ)
    hook = make_t6_hook(plan, CFG, gf, engine=eng, mode="replay",
                        run_tag="stale", snapshot_dir=tmp_path, sink=None,
                        pv_fn=_pv_canned(), a_map={("day", D): 100})
    ctx = hook(t, _pool3(t), conn, CFG, _st(t))
    assert ctx["alerts"] == []
    assert ctx["alert_state"] == {}               # STALE：去抖零推进、无 deb 键


def test_hook_alpha_off_tracker_untouched(tmp_path):
    """α off：ctx.alpha=off/1.0；tracker 不更新（spy update 零调用）。"""
    plan = _plan()
    gf = RawGuard()
    trk = AlphaTracker(baseline={})
    called = []
    orig = trk.update

    def spy(*a, **k):
        called.append(a)
        return orig(*a, **k)
    trk.update = spy
    conn = AConn({("day", D): 87})
    t = datetime(2026, 9, 9, 5, 0, tzinfo=TZ)
    hook = make_t6_hook(plan, CFG, gf, engine=None, mode="wall",
                        run_tag="alpha", snapshot_dir=tmp_path, sink=None,
                        pv_fn=_pv_canned(), a_map={("day", D): 87},
                        tracker=trk, exit_count_fn=lambda c, a, b: 0)
    ctx = hook(t, _pool3(t), conn, CFG, _st(t))
    assert ctx["alpha"] == {"mode": "off", "value": 1.0}
    assert called == []


def test_hook_alpha_on_update_called(tmp_path):
    """α on：tracker.alpha() 进 ctx + update 每轮（观察窗内）。"""
    cfg_on = DSSConfig(alpha_mode="on")
    plan = _plan()
    gf = RawGuard()
    trk = AlphaTracker(baseline={})
    calls = []

    def fake_update(t_, s_, n_, h_):
        calls.append((t_, s_.kind, n_, h_))
    trk.update = fake_update
    conn = AConn({("day", D): 87, ("mid", D): 0})
    t = datetime(2026, 9, 9, 10, 0, tzinfo=TZ)      # 日班观察窗内
    hook = make_t6_hook(plan, cfg_on, gf, engine=None, mode="wall",
                        run_tag="alphaon", snapshot_dir=tmp_path, sink=None,
                        pv_fn=_pv_canned(), a_map={("day", D): 87, ("mid", D): 0},
                        tracker=trk, exit_count_fn=lambda c, a, b: 12)
    ctx = hook(t, _pool3(t), conn, cfg_on, _st(t))
    assert ctx["alpha"]["mode"] == "on"
    assert len(calls) == 1 and calls[0][2] == 12     # 出口数透传


def test_hook_wall_diagnose_called(tmp_path):
    plan = _plan()
    gf = RawGuard()
    conn = AConn({("day", D): 87})
    t = datetime(2026, 9, 9, 5, 0, tzinfo=TZ)
    hook = make_t6_hook(plan, CFG, gf, engine=None, mode="wall",
                        run_tag="w", snapshot_dir=tmp_path, sink=None,
                        pv_fn=_pv_canned(), a_map={("day", D): 87})
    hook(t, _pool3(t), conn, CFG, _st(t))
    assert gf._diag_calls == 1                        # wall 模式诊断
    gf2 = RawGuard()
    hook3 = make_t6_hook(plan, CFG, gf2, engine=None, mode="replay",
                         run_tag="w3", snapshot_dir=tmp_path, sink=None,
                         pv_fn=_pv_canned(), a_map={("day", D): 87})
    hook3(t, _pool3(t), conn, CFG, _st(t))
    assert gf2._diag_calls == 0                       # replay 模式零诊断


def test_hook_plan_anchor_engine_n1_target(tmp_path):
    """plan-anchor 开 + 注入 plan_anchor_fn：引擎 shift-scope 采信 plan-anchor pred +
    N1 目标=h_plan。门控中班（pred=350<h_plan=500）→ 基线即红、delta=(350-500)/500=-0.30。
    对照：by-vehicle 路径 pred=A+hit（不同值），delta 不会恰为 -0.30。"""
    plan = _plan()                                    # total=956, 日/中 11h
    gf = RawGuard()
    eng = AlertEngine(_engine_plan(), CFG, {"10IS255": "W53"}, guard=_eng_adapter(gf))
    def pa_fn(conn_, s, t, cfg_, stale):
        if s.kind == "mid":
            return {"pred": 350.0, "a": 200, "source": "plan_anchor_gated",
                    "gated": True, "h_plan": 500.0, "plan_reliable": True}
        return {"pred": 450.0, "a": 300, "source": "plan_anchor",
                "gated": False, "h_plan": 450.0, "plan_reliable": True}
    pa_cfg = DSSConfig(alpha_mode="off", plan_anchor_enabled=1)
    conn = AConn({("day", D): 300, ("mid", D): 200})
    t = datetime(2026, 9, 9, 21, 30, tzinfo=TZ)       # 中班活跃 [16:30, 次日 04:00)
    hook = make_t6_hook(plan, pa_cfg, gf, engine=eng, mode="replay",
                        run_tag="pa", snapshot_dir=tmp_path, sink=None,
                        pv_fn=_pv_canned(), a_map={("day", D): 300, ("mid", D): 200},
                        plan_anchor_fn=pa_fn)
    ctx = hook(t, _pool3(t), conn, pa_cfg, _st(t))
    mid_al = next(a for a in ctx["alerts"] if a["sid"] == "2026-09-09_mid")
    assert mid_al["level"] == "red"
    assert mid_al["delta"] == pytest.approx(-0.30, abs=1e-6)   # (350-500)/500


def test_hook_plan_anchor_normal_shift_green(tmp_path):
    """plan-anchor 开：正常中班（pred=h_plan，未门控）→ delta=0 → 基线绿（N1：不再恒定红）。"""
    plan = _plan()
    gf = RawGuard()
    eng = AlertEngine(_engine_plan(), CFG, {"10IS255": "W53"}, guard=_eng_adapter(gf))
    def pa_fn(conn_, s, t, cfg_, stale):
        return {"pred": 500.0, "a": 200, "source": "plan_anchor",
                "gated": False, "h_plan": 500.0, "plan_reliable": True}
    pa_cfg = DSSConfig(alpha_mode="off", plan_anchor_enabled=1)
    conn = AConn({("day", D): 300, ("mid", D): 200})
    t = datetime(2026, 9, 9, 21, 30, tzinfo=TZ)
    hook = make_t6_hook(plan, pa_cfg, gf, engine=eng, mode="replay",
                        run_tag="pan", snapshot_dir=tmp_path, sink=None,
                        pv_fn=_pv_canned(), a_map={("day", D): 300, ("mid", D): 200},
                        plan_anchor_fn=pa_fn)
    ctx = hook(t, _pool3(t), conn, pa_cfg, _st(t))
    mid_al = next(a for a in ctx["alerts"] if a["sid"] == "2026-09-09_mid")
    assert mid_al["level"] == "green" and mid_al["delta"] == pytest.approx(0.0)


def test_hook_plan_anchor_unreliable_skips_scope(tmp_path):
    """plan-anchor 不可靠帧（无计划日回退，plan_reliable=False）→ N-a 跳过该 scope（无 shift 告警）。"""
    plan = _plan()
    gf = RawGuard()
    eng = AlertEngine(_engine_plan(), CFG, {"10IS255": "W53"}, guard=_eng_adapter(gf))
    def pa_fn(conn_, s, t, cfg_, stale):
        return {"pred": 200.0, "a": 200, "source": "plan_anchor_fallback",
                "gated": False, "h_plan": None, "plan_reliable": False,
                "fallback_reason": "no_plan"}
    pa_cfg = DSSConfig(alpha_mode="off", plan_anchor_enabled=1)
    conn = AConn({("day", D): 300, ("mid", D): 200})
    t = datetime(2026, 9, 9, 21, 30, tzinfo=TZ)
    hook = make_t6_hook(plan, pa_cfg, gf, engine=eng, mode="replay",
                        run_tag="pau", snapshot_dir=tmp_path, sink=None,
                        pv_fn=_pv_canned(), a_map={("day", D): 300, ("mid", D): 200},
                        plan_anchor_fn=pa_fn)
    ctx = hook(t, _pool3(t), conn, pa_cfg, _st(t))
    assert all(a["sid"] != "2026-09-09_mid" for a in ctx["alerts"])   # N-a 跳过


def test_hook_plan_anchor_off_zero_drift(tmp_path):
    """plan_anchor_enabled=0（默认）：plan_anchor_fn 零调用 → 引擎走原 by-vehicle 路径（逐位零漂移）。"""
    plan = _plan()
    gf = RawGuard()
    eng = AlertEngine(_engine_plan(), CFG, {"10IS255": "W53"}, guard=_eng_adapter(gf))
    calls = []
    def pa_fn(conn_, s, t, cfg_, stale):
        calls.append(s.kind)
        return {"pred": 350.0, "a": 200, "source": "plan_anchor_gated",
                "gated": True, "h_plan": 500.0, "plan_reliable": True}
    conn = AConn({("day", D): 300, ("mid", D): 200})
    t = datetime(2026, 9, 9, 21, 30, tzinfo=TZ)
    hook = make_t6_hook(plan, CFG, gf, engine=eng, mode="replay",   # CFG: plan_anchor_enabled=0
                        run_tag="paoff", snapshot_dir=tmp_path, sink=None,
                        pv_fn=_pv_canned(), a_map={("day", D): 300, ("mid", D): 200},
                        plan_anchor_fn=pa_fn)
    hook(t, _pool3(t), conn, CFG, _st(t))
    assert calls == []                                       # 开关关 → plan_anchor_fn 零调用


def test_hook_plan_anchor_frame_day_total_option_b(tmp_path):
    """工单B R2 修复（cc 在线 hook 接线复审）：可靠 plan-anchor 帧时帧 day_total 用 pred=total/delta=0
    （与引擎 option B 一致）——否则帧显示 by-vehicle 红但引擎无 day_total 告警。"""
    plan = _plan()                                    # total=956
    gf = RawGuard()
    pa_cfg = DSSConfig(alpha_mode="off", plan_anchor_enabled=1)
    def pa_fn(conn_, s, t, cfg_, stale):
        return {"pred": 350.0, "a": 200, "source": "plan_anchor", "h_plan": 500.0,
                "plan_reliable": True, "gated": False}
    conn = AConn({("day", D): 300, ("mid", D): 200})
    t = datetime(2026, 9, 9, 21, 30, tzinfo=TZ)       # 中班时段（day_total 填充）
    hook = make_t6_hook(plan, pa_cfg, gf, mode="replay",
                        run_tag="pa_dt", snapshot_dir=tmp_path, sink=None,
                        pv_fn=_pv_canned(), a_map={("day", D): 300, ("mid", D): 200},
                        plan_anchor_fn=pa_fn)
    ctx = hook(t, _pool3(t), conn, pa_cfg, _st(t))
    dt = ctx["pred"]["day_total"]
    assert dt["pred"] == 956.0, f"day_total.pred={dt['pred']}（应=total，引擎 option B）"
    assert dt["delta"] == 0.0, f"delta={dt['delta']}"
    assert dt["grade"] == "green"


def test_hook_plan_anchor_frame_render_tag(tmp_path):
    """工单B R1 修复（cc 在线 hook 接线复审）：plan-anchor 帧 render_frame 控制台显示 [计划锚]/[门控] 标注。"""
    plan = _plan()
    gf = RawGuard()
    pa_cfg = DSSConfig(alpha_mode="off", plan_anchor_enabled=1)
    def pa_fn(conn_, s, t, cfg_, stale):
        return {"pred": 350.0, "a": 200, "source": "plan_anchor_gated", "h_plan": 500.0,
                "plan_reliable": True, "gated": True}
    conn = AConn({("day", D): 300, ("mid", D): 200})
    t = datetime(2026, 9, 9, 21, 30, tzinfo=TZ)       # 中班锚点后
    hook = make_t6_hook(plan, pa_cfg, gf, mode="replay",
                        run_tag="pa_rt", snapshot_dir=tmp_path, sink=None,
                        pv_fn=_pv_canned(), a_map={("day", D): 300, ("mid", D): 200},
                        plan_anchor_fn=pa_fn)
    ctx = hook(t, _pool3(t), conn, pa_cfg, _st(t))
    txt = render_frame(ctx)
    assert "[计划锚]" in txt, f"render 缺 [计划锚] 标注: {txt!r}"
    assert "[门控]" in txt, f"render 缺 [门控] 标注: {txt!r}"


def test_plan_anchor_fn_memoizes_per_date():
    """工厂 per-date 懒算 + memoize：同日期 build 一次，换日期重算；predict 拿缓存 tables。"""
    from spike_w3.dashboard import make_plan_anchor_fn
    builds, predicts = [], []
    def fake_build(conn_, cfg_, dates):
        builds.append(tuple(str(d)[:10] for d in dates))
        return {"plan": {}, "share": {}, "p5": {}, "day_act": {}}
    def fake_predict(conn_, s, t, tables, cfg_, stale):
        predicts.append((s.day.isoformat(), tables is not None))
        return {"pred": 1.0, "source": "plan_anchor", "plan_reliable": True, "h_plan": 1.0}
    pa_fn = make_plan_anchor_fn(build_fn=fake_build, predict_fn=fake_predict)
    from datetime import datetime as _dt
    class _S:
        def __init__(self, day, kind="day"): self.day = day; self.kind = kind
    d1 = _dt(2026, 9, 9)
    pa_fn(None, _S(d1.date()), _dt(2026, 9, 9, 21, 30, tzinfo=TZ), object(), False)
    pa_fn(None, _S(d1.date()), _dt(2026, 9, 9, 21, 35, tzinfo=TZ), object(), False)
    assert len(builds) == 1 and builds[0] == ("2026-09-09",)      # 同日期+班种 build 一次
    d2 = _dt(2026, 9, 10)
    pa_fn(None, _S(d2.date()), _dt(2026, 9, 10, 21, 30, tzinfo=TZ), object(), False)
    assert len(builds) == 2 and builds[1] == ("2026-09-10",)       # 换日期重算
    assert len(predicts) == 3                                       # 每次调 predict


def test_build_t6_components_wires_plan_anchor_fn():
    """build_t6_components 开关开 → 传 plan_anchor_fn（非 None）；开关关 → None（零漂移）。"""
    from pathlib import Path
    import os
    src = Path(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                            "spike_w3", "dashboard.py")).read_text(encoding="utf-8")
    i = src.index("def build_t6_components")
    j = src.index("def _w3_03")
    body = src[i:j]
    assert "plan_anchor_fn=" in body                                  # 传给 make_t6_hook
    assert "plan_anchor_enabled" in body                              # 按开关门控


def test_hook_plan_anchor_frame_headline(tmp_path):
    """plan-anchor 开：帧显示 pred.shift 头部 = plan-anchor 值（pred/target/delta）+ plan_source 标注。
    （非 by-vehicle A+hit；N1 target=h_plan；日班不伪装成投影。）"""
    plan = _plan()                                    # total=956
    gf = RawGuard()
    eng = AlertEngine(_engine_plan(), CFG, {"10IS255": "W53"}, guard=_eng_adapter(gf))
    def pa_fn(conn_, s, t, cfg_, stale):
        if s.kind == "mid":
            return {"pred": 350.0, "a": 200, "source": "plan_anchor_gated",
                    "gated": True, "h_plan": 500.0, "plan_reliable": True}
        return {"pred": 450.0, "a": 300, "source": "plan_anchor",
                "gated": False, "h_plan": 450.0, "plan_reliable": True}
    pa_cfg = DSSConfig(alpha_mode="off", plan_anchor_enabled=1)
    conn = AConn({("day", D): 300, ("mid", D): 200})
    t = datetime(2026, 9, 9, 21, 30, tzinfo=TZ)       # 中班活跃
    hook = make_t6_hook(plan, pa_cfg, gf, engine=eng, mode="replay",
                        run_tag="pah", snapshot_dir=tmp_path, sink=None,
                        pv_fn=_pv_canned(), a_map={("day", D): 300, ("mid", D): 200},
                        plan_anchor_fn=pa_fn)
    ctx = hook(t, _pool3(t), conn, pa_cfg, _st(t))
    sh = ctx["pred"]["shift"]
    assert sh["pred"] == 350.0                          # plan-anchor pred（非 A+hit）
    assert sh["target"] == 500.0                        # N1 target=h_plan
    assert sh["delta"] == pytest.approx(-0.30)
    assert sh["plan_source"] == "plan_anchor_gated"     # 标注（不伪装成投影）


def test_hook_plan_anchor_off_frame_zero_drift(tmp_path):
    """plan_anchor_enabled=0：帧显示无 plan_source 键、pred 走原 by-vehicle（零漂移）。"""
    plan = _plan()
    gf = RawGuard()
    eng = AlertEngine(_engine_plan(), CFG, {"10IS255": "W53"}, guard=_eng_adapter(gf))
    def pa_fn(conn_, s, t, cfg_, stale):
        return {"pred": 350.0, "a": 200, "source": "plan_anchor_gated",
                "gated": True, "h_plan": 500.0, "plan_reliable": True}
    conn = AConn({("day", D): 300, ("mid", D): 200})
    t = datetime(2026, 9, 9, 21, 30, tzinfo=TZ)
    hook = make_t6_hook(plan, CFG, gf, engine=eng, mode="replay",   # CFG: 开关关
                        run_tag="pafoff", snapshot_dir=tmp_path, sink=None,
                        pv_fn=_pv_canned(), a_map={("day", D): 300, ("mid", D): 200},
                        plan_anchor_fn=pa_fn)
    ctx = hook(t, _pool3(t), conn, CFG, _st(t))
    sh = ctx["pred"]["shift"]
    assert sh["plan_source"] is None and sh["gated"] is False   # 开关关 → plan_source=None（键恒在，schema 要求）
    assert sh["pred"] != 350.0                            # 非 plan-anchor 值（by-vehicle A+hit）


def test_plan_anchor_fn_cache_keyed_by_kind():
    """B1：工厂缓存按 (date, kind) 键——日班与中班分开构建，中班表在 16:30 后首帧构建（day_act 已封口）。
    修前：缓存按 date 键，日班 04:45 首帧建（day_act≈0 partial），中班 16:30 复用 → H_plan 被放大。"""
    from spike_w3.dashboard import make_plan_anchor_fn
    builds = []
    def fake_build(conn_, cfg_, dates):
        builds.append(tuple(str(d)[:10] for d in dates))
        return {"plan": {}, "share": {}, "p5": {}, "day_act": {}}
    def fake_predict(conn_, s, t, tables, cfg_, stale):
        return {"pred": 1.0, "source": "plan_anchor", "plan_reliable": True, "h_plan": 1.0}
    pa_fn = make_plan_anchor_fn(build_fn=fake_build, predict_fn=fake_predict)
    from datetime import datetime as _dt
    class _S:
        def __init__(self, day, kind): self.day = day; self.kind = kind
    d1 = _dt(2026, 9, 9)
    pa_fn(None, _S(d1.date(), "day"), _dt(2026, 9, 9, 4, 45, tzinfo=TZ), object(), False)
    assert len(builds) == 1                                     # 日班表构建（day_act partial，日班不消费）
    pa_fn(None, _S(d1.date(), "mid"), _dt(2026, 9, 9, 16, 30, tzinfo=TZ), object(), False)
    assert len(builds) == 2                                      # 中班表重新构建（16:30 后，day_act 已封口）
    pa_fn(None, _S(d1.date(), "mid"), _dt(2026, 9, 9, 17, 0, tzinfo=TZ), object(), False)
    assert len(builds) == 2                                      # 中班表缓存复用（同 date+kind 不重建）


def test_main_wires_console_hook_static():
    """main() 源码钉：cfg.console 门 + round_hook 传参（replay 与 wall 两分支）。"""
    from pathlib import Path
    import os
    src = Path(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                            "spike_w3", "01_boot_online.py")).read_text(encoding="utf-8")
    i_main = src.index("def main()")
    body = src[i_main:]
    assert "cfg.console" in body
    assert "build_t6_components" in body
    n_hook = body.count("round_hook=")
    assert n_hook >= 2                               # replay + wall 两分支
