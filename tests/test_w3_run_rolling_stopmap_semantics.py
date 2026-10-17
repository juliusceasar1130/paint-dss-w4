# -*- coding: utf-8 -*-
"""W5-P1 票5 M1 验收量测 bug 修复（agy 复审 2.1 Major）：run_rolling stop_map None/{} 语义反转钉死。

语义反转：predictor.predict 的 stop_map=None = 「不钳制（名义班末）」，而 run_rolling
把 None 重载为「内部 build_stop_baseline 学出 + 钳制」（生产/在线语义）——同名参数
语义反转曾诱发验收 driver 误用 None 作名义臂（421→421 空转报告）。修复走 agy 建议的
文档化路线（代码行为不变），本单测钉死两侧语义：
- run_rolling(stop_map={}) → pred = 名义（不钳制，含 02:33:44–04:00 带车）；
  build_stop_baseline 不被调用，stop_cut = 名义班末 04:00、来源 nominal_end；
- run_rolling(stop_map=None) → pred = 被钳制（带内车剔除）；
  build_stop_baseline 调用一次（内部自建），stop_cut = 学习停工 02:33:44、来源
  learned_default，且 predict 收到的一律是自建 map（从不收到 None）；
- 两臂差 = 带内台数（合成 3 台）。
全离线：FakeConn + 合成 ETA 的记录型 predict 替身（TDD 注入点，prior art =
tests/test_w3_stop_wiring.py 的 recording predict_fn）+ monkeypatch bootstrap /
EventStream / build_takt_baseline / _prefetch_exits / _w3_boot——不连库、不触学习表。
"""
from __future__ import annotations

import importlib.util
import sys
from datetime import date, datetime, time, timedelta
from pathlib import Path
from types import SimpleNamespace
from zoneinfo import ZoneInfo

from spike_w3.common import DSSConfig
from spike_w3.predictor import effective_stop_cutoff, stop_source_of

TZ = ZoneInfo("Asia/Shanghai")
D = date(2026, 9, 8)                                   # 中班开班日（合成 11h/11h）
START = datetime(2026, 9, 8, 16, 30, tzinfo=TZ)        # 回放起点 = 开班（锚点 5min 步对齐）
END = datetime(2026, 9, 9, 4, 30, tzinfo=TZ)           # 回放止（覆盖中班完整归属窗 →04:00）
MID_END = datetime(2026, 9, 9, 4, 0, tzinfo=TZ)        # 名义班末 04:00（次日）
STOP_SEC = 36224.0                                     # 学习停工流逝秒（与真实学习值 02:33:44 同形）
LEARNED_STOP = datetime(2026, 9, 9, 2, 33, 44, tzinfo=TZ)
CLAMP_MAP = {("mid", "11h"): (STOP_SEC, 17525, "direct", 33960.0, False)}

A_COUNT = 100                                          # 合成已完成下线量（A 分母）
# 截止线以内（≤ 02:33:44）5 台 + 带内（02:33:44, 04:00] 3 台
BELOW_ETAS = [datetime(2026, 9, 9, h, m, tzinfo=TZ)
              for h, m in ((0, 0), (0, 30), (1, 0), (1, 30), (2, 0))]
BAND_ETAS = [datetime(2026, 9, 9, h, m, tzinfo=TZ)
             for h, m in ((2, 45), (3, 15), (3, 45))]
BAND_N = len(BAND_ETAS)
NOMINAL_PRED = A_COUNT + len(BELOW_ETAS) + BAND_N      # 名义 108（含带内 3 台）
CLAMP_PRED = A_COUNT + len(BELOW_ETAS)                 # 钳制 105（带内剔除）


class FakeCursor:
    """run_rolling 内唯一真 SQL = 门锚点 roll_A_bodies 审计查询（fetchall → []）。"""

    def __init__(self, sqls):
        self._sqls = sqls

    def execute(self, sql, params=None):
        self._sqls.append(sql)

    def fetchall(self):
        return []

    def close(self):
        pass


class FakeConn:
    def __init__(self):
        self.sqls = []
        self.closed = False

    def cursor(self):
        return FakeCursor(self.sqls)

    def close(self):
        self.closed = True


def _make_rec_predict():
    """记录型 predict 替身（同签名 TDD 注入点）：pred = A + Σ[ETA ≤ stop_cut]，
    stop_cut 走真决策函数 effective_stop_cutoff（不重实现钳制判据）。"""
    calls = []

    def rec_predict(conn, pool, shift, t, tables, comp_excl, cfg, alpha=1.0,
                    stop_map=None, recent_flow=0, stale=False, cap_map=None,
                    hourly_profile=None, nominal_takt=None):
        stop_cut = effective_stop_cutoff(shift, t, recent_flow, stop_map, stale)
        source = stop_source_of(shift, t, recent_flow, stop_map, stale)
        hit = sum(1 for eta in BELOW_ETAS + BAND_ETAS if eta <= stop_cut)
        calls.append({"t": t, "alpha": alpha, "stop_map": stop_map,
                      "recent_flow": recent_flow, "stale": stale,
                      "cap_map": cap_map,
                      "stop_cut": stop_cut, "stop_source": source})
        # M2 Cap（票3 契约镜像 predict）：cap_map 有键 → cap_rate=[0]、钳判定；
        # 无键/None → cap_rate=None、cap_bound=False（不钳制，向后兼容）
        cap_rate = None
        cap_bound = False
        if cap_map is not None:
            ce = cap_map.get((shift.kind, shift.type))
            if ce is not None:
                cap_rate = ce[0]
                budget = cap_rate * max(0.0, (stop_cut - t).total_seconds() / 3600.0)
                cap_bound = hit > budget
        return {"shift_id": f"{shift.day.isoformat()}_{shift.kind}", "t": t,
                "A": A_COUNT, "inproc": len(BELOW_ETAS) + BAND_N, "pred": A_COUNT + hit,
                "no_eta": 0, "stale": 0, "by_vehicle": [],
                "stop_cut": stop_cut, "stop_source": source,
                "cap_rate": cap_rate, "cap_bound": cap_bound}

    return rec_predict, calls


