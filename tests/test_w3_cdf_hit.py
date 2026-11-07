# -*- coding: utf-8 -*-
"""工单 B 第 1 步：CDF 概率命中（点值硬阈值 → 概率积分）。

契约（2026-11-05 三方合议 + A 组拍板）：
- 命中判据 `hit += 1 if rem ≤ budget·α else 0` 改为 `hit += P(rem_true ≤ budget·α)`。
- 分布：log-normal，由学表行 (p50, mean, p90, n) 的 p50/p90 定 sigma
  `sigma = (ln p90 − ln p50) / z_{0.9}`，`z_{0.9} = 1.2815515655446004`。
- 位置参数用**点值 rem**（已含 α/路径/cohort 缩放），即 `P = Φ((ln thr − ln rem)/sigma)`。
- 回退（任一不满足即回退点值，保零漂移）：
  ① 表行缺失；② p50 ≤ 0 或 p90 ≤ p50；③ rem ≤ 0；④ thr ≤ 0；
  ⑤ sigma ≤ 0.05（分布过窄）；⑥ sigma ≥ 1.2（复审 M7：分布过肥，远阈外灌水）；
  ⑦ effective_flag ∈ {1,2}（返修/黑顶环，与 rem_of 同口径，复审 M9）。
- 开关 `DSS_CDF_HIT_ENABLED`：0=关（默认，逐位零漂移），1=开。
"""
import math

import pytest

from spike_w3.predictor import cdf_hit_prob


# ---------- 纯函数：cdf_hit_prob ----------

def _row(p50=4 * 3600.0, mean=6 * 3600.0, p90=12 * 3600.0, n=100):
    return (p50, mean, p90, n)


def test_missing_row_falls_back_to_point_value():
    """表行缺失 → 点值语义（rem ≤ thr → 1.0，否则 0）。"""
    thr = 5 * 3600.0
    assert cdf_hit_prob(None, rem=3 * 3600.0, thr_seconds=thr) == 1.0
    assert cdf_hit_prob(None, rem=9 * 3600.0, thr_seconds=thr) == 0.0


def test_degenerate_distribution_falls_back_to_point_value():
    """p50 ≤ 0 或 p90 ≤ p50 → 点值回退。"""
    thr = 5 * 3600.0
    assert cdf_hit_prob(_row(p50=0.0, p90=0.0), rem=3 * 3600.0, thr_seconds=thr) == 1.0
    assert cdf_hit_prob(_row(p50=8 * 3600.0, p90=8 * 3600.0), rem=3 * 3600.0, thr_seconds=thr) == 1.0
    assert cdf_hit_prob(_row(p50=8 * 3600.0, p90=4 * 3600.0), rem=9 * 3600.0, thr_seconds=thr) == 0.0


def test_zero_threshold_gives_zero_probability():
    """thr ≤ 0 → 概率 0（无剩余预算，任何车都完不成）。"""
    assert cdf_hit_prob(_row(), rem=3600.0, thr_seconds=0.0) == 0.0
    assert cdf_hit_prob(_row(), rem=3600.0, thr_seconds=-10.0) == 0.0


def test_probability_at_point_value_is_half():
    """thr == rem → Φ(0) = 0.5（位置参数是 rem）。"""
    rem = 5 * 3600.0
    p = cdf_hit_prob(_row(), rem=rem, thr_seconds=rem)
    assert p == pytest.approx(0.5, abs=1e-6)


def test_probability_monotone_in_threshold():
    """thr 增大 → 概率单调不减。"""
    rem = 6 * 3600.0
    row = _row()
    prev = 0.0
    for h in range(1, 21):
        p = cdf_hit_prob(row, rem=rem, thr_seconds=h * 3600.0)
        assert 0.0 <= p <= 1.0
        assert p >= prev - 1e-12
        prev = p


def test_probability_bounds():
    """极端情形概率收敛到 0 / 1，不越界。"""
    row = _row(p50=4 * 3600.0, p90=12 * 3600.0)
    assert cdf_hit_prob(row, rem=1.0, thr_seconds=100 * 3600.0) > 0.99
    assert cdf_hit_prob(row, rem=100 * 3600.0, thr_seconds=1.0) < 0.01


