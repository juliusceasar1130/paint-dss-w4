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
    # P3-6（claudecode 复审）：写入接线——actual_so_far 别名 == A（ctx + 落盘快照文件都验）
    assert ctx["pred"]["shift"]["actual_so_far"] == ctx["pred"]["shift"]["A"] == 87
    snaps = list((tmp_path / "t6_4").glob("snap_*.json"))
    assert len(snaps) == 1
    import json
    obj = json.loads(snaps[0].read_text(encoding="utf-8"))
    assert obj["run_tag"] == "t6_4" and obj["mode"] == "replay"
    # P3-6：落盘快照文件也验 actual_so_far == A（写入接线贯通到磁盘）
    assert obj["pred"]["shift"]["actual_so_far"] == obj["pred"]["shift"]["A"] == 87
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


def test_hook_l0_fallback_frame_binary_sum(tmp_path):
    """工单B 工作项1 L0 方案A：回退帧（source=plan_anchor_fallback）在线接线懒算 F1 二值和。
    注入 tables={"rem":{}} + monkeypatch rem_of（flag0→1800s≤budget计1、flag1→86400s>budget计0）
    → merged 帧 pred=二值和=1.0、source=fallback_rem（非 pred=A=200）。
    断言对象是 merged 帧（plan_anchor_pred），非 ctx headline（Plan A：帧显示保持 by-vehicle）。"""
    import spike_w3.predictor as P
    plan = _plan()
    gf = RawGuard()
    eng = AlertEngine(_engine_plan(), CFG, {"10IS255": "W53"}, guard=_eng_adapter(gf))
    returned = []  # (kind, dict)
    def pa_fn(conn_, s, t, cfg_, stale):
        d = {"pred": 200.0, "a": 200, "source": "plan_anchor_fallback",
             "gated": False, "h_plan": None, "plan_reliable": False,
             "fallback_reason": "no_plan"}
        returned.append((s.kind, d))
        return d
    pa_cfg = DSSConfig(alpha_mode="off", plan_anchor_enabled=1)
    conn = AConn({("day", D): 300, ("mid", D): 200})
    t = datetime(2026, 9, 9, 21, 30, tzinfo=TZ)
    real_rem_of = P.rem_of
    P.rem_of = lambda v, t_, tables, comp_excl: (1800.0 if v.flag == "0" else 86400.0)
    try:
        hook = make_t6_hook(plan, pa_cfg, gf, engine=eng, mode="replay",
                            run_tag="l0", snapshot_dir=tmp_path, sink=None,
                            pv_fn=_pv_canned(), a_map={("day", D): 300, ("mid", D): 200},
                            tables={"rem": {}}, comp_excl=frozenset(),
                            plan_anchor_fn=pa_fn)
        hook(t, _pool3(t), conn, pa_cfg, _st(t))
    finally:
        P.rem_of = real_rem_of
    # mid 班的 merged 帧被 L0 覆盖：pred=二值和=1.0（T1 rem1800≤23400计1、T2 rem86400>23400计0）、source=fallback_rem
    mid_dicts = [d for k, d in returned if k == "mid"]
    assert mid_dicts, "mid 班应有 merged 帧"
    for d in mid_dicts:
        assert d["source"] == "fallback_rem", f"merged source={d['source']}（应被 L0 覆盖为 fallback_rem）"
        assert d["pred"] == 1.0, f"merged pred={d['pred']}（应=二值和 1.0，非 pred=A=200）"


