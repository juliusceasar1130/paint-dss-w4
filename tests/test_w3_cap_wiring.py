# -*- coding: utf-8 -*-
"""W5-P2 票4 M2 Cap：在线 + 回放接线 · 帧显示 · 快照 schema 同步。

全离线：不连库（记录型 predict_fn / 合成 exits 字典 / RawGuard / 注入 pv_fn /
FakeConn + monkeypatch 启动聚合，prior art = tests/test_w3_stop_wiring.py +
tests/test_w3_run_rolling_stopmap_semantics.py）。
- cap_line：三态（无基线 / 未绑 / 已绑）+ 值/来源/是否绑单一事实源（票4 定案措辞，
  在线帧与回放报告共用，不双写）；
- 回放启动聚合接线：run_rolling cap_map=None = M2 默认，内部 build_cap_baseline 学出
  并钳制（生产语义，学习窗与 takt/停工同源同 min_samples）；{} = 不钳制（真名义入口）；
  注入 = 与启动聚合共用单一事实源；run_anchor_predict 两臂同参收 cap_map（票3 契约：
  三元组整体透传，predict 只解包 [0]）；
- 回放报告：render_report 渲染 (vii) Cap 节（值/来源/是否绑）+ float pred 容纳
  （票3 open risk：钳制生效时 pred = A + Cap×工时 为 float，`:+d` 会崩）；
- 在线：build_frame_ctx 收 cap_rate/cap_source → pred 用 Cap×工时钳制（与 predict()
  同式，工时绑 stop_cut − t），shift payload 加 cap_rate/cap_bound/cap_source（快照可审计），
  render_frame 加 Cap 行；快照 _SHIFT_KEYS 严格键集同步（test_w3_snapshot 夹具）；
- cap_map=None → 不钳制、帧显示不绑（向后兼容，W4/M1 行为逐字节不变）。
不碰 build_cap_baseline / predict / build_stop_baseline 内部逻辑（只调用，不改）。
"""
from __future__ import annotations

import importlib.util
import sys
from datetime import date, datetime, time, timedelta
from pathlib import Path
from types import SimpleNamespace
from zoneinfo import ZoneInfo

from spike_w3.common import DSSConfig, Shift
from spike_w3.dashboard import (build_frame_ctx, make_t6_hook, render_frame,
                                validate_snapshot)
from spike_w3.predictor import AlphaTracker, cap_line, effective_stop_cutoff
from spike_w3.plan_loader import PlanRow, WeeklyPlan
from spike_w3.stream_pipeline import VehicleState

TZ = ZoneInfo("Asia/Shanghai")
D = date(2026, 9, 9)          # KW37 周三 11h/11h（在线测试计划日）
CFG = DSSConfig()

MID_ANCHOR_0908 = datetime(2026, 9, 8, 21, 30, tzinfo=TZ)  # 回放 G2 锚点 21:30（5h）
T_ONLINE = datetime(2026, 9, 9, 21, 30, tzinfo=TZ)         # 在线：09-09 中班 5h 锚点
STOP_0200 = datetime(2026, 9, 10, 2, 0, tzinfo=TZ)         # 学习停工 02:00（次日）


def _mid_shift(day=date(2026, 9, 8)):
    """回放合成中班（16:30 开班 → 次日 04:00 名义班末，11.5h 窗）。"""
    attr = datetime.combine(day, time(16, 30), tzinfo=TZ)
    return Shift(kind="mid", day=day, work_start=attr,
                 attr_start=attr, end=attr + timedelta(hours=11, minutes=30),
                 type="11h")


def _cap_map(rate=85.0, source="direct"):
    """cap_map 三元组契约（票2 build_cap_baseline 产出）：(cap_rate, n_hours, source)。
    predict 只解包 [0]；source 字段在票4 侧消费做帧显示（票3 open risk 定案）。"""
    return {("mid", "11h"): (rate, 120, source)}