def test_sigma_from_p50_p90():
    """sigma 由 (ln p90 − ln p50) / z90 定：手算校验一个中间点。"""
    p50, p90 = 4 * 3600.0, 12 * 3600.0
    z90 = 1.2815515655446004
    sigma = (math.log(p90) - math.log(p50)) / z90
    row = _row(p50=p50, p90=p90)
    rem = 5 * 3600.0
    thr = 8 * 3600.0
    expect = 0.5 * (1.0 + math.erf(((math.log(thr) - math.log(rem)) / sigma) / math.sqrt(2.0)))
    assert cdf_hit_prob(row, rem=rem, thr_seconds=thr) == pytest.approx(expect, rel=1e-9)


def test_too_narrow_distribution_falls_back():
    """sigma ≤ 0.05（p90/p50 极接近）→ 退化为点值，避免数值不稳。"""
    row = _row(p50=3600.0, p90=3600.0 * 1.02)  # ln(1.02)/1.2816 ≈ 0.0154 < 0.05
    thr = 4 * 3600.0
    assert cdf_hit_prob(row, rem=3600.0, thr_seconds=thr) == 1.0
    assert cdf_hit_prob(row, rem=10 * 3600.0, thr_seconds=thr) == 0.0


def test_rem_nonpositive_falls_back():
    """rem ≤ 0（异常输入）→ 点值回退。"""
    thr = 5 * 3600.0
    assert cdf_hit_prob(_row(), rem=0.0, thr_seconds=thr) == (1.0 if 0.0 <= thr else 0.0)

# ---------- resolve_rem_row：三层回退 + min_n 门 ----------

def test_resolve_rem_row_three_tier_fallback():
    """车型 → 前缀 → ALL 三层回退；n<min_n 的行视为不可用。"""
    from spike_w3.predictor import resolve_rem_row
    from spike_w2.eta_v2 import MIN_N
    good = (3600.0, 7200.0, 10800.0, MIN_N)
    tables = {"rem": {
        ("16IS200", "2N54Y-"): good,                        # 精确命中
        ("17IS200", "2N"): (4000.0, 8000.0, 12000.0, MIN_N),   # 前缀命中（生产前缀=LEFT(model,2)）
        ("18IS225", "ALL"): (5000.0, 9000.0, 14000.0, MIN_N),  # ALL 命中
    }}
    assert resolve_rem_row(tables, "16IS200", "2N54Y-") == good
    assert resolve_rem_row(tables, "17IS200", "2N54Y-")[0] == 4000.0
    assert resolve_rem_row(tables, "18IS225", "2N54Y-")[0] == 5000.0
    assert resolve_rem_row(tables, "99IS999", "2N54Y-") is None


def test_resolve_rem_row_respects_min_n():
    """n < MIN_N 的行不可用，落下一层。"""
    from spike_w3.predictor import resolve_rem_row
    from spike_w2.eta_v2 import MIN_N
    tables = {"rem": {
        ("16IS200", "2N54Y-"): (3600.0, 7200.0, 10800.0, MIN_N - 1),  # 样本不足
        ("16IS200", "ALL"): (5000.0, 9000.0, 14000.0, MIN_N),
    }}
    assert resolve_rem_row(tables, "16IS200", "2N54Y-")[0] == 5000.0


def test_resolve_rem_row_missing_table_is_none():
    from spike_w3.predictor import resolve_rem_row
    assert resolve_rem_row({}, "16IS200", "2N54Y-") is None
    assert resolve_rem_row({"rem": None}, "16IS200", "2N54Y-") is None


# ---------- 开关：DSS_CDF_HIT_ENABLED ----------

def test_env_switch_defaults_off(monkeypatch):
    """未设 → 0（关，零漂移默认）。"""
    from spike_w3.common import load_config
    monkeypatch.delenv("DSS_CDF_HIT_ENABLED", raising=False)
    assert load_config().cdf_hit_enabled == 0