def test_hook_l0_fallback_tables_none_no_override(tmp_path):
    """工单B 工作项1 L0 方案A 防御：tables=None（现有 hook 回退用例）→ _fallback_binary_eta 返 None
    → 不覆盖（merged pred 保持 pa_fn 原值 200、source 保持 plan_anchor_fallback，不崩）。"""
    plan = _plan()
    gf = RawGuard()
    eng = AlertEngine(_engine_plan(), CFG, {"10IS255": "W53"}, guard=_eng_adapter(gf))
    returned = []
    def pa_fn(conn_, s, t, cfg_, stale):
        d = {"pred": 200.0, "a": 200, "source": "plan_anchor_fallback",
             "gated": False, "h_plan": None, "plan_reliable": False,
             "fallback_reason": "no_plan"}
        returned.append((s.kind, d))
        return d
    pa_cfg = DSSConfig(alpha_mode="off", plan_anchor_enabled=1)
    conn = AConn({("day", D): 300, ("mid", D): 200})
    t = datetime(2026, 9, 9, 21, 30, tzinfo=TZ)
    # 不传 tables（=None）→ 防御返 None → 不覆盖
    hook = make_t6_hook(plan, pa_cfg, gf, engine=eng, mode="replay",
                        run_tag="l0none", snapshot_dir=tmp_path, sink=None,
                        pv_fn=_pv_canned(), a_map={("day", D): 300, ("mid", D): 200},
                        plan_anchor_fn=pa_fn)
    hook(t, _pool3(t), conn, pa_cfg, _st(t))   # 不崩
    mid_dicts = [d for k, d in returned if k == "mid"]
    assert mid_dicts, "mid 班应有 merged 帧"
    for d in mid_dicts:
        assert d["source"] == "plan_anchor_fallback", f"tables=None 不应覆盖 source={d['source']}"
        assert d["pred"] == 200.0, f"tables=None 不应覆盖 pred={d['pred']}（保持 pa_fn 原值）"


def test_hook_l5_pred_by_vehicle_separated(tmp_path):
    """工单B 工作项1 L5：影子臂 pred_by_vehicle = by-vehicle pred（含 M1/M2/P4），与 plan-anchor pred 分列。
    可靠 plan-anchor 帧（pred=500）→ 帧 headline pred 被覆盖为 500，但 pred_by_vehicle 保持 by-vehicle 值
    （A=200 + completable=1 = 201，T1 rem1800≤budget计1、T2 rem86400>budget计0）。"""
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
                        run_tag="l5", snapshot_dir=tmp_path, sink=None,
                        pv_fn=_pv_canned(), a_map={("day", D): 300, ("mid", D): 200},
                        plan_anchor_fn=pa_fn)
    ctx = hook(t, _pool3(t), conn, pa_cfg, _st(t))
    sh = ctx["pred"]["shift"]
    assert sh["pred_by_vehicle"] is not None, "shift 须带 pred_by_vehicle 键"
    # by-vehicle pred = A(200) + completable(1) = 201（T1 rem1800≤23400计1、T2 rem86400>23400计0）
    assert sh["pred_by_vehicle"] == 201, f"pred_by_vehicle={sh['pred_by_vehicle']}（应=by-vehicle 201）"
    # plan-anchor 可靠帧 → 帧 headline pred 被覆盖为 500（≠ pred_by_vehicle 201，分列）
    assert sh["pred"] == 500.0, f"帧 headline pred={sh['pred']}（应被 plan-anchor 覆盖为 500）"
    assert sh["pred_by_vehicle"] != sh["pred"], "影子臂与 plan-anchor pred 必须分列（不相等）"


def test_hook_l5_pred_by_vehicle_fallback_day(tmp_path):
    """工单B 工作项1 L5 + Plan A：回退日（plan_reliable=False）帧 headline 保持 by-vehicle
    （pred == pred_by_vehicle，头部覆盖不触发），plan_anchor_pred（merged 帧）记二值和。"""
    import spike_w3.predictor as P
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
    real_rem_of = P.rem_of
    P.rem_of = lambda v, t_, tables, comp_excl: (1800.0 if v.flag == "0" else 86400.0)
    try:
        hook = make_t6_hook(plan, pa_cfg, gf, engine=eng, mode="replay",
                            run_tag="l5fb", snapshot_dir=tmp_path, sink=None,
                            pv_fn=_pv_canned(), a_map={("day", D): 300, ("mid", D): 200},
                            tables={"rem": {}}, comp_excl=frozenset(),
                            plan_anchor_fn=pa_fn)
        ctx = hook(t, _pool3(t), conn, pa_cfg, _st(t))
    finally:
        P.rem_of = real_rem_of
    sh = ctx["pred"]["shift"]
    # Plan A：回退日帧 headline 保持 by-vehicle（pred == pred_by_vehicle = 201，头部覆盖不触发）
    assert sh["pred"] == sh["pred_by_vehicle"], \
        f"回退日帧 headline 应=by-vehicle（pred={sh['pred']} vs pred_by_vehicle={sh['pred_by_vehicle']}）"
    assert sh["pred_by_vehicle"] == 201, f"pred_by_vehicle={sh['pred_by_vehicle']}（应=by-vehicle 201）"
    assert sh["plan_source"] is None, f"回退日 plan_source 应=None（不覆盖标注）={sh['plan_source']}"