def _stop_map():
    """stop_map 五元组契约（票1/票2 共享）：学习停工 02:00（次日）。"""
    return {("mid", "11h"): (34200.0, 50, "direct", 33960.0, False)}


def _load_m9():
    p = Path(__file__).resolve().parent.parent / "spike_w3" / "02_shadow_replay.py"
    name = "w3_shadow_replay_cap_wiring"
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, p)
    m = importlib.util.module_from_spec(spec)
    sys.modules[name] = m
    spec.loader.exec_module(m)
    return m


# ---------------------------------------------------------------------------
# cap_line（票4 帧显示措辞：无基线 / 未绑 / 已绑）
# ---------------------------------------------------------------------------

def test_cap_line_three_states():
    # 无基线（cap_map=None / 该型无键）→ 未钳制
    assert cap_line(None, None, False) == "Cap=—（无该型基线，未钳制）"
    # 已绑：池膨胀超 Cap×工时，pred 钳至 Cap×工时（float）
    assert cap_line(85.0, "direct", True) == \
        "Cap=85台/h（direct，已绑：池超 Cap×工时，pred 钳至 Cap×工时）"
    # 未绑：pred ≤ Cap×工时（值原样、:g 格式不贴零尾）
    assert cap_line(53.75, "fallback_10h", False) == \
        "Cap=53.75台/h（fallback_10h，未绑）"
    # 整值 :g 不贴 .0（85.0 → 85）
    assert cap_line(54.0, "direct", False) == "Cap=54台/h（direct，未绑）"


# ---------------------------------------------------------------------------
# 回放接线：锚点 predict 两臂同参收 cap_map（票3 契约：三元组整体透传）
# ---------------------------------------------------------------------------

class FakeGuard:
    def __init__(self, status="NORMAL"):
        self.status = status


def _exits(t):
    """合成出口字典：2 车近 30min 内出口、1 车 1h 前（窗外）。epoch 浮点。"""
    ep = t.timestamp()
    return {"78202X1": [ep - 600.0], "78202X2": [ep - 900.0], "78202X3": [ep - 3600.0]}


def test_replay_anchor_wiring_passes_cap_args():
    m = _load_m9()
    s = _mid_shift()
    smap = _stop_map()
    cmap = _cap_map()
    tracker = AlphaTracker(baseline={("mid", "11h"): (5.0, 30, "direct")})
    calls = []

    def rec_predict(conn, pool, shift, t, tables, comp_excl, cfg, alpha=1.0,
                    stop_map=None, recent_flow=0, stale=False, cap_map=None,
                    hourly_profile=None, nominal_takt=None):
        calls.append({"alpha": alpha, "stop_map": stop_map, "cap_map": cap_map,
                      "recent_flow": recent_flow, "stale": stale, "t": t})
        return {"pred": 30, "stop_cut": shift.end, "stop_source": "nominal_end",
                "cap_bound": False, "cap_rate": None, "by_vehicle": []}

    # off/on 两臂同参收 cap_map（同 stop_map 接线模式；α 只缩 rem，不动吞吐上限）
    res = m.run_anchor_predict(rec_predict, None, None, s, MID_ANCHOR_0908, {},
                               frozenset(), CFG, tracker, smap, cmap,
                               _exits(MID_ANCHOR_0908), FakeGuard())
    assert res["recent_flow"] == 2 and res["stale"] is False
    assert len(calls) == 2 and calls[0]["alpha"] == 1.0      # off 臂
    assert calls[1]["alpha"] == tracker.alpha()             # on 臂
    for c in calls:                                         # 两臂同参
        assert c["cap_map"] is cmap and c["stop_map"] is smap
        assert c["recent_flow"] == 2 and c["stale"] is False

    # STALE：guard 冻结 → stale=True（与 stop 接线同参透传）
    calls.clear()
    m.run_anchor_predict(rec_predict, None, None, s, MID_ANCHOR_0908, {}, frozenset(),
                         CFG, tracker, smap, cmap, _exits(MID_ANCHOR_0908),
                         FakeGuard("STALE"))
    assert len(calls) == 2 and all(c["stale"] is True for c in calls)

    # cap_map=None（不传）→ 原逻辑（predict 侧 cap_map=None 向后兼容，不钳制）
    calls.clear()
    m.run_anchor_predict(rec_predict, None, None, s, MID_ANCHOR_0908, {}, frozenset(),
                         CFG, tracker, smap, None, _exits(MID_ANCHOR_0908), FakeGuard())
    assert len(calls) == 2 and all(c["cap_map"] is None for c in calls)


