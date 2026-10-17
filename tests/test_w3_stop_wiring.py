# -*- coding: utf-8 -*-
"""W5-P1 票4 M1 停工钳制：在线 + 回放接线 · 帧显示 · 快照 schema 同步。

全离线：不连库（记录型 predict_fn / 合成 exits 字典 / RawGuard / 注入 pv_fn）。
- stop_line：三态 + 名义措辞（票4 定案：在线帧与回放报告共用同一行，操作员可复核
  「为什么这次用 02:00/04:00」）；
- stop_source_of：来源派生单一事实源（predict 与在线帧共用，不双写）；
- 回放：锚点 predict 收 stop_map + recent_flow（近 30min 出口计数，与 α 观察同口径
  _count_exits_in）+ stale（guard STALE 冻结覆盖），off/on 两臂同参（Phase 0 α
  接线缺口不重蹈）；render_report 渲染停工截止 + 来源行（正常夜=学习默认 /
  追赶夜=实时覆盖 / 漂移=告警行 / 日班=名义班末）；
- 在线：make_t6_hook 传 stop_map → 帧 pred 用 stop_cut 作 scope_end（池三分同换），
  shift payload 加 stop_cut_hm/stop_source/stop_recent_p99_hm/stop_drift（快照可审计），
  render_frame 加停工截止行；快照 _SHIFT_KEYS 严格键集同步（test_w3_snapshot 夹具）。
不碰 a_of / 计划目标 / AlphaTracker / obs_window / build_takt_baseline /
build_stop_baseline 内部逻辑（只调用，不改）。
"""
from __future__ import annotations

import importlib.util
import sys
from datetime import date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from spike_w3.common import DSSConfig, Shift
from spike_w3.dashboard import build_frame_ctx, make_t6_hook, render_frame
from spike_w3.predictor import AlphaTracker
from spike_w3.plan_loader import PlanRow, WeeklyPlan
from spike_w3.stream_pipeline import VehicleState

TZ = ZoneInfo("Asia/Shanghai")
D = date(2026, 9, 9)          # KW37 周三 11h/11h（在线测试计划日）
CFG = DSSConfig()

MID_ATTR_0908 = datetime(2026, 9, 8, 16, 30, tzinfo=TZ)   # 回放合成中班开班
MID_ANCHOR_0908 = datetime(2026, 9, 8, 21, 30, tzinfo=TZ)  # 回放 G2 锚点 21:30（5h）
T_ONLINE = datetime(2026, 9, 9, 21, 30, tzinfo=TZ)         # 在线：09-09 中班 5h 锚点
STOP_0200 = datetime(2026, 9, 10, 2, 0, tzinfo=TZ)         # 学习停工 02:00（次日）
END_0400 = datetime(2026, 9, 10, 4, 0, tzinfo=TZ)          # 名义班末 04:00（次日）


def _mid_shift(day=date(2026, 9, 8)):
    """回放合成中班（16:30 开班 → 次日 04:00 名义班末，11.5h 窗）。"""
    attr = datetime.combine(day, time(16, 30), tzinfo=TZ)
    return Shift(kind="mid", day=day, work_start=attr,
                 attr_start=attr, end=attr + timedelta(hours=11, minutes=30),
                 type="11h")


def _stop_map(drift=False, recent_p99_sec=33960.0):
    """stop_map 五元组契约（票1/票2 共享）：(stop_sec, n, source, recent_p99_sec, is_drift)。
    相对开班 16:30 流逝：stop_sec=34200s → 学习停工 02:00（次日）；
    recent_p99_sec=33960s → 近 4 周 P99=01:56。"""
    return {("mid", "11h"): (34200.0, 50, "direct", recent_p99_sec, drift)}


def _load_m9():
    p = Path(__file__).resolve().parent.parent / "spike_w3" / "02_shadow_replay.py"
    name = "w3_shadow_replay_wiring"
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, p)
    m = importlib.util.module_from_spec(spec)
    sys.modules[name] = m
    spec.loader.exec_module(m)
    return m


# ---------------------------------------------------------------------------
# stop_line（票4 帧显示措辞：正常夜 / 追赶夜 / 漂移 / 名义）
# ---------------------------------------------------------------------------

