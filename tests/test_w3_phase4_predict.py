# -*- coding: utf-8 -*-
"""W5-P4 票4：predict() 接有效工时（单车 ETA 判定 + M2 Cap 预算）。

spec v2 预测端有效工时积分（agy 两轮复审定案）。全离线合成池单测
（prior art = test_w3_cap_predict.py 的合成池 predict 模式 + FakeConn/FakeCursor）。
覆盖 5 场景：
1. hourly_profile=None → 原逻辑逐字节不变（向后兼容），新字段中性值
   （profile_applied=False / effective_hours=自然工时）。
2. 有 profile（10-14 日班权重：10h 午餐 / 15h 交接 / 16h 收班折损）→ 原卡
   15:30-16:30 带的车被精准挤出（hit 下降），日班早高峰高估真修。
3. M2 Cap 预算工时换 effective_hours（74×5.59 收缩自 74×6.5），Cap 钳制生效。
4. 中班 profile（18-20h 晚餐凹陷）→ 中班预测正确折损；日班 profile 不污染中班
   （严格班次型隔离，防回归门禁）。
5. 返回值 effective_hours / profile_applied 正确。

红线：不改 build_takt_baseline / G2 actual；向后兼容（hourly_profile=None=现状）。
"""
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from spike_w3.common import DSSConfig, Shift
from spike_w3.stream_pipeline import Event, VehiclePool
from test_w3_predictor import CST, FakeConn, FakeCursor


@pytest.fixture(autouse=True)
def _pin_legacy_engine(monkeypatch):
    """W4.3d：旧引擎（DUAL_RING=0 + DSS_USE_NET_DELAY=0）行为回归钉死。"""
    monkeypatch.setenv("DSS_DUAL_RING", "0")
    monkeypatch.setenv("DSS_USE_NET_DELAY", "0")


DAY_ATTR = datetime(2026, 9, 8, 4, 45, tzinfo=CST)
DAY_END = datetime(2026, 9, 8, 16, 30, tzinfo=CST)
DAY_T = datetime(2026, 9, 8, 10, 0, 0, tzinfo=CST)   # 自然 6.5h


def _day_shift():
    return Shift(kind="day", day=date(2026, 9, 8), work_start=DAY_ATTR,
                 attr_start=DAY_ATTR, end=DAY_END, type="11h")


def _day_profile():
    """10-14 日班 11h 剖面 (kind,ttype,hour)->(p50,n)：normal=51，
    10h 午餐 36 / 15h 交接 30 / 16h 收班 30。nominal_takt=51。"""
    prof = {}
    for h in range(5, 17):
        p50 = {10: 36.0, 15: 30.0, 16: 30.0}.get(h, 51.0)
        prof[("day", "11h", h)] = (p50, 100)
    return prof


def _profile_pool(rem_by_type: dict, t: datetime = DAY_T) -> VehiclePool:
    """合成池：每 body_type 一台产品车在 14IS260、flag=0、last=t（新鲜）。"""
    pool = VehiclePool()
    i = 0
    for bt in rem_by_type:
        i += 1
        body = f"78202C{i:04d}"
        pool.ingest(Event(body, "2N54Y-", "01IS205", "0", t - timedelta(hours=12), i * 2 - 1))
        pool.ingest(Event(body, "2N54Y-", "14IS260", "0", t, i * 2))
        pool._vehicles[body].body_type = bt  # 钉 body_type（rem 查表键）
    return pool


def _tables(rem_by_type: dict) -> dict:
    """合成表：主分布 P50 = 各 body_type 的 rem（fut_all 空 → rem_of = rem 整值）。"""
    rem = {}
    for bt, r in rem_by_type.items():
        rem[("14IS260", bt)] = (float(r), float(r) * 1.1, float(r) * 1.4, 100)
    return {
        "rem": rem, "loop_rem": {}, "loop_dur": {}, "takt": {},
        "fut_week": {}, "fut_all": {}, "cohort": {}, "lineprob": {}, "quality": {},
    }


def test_profile_none_backward_compat():
    """hourly_profile=None → 原逻辑逐字节不变：4 车 rem=20000/21000/23000/24000，
    名义 6.5h（23400s）内 20000/21000/23000 命中（hit=3），pred=A+3=33。
    新字段中性值 profile_applied=False / effective_hours=6.5。"""
    from spike_w3.predictor import predict

    rem = {"A": 20000, "B": 21000, "C": 23000, "D": 24000}
    pool, tables = _profile_pool(rem), _tables(rem)
    r = predict(FakeConn(FakeCursor([[(30,)]])), pool, _day_shift(), DAY_T,
                tables, frozenset(), DSSConfig())
    assert r["A"] == 30 and r["inproc"] == 4
    assert r["pred"] == 33                      # 30 + 3（20000/21000/23000 命中）
    assert r["profile_applied"] is False
    assert r["effective_hours"] == pytest.approx(6.5)


