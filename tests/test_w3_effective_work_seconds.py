# -*- coding: utf-8 -*-
"""W5-P4 票3 effective_work_seconds 有效工时积分纯函数（spec v2 2026-10-17 agy 复审定案）。

全离线合成剖面驱动：无 DB 依赖、无逐车仿真（profile = hour -> P50 子映射，
票1 build_hourly_profile (kind,ttype,hour)->P50 产物按单一 (kind,ttype) 提取）。
覆盖：
- 10-14 10:00 锚点（agy 实测值）：自然 6.5h → 有效 ≈5.61h（容差 ±0.1h），
  权重 06-09h=1.00~1.16 早高峰 / 10h=0.69 午餐 / 11-14h=0.94~1.12 午后 /
  15h=0.55 交接 / 16h=0.63 收班；
- 无作息折损剖面（全 w=1.0）→ effective_hours = 自然时长；
- t ≥ stop_cut → 0（含 t = stop_cut 边界）；
- 剖面缺某 hour → fallback w=1.0（无作息折损；显式 P50=0.0 ≠ 缺 key）；
- 头/尾不足整小时段按小数小时数乘该段钟点权重；
- nominal_takt ≤ 0 → ValueError；naive datetime → TypeError（时区纪律同本模块）。
"""
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from spike_w3.predictor import effective_hours, effective_work_seconds

CST = ZoneInfo("Asia/Shanghai")
NOMINAL_TAKT = 51.0  # 日班新窗名义 takt JPH（spec v2 数据源节 v_nominal）


def _p50(w: float) -> float:
    """权重 → P50 JPH（P50 = w × nominal_takt，w(h) = P50(h)/nominal_takt 的逆）。"""
    return w * NOMINAL_TAKT


# 10-14 日班 11h 合成剖面（agy 实测权重序列，spec v2 §预测端消费；
# 票2 数据源方案复审 §四：06-09h=1.00~1.16 / 10h=0.69 / 11-14h=0.94~1.12 /
# 15h=0.55 / 16h=0.63）
DAY_11H_PROFILE = {
    6: _p50(1.00),
    7: _p50(1.08),
    8: _p50(1.10),
    9: _p50(1.16),
    10: _p50(0.69),
    11: _p50(0.98),
    12: _p50(1.12),
    13: _p50(1.02),
    14: _p50(0.94),
    15: _p50(0.55),
    16: _p50(0.63),
}


def test_anchor_1014_1000_effective_hours_5_61():
    """10-14 10:00 锚点（agy 实测 5.61h）：自然 6.5h → 有效 ≈5.61h（容差 ±0.1h）。

    0.69×1 + 0.98×1 + 1.12×1 + 1.02×1 + 0.94×1 + 0.55×1 + 0.63×0.5 = 5.615h
    （16:00–16:30 半时段 × 16h 权重 0.63；比自然 6.5h 折损 53min 有效作业）。"""
    t = datetime(2026, 10, 14, 10, 0, tzinfo=CST)
    stop_cut = datetime(2026, 10, 14, 16, 30, tzinfo=CST)
    assert effective_hours(t, stop_cut, DAY_11H_PROFILE, NOMINAL_TAKT) \
        == pytest.approx(5.61, abs=0.1)
    assert effective_work_seconds(t, stop_cut, DAY_11H_PROFILE, NOMINAL_TAKT) \
        == pytest.approx(5.61 * 3600, abs=0.1 * 3600)


def test_no_downtime_profile_equals_natural_hours():
    """无作息折损剖面（全小时 w=1.0）→ effective_hours = 自然时长（零折损）。"""
    flat = {h: NOMINAL_TAKT for h in range(24)}
    t = datetime(2026, 10, 14, 10, 0, tzinfo=CST)
    stop_cut = datetime(2026, 10, 14, 16, 30, tzinfo=CST)
    assert effective_hours(t, stop_cut, flat, NOMINAL_TAKT) == pytest.approx(6.5)
    assert effective_work_seconds(t, stop_cut, flat, NOMINAL_TAKT) \
        == pytest.approx(6.5 * 3600)