def test_stop_line_three_states_and_nominal():
    from spike_w3.predictor import stop_line

    # 正常夜：学习默认 + 近 4 周 P99 + 无实时覆盖
    assert stop_line("02:00", "learned_default", "01:56", False) == \
        "停工截止=02:00（学习默认，近4周P99=01:56，无实时覆盖）"
    # 漂移夜：学习默认 + ⚠ 告警行（差>30min，建议人工复核）
    assert stop_line("02:00", "learned_default", "02:40", True) == \
        "停工截止=02:00（学习默认）⚠ 近4周P99=02:40，差>30min，建议人工复核"
    # 追赶夜：实时覆盖（XX:XX 仍有下线流水，线未停）
    assert stop_line("04:00", "realtime_override", None, False, flow_at_hm="02:30") == \
        "停工截止=04:00（实时覆盖：02:30 仍有下线流水，线未停）"
    # 名义班末：stop_map=None / 无条目 / 日班硬守卫（未钳制）
    assert stop_line("16:30", "nominal_end", None, False) == \
        "停工截止=16:30（名义班末，未钳制）"
    # 近 4 周无样本哨兵（recent_p99_hm=None）→ 显示 —
    assert stop_line("02:00", "learned_default", None, False) == \
        "停工截止=02:00（学习默认，近4周P99=—，无实时覆盖）"


# ---------------------------------------------------------------------------
# stop_source_of（来源派生单一事实源：predict 与在线帧共用）
# ---------------------------------------------------------------------------

def test_stop_source_of_states():
    from spike_w3.predictor import stop_source_of

    s = _mid_shift()
    smap = _stop_map()
    t_after = datetime(2026, 9, 9, 2, 30, tzinfo=TZ)      # > 学习停工 02:00
    # 正常夜（t≤学习停工 02:00）→ 学习默认
    assert stop_source_of(s, MID_ANCHOR_0908, 0, smap, False) == "learned_default"
    # 追赶夜（t>学习停工 且有流水 且非 STALE）→ 实时覆盖
    assert stop_source_of(s, t_after, 5, smap, False) == "realtime_override"
    # PF 夜（无流水）→ 不覆盖，回退学习默认
    assert stop_source_of(s, t_after, 0, smap, False) == "learned_default"
    # STALE（guard 冻结流水）→ 冻结覆盖，回退学习默认
    assert stop_source_of(s, t_after, 5, smap, True) == "learned_default"
    # 未钳制：日班硬守卫 / stop_map=None / 该型无条目
    day = Shift(kind="day", day=D, work_start=datetime(2026, 9, 9, 5, 0, tzinfo=TZ),
                attr_start=datetime(2026, 9, 9, 4, 45, tzinfo=TZ),
                end=datetime(2026, 9, 9, 16, 30, tzinfo=TZ), type="11h")
    assert stop_source_of(day, datetime(2026, 9, 9, 10, 0, tzinfo=TZ), 5, smap, False) \
        == "nominal_end"
    assert stop_source_of(s, MID_ANCHOR_0908, 0, None, False) == "nominal_end"
    assert stop_source_of(s, MID_ANCHOR_0908, 0, {}, False) == "nominal_end"
    assert stop_source_of(s, MID_ANCHOR_0908, 0,
                          {("mid", "8h"): (16200.0, 50, "direct", 15960.0, False)},
                          False) == "nominal_end"


# ---------------------------------------------------------------------------
# 回放接线：锚点 predict 收 stop_map + recent_flow + stale（off/on 同参）
# ---------------------------------------------------------------------------

class FakeGuard:
    def __init__(self, status="NORMAL"):
        self.status = status


def _exits(t):
    """合成出口字典：2 车近 30min 内出口、1 车 1h 前（窗外）。epoch 浮点。"""
    ep = t.timestamp()
    return {"78202X1": [ep - 600.0], "78202X2": [ep - 900.0], "78202X3": [ep - 3600.0]}