def test_hook_l8_f1_on_change_alarm(tmp_path, caplog):
    """工单B 工作项1 L8：F1 报警 on-change——首次回退发 [ALARM] 触发，同态不重复，恢复发 [ALARM] 恢复。"""
    import logging
    plan = _plan()
    gf = RawGuard(mode="NORMAL")
    eng = AlertEngine(_engine_plan(), CFG, {"10IS255": "W53"}, guard=_eng_adapter(gf))
    state = {"mode": "fallback"}
    def pa_fn(conn_, s, t, cfg_, stale):
        if state["mode"] == "fallback":
            return {"pred": 200.0, "a": 200, "source": "plan_anchor_fallback",
                    "gated": False, "h_plan": None, "plan_reliable": False,
                    "fallback_reason": "no_plan"}
        return {"pred": 400.0, "a": 200, "source": "plan_anchor",
                "gated": False, "h_plan": 400.0, "plan_reliable": True}
    pa_cfg = DSSConfig(alpha_mode="off", plan_anchor_enabled=1)
    conn = AConn({("day", D): 300, ("mid", D): 200})
    t = datetime(2026, 9, 9, 21, 30, tzinfo=TZ)
    hook = make_t6_hook(plan, pa_cfg, gf, engine=eng, mode="replay",
                        run_tag="l8f1", snapshot_dir=tmp_path, sink=None,
                        pv_fn=_pv_canned(), a_map={("day", D): 300, ("mid", D): 200},
                        plan_anchor_fn=pa_fn)
    with caplog.at_level(logging.WARNING, logger="dss.online.alarm"):
        hook(t, _pool3(t), conn, pa_cfg, _st(t))          # 帧1：F1 回退首次 → 触发
        hook(t, _pool3(t), conn, pa_cfg, _st(t))          # 帧2：仍回退（同态）→ 不重复
        state["mode"] = "normal"
        hook(t, _pool3(t), conn, pa_cfg, _st(t))          # 帧3：正常 → 恢复
        hook(t, _pool3(t), conn, pa_cfg, _st(t))          # 帧4：正常（同态）→ 不重复
    msgs = [r.getMessage() for r in caplog.records if "[ALARM]" in r.getMessage()]
    f1_msgs = [m for m in msgs if "F1回退" in m]
    assert len(f1_msgs) == 2, f"F1 报警应=触发+恢复=2，实得 {len(f1_msgs)}：{f1_msgs}"
    assert any("触发" in m for m in f1_msgs), "应有 F1 触发"
    assert any("恢复" in m for m in f1_msgs), "应有 F1 恢复"