# ---------------------------------------------------------------------------
# 回放启动聚合接线：run_rolling cap_map None/{} /注入 三态（同 stop_map 语义反转
# 钉死模式，tests/test_w3_run_rolling_stopmap_semantics.py 同构）
# ---------------------------------------------------------------------------

A_COUNT = 100                    # 合成已完成下线量（A 分母）
MID_END = datetime(2026, 9, 9, 4, 0, tzinfo=TZ)     # 名义班末 04:00（次日）
# 截止线以内 5 台 + 名义带内 3 台（stop_map={} → 全 8 台 ETA ≤ 04:00）
BELOW_ETAS = [datetime(2026, 9, 9, h, m, tzinfo=TZ)
              for h, m in ((0, 0), (0, 30), (1, 0), (1, 30), (2, 0))]
BAND_ETAS = [datetime(2026, 9, 9, h, m, tzinfo=TZ)
             for h, m in ((2, 45), (3, 15), (3, 45))]
CAP_RATE = 0.5                   # 台/h（低 Cap，逼出钳制）
CAP_MAP = {("mid", "11h"): (CAP_RATE, 30, "direct")}
NOMINAL_PRED = A_COUNT + len(BELOW_ETAS) + len(BAND_ETAS)   # 108（含带内 3 台）


class _FakeCursor:
    """run_rolling 内唯一真 SQL = 门锚点 roll_A_bodies 审计查询（fetchall → []）。"""

    def __init__(self, sqls):
        self._sqls = sqls

    def execute(self, sql, params=None):
        self._sqls.append(sql)

    def fetchall(self):
        return []

    def close(self):
        pass


class _FakeConn:
    def cursor(self):
        return _FakeCursor([])


def _make_rec_predict():
    """记录型 predict 替身（同签名 TDD 注入点）：pred = A + 本班可完工，
    stop_cut 走真决策函数 effective_stop_cutoff，Cap 按票3 契约同式
    （completable = min(hit, Cap×max(0, stop_cut−t))）——不重实现判据。"""
    calls = []

    def rec_predict(conn, pool, shift, t, tables, comp_excl, cfg, alpha=1.0,
                    stop_map=None, recent_flow=0, stale=False, cap_map=None,
                    hourly_profile=None, nominal_takt=None):
        stop_cut = effective_stop_cutoff(shift, t, recent_flow, stop_map, stale)
        hit = sum(1 for eta in BELOW_ETAS + BAND_ETAS if eta <= stop_cut)
        cap_rate, cap_bound = None, False
        completable = hit
        entry = (cap_map or {}).get((shift.kind, shift.type))
        if entry is not None:
            cap_rate = float(entry[0])
            hours = max(0.0, (stop_cut - t).total_seconds() / 3600.0)
            budget = cap_rate * hours
            cap_bound = hit > budget
            completable = min(hit, budget)
        calls.append({"t": t, "alpha": alpha, "stop_map": stop_map,
                      "cap_map": cap_map, "stop_cut": stop_cut,
                      "cap_bound": cap_bound, "cap_rate": cap_rate})
        return {"shift_id": f"{shift.day.isoformat()}_{shift.kind}", "t": t,
                "A": A_COUNT, "inproc": len(BELOW_ETAS) + len(BAND_ETAS),
                "pred": A_COUNT + completable, "no_eta": 0, "stale": 0,
                "by_vehicle": [], "stop_cut": stop_cut,
                "stop_source": "nominal_end",
                "cap_bound": cap_bound, "cap_rate": cap_rate}

    return rec_predict, calls