def test_replay_anchor_wiring_passes_stop_args():
    m = _load_m9()
    s = _mid_shift()
    smap = _stop_map()
    tracker = AlphaTracker(baseline={("mid", "11h"): (5.0, 30, "direct")})
    calls = []

    def rec_predict(conn, pool, shift, t, tables, comp_excl, cfg, alpha=1.0,
                    stop_map=None, recent_flow=0, stale=False, cap_map=None,
                    hourly_profile=None, nominal_takt=None):
        calls.append({"alpha": alpha, "stop_map": stop_map,
                      "recent_flow": recent_flow, "stale": stale, "t": t})
        return {"pred": 30, "stop_cut": shift.end, "stop_source": "nominal_end",
                "cap_bound": False, "cap_rate": None, "by_vehicle": []}

    # NORMAL：recent_flow = 近 30min 出口计数 = 2（X3 在 1h 前窗外）；stale=False
    res = m.run_anchor_predict(rec_predict, None, None, s, MID_ANCHOR_0908, {},
                               frozenset(), CFG, tracker, smap, None,
                               _exits(MID_ANCHOR_0908), FakeGuard())
    assert res["recent_flow"] == 2 and res["stale"] is False
    assert len(calls) == 2 and calls[0]["alpha"] == 1.0      # off 臂
    assert calls[1]["alpha"] == tracker.alpha()             # on 臂
    for c in calls:                                         # 两臂同参（不重蹈 α 接线缺口）
        assert c["stop_map"] is smap
        assert c["recent_flow"] == 2 and c["stale"] is False

    # STALE：guard 冻结 → stale=True（覆盖判定冻结，回退学习默认）
    calls.clear()
    m.run_anchor_predict(rec_predict, None, None, s, MID_ANCHOR_0908, {}, frozenset(),
                         CFG, tracker, smap, None, _exits(MID_ANCHOR_0908),
                         FakeGuard("STALE"))
    assert len(calls) == 2 and all(c["stale"] is True for c in calls)

    # stop_map=None（不传）→ 原逻辑（predict 侧 stop_map=None 向后兼容）
    calls.clear()
    m.run_anchor_predict(rec_predict, None, None, s, MID_ANCHOR_0908, {}, frozenset(),
                         CFG, tracker, None, None, _exits(MID_ANCHOR_0908), FakeGuard())
    assert len(calls) == 2 and all(c["stop_map"] is None for c in calls)


# ---------------------------------------------------------------------------
# 回放报告：render_report 渲染停工截止 + 来源行（三态 + 名义）
# ---------------------------------------------------------------------------