def test_env_switch_on(monkeypatch):
    from spike_w3.common import load_config
    monkeypatch.setenv("DSS_CDF_HIT_ENABLED", "1")
    assert load_config().cdf_hit_enabled == 1


def test_env_switch_rejects_invalid(monkeypatch):
    from spike_w3.common import load_config
    monkeypatch.setenv("DSS_CDF_HIT_ENABLED", "yes")
    with pytest.raises(Exception):
        load_config()


# ---------- 复审 M7：sigma 上界护栏（远阈外灌水回退） ----------

def test_sigma_upper_bound_falls_back_to_point_value():
    """sigma ≥ _CDF_MAX_SIGMA（分布过肥，远阈外车被灌正概率）→ 点值回退。"""
    import spike_w3.predictor as P
    # p90 = 5·p50 → ln(5)/1.2816 = 1.256 ≥ 1.2 → 回退点值
    row = _row(p50=3600.0, p90=3600.0 * 5.0)
    thr = 4 * 3600.0
    assert P._CDF_MAX_SIGMA == 1.2
    # rem 远在阈内/阈外都应回退到点值（1[rem≤thr]）
    assert cdf_hit_prob(row, rem=3600.0, thr_seconds=thr) == 1.0
    assert cdf_hit_prob(row, rem=50 * 3600.0, thr_seconds=thr) == 0.0


def test_sigma_just_below_upper_bound_still_cdf():
    """sigma 略低于上界（如 0.9）仍走 CDF（不回退）。"""
    # p90/p50 = e^{0.9*1.2816} = e^{1.1534} = 3.169
    import math
    row = _row(p50=3600.0, p90=3600.0 * math.exp(0.9 * 1.2815515655446004))
    rem = 3600.0
    thr = 10 * 3600.0
    p = cdf_hit_prob(row, rem=rem, thr_seconds=thr)
    assert p > 0.99  # thr 远大于 rem，CDF 应接近 1（非点值回退的 1.0 也能区分）
    # 关键：确认没走点值回退——点值在此情形也是 1.0，故用 rem>thr 的情形区分
    p2 = cdf_hit_prob(row, rem=50 * 3600.0, thr_seconds=thr)
    assert 0.0 < p2 < 1.0  # CDF 给正概率；点值回退会给 0.0


# ---------- 复审 M9：CDF 排除口径与 rem_of 的 flag 解析一致 ----------

import types
import pytest as _pt


def _v(station="16IS200", flag137="0", flag="0", passed_oven=False, loop_exited=False):
    return types.SimpleNamespace(
        station=station, flag_137=flag137, flag=flag,
        passed_oven=passed_oven, loop_exited=loop_exited)


def test_cdf_effective_flag_dual_ring_on_uses_resolver(monkeypatch):
    """双环门开 → 走 resolve_effective_flag（137/出炉/出环守卫）。
    raw '2' + 137='1' + 未出炉 → effective '2'（黑顶，CDF 排除）。"""
    import spike_w2.eta_v2 as E
    import spike_w3.predictor as P
    monkeypatch.setenv("DSS_DUAL_RING", "1")
    # 用 monkeypatch 固定 dual_ring_enabled，避免 env 缓存串扰
    monkeypatch.setattr(E, "dual_ring_enabled", lambda: True)
    v = _v(flag137="1", flag="2", passed_oven=True)
    assert P._cdf_effective_flag(v) == "2"  # 黑顶环(已出炉) → 排除
    # raw '2' 但 137≠1（单色车）→ effective '0'（干净）→ CDF 适用
    v2 = _v(flag137="0", flag="2")
    assert P._cdf_effective_flag(v2) == "0"


def test_cdf_effective_flag_dual_ring_off_uses_raw(monkeypatch):
    """双环门关 → 直接用原始 139 位。"""
    import spike_w2.eta_v2 as E
    import spike_w3.predictor as P
    monkeypatch.setattr(E, "dual_ring_enabled", lambda: False)
    assert P._cdf_effective_flag(_v(flag="1")) == "1"
    assert P._cdf_effective_flag(_v(flag="2")) == "2"
    assert P._cdf_effective_flag(_v(flag="0")) == "0"