def _schedule():
    """回放窗 [09-08 16:30, 09-09 04:30] 覆盖两天排班：仅 09-08 有中班（11h/休）。"""
    return {date(2026, 9, 8): ("11h", "11h"),
            date(2026, 9, 9): (None, None)}


def _setup(monkeypatch):
    m = _load_m9()
    rec_predict, calls = _make_rec_predict()
    cap_build_calls = []
    stop_build_calls = []

    def fake_build_cap_baseline(conn, win_start, win_end, min_samples):
        cap_build_calls.append((win_start, win_end, min_samples))
        return CAP_MAP

    monkeypatch.setattr(m, "_w3_boot",
                        lambda: SimpleNamespace(load_rest_days=lambda p: set(),
                                                _rebuild=lambda *a, **k: None,
                                                run_one_round=lambda *a, **k: None))
    monkeypatch.setattr(
        m, "bootstrap",
        lambda conn, cfg, pool, replay_start: SimpleNamespace(
            pool_size=0, watermark=replay_start, data_max_ts=replay_start))

    class FakeEventStream:
        def __init__(self, conn, wm=None, skew_window_min=None):
            self.front = wm
    monkeypatch.setattr(m, "EventStream", FakeEventStream)
    monkeypatch.setattr(m, "build_takt_baseline",
                        lambda conn, ws, we, n: {("mid", "11h"): (5.0, 30, "direct")})
    monkeypatch.setattr(m, "build_stop_baseline",
                        lambda conn, ws, we, n: stop_build_calls.append((ws, we, n)) or {})
    monkeypatch.setattr(m, "build_cap_baseline", fake_build_cap_baseline)
    monkeypatch.setattr(m, "_prefetch_exits", lambda conn, s, e: {})
    monkeypatch.setattr(m, "predict", rec_predict)
    return m, calls, cap_build_calls, stop_build_calls


def test_run_rolling_capmap_empty_dict_is_true_nominal(monkeypatch):
    """cap_map={} → 真名义臂：不钳制、pred = A + 8 台 = 108（int）；
    build_cap_baseline 不被调用（{} 直接透传，不触发 is None 自建分支）；
    门锚点 Cap 留痕 = 无基线（rate/source None、未绑）。
    stop_map 同 {} —— M1 不介入，本测隔离 Cap 单变量。"""
    m, calls, cap_build_calls, _ = _setup(monkeypatch)
    res = m.run_rolling(_FakeConn(), CFG,
                        datetime(2026, 9, 8, 16, 30, tzinfo=TZ),
                        datetime(2026, 9, 9, 4, 30, tzinfo=TZ), _schedule(),
                        {}, frozenset(), stop_map={}, cap_map={})
    assert cap_build_calls == []
    mid = res["shifts"]["2026-09-08_mid"]
    for h in (3, 4, 5, 6):
        assert mid["pred_off"][h] == NOMINAL_PRED == mid["pred_on"][h]
        assert isinstance(mid["pred_off"][h], int)
    # 门锚点 Cap 留痕 = 无基线（未钳制）
    assert mid["cap"]["rate"] is None and mid["cap"]["source"] is None
    assert mid["cap"]["bound"] is False
    # 每轮 predict 收到的都是 {}（原样透传，未被重载）
    assert calls and all(c["cap_map"] == {} for c in calls)