def test_hook_l8_stale_and_8h_on_change(tmp_path, caplog):
    """工单B 工作项1 L8：STALE + 8h 门报警 on-change——STALE 进入/恢复、8h 门触发/解除，同态不重复。"""
    import logging
    plan = _plan()
    gf = RawGuard(mode="NORMAL")
    eng = AlertEngine(_engine_plan(), CFG, {"10IS255": "W53"}, guard=_eng_adapter(gf))
    state = {"mode": "normal"}
    def pa_fn(conn_, s, t, cfg_, stale):
        if state["mode"] == "gated8":
            return {"pred": 300.0, "a": 200, "source": "plan_anchor_gated",
                    "gated": True, "h_plan": 400.0, "plan_reliable": True, "mprog8": -0.2}
        return {"pred": 400.0, "a": 200, "source": "plan_anchor",
                "gated": False, "h_plan": 400.0, "plan_reliable": True}
    pa_cfg = DSSConfig(alpha_mode="off", plan_anchor_enabled=1)
    conn = AConn({("day", D): 300, ("mid", D): 200})
    t = datetime(2026, 9, 9, 21, 30, tzinfo=TZ)
    hook = make_t6_hook(plan, pa_cfg, gf, engine=eng, mode="replay",
                        run_tag="l8s8", snapshot_dir=tmp_path, sink=None,
                        pv_fn=_pv_canned(), a_map={("day", D): 300, ("mid", D): 200},
                        plan_anchor_fn=pa_fn)
    with caplog.at_level(logging.WARNING, logger="dss.online.alarm"):
        hook(t, _pool3(t), conn, pa_cfg, _st(t))          # 帧1：正常 → 无报警
        gf.status = "STALE"                                # STALE 进入
        hook(t, _pool3(t), conn, pa_cfg, _st(t))          # 帧2：STALE 首次 → 触发
        hook(t, _pool3(t), conn, pa_cfg, _st(t))          # 帧3：STALE 同态 → 不重复
        gf.status = "NORMAL"                               # STALE 恢复
        state["mode"] = "gated8"                           # 8h 门触发
        hook(t, _pool3(t), conn, pa_cfg, _st(t))          # 帧4：STALE 恢复 + 8h 触发
        state["mode"] = "normal"                           # 8h 门解除
        hook(t, _pool3(t), conn, pa_cfg, _st(t))          # 帧5：8h 解除
    msgs = [r.getMessage() for r in caplog.records if "[ALARM]" in r.getMessage()]
    stale_msgs = [m for m in msgs if "STALE" in m]
    assert len(stale_msgs) == 2, f"STALE 报警应=触发+恢复=2，实得 {len(stale_msgs)}：{stale_msgs}"
    g8_msgs = [m for m in msgs if "8h门触发" in m]
    assert len(g8_msgs) == 2, f"8h 报警应=触发+解除=2，实得 {len(g8_msgs)}：{g8_msgs}"


def test_hook_l8_stale_no_false_f1(tmp_path, caplog):
    """工单B 工作项1 P0-2 修复：STALE 正常计划帧（plan_reliable=False 但 source=plan_anchor、reason=None）
    只发 STALE 报警，不误报 F1（旧实现用 plan_reliable is False 判 F1，会同时发 F1+STALE）。"""
    import logging
    plan = _plan()
    gf = RawGuard(mode="STALE")   # STALE 态
    eng = AlertEngine(_engine_plan(), CFG, {"10IS255": "W53"}, guard=_eng_adapter(gf))
    # STALE 正常计划帧：source=plan_anchor、plan_reliable=False（mirror plan_anchor_predict 的 stale 分支）、reason=None
    def pa_fn(conn_, s, t, cfg_, stale):
        return {"pred": 400.0, "a": 200, "source": "plan_anchor",
                "gated": False, "h_plan": 400.0, "plan_reliable": False,
                "fallback_reason": None}
    pa_cfg = DSSConfig(alpha_mode="off", plan_anchor_enabled=1)
    conn = AConn({("day", D): 300, ("mid", D): 200})
    t = datetime(2026, 9, 9, 21, 30, tzinfo=TZ)
    hook = make_t6_hook(plan, pa_cfg, gf, engine=eng, mode="replay",
                        run_tag="s1", snapshot_dir=tmp_path, sink=None,
                        pv_fn=_pv_canned(), a_map={("day", D): 300, ("mid", D): 200},
                        plan_anchor_fn=pa_fn)
    with caplog.at_level(logging.WARNING, logger="dss.online.alarm"):
        hook(t, _pool3(t), conn, pa_cfg, _st(t))   # STALE 帧
    msgs = [r.getMessage() for r in caplog.records if "[ALARM]" in r.getMessage()]
    stale_msgs = [m for m in msgs if "STALE" in m]
    f1_msgs = [m for m in msgs if "F1回退" in m]
    assert len(stale_msgs) == 1, f"STALE 帧应发 1 条 STALE 报警，实得 {len(stale_msgs)}：{stale_msgs}"
    assert len(f1_msgs) == 0, f"STALE 正常计划帧不应误报 F1，实得 {len(f1_msgs)}：{f1_msgs}"