# ---------- 复审 M8/F4：predict() 接线缝（开关两态 / flag 回退 / MIN_N 门） ----------
from datetime import timedelta as _td
from spike_w3.common import DSSConfig
from spike_w3.predictor import predict
from spike_w3.stream_pipeline import Event, VehiclePool
from test_w3_phase4_predict import CST as _CST, DAY_T as _DAY_T, FakeConn as _FakeConn, FakeCursor as _FakeCursor
from test_w3_phase4_predict import _day_shift as _day_shift, _tables as _tables, _profile_pool as _profile_pool


def _pin_legacy(monkeypatch):
    monkeypatch.setenv("DSS_DUAL_RING", "0")
    monkeypatch.setenv("DSS_USE_NET_DELAY", "0")


def test_predict_cdf_on_changes_pred_vs_point_value(monkeypatch):
    """接线缝：同池同表，CDF 关=点值(0)，CDF 开=正概率 → 证明新分支真的被路由。"""
    _pin_legacy(monkeypatch)
    # rem p50=8h > 自然预算 6.5h → 点值 miss；CDF 给正概率
    pool = _profile_pool({"2N54Y-": 8 * 3600})
    tables = _tables({"2N54Y-": 8 * 3600})
    r_off = predict(_FakeConn(_FakeCursor([[(0,)]])), pool, _day_shift(), _DAY_T,
                    tables, frozenset(), DSSConfig(), hourly_profile=None)
    r_on = predict(_FakeConn(_FakeCursor([[(0,)]])), pool, _day_shift(), _DAY_T,
                  tables, frozenset(), DSSConfig(cdf_hit_enabled=1), hourly_profile=None)
    assert r_off["pred"] == 0.0
    assert 0.0 < r_on["pred"] < 1.0  # CDF 命中概率在 (0,1)
    # 关闭时 hit 是 int（pred=a+hit，a=0，hit=0）；开启后 pred 是 float
    assert isinstance(r_off["pred"], int)


def test_predict_cdf_excludes_rework_flag_car(monkeypatch):
    """M9：effective_flag≠0（返修/黑顶环）的车即便 CDF 开也回退点值。"""
    _pin_legacy(monkeypatch)
    pool = VehiclePool()
    body = "78202C9001"
    pool.ingest(Event(body, "2N54Y-", "01IS205", "0", _DAY_T - _td(hours=12), 1))
    pool.ingest(Event(body, "2N54Y-", "14IS260", "2", _DAY_T, 2))  # 最新事件 flag='2'
    pool._vehicles[body].body_type = "2N54Y-"
    tables = _tables({"2N54Y-": 8 * 3600})
    r_on = predict(_FakeConn(_FakeCursor([[(0,)]])), pool, _day_shift(), _DAY_T,
                  tables, frozenset(), DSSConfig(cdf_hit_enabled=1), hourly_profile=None)
    # flag='2' → CDF 排除 → 点值 miss（rem 8h > 6.5h 预算）→ pred=0
    assert r_on["pred"] == 0.0


def test_predict_cdf_min_n_row_falls_back(monkeypatch):
    """MIN_N 门：rem 表行 n<30 → resolve_rem_row 返 None → CDF 回退点值。"""
    _pin_legacy(monkeypatch)
    pool = _profile_pool({"2N54Y-": 8 * 3600})
    rem = {("14IS260", "2N54Y-"): (8 * 3600, 8.8 * 3600, 11.2 * 3600, 10)}  # n=10 < 30
    tables = {"rem": rem, "loop_rem": {}, "loop_dur": {}, "takt": {},
              "fut_week": {}, "fut_all": {}, "cohort": {}, "lineprob": {}, "quality": {}}
    r_on = predict(_FakeConn(_FakeCursor([[(0,)]])), pool, _day_shift(), _DAY_T,
                  tables, frozenset(), DSSConfig(cdf_hit_enabled=1), hourly_profile=None)
    assert r_on["pred"] == 0.0  # 点值回退（n 不足无有效 σ 行）