def _load_m9():
    p = Path(__file__).resolve().parent.parent / "spike_w3" / "02_shadow_replay.py"
    name = "w3_shadow_replay_stop_semantics"
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, p)
    m = importlib.util.module_from_spec(spec)
    sys.modules[name] = m
    spec.loader.exec_module(m)
    return m


def _schedule():
    """回放窗 [09-08 16:30, 09-09 04:30] 覆盖两天排班：仅 09-08 有中班（11h/休）。"""
    return {D: ("11h", "11h"),
            D + timedelta(days=1): (None, None)}


def _setup(monkeypatch):
    m = _load_m9()
    rec_predict, calls = _make_rec_predict()
    build_calls = []

    def fake_build_stop_baseline(conn, win_start, win_end, min_samples):
        build_calls.append((win_start, win_end, min_samples))
        return CLAMP_MAP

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
    monkeypatch.setattr(m, "build_stop_baseline", fake_build_stop_baseline)
    monkeypatch.setattr(m, "_prefetch_exits", lambda conn, s, e: {})
    monkeypatch.setattr(m, "predict", rec_predict)
    return m, calls, build_calls


def test_run_rolling_stopmap_empty_dict_is_true_nominal(monkeypatch):
    """stop_map={} → 真名义臂：不钳制、含 02:33:44–04:00 带 3 台（pred 108）；
    build_stop_baseline 不被调用（{} 直接透传，不触发 is None 自建分支），
    stop_cut = 名义班末 04:00、来源 nominal_end（agy 2.1：W4 基线对照臂的真名义入口）。"""
    m, calls, build_calls = _setup(monkeypatch)
    res = m.run_rolling(FakeConn(), DSSConfig(), START, END, _schedule(),
                        {}, frozenset(), stop_map={})
    assert build_calls == []
    mid = res["shifts"]["2026-09-08_mid"]
    for h in (3, 4, 5, 6):
        assert mid["pred_off"][h] == NOMINAL_PRED == mid["pred_on"][h]
    # 门锚点停工留痕 = 名义班末（未钳制）
    assert mid["stop"]["cut"] == MID_END and mid["stop"]["source"] == "nominal_end"
    # 每轮 predict 收到的都是 {}（原样透传，未被重载）
    assert calls and all(c["stop_map"] == {} for c in calls)
    assert all(c["stop_cut"] == MID_END and c["stop_source"] == "nominal_end"
               for c in calls)


def test_run_rolling_stopmap_none_selfbuilds_clamped_and_diff_is_band(monkeypatch):
    """stop_map=None → M1 默认：内部自建 + 钳制，带内 3 台剔除（pred 105）；
    build_stop_baseline 恰好调用一次（单一事实源、不逐轮重学），predict 收到的
    一律是自建 map（从不收到 None）；与 {} 臂的差 = 带内台数 3（agy 2.1 语义反转
    钉死：None ≠ predict 的「不钳制」名义）。"""
    m, calls, build_calls = _setup(monkeypatch)
    res_clamped = m.run_rolling(FakeConn(), DSSConfig(), START, END, _schedule(),
                                {}, frozenset(), stop_map=None)
    res_nominal = m.run_rolling(FakeConn(), DSSConfig(), START, END, _schedule(),
                                {}, frozenset(), stop_map={})
    mid_c = res_clamped["shifts"]["2026-09-08_mid"]
    mid_n = res_nominal["shifts"]["2026-09-08_mid"]
    # None = 自建一次（学习窗参数 = cfg 学习窗，与 takt 同源的 BASELINE_MIN_SAMPLES）
    assert len(build_calls) == 1
    # 钳制臂：带内 3 台剔除，stop_cut = 学习停工 02:33:44、来源 learned_default
    for h in (3, 4, 5, 6):
        assert mid_c["pred_off"][h] == CLAMP_PRED
    assert mid_c["stop"]["cut"] == LEARNED_STOP
    assert mid_c["stop"]["source"] == "learned_default"
    # 前 8 次调用 = None 臂（off/on × 4 锚点）：收到的都是自建 map，从不收到 None
    none_arm = calls[:8]
    assert len(none_arm) == 8
    assert all(c["stop_map"] is CLAMP_MAP for c in none_arm)
    # 语义差 = 带内台数（02:33:44–04:00 带，两臂各自锚点恒等）
    for h in (3, 4, 5, 6):
        assert mid_n["pred_off"][h] - mid_c["pred_off"][h] == BAND_N
        assert mid_n["pred_off"][h] == NOMINAL_PRED and mid_c["pred_off"][h] == CLAMP_PRED