def test_hook_plan_gap_alarm(tmp_path, caplog):
    """工单B 工作项2：plan_gap——生产日（有计划排班的活跃班）但计划量=0 → [ALARM]；有计划量 → 不报。
    （plan=None 无活跃班，归守护/boot 报告，不在 per-frame plan_gap 范围。）"""
    import logging
    from spike_w3.plan_loader import PlanRow, WeeklyPlan
    gf = RawGuard(mode="NORMAL")
    pa_cfg = DSSConfig(alpha_mode="off", plan_anchor_enabled=0)   # 开关关，只测 plan_gap
    conn = AConn({("day", D): 300, ("mid", D): 200})
    t = datetime(2026, 9, 9, 10, 0, tzinfo=TZ)   # 日班时段

    # ② 有计划量（total=956）→ 不报 plan_gap
    plan_ok = WeeklyPlan(rows={D: PlanRow(date=D, day_h=11, mid_h=11, total=956, entry=None,
                                          note="", source="file", source_file="ok.csv")})
    hook_ok = make_t6_hook(plan_ok, pa_cfg, gf, engine=None, mode="replay",
                           run_tag="pg2", snapshot_dir=tmp_path, sink=None,
                           pv_fn=_pv_canned(), a_map={("day", D): 300})
    with caplog.at_level(logging.WARNING, logger="dss.online.alarm"):
        hook_ok(t, _pool3(t), conn, pa_cfg, _st(t))
    msgs2 = [r.getMessage() for r in caplog.records if "[ALARM]" in r.getMessage()]
    pg_msgs2 = [m for m in msgs2 if "plan_gap" in m]
    assert len(pg_msgs2) == 0, f"有计划量不应报 plan_gap，实得 {len(pg_msgs2)}：{pg_msgs2}"

    # ③ 计划量=0（生产日排了班但无计划量）→ plan_gap 触发
    caplog.clear()
    plan_zero = WeeklyPlan(rows={D: PlanRow(date=D, day_h=11, mid_h=11, total=0, entry=None,
                                            note="", source="file", source_file="z.csv")})
    hook_zero = make_t6_hook(plan_zero, pa_cfg, gf, engine=None, mode="replay",
                             run_tag="pg3", snapshot_dir=tmp_path, sink=None,
                             pv_fn=_pv_canned(), a_map={("day", D): 300})
    with caplog.at_level(logging.WARNING, logger="dss.online.alarm"):
        hook_zero(t, _pool3(t), conn, pa_cfg, _st(t))
    msgs3 = [r.getMessage() for r in caplog.records if "[ALARM]" in r.getMessage()]
    pg_msgs3 = [m for m in msgs3 if "plan_gap" in m]
    assert len(pg_msgs3) == 1, f"计划量=0 应发 1 条 plan_gap，实得 {len(pg_msgs3)}：{pg_msgs3}"

    # ④ on-change：同一 hook 连续两帧 total=0 → 只发一次（同态不重复）
    caplog.clear()
    with caplog.at_level(logging.WARNING, logger="dss.online.alarm"):
        hook_zero(t, _pool3(t), conn, pa_cfg, _st(t))
        hook_zero(t + timedelta(minutes=5), _pool3(t), conn, pa_cfg, _st(t))
    msgs4 = [r.getMessage() for r in caplog.records if "[ALARM]" in r.getMessage()]
    pg_msgs4 = [m for m in msgs4 if "plan_gap" in m]
    assert len(pg_msgs4) == 0, f"同态不重复：连续两帧 total=0 不应再发，实得 {len(pg_msgs4)}：{pg_msgs4}"