def test_run_rolling_capmap_none_selfbuilds_clamped_and_injection_identical(
        monkeypatch):
    """cap_map=None → M2 默认：内部 build_cap_baseline 恰好调用一次（单一事实源、
    不逐轮重学，学习窗 = cfg 学习窗、min_samples = BASELINE_MIN_SAMPLES 同 takt/停工）
    + 钳制（pred = A + Cap×工时，float）；predict 收到的一律是自建 map（从不收到
    None）；注入臂（cap_map=CAP_MAP）与自建臂 pred 恒等（免重复聚合、两臂 Cap 恒等）。"""
    m, calls, cap_build_calls, _ = _setup(monkeypatch)
    start, end = (datetime(2026, 9, 8, 16, 30, tzinfo=TZ),
                  datetime(2026, 9, 9, 4, 30, tzinfo=TZ))
    res_none = m.run_rolling(_FakeConn(), CFG, start, end, _schedule(),
                             {}, frozenset(), stop_map={}, cap_map=None)
    res_inj = m.run_rolling(_FakeConn(), CFG, start, end, _schedule(),
                            {}, frozenset(), stop_map={}, cap_map=CAP_MAP)
    # None = 自建一次（学习窗与 takt/停工同源、同 min_samples）
    assert cap_build_calls == [(CFG.learn_win_start, CFG.learn_win_end, 30)]
    mid_c = res_none["shifts"]["2026-09-08_mid"]
    mid_i = res_inj["shifts"]["2026-09-08_mid"]
    # 钳制臂：工时绑名义班末 − t（stop_map={} → 04:00），pred = A + Cap×工时（float）
    for h, hours in ((3, 8.5), (4, 7.5), (5, 6.5), (6, 5.5)):
        exp = A_COUNT + CAP_RATE * hours
        assert mid_c["pred_off"][h] == exp and isinstance(mid_c["pred_off"][h], float)
        # 注入臂与自建臂 Cap 恒等（单一事实源）
        assert mid_i["pred_off"][h] == mid_c["pred_off"][h]
    # 门锚点 Cap 留痕：值/来源/已绑（池 8 台 > Cap×工时）
    assert mid_c["cap"]["rate"] == CAP_RATE and mid_c["cap"]["bound"] is True
    assert mid_c["cap"]["source"] == "direct"
    assert mid_i["cap"] == mid_c["cap"]
    # 前 8 次调用 = None 臂（off/on × 4 锚点）：收到的都是自建 map，从不收到 None
    none_arm = calls[:8]
    assert len(none_arm) == 8 and all(c["cap_map"] is CAP_MAP for c in none_arm)
    assert all(c["cap_bound"] is True for c in none_arm)
    # 注入臂 8 次调用收原样注入 map（透传，未触发自建）
    assert all(c["cap_map"] is CAP_MAP for c in calls[8:16])
    # 语义差：名义臂（cap_map={} 在 test 1）− 钳制臂 = 池超 Cap×工时 的虚假台数
    assert NOMINAL_PRED - mid_c["pred_off"][5] == 8 - CAP_RATE * 6.5


# ---------------------------------------------------------------------------
# 回放报告：render_report (vii) Cap 节 + float pred 容纳（票3 open risk）
# ---------------------------------------------------------------------------

def _m9_ctx(m, shifts_spec):
    """合成 M9 ctx（一窗多班次）：static/rolling/gates/rows 全形状，含 (vii) Cap 留痕
    与 float pred（票3 钳制生效 → pred = A + Cap×工时 为 float）。"""
    static, rolling, ext_shifts = {}, {}, {}
    rows = []
    for sid, kind, type_, cap in shifts_spec:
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
                        "inproc_5h": set(), "cap": cap}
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