def _m9_ctx(m, shifts_spec):
    """合成 M9 ctx（一窗多班次，四态各一班）：static/rolling/gates/rows 全形状。"""
    static, rolling, ext_shifts = {}, {}, {}
    rows = []
    for sid, kind, type_, stop in shifts_spec:
        actual = 600
        pred = {h: actual for h in (3, 4, 5, 6)}
        static[sid] = {"kind": kind, "type": type_, "actual": actual,
                       "pred": dict(pred),
                       "A": {h: actual // 2 for h in (3, 4, 5, 6)},
                       "inproc": {h: 100 for h in (3, 4, 5, 6)},
                       "no_eta": {h: 5 for h in (3, 4, 5, 6)},
                       "clip_pred": {5: actual - 4} if kind == "mid" else {}}
        rolling[sid] = {"kind": kind, "pred_off": dict(pred), "pred_on": dict(pred),
                        "alpha": {h: 1.0 for h in (3, 4, 5, 6)},
                        "inproc_5h": set(), "stop": stop}
        rows.append({"shift_id": sid, "kind": kind, "actual": actual,
                     "pred_static": actual, "pred_roll_off": actual,
                     "pred_roll_on": actual, "p3_inproc": 0})
        ext_shifts[sid] = {"actual": actual, "pred": {5: actual}, "A": {5: actual // 2},
                           "I_bodies": [], "A_bodies": []}
    static_ext = m.static_ext_view({"ev_window": ("2026-08-29", "2026-09-14"),
                                    "ev_rows": 100000, "tail_days": 7,
                                    "p3_candidates": set(), "shifts": ext_shifts})
    return {"static": {"shifts": static, "ev_window": ("2026-09-05", "2026-09-13"),
                       "ev_rows": 90000, "p3_candidates": set(), "shifts_list": []},
            "rolling": {"shifts": rolling, "alpha_trace": {}, "alerts": [],
                        "cfg_echo": {"bootstrap_hours": 168.0, "rebuild_hours": 24.0,
                                     "eta_stale_hours": 6.0}},
            "gates": m.gates(rows), "rows": rows,
            "pass": True, "g4_soft": False, "alpha_mode": "off",
            "self_check_band": (0.08, 0.13),
            "static_ext": static_ext, "g4_note": "x",
            "median_err_static_selfcheck": 0.0874, "elapsed_sec": 1.0}


def test_render_report_stop_section():
    m = _load_m9()
    normal = {"cut": datetime(2026, 9, 9, 2, 0, tzinfo=TZ), "source": "learned_default",
              "recent_flow": 0, "stale": False, "recent_p99_hm": "01:56",
              "is_drift": False, "t_hm": "21:30"}
    drift = {**normal, "recent_p99_hm": "02:40", "is_drift": True}
    override = {"cut": datetime(2026, 9, 9, 4, 0, tzinfo=TZ),
                "source": "realtime_override", "recent_flow": 5, "stale": False,
                "recent_p99_hm": "01:56", "is_drift": False, "t_hm": "02:30"}
    nominal = {"cut": datetime(2026, 9, 9, 16, 30, tzinfo=TZ), "source": "nominal_end",
               "recent_flow": 0, "stale": False, "recent_p99_hm": None,
               "is_drift": False, "t_hm": "10:00"}
    ctx = _m9_ctx(m, [
        ("2026-09-05_day", "day", "11h", nominal),
        ("2026-09-06_mid", "mid", "11h", normal),
        ("2026-09-07_mid", "mid", "11h", drift),
        ("2026-09-08_mid", "mid", "11h", override),
    ])
    rep = m.render_report(ctx)
    # (vi) 节存在 + 四态措辞逐字（票4 定案）
    assert "## (vi) M1 停工截止" in rep
    assert "2026-09-05_day（11h）: 停工截止=16:30（名义班末，未钳制）" in rep
    assert ("2026-09-06_mid（11h）: 停工截止=02:00（学习默认，近4周P99=01:56，"
            "无实时覆盖）" in rep)
    assert ("2026-09-07_mid（11h）: 停工截止=02:00（学习默认）⚠ 近4周P99=02:40，"
            "差>30min，建议人工复核" in rep)
    assert ("2026-09-08_mid（11h）: 停工截止=04:00（实时覆盖：02:30 仍有下线流水，"
            "线未停）" in rep)


# ---------------------------------------------------------------------------
# 在线接线：build_frame_ctx 收 stop_cut → scope_end 换停工截止 + shift payload
# ---------------------------------------------------------------------------

def _vs(body_id, station, flag, last_dt):
    return VehicleState(body_type="78202A", station=station, flag=flag,
                        last_event_ts=last_dt, entry_ts=last_dt - timedelta(hours=2),
                        exits_seen=0, loop_count=0)


def _pool3(t):
    class P:
        def snapshot(self):
            return {"78202T1": _vs("78202T1", "10IS255", "0", t - timedelta(minutes=30)),
                    "78202T2": _vs("78202T2", "12IS015", "1", t - timedelta(minutes=10)),
                    "78202T3": _vs("78202T3", "14IS015", "2", t - timedelta(minutes=5))}
    return P()


def _rem_fn(rem_map):
    def pred_fn(t_):
        return {"by_vehicle": [
            {"body_id": "78202T1", "station": "10IS255", "flag": "0",
             "rem_sec": rem_map.get("T1"), "stale": False},
            {"body_id": "78202T2", "station": "12IS015", "flag": "1",
             "rem_sec": rem_map.get("T2"), "stale": False},
            {"body_id": "78202T3", "station": "14IS015", "flag": "2",
             "rem_sec": rem_map.get("T3"), "stale": False}]}
    return pred_fn


class FakeGuardDiag:
    def __init__(self, status="NORMAL"):
        self.status = status
        self.label = "数据新鲜"
        self.lag_minutes = 2.0
        self.is_anomaly = False

    def diagnose(self, conn, now):
        return {"s1_sync_job": {"started_at": None, "status": "success", "lag_min": 1.0},
                "s2_watermark": {"etl_max_id": 1, "table_max_id": 1, "gap": 0},
                "s3_max_event_ts": None, "s3_lag_min": 1.0,
                "s4_rb_max_ts": None, "s4_lag_min": 1.0,
                "event_fresh": True, "etl_healthy": True, "verdict": "新鲜"}


def _plan():
    rows = {D: PlanRow(date=D, day_h=11, mid_h=11, total=956, entry=None,
                       note="", source="file", source_file="t.csv")}
    return WeeklyPlan(rows=rows)


def _ctx_kw(t, rem_map, a_map, **kw):
    def a_fn(s, t_):
        return a_map.get((s.kind, s.day), 0)
    return build_frame_ctx(_pool3(t), None, FakeGuardDiag(), _plan(), CFG, t,
                           _rem_fn(rem_map), a_fn, mode="wall",
                           max_ts=t - timedelta(minutes=2), **kw)


def test_frame_ctx_stop_cut_clamps_pool_and_payload():
    """t=21:30 中班：T1 rem 1800s（ETA 23:30 ≤ 02:00 计）；T2 rem 18000s（ETA 02:30
    落 02:00–04:00 带）——stop_cut=02:00 时 T2 从在制移入瓶颈（scope_end 换停工截止），
    无 stop_cut 时 T2 在制（名义 04:00 截止）。shift payload 带停工截止四字段。"""
    # 无 stop（向后兼容）：scope_end = 名义 04:00 → T1/T2 均在制
    ctx0 = _ctx_kw(T_ONLINE, {"T1": 1800.0, "T2": 18000.0, "T3": None},
                   {("mid", D): 12})
    assert ctx0["pool"]["inproc_n"] == 2 and ctx0["pool"]["bottleneck_n"] == 0
    sh0 = ctx0["pred"]["shift"]
    assert sh0["shift_sid"] == "2026-09-09_mid"
    assert sh0["stop_cut_hm"] == "04:00" and sh0["stop_source"] == "nominal_end"
    assert sh0["stop_recent_p99_hm"] is None and sh0["stop_drift"] is False

    # stop_cut=02:00（学习默认）：T2 移入瓶颈，pred 收窄 1 台
    ctx1 = _ctx_kw(T_ONLINE, {"T1": 1800.0, "T2": 18000.0, "T3": None},
                   {("mid", D): 12},
                   stop_cut=STOP_0200, stop_source="learned_default",
                   stop_recent_p99_hm="01:56", stop_drift=False)
    assert ctx1["pool"]["inproc_n"] == 1 and ctx1["pool"]["bottleneck_n"] == 1
    assert ctx1["pred"]["shift"]["pred"] == 13      # A=12 + 1（T2 被钳制剔除）
    sh1 = ctx1["pred"]["shift"]
    assert sh1["stop_cut_hm"] == "02:00" and sh1["stop_source"] == "learned_default"
    assert sh1["stop_recent_p99_hm"] == "01:56" and sh1["stop_drift"] is False
    # 帧显示行（票4 三态措辞）
    out = render_frame(ctx1)
    assert "停工截止=02:00（学习默认，近4周P99=01:56，无实时覆盖）" in out
    # 漂移态 ⚠ 行
    ctxd = _ctx_kw(T_ONLINE, {"T1": 1800.0, "T2": 18000.0, "T3": None},
                   {("mid", D): 12},
                   stop_cut=STOP_0200, stop_source="learned_default",
                   stop_recent_p99_hm="02:40", stop_drift=True)
    assert "⚠ 近4周P99=02:40，差>30min，建议人工复核" in render_frame(ctxd)
    # 追赶夜覆盖态行（flow 时刻 = 帧 ts 的 HH:MM——近 30min 流水截至帧时刻）
    ctxo = _ctx_kw(T_ONLINE, {"T1": 1800.0, "T2": 18000.0, "T3": None},
                   {("mid", D): 12},
                   stop_cut=END_0400, stop_source="realtime_override",
                   stop_recent_p99_hm="01:56", stop_drift=False)
    assert "停工截止=04:00（实时覆盖：21:30 仍有下线流水，线未停）" in render_frame(ctxo)


def test_hook_stop_map_wiring_normal_and_stale(tmp_path):
    """make_t6_hook 传 stop_map：recent_flow 从 stream 近 30min 出口事件算
    （exit_count_fn 收 [t−30min, t] 窗，同 α 观察出口计数 helper 口径），
    stale = guard STALE；帧 payload 四字段。"""
    plan = _plan()
    smap = _stop_map()
    t = T_ONLINE      # 09-09 中班 5h 锚点（21:30 ≤ 学习停工 02:00 → 学习默认）

    def pv_fn(t_):
        return {"by_vehicle": [
            {"body_id": "78202T1", "station": "10IS255", "flag": "0",
             "rem_sec": 1800.0, "stale": False},
            {"body_id": "78202T2", "station": "12IS015", "flag": "1",
             "rem_sec": 18000.0, "stale": False}]}

    windows = []

    def exit_count(conn_, a, b):
        windows.append((a, b))
        return 0

    hook = make_t6_hook(plan, CFG, FakeGuardDiag("NORMAL"), engine=None,
                        mode="replay", run_tag="m1", snapshot_dir=tmp_path,
                        sink=None, pv_fn=pv_fn,
                        a_map={("mid", D): 12, ("day", D): 0},
                        exit_count_fn=exit_count, stop_map=smap)
    ctx = hook(t, _pool3(t), None, CFG, {"max_ts": t})
    sh = ctx["pred"]["shift"]
    assert sh["shift_sid"] == "2026-09-09_mid"
    # 学习停工 02:00（16:30 + 16200s）；近 4 周 P99 = 16:30 + 15960s = 01:56
    assert sh["stop_cut_hm"] == "02:00" and sh["stop_source"] == "learned_default"
    assert sh["stop_recent_p99_hm"] == "01:56" and sh["stop_drift"] is False
    assert ctx["pool"]["inproc_n"] == 1 and sh["pred"] == 13     # T2 被钳制剔除
    # recent_flow 窗口 = [t−30min, t]（α 观察同款出口计数 helper 口径）
    assert windows and windows[0] == (t - timedelta(minutes=30), t)

    # STALE：近 30min 有 5 台出口也被冻结 → 学习默认（不覆盖延长）
    hook_stale = make_t6_hook(plan, CFG, FakeGuardDiag("STALE"), engine=None,
                              mode="replay", run_tag="m1s", snapshot_dir=tmp_path,
                              sink=None, pv_fn=pv_fn,
                              a_map={("mid", D): 12, ("day", D): 0},
                              exit_count_fn=lambda c, a, b: 5, stop_map=smap)
    ctxs = hook_stale(t, _pool3(t), None, CFG, {"max_ts": t})
    assert ctxs["pred"]["shift"]["stop_source"] == "learned_default"
    assert ctxs["pred"]["shift"]["stop_cut_hm"] == "02:00"


def test_hook_stop_map_override_catchup_night(tmp_path):
    """追赶夜：t=02:30（> 学习停工 02:00）且近 30min 有 5 台下线流水、非 STALE
    → 实时覆盖延长截止 04:00（realtime_override）。"""
    plan = _plan()
    smap = _stop_map()
    t = datetime(2026, 9, 10, 2, 30, tzinfo=TZ)      # 09-09 中班仍在班（16:30→04:00）

    def pv_fn(t_):
        return {"by_vehicle": [
            {"body_id": "78202T1", "station": "10IS255", "flag": "0",
             "rem_sec": 1800.0, "stale": False},
            {"body_id": "78202T2", "station": "12IS015", "flag": "1",
             "rem_sec": 18000.0, "stale": False}]}

    hook = make_t6_hook(plan, CFG, FakeGuardDiag("NORMAL"), engine=None,
                        mode="replay", run_tag="m1o", snapshot_dir=tmp_path,
                        sink=None, pv_fn=pv_fn,
                        a_map={("mid", D): 12, ("day", D): 0},
                        exit_count_fn=lambda c, a, b: 5, stop_map=smap)
    ctx = hook(t, _pool3(t), None, CFG, {"max_ts": t})
    sh = ctx["pred"]["shift"]
    assert sh["shift_sid"] == "2026-09-09_mid"
    assert sh["stop_cut_hm"] == "04:00" and sh["stop_source"] == "realtime_override"
    # T1 rem 1800s → ETA 03:30 ≤ 04:00 计；T2 rem 18000s → ETA 07:30 > 04:00 瓶颈
    assert ctx["pool"]["inproc_n"] == 1 and sh["pred"] == 13
    assert "停工截止=04:00（实时覆盖：02:30 仍有下线流水，线未停）" \
        in render_frame(ctx)