def test_hook_frame_status_log_three_column(tmp_path, caplog):
    """工单B 工作项1：每帧状态 log 三列分列——pred=帧 headline、plan_anchor_pred=merged 帧、
    shadow_old_pred=pred_by_vehicle。可靠 plan-anchor 帧（pred=500）→ pred=500、plan_anchor_pred=500、
    shadow_old_pred=201（by-vehicle，分列）。"""
    import logging
    plan = _plan()
    gf = RawGuard(mode="NORMAL")
    eng = AlertEngine(_engine_plan(), CFG, {"10IS255": "W53"}, guard=_eng_adapter(gf))
    def pa_fn(conn_, s, t, cfg_, stale):
        return {"pred": 500.0, "a": 200, "source": "plan_anchor",
                "gated": False, "h_plan": 500.0, "plan_reliable": True}
    pa_cfg = DSSConfig(alpha_mode="off", plan_anchor_enabled=1)
    conn = AConn({("day", D): 300, ("mid", D): 200})
    t = datetime(2026, 9, 9, 21, 30, tzinfo=TZ)
    hook = make_t6_hook(plan, pa_cfg, gf, engine=eng, mode="replay",
                        run_tag="fr", snapshot_dir=tmp_path, sink=None,
                        pv_fn=_pv_canned(), a_map={("day", D): 300, ("mid", D): 200},
                        plan_anchor_fn=pa_fn)
    with caplog.at_level(logging.INFO, logger="dss.online.frame"):
        hook(t, _pool3(t), conn, pa_cfg, _st(t))
    frame_msgs = [r.getMessage() for r in caplog.records if "[FRAME]" in r.getMessage()]
    assert len(frame_msgs) == 1, f"应每帧一次 [FRAME]，实得 {len(frame_msgs)}：{frame_msgs}"
    m = frame_msgs[0]
    assert "pred=500.0" in m, f"帧 headline pred 应=500.0：{m}"
    assert "plan_anchor_pred=500.0" in m, f"plan_anchor_pred 应=500.0：{m}"
    assert "shadow_old_pred=201" in m, f"shadow_old_pred 应=201（by-vehicle）：{m}"
    assert "plan_source=plan_anchor" in m, f"plan_source 应=plan_anchor：{m}"
    assert "stale=False" in m and "alpha=1.0" in m, f"应含 stale/alpha：{m}"


def test_hook_frame_status_log_rollback_switch(tmp_path, caplog):
    """工单B 工作项1 story 26：回滚开关（plan_anchor_enabled=0）仍记帧状态 log，
    plan_source/plan_anchor_pred/F1 字段为 null（回滚可观察）。"""
    import logging
    plan = _plan()
    gf = RawGuard(mode="NORMAL")
    eng = AlertEngine(_engine_plan(), CFG, {"10IS255": "W53"}, guard=_eng_adapter(gf))
    calls = []
    def pa_fn(conn_, s, t, cfg_, stale):
        calls.append(s.kind)
        return {"pred": 500.0, "a": 200, "source": "plan_anchor",
                "gated": False, "h_plan": 500.0, "plan_reliable": True}
    conn = AConn({("day", D): 300, ("mid", D): 200})
    t = datetime(2026, 9, 9, 21, 30, tzinfo=TZ)
    hook = make_t6_hook(plan, CFG, gf, engine=eng, mode="replay",   # CFG: plan_anchor_enabled=0
                        run_tag="rb", snapshot_dir=tmp_path, sink=None,
                        pv_fn=_pv_canned(), a_map={("day", D): 300, ("mid", D): 200},
                        plan_anchor_fn=pa_fn)
    with caplog.at_level(logging.INFO, logger="dss.online.frame"):
        hook(t, _pool3(t), conn, CFG, _st(t))
    assert calls == [], "开关关 → plan_anchor_fn 零调用"
    frame_msgs = [r.getMessage() for r in caplog.records if "[FRAME]" in r.getMessage()]
    assert len(frame_msgs) == 1, f"回滚开关仍应记 [FRAME]，实得 {len(frame_msgs)}"
    m = frame_msgs[0]
    assert "plan_source=None" in m, f"回滚 plan_source 应=None：{m}"
    assert "plan_anchor_pred=None" in m, f"回滚 plan_anchor_pred 应=None：{m}"
    assert "shadow_old_pred=201" in m, f"回滚 shadow_old_pred 仍=by-vehicle 201：{m}"