def test_profile_excludes_afternoon_band():
    """有 profile → 有效工时 5.59h（< 自然 6.5h）：21000/23000 落 15:30-16:30 带被挤出，
    仅 20000 命中（hit=1），pred=A+1=31。日班早高峰高估真修（agy 45-60 台挤出逻辑）。"""
    from spike_w3.predictor import predict

    rem = {"A": 20000, "B": 21000, "C": 23000, "D": 24000}
    pool, tables = _profile_pool(rem), _tables(rem)
    r = predict(FakeConn(FakeCursor([[(30,)]])), pool, _day_shift(), DAY_T,
                tables, frozenset(), DSSConfig(), hourly_profile=_day_profile(),
                nominal_takt=51.0)
    assert r["inproc"] == 4
    assert r["pred"] == 31                      # 30 + 1（仅 20000 命中）
    assert r["profile_applied"] is True
    # 有效工时 ≈ 5.59h（10h=36/51=0.706 + 11-14h=4×1.0 + 15h=30/51=0.588 + 16h=0.5×30/51=0.294）
    assert r["effective_hours"] == pytest.approx(5.588, abs=0.01)


def test_profile_cap_budget_shrinks():
    """M2 Cap 预算工时换 effective_hours：Cap=74，名义 74×6.5=481 → 有效 74×5.59=414。
    池膨胀（hit 远超 Cap 预算）→ pred 被钳到 A + Cap×有效工时（收缩后更小）。"""
    from spike_w3.predictor import predict

    # 50 台全 rem=1000s（全命中，hit=50）；Cap=5 → 名义 Cap×工时 = 5×6.5 = 32.5 < 50 → 绑
    rem = {f"T{i}": 1000 for i in range(50)}
    pool, tables = _profile_pool(rem), _tables(rem)
    cap_map = {("day", "11h"): (5.0, 50, "direct")}

    r_nominal = predict(FakeConn(FakeCursor([[(30,)]])), pool, _day_shift(), DAY_T,
                        tables, frozenset(), DSSConfig(), cap_map=cap_map)
    assert r_nominal["cap_bound"] is True
    assert r_nominal["pred"] == pytest.approx(30 + 5 * 6.5)   # 30 + 32.5

    r_profile = predict(FakeConn(FakeCursor([[(30,)]])), pool, _day_shift(), DAY_T,
                        tables, frozenset(), DSSConfig(), cap_map=cap_map,
                        hourly_profile=_day_profile(), nominal_takt=51.0)
    assert r_profile["cap_bound"] is True
    # Cap 预算收缩：5 × 5.588 ≈ 27.94（< 32.5），pred 钳到更小值
    assert r_profile["pred"] == pytest.approx(30 + 5 * 5.588, abs=0.1)
    assert r_profile["pred"] < r_nominal["pred"]


def test_mid_profile_not_polluted_by_day():
    """严格班次型隔离（防回归门禁）：日班 profile 不污染中班。
    中班 shift（type=11h）+ 只提供日班 profile → 型提取子剖面为空 →
    profile_applied=False、有效工时=自然 6.5h（同无 profile 行为，不折损）。"""
    from spike_w3.predictor import predict
    from test_w3_cap_predict import _mid_feed_pool, _mid_shift

    pool, tables, t = _mid_feed_pool()
    shift = _mid_shift()   # kind=mid, type=11h
    # 只传日班 profile（无 mid 键）→ 中班型提取为空 → 不折损
    r = predict(FakeConn(FakeCursor([[(30,)]])), pool, shift, t, tables,
                frozenset(), DSSConfig(), hourly_profile=_day_profile(),
                nominal_takt=51.0)
    assert r["profile_applied"] is False          # 日班 profile 不作用于中班
    assert r["effective_hours"] == pytest.approx(6.5)  # 自然工时（无折损）


def test_mid_profile_damps_mid_shift():
    """中班 profile（18h 晚餐凹陷）→ 中班预测正确折损（profile_applied=True，
    有效工时 < 自然 6.5h）。"""
    from spike_w3.predictor import predict
    from test_w3_cap_predict import _mid_feed_pool, _mid_shift

    pool, tables, t = _mid_feed_pool()   # 锚点 21:30，span [21:30, 04:00) = 6.5h
    shift = _mid_shift()   # kind=mid, type=11h, end=04:00
    # 中班 profile：0h=10（夜半交接凹陷，在 span 内）/ 其余 46（normal），nominal=46
    mid_prof = {}
    for h in (21, 22, 23, 0, 1, 2, 3):
        p50 = {0: 10.0}.get(h, 46.0)
        mid_prof[("mid", "11h", h)] = (p50, 100)
    r = predict(FakeConn(FakeCursor([[(30,)]])), pool, shift, t, tables,
                frozenset(), DSSConfig(), hourly_profile=mid_prof, nominal_takt=46.0)
    assert r["profile_applied"] is True
    # 0h 夜半凹陷折损：有效工时 = 0.5(21h) + 1(22) + 1(23) + 10/46(0h) + 1(1) + 1(2) + 1(3)
    # ≈ 0.5+1+1+0.217+1+1+1 = 5.717h < 自然 6.5h
    assert r["effective_hours"] == pytest.approx(5.717, abs=0.01)
    assert r["effective_hours"] < 6.5