def test_t_ge_stop_cut_returns_zero():
    """t ≥ stop_cut → 0（无剩余工时；含 t = stop_cut 边界与 t > stop_cut）。"""
    stop_cut = datetime(2026, 10, 14, 16, 30, tzinfo=CST)
    for t in (stop_cut, stop_cut + timedelta(hours=1)):
        assert effective_work_seconds(t, stop_cut, DAY_11H_PROFILE, NOMINAL_TAKT) == 0.0
        assert effective_hours(t, stop_cut, DAY_11H_PROFILE, NOMINAL_TAKT) == 0.0


def test_missing_hour_fallback_w1():
    """剖面缺某 hour → fallback w=1.0（无作息折损）；空剖面 ≡ 全 fallback = 自然时长。"""
    partial = {10: _p50(0.69), 15: _p50(0.55)}  # 仅 10h/15h 有剖面，其余小时缺
    t = datetime(2026, 10, 14, 10, 0, tzinfo=CST)
    stop_cut = datetime(2026, 10, 14, 16, 30, tzinfo=CST)
    # 10h=0.69 + 11-14h 4h fallback 1.0 + 15h=0.55 + 16h 0.5h fallback 1.0 = 6.24h
    assert effective_hours(t, stop_cut, partial, NOMINAL_TAKT) \
        == pytest.approx(0.69 + 4.0 + 0.55 + 0.5)
    assert effective_hours(t, stop_cut, {}, NOMINAL_TAKT) == pytest.approx(6.5)


def test_explicit_zero_p50_is_full_rest_not_fallback():
    """显式 P50=0.0 ≠ 缺 key：全休 0 权重（不触发 fallback w=1.0）。"""
    profile = {10: 0.0, 11: NOMINAL_TAKT}
    t = datetime(2026, 10, 14, 10, 0, tzinfo=CST)
    stop_cut = datetime(2026, 10, 14, 12, 0, tzinfo=CST)
    # 10h 全休 0.0 + 11h 1.0 = 1.0h（若误走 fallback 会得 2.0h）
    assert effective_hours(t, stop_cut, profile, NOMINAL_TAKT) == pytest.approx(1.0)


def test_partial_hours_at_both_ends():
    """头/尾不足整小时段：头段取起始钟点权重、尾段取结束钟点权重，乘小数小时数。"""
    t = datetime(2026, 10, 14, 10, 30, tzinfo=CST)      # 头段 0.5h × 10h 权重 0.69
    stop_cut = datetime(2026, 10, 14, 15, 30, tzinfo=CST)  # 尾段 0.5h × 15h 权重 0.55
    # 0.5×0.69 + 11h×0.98 + 12h×1.12 + 13h×1.02 + 14h×0.94 + 0.5×0.55 = 4.68h
    assert effective_hours(t, stop_cut, DAY_11H_PROFILE, NOMINAL_TAKT) \
        == pytest.approx(0.5 * 0.69 + 0.98 + 1.12 + 1.02 + 0.94 + 0.5 * 0.55)


def test_nominal_takt_nonpositive_raises_valueerror():
    """nominal_takt ≤ 0 → ValueError（除零守卫）。"""
    t = datetime(2026, 10, 14, 10, 0, tzinfo=CST)
    stop_cut = datetime(2026, 10, 14, 16, 30, tzinfo=CST)
    for bad in (0.0, -1.0):
        with pytest.raises(ValueError):
            effective_work_seconds(t, stop_cut, DAY_11H_PROFILE, bad)


def test_naive_datetime_raises_typeerror():
    """naive t 或 naive stop_cut → TypeError（时区纪律同本模块 _require_aware）。"""
    t_naive = datetime(2026, 10, 14, 10, 0)
    stop_naive = datetime(2026, 10, 14, 16, 30)
    t_aware = datetime(2026, 10, 14, 10, 0, tzinfo=CST)
    stop_aware = datetime(2026, 10, 14, 16, 30, tzinfo=CST)
    with pytest.raises(TypeError):
        effective_work_seconds(t_naive, stop_aware, DAY_11H_PROFILE, NOMINAL_TAKT)
    with pytest.raises(TypeError):
        effective_work_seconds(t_aware, stop_naive, DAY_11H_PROFILE, NOMINAL_TAKT)