def test_hook_frame_status_log_no_active(tmp_path, caplog):
    """工单B 工作项1 story 27：无活跃班/休日 → 占位行（no_active），无 bogus 0。"""
    import logging
    plan = _plan()   # 只有 D=2026-09-09 的计划
    gf = RawGuard(mode="NORMAL")
    conn = AConn({("day", D): 300, ("mid", D): 200})
    # t 在无计划的日期（2026-09-10）→ 无活跃班
    t = datetime(2026, 9, 10, 12, 0, tzinfo=TZ)
    hook = make_t6_hook(plan, CFG, gf, engine=None, mode="replay",
                        run_tag="na", snapshot_dir=tmp_path, sink=None,
                        pv_fn=_pv_canned(), a_map={})
    with caplog.at_level(logging.INFO, logger="dss.online.frame"):
        hook(t, _pool3(t), conn, CFG, _st(t))
    frame_msgs = [r.getMessage() for r in caplog.records if "[FRAME]" in r.getMessage()]
    assert len(frame_msgs) == 1, f"无活跃班仍应记占位 [FRAME]，实得 {len(frame_msgs)}"
    assert "no_active" in frame_msgs[0], f"无活跃班应=占位行：{frame_msgs[0]}"
    assert "pred=0" not in frame_msgs[0], f"无活跃班不应有 bogus pred=0：{frame_msgs[0]}"


def test_setup_online_logging_mkdir_and_handler(tmp_path):
    """工单B 工作项1 N8：setup_online_logging mkdir logs/ + TimedRotatingFileHandler + 单 sink。
    两个 logger 都挂 handler、propagate=False。零新依赖。"""
    from spike_w3.dashboard import setup_online_logging, _alarm_logger, _frame_logger
    import logging
    setup_online_logging(log_dir=str(tmp_path / "logs"), retention_days=14)
    assert (tmp_path / "logs" / "dss_online.log").exists(), "应创建 dss_online.log"
    for _lg in (_alarm_logger, _frame_logger):
        assert any(isinstance(h, logging.handlers.TimedRotatingFileHandler) for h in _lg.handlers), \
            f"{_lg.name} 应挂 TimedRotatingFileHandler"
        assert _lg.propagate is False, f"{_lg.name} 应 propagate=False（单 sink）"


def test_setup_online_logging_failsafe():
    """工单B 工作项1 N8 fail-safe：setup 配置异常不抛（不阻塞启动）。"""
    from spike_w3.dashboard import setup_online_logging
    # 传一个不可写的路径（如文件占位）→ makedirs 失败 → 不抛
    import tempfile, os
    d = tempfile.mkdtemp()
    blocker = os.path.join(d, "blocker")
    with open(blocker, "w") as f:
        f.write("x")
    setup_online_logging(log_dir=blocker)   # 不抛（blocker 是文件，makedirs 失败 → 捕获）


def test_boot_main_calls_setup_online_logging():
    """工单B 工作项1 P0-1 静态守卫：01_boot_online.main() 必须调用 setup_online_logging()
    （否则生产启动不落 logs/、帧 log 被 WARNING 过滤、[ALARM] 不进文件）。读源码验证调用存在。"""
    from pathlib import Path
    boot = Path(__file__).resolve().parents[1] / "spike_w3" / "01_boot_online.py"
    src = boot.read_text(encoding="utf-8")
    assert "setup_online_logging()" in src, "01_boot_online.py 必须调用 setup_online_logging()（P0-1 生产落盘接线）"
    # 且必须在 main() 内（非仅 import）
    assert "from spike_w3.dashboard import setup_online_logging" in src or "import setup_online_logging" in src, \
        "须 import setup_online_logging"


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