def test_render_report_cap_section():
    m = _load_m9()
    ctx = _m9_ctx(m, [
        ("2026-10-12_day", "day", "11h",
         {"rate": 85.0, "source": "direct", "bound": True, "t_hm": "13:30"}),
        ("2026-10-13_mid", "mid", "10h",
         {"rate": 53.75, "source": "fallback_8h", "bound": False, "t_hm": "21:30"}),
        ("2026-10-14_mid", "mid", "11h", None),
    ])
    rep = m.render_report(ctx)
    # (vii) 节存在 + 三态措辞逐字（票4 定案，cap_line 单一事实源）
    assert "## (vii) M2 Cap" in rep
    assert ("2026-10-12_day（11h）: Cap=85台/h（direct，已绑：池超 Cap×工时，"
            "pred 钳至 Cap×工时）" in rep)
    assert "2026-10-13_mid（10h）: Cap=53.75台/h（fallback_8h，未绑）" in rep
    assert "2026-10-14_mid（11h）: —（无 5h 锚点 Cap 信息）" in rep


def test_render_report_float_pred_tolerance():
    """票3 open risk：钳制生效时 pred 为 float（如 560.25）——(i) 轨迹表 str() 渲染、
    (iv) Δ 列 `:+.0f` 格式化不得崩（原 `:+d` 对 float 抛 ValueError）。"""
    m = _load_m9()
    ctx = _m9_ctx(m, [("2026-10-12_day", "day", "11h",
                       {"rate": 85.0, "source": "direct", "bound": True,
                        "t_hm": "13:30"})])
    ctx["rows"][0]["pred_roll_off"] = 560.25        # Cap 钳制后的 float pred
    ctx["rolling"]["shifts"]["2026-10-12_day"]["pred_off"][5] = 560.25
    rep = m.render_report(ctx)                      # 不抛异常即过
    assert "560.25" in rep                          # (i) 轨迹表 float 原样渲染
    assert "| -40 " in rep                          # (iv) Δ = 560.25−600 → -40（:.0f）


# ---------------------------------------------------------------------------
# 在线接线：build_frame_ctx 收 cap_rate/cap_source → pred Cap×工时钳制 + payload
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


def test_frame_ctx_cap_clamps_pred_and_payload():
    """t=21:30 中班：T1 rem 1800s（ETA 23:30 ≤ 02:00 在制）；T2 rem 18000s（ETA 02:30
    瓶颈）。cap_rate=0.1 + stop_cut=02:00 → 工时 4.5h → 预算 0.45 台 < hit=1 → 已绑，
    pred = A + 0.45 = 12.45（float，票3 契约）；cap_rate=1.0 → 预算 4.5 ≥ hit=1 →
    未绑，pred = A + 1 = 13（int，hit 不钳）；无 cap → 原逻辑（向后兼容）。"""
    # 无 cap（向后兼容）：名义 04:00 截止 → T1/T2 均在制，pred int，Cap 三字段 null/False
    ctx0 = _ctx_kw(T_ONLINE, {"T1": 1800.0, "T2": 18000.0, "T3": None},
                   {("mid", D): 12})
    assert ctx0["pool"]["inproc_n"] == 2 and ctx0["pool"]["bottleneck_n"] == 0
    sh0 = ctx0["pred"]["shift"]
    assert sh0["pred"] == 14 and isinstance(sh0["pred"], int)
    assert sh0["cap_rate"] is None and sh0["cap_bound"] is False
    assert sh0["cap_source"] is None
    assert "Cap=—（无该型基线，未钳制）" in render_frame(ctx0)

    # 已绑：预算 0.45 < hit 1 → pred 12.45 float + payload 三字段 + 帧显示已绑行
    ctx1 = _ctx_kw(T_ONLINE, {"T1": 1800.0, "T2": 18000.0, "T3": None},
                   {("mid", D): 12},
                   stop_cut=STOP_0200, stop_source="learned_default",
                   stop_recent_p99_hm="01:56", stop_drift=False,
                   cap_rate=0.1, cap_source="direct")
    assert ctx1["pool"]["inproc_n"] == 1 and ctx1["pool"]["bottleneck_n"] == 1
    sh1 = ctx1["pred"]["shift"]
    assert sh1["pred"] == 12.45 and isinstance(sh1["pred"], float)
    assert sh1["cap_rate"] == 0.1 and sh1["cap_bound"] is True
    assert sh1["cap_source"] == "direct"
    # 帧显示行（票4 措辞，cap_line 单一事实源）
    assert ("Cap=0.1台/h（direct，已绑：池超 Cap×工时，pred 钳至 Cap×工时）"
            in render_frame(ctx1))
    # 全天累计轨同钳（A_all + 可完工，同 predict 语义）
    assert ctx1["pred"]["day_total"]["pred"] == 0.45

    # 未绑：预算 4.5 ≥ hit 1 → pred 13 int、cap_bound False、帧显示未绑行
    ctx2 = _ctx_kw(T_ONLINE, {"T1": 1800.0, "T2": 18000.0, "T3": None},
                   {("mid", D): 12},
                   stop_cut=STOP_0200, stop_source="learned_default",
                   stop_recent_p99_hm="01:56", stop_drift=False,
                   cap_rate=1.0, cap_source="fallback_10h")
    sh2 = ctx2["pred"]["shift"]
    assert sh2["pred"] == 13 and isinstance(sh2["pred"], int)
    assert sh2["cap_bound"] is False and sh2["cap_source"] == "fallback_10h"
    assert "Cap=1台/h（fallback_10h，未绑）" in render_frame(ctx2)


