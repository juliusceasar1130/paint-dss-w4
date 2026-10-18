# -*- coding: utf-8 -*-
"""W5 第1层 名义统一51：run_rolling 用学习窗 takt 作 nominal_takt（标称节拍一致性修复）。

背景：α 基线用学习窗 takt（build_takt_baseline，day/11h=51 / mid/11h=38），但
predict() 的 nominal_takt 缺省走"子剖面稳定小时中位"（day=53）——两处本该是同一个
量（"该班型标称节拍"）却差 3.9%，日班有效工时预算偏小、部分日班被低估。

修复（对齐 cap_map/stop_map 的 None 自建 + 注入 per-(kind,type) 模式）：
- run_rolling 收 nominal_takt_map: dict = None。
- **None = M 默认：用内部 build_takt_baseline 学出的 takt 基线**（run_rolling 本来就在
  L491 建 baseline 给 α，单一事实源、不重复聚合），按当前 shift 的 (kind,type) 取出 takt
  作 nominal_takt 透传 run_anchor_predict→predict。默认即一致（α 与有效工时预算同一
  标称节拍）。
- {}（空字典）= 不注入 nominal → predict 收 None（走原"子剖面稳定小时中位"fallback，
  真名义/对照臂入口，同 cap_map={} 语义）。
- 注入（非空）= 用注入 map（单一事实源，免重复聚合）。
- predict()/run_anchor_predict 签名不动（仍 nominal_takt: float）。
"""
from __future__ import annotations

import importlib.util
import sys
from datetime import date, datetime, time, timedelta
from pathlib import Path
from types import SimpleNamespace
from zoneinfo import ZoneInfo

from spike_w3.common import DSSConfig, Shift

TZ = ZoneInfo("Asia/Shanghai")
CFG = DSSConfig()


def _load_m9():
    p = Path(__file__).resolve().parent.parent / "spike_w3" / "02_shadow_replay.py"
    name = "w3_shadow_replay_nominal_takt_map"
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, p)
    m = importlib.util.module_from_spec(spec)
    sys.modules[name] = m
    spec.loader.exec_module(m)
    return m


class _FakeCursor:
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


def _schedule_both():
    """09-08 日班 11h + 中班 11h（同一天两班型，验证按 (kind,type) 分流）。"""
    return {date(2026, 9, 8): ("11h", "11h")}


def _make_rec_predict():
    calls = []

    def rec_predict(conn, pool, shift, t, tables, comp_excl, cfg, alpha=1.0,
                    stop_map=None, recent_flow=0, stale=False, cap_map=None,
                    hourly_profile=None, nominal_takt=None):
        calls.append({"kind": shift.kind, "type": shift.type, "t": t,
                      "alpha": alpha, "nominal_takt": nominal_takt})
        return {"pred": 0, "stop_cut": shift.end, "stop_source": "nominal_end",
                "cap_bound": False, "cap_rate": None, "by_vehicle": []}

    return rec_predict, calls


def _setup(monkeypatch, takt_baseline):
    m = _load_m9()
    rec_predict, calls = _make_rec_predict()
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
                        lambda conn, ws, we, n: takt_baseline)
    monkeypatch.setattr(m, "build_stop_baseline", lambda conn, ws, we, n: {})
    monkeypatch.setattr(m, "build_cap_baseline", lambda conn, ws, we, n: {})
    monkeypatch.setattr(m, "_prefetch_exits", lambda conn, s, e: {})
    monkeypatch.setattr(m, "predict", rec_predict)
    return m, calls


TAKT = {("day", "11h"): (51.0, 30, "direct"), ("mid", "11h"): (38.0, 30, "direct")}


def test_run_rolling_none_passthrough_to_fallback(monkeypatch):
    """nominal_takt_map=None（默认）→ 透传（predict 收 None，走原“子剖面稳定小时中位 53”
    fallback，守物理稳态基准）。agy2 2026-10-18 复审：51（α 分母毛节奏）与 53（作息掩码
    稳态流速）是不同物理量，默认不强制覆盖为 51（会破坏 w(h)≤1.0 + 与 α 双重虚增 8%）。"""
    m, calls = _setup(monkeypatch, TAKT)
    m.run_rolling(_FakeConn(), CFG,
                  datetime(2026, 9, 8, 4, 0, tzinfo=TZ),
                  datetime(2026, 9, 9, 4, 30, tzinfo=TZ), _schedule_both(),
                  {}, frozenset(), stop_map={}, cap_map={})
    assert calls, "应有 predict 调用"
    assert all(c["nominal_takt"] is None for c in calls), \
        f"None → 透传 predict 收 None（53 fallback），got {set(c['nominal_takt'] for c in calls)}"


def test_run_rolling_empty_dict_falls_back_to_none(monkeypatch):
    """nominal_takt_map={} → 不注入 nominal → predict 收 None（走原"子剖面稳定小时中位"
    fallback，真名义/对照臂入口，同 cap_map={} 语义）。"""
    m, calls = _setup(monkeypatch, TAKT)
    m.run_rolling(_FakeConn(), CFG,
                  datetime(2026, 9, 8, 4, 0, tzinfo=TZ),
                  datetime(2026, 9, 9, 4, 30, tzinfo=TZ), _schedule_both(),
                  {}, frozenset(), stop_map={}, cap_map={}, nominal_takt_map={})
    assert calls, "应有 predict 调用"
    assert all(c["nominal_takt"] is None for c in calls), \
        f"{{}} → predict 收 None，got {set(c['nominal_takt'] for c in calls)}"


def test_run_rolling_injected_map_used(monkeypatch):
    """注入非空 nominal_takt_map → 用注入值（单一事实源，免重复聚合）；与内部 takt 无关。"""
    m, calls = _setup(monkeypatch, TAKT)
    inj = {("day", "11h"): 55.0, ("mid", "11h"): 40.0}   # 故意不同于 TAKT
    m.run_rolling(_FakeConn(), CFG,
                  datetime(2026, 9, 8, 4, 0, tzinfo=TZ),
                  datetime(2026, 9, 9, 4, 30, tzinfo=TZ), _schedule_both(),
                  {}, frozenset(), stop_map={}, cap_map={}, nominal_takt_map=inj)
    by_kind = {}
    for c in calls:
        by_kind.setdefault(c["kind"], set()).add(c["nominal_takt"])
    assert by_kind.get("day") == {55.0}, f"注入 day 55，got {by_kind.get('day')}"
    assert by_kind.get("mid") == {40.0}, f"注入 mid 40，got {by_kind.get('mid')}"


def test_run_rolling_missing_key_falls_back_to_none(monkeypatch):
    """注入 map 缺某 (kind,type) 键 → 该班型 predict 收 None（走 fallback），不崩。"""
    m, calls = _setup(monkeypatch, TAKT)
    inj = {("mid", "11h"): 38.0}   # 无 day 键
    m.run_rolling(_FakeConn(), CFG,
                  datetime(2026, 9, 8, 4, 0, tzinfo=TZ),
                  datetime(2026, 9, 9, 4, 30, tzinfo=TZ), _schedule_both(),
                  {}, frozenset(), stop_map={}, cap_map={}, nominal_takt_map=inj)
    by_kind = {}
    for c in calls:
        by_kind.setdefault(c["kind"], set()).add(c["nominal_takt"])
    assert by_kind.get("day") == {None}, f"day 无键 → None，got {by_kind.get('day')}"
    assert by_kind.get("mid") == {38.0}, f"mid 有键 → 38，got {by_kind.get('mid')}"