def test_hook_cap_map_wiring(tmp_path):
    """make_t6_hook 传 cap_map：hook 侧从三元组解包 rate=[0]/source=[2]（票3 契约：
    predict 只解包 [0]，source 在票4 侧消费做帧显示）；帧 payload 三字段 + Cap 行。
    cap_map=None → 不钳、帧显示不绑（向后兼容）。"""
    t = T_ONLINE      # 09-09 中班 5h 锚点（21:30 ≤ 学习停工 02:00 → 学习默认）

    def pv_fn(t_):
        return {"by_vehicle": [
            {"body_id": "78202T1", "station": "10IS255", "flag": "0",
             "rem_sec": 1800.0, "stale": False},
            {"body_id": "78202T2", "station": "12IS015", "flag": "1",
             "rem_sec": 18000.0, "stale": False}]}

    # 未绑臂：Cap=85 → 预算 85×4.5h=382.5 ≥ hit 1 → 未绑，pred = 12+1 = 13（int）
    hook = make_t6_hook(_plan(), CFG, FakeGuardDiag("NORMAL"), engine=None,
                        mode="replay", run_tag="m2", snapshot_dir=tmp_path,
                        sink=None, pv_fn=pv_fn,
                        a_map={("mid", D): 12, ("day", D): 0},
                        exit_count_fn=lambda c, a, b: 0,
                        stop_map=_stop_map(), cap_map=_cap_map(85.0))
    ctx = hook(t, _pool3(t), None, CFG, {"max_ts": t})
    sh = ctx["pred"]["shift"]
    assert sh["shift_sid"] == "2026-09-09_mid"
    assert sh["cap_rate"] == 85.0 and sh["cap_bound"] is False
    assert sh["cap_source"] == "direct"
    assert sh["pred"] == 13 and isinstance(sh["pred"], int)
    assert "Cap=85台/h（direct，未绑）" in render_frame(ctx)

    # 已绑臂：Cap=0.1 → 预算 0.45 < hit 1 → 已绑，pred = 12.45（float）
    hook_b = make_t6_hook(_plan(), CFG, FakeGuardDiag("NORMAL"), engine=None,
                          mode="replay", run_tag="m2b", snapshot_dir=tmp_path,
                          sink=None, pv_fn=pv_fn,
                          a_map={("mid", D): 12, ("day", D): 0},
                          exit_count_fn=lambda c, a, b: 0,
                          stop_map=_stop_map(), cap_map=_cap_map(0.1))
    ctx_b = hook_b(t, _pool3(t), None, CFG, {"max_ts": t})
    sh_b = ctx_b["pred"]["shift"]
    assert sh_b["cap_bound"] is True and sh_b["cap_rate"] == 0.1
    assert sh_b["pred"] == 12.45 and isinstance(sh_b["pred"], float)
    assert ("Cap=0.1台/h（direct，已绑：池超 Cap×工时，pred 钳至 Cap×工时）"
            in render_frame(ctx_b))

    # cap_map=None（不传）→ 不钳制（原逻辑）、帧显示不绑（向后兼容）
    hook0 = make_t6_hook(_plan(), CFG, FakeGuardDiag("NORMAL"), engine=None,
                         mode="replay", run_tag="m2n", snapshot_dir=tmp_path,
                         sink=None, pv_fn=pv_fn,
                         a_map={("mid", D): 12, ("day", D): 0},
                         exit_count_fn=lambda c, a, b: 0,
                         stop_map=_stop_map())
    ctx0 = hook0(t, _pool3(t), None, CFG, {"max_ts": t})
    sh0 = ctx0["pred"]["shift"]
    assert sh0["cap_rate"] is None and sh0["cap_bound"] is False
    assert sh0["cap_source"] is None
    assert sh0["pred"] == 13 and isinstance(sh0["pred"], int)   # T2 被 M1 钳制剔除
    assert "Cap=—（无该型基线，未钳制）" in render_frame(ctx0)


# ---------------------------------------------------------------------------
# 快照 schema：_SHIFT_KEYS 键集 + validate_snapshot Cap 字段 + float pred 门
# ---------------------------------------------------------------------------

def test_shift_keys_include_cap_fields():
    from spike_w3.dashboard import _SHIFT_KEYS
    assert {"cap_rate", "cap_bound", "cap_source"} <= _SHIFT_KEYS


def test_validate_snapshot_cap_fields(tmp_path):
    from tests.test_w3_snapshot import TS, _valid_ctx
    from spike_w3.dashboard import write_snapshot

    def _errs(mut):
        c = _valid_ctx()
        mut(c)
        p = write_snapshot(c, "capval", tmp_path, TS)
        import json
        return validate_snapshot(json.loads(p.read_text(encoding="utf-8")))

    # 夹具（test_w3_snapshot 同步）：无基线日班 → cap_rate/cap_source null、未绑，过校验
    assert _errs(lambda c: None) == []

    # 有基线未绑（mid）：三字段合法 → 过校验
    def m_ok(c):
        c["pred"]["shift"].update({"kind": "mid", "cap_rate": 85.0,
                                   "cap_bound": False, "cap_source": "direct"})
    assert _errs(m_ok) == []

    # 已绑 + float pred（票3 契约）：pred = A + Cap×工时 为 float → 过校验
    def m_bound(c):
        c["pred"]["shift"].update({"kind": "mid", "cap_rate": 0.1,
                                   "cap_bound": True, "cap_source": "direct",
                                   "pred": 12.45,
                                   "delta": 12.45 / 478 - 1})
    assert _errs(m_bound) == []

    # 来源枚举拦截：cap_source 非 direct/fallback_xh 非 null
    def m_bad_src(c):
        c["pred"]["shift"]["cap_source"] = "banana"
    assert any("cap_source" in e for e in _errs(m_bad_src))

    # 未绑却 float pred → 拦截（float pred 仅 Cap 已绑合法）
    def m_float_unbound(c):
        c["pred"]["shift"].update({"cap_bound": False, "pred": 12.45,
                                   "delta": 12.45 / 478 - 1})
    assert any("pred" in e for e in _errs(m_float_unbound))

    # 类型漂移拦截：cap_bound 非布尔 / cap_rate 负数
    def m_bad_type(c):
        c["pred"]["shift"]["cap_bound"] = "yes"
        c["pred"]["shift"]["cap_rate"] = -1.0
    errs = _errs(m_bad_type)
    assert any("cap_bound" in e for e in errs)
    assert any("cap_rate" in e for e in errs)
