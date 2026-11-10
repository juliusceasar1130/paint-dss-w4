# -*- coding: utf-8 -*-
"""票3 上游 hit_up 低估校准（DSS_REM_P50_CALIB，docs/28 核心约束配套，2026-11-10）。

契约（根因见 agy 审计 09 PART 4，KW42 11 班实测）：
- 上游站 rem mean 右偏（mean/p50 = 1.45~3.34x）把刚过站活车（gap 中位 0.03~0.96h）rem 拉大，
  硬阈值 r=α·budget/rem 把 +53.91 台/班真实完工车截 0（上游低估 −28.55 台/班，32 站口径）。
- 校准 = 统一引擎 shift（班次计数）模式下 rem 族（rem 三层回退 / loop_rem / loop_dur 兜底 /
  2D 链原表兜底）改消费 p50 列（row[0]）而非 mean 列（row[1]）。
- delay 两档本就消费 delay_p50_s（W4.4b）、cohort 混合本就消费 p50（resolve_cohort_p50）→ 不重复校准。
- mode='vehicle'（dashboard 单车 ETA）不受影响（本就 row[0]）；旧引擎/ND 回滚路径不消费。
- 铁律：与 DSS_SEG_SURVIVAL_ENABLED 配套开/关——单独上任一侧打破现网正负抵消、破门。
- 默认 0 = 零 diff（mean 列消费逐位不变，现网基线逐位不变）。
"""
import pytest

from spike_w2 import eta_v2 as E

T0 = 1_700_000_000  # 锚点秒（任意常量）
MODEL = "2N54Y-"
WEEK = "2026-W39"


def _tables(rem_row=(3600.0, 7200.0, 10800.0, 100),
            delay_row=(100.0, 50.0, 40, 40),
            loop_rem_row=None, loop_dur_row=None):
    """合成表：rem/delay 三层 ALL 行；loop 行可选。delay 行 = (delay_mean, delay_p50, n_fut, n_clean)。"""
    t = {
        "rem": {("17IS200", MODEL): rem_row} if rem_row else {},
        "loop_rem": {("16IS200", "2", MODEL): loop_rem_row} if loop_rem_row else {},
        "loop_dur": {("2", MODEL): loop_dur_row} if loop_dur_row else {},
        "takt": {},
        "fut_week": {}, "fut_all": {},
        "cohort": {}, "lineprob": {}, "quality": {},
        "expected_delay": {("17IS200", MODEL): delay_row} if delay_row else {},
        "expected_delay_shift": {},
        "purple_whitelist": frozenset(), "model_stability": {},
    }
    return t


def _unified(tables, mode="shift", station="17IS200", eff="0"):
    return E.estimate_event_unified(
        T0, station, None, None, MODEL, WEEK, tables,
        mode=mode, effective_flag=eff)  # effective_flag 直通（跳过在线状态机）


# ---------- 开关解析（_strict01 纪律） ----------

def test_env_switch_defaults_off(monkeypatch):
    monkeypatch.delenv("DSS_REM_P50_CALIB", raising=False)
    assert E.rem_p50_calib_enabled() is False


def test_env_switch_on_off_values(monkeypatch):
    monkeypatch.setenv("DSS_REM_P50_CALIB", "1")
    assert E.rem_p50_calib_enabled() is True
    monkeypatch.setenv("DSS_REM_P50_CALIB", "0")
    assert E.rem_p50_calib_enabled() is False


def test_env_switch_rejects_invalid(monkeypatch):
    monkeypatch.setenv("DSS_REM_P50_CALIB", "yes")
    with pytest.raises(ValueError):
        E.rem_p50_calib_enabled()


# ---------- 分支 B（eff='0' 主线）：rem 回退链 mean ↔ p50 ----------

def test_shift_mode_consumes_mean_when_off(monkeypatch):
    """默认 off：shift 模式 rem 回退消费 mean 列（7200s）——现网基线逐位回归钉。
    eta = t + round(mean + delay_p50) = t + 7250。"""
    monkeypatch.delenv("DSS_REM_P50_CALIB", raising=False)
    eta, used = _unified(_tables(), mode="shift")
    assert used is False
    assert eta == T0 + 7200 + 50


def test_shift_mode_consumes_p50_when_on(monkeypatch):
    """on：shift 模式改消费 p50 列（3600s）。eta = t + round(p50 + delay_p50) = t + 3650。"""
    monkeypatch.setenv("DSS_REM_P50_CALIB", "1")
    eta, _ = _unified(_tables(), mode="shift")
    assert eta == T0 + 3600 + 50


def test_vehicle_mode_unaffected_by_switch(monkeypatch):
    """vehicle 模式本就消费 p50：开关两态逐位一致（dashboard 单车 ETA 不受校准影响）。"""
    tables = _tables()
    for v in ("0", "1"):
        monkeypatch.setenv("DSS_REM_P50_CALIB", v)
        eta, _ = _unified(tables, mode="vehicle")
        assert eta == T0 + 3600 + 50


def test_delay_still_p50_when_on(monkeypatch):
    """delay 不受校准影响：两态均消费 delay_p50_s（50s），非 delay_mean（100s）。"""
    for v in ("0", "1"):
        monkeypatch.setenv("DSS_REM_P50_CALIB", v)
        eta, _ = _unified(_tables(), mode="shift")
        assert (eta - T0) % 100 == 50 % 100  # delay 分量恒 50s
    # 显式：off = mean(7200)+50，on = p50(3600)+50——delay 从未取过 100
    monkeypatch.setenv("DSS_REM_P50_CALIB", "0")
    assert _unified(_tables(), mode="shift")[0] == T0 + 7250
    monkeypatch.setenv("DSS_REM_P50_CALIB", "1")
    assert _unified(_tables(), mode="shift")[0] == T0 + 3650


def test_cohort_hit_base_unchanged_by_switch(monkeypatch):
    """cohort 混合本就消费 p50（行内混合，mode 无关）：开关两态逐位一致。"""
    cohort = {
        ("17IS200", "08", MODEL): (1000.0, 2000.0, 3000.0, 100),
        ("17IS200", "09", MODEL): (3000.0, 4000.0, 5000.0, 100),
    }
    lineprob = {(MODEL, WEEK): (0.6, 100)}
    t = _tables()
    t["cohort"] = cohort
    t["lineprob"] = lineprob
    base = 0.6 * 1000 + 0.4 * 3000  # = 1800（p50 混合，两态同值）
    for v in ("0", "1"):
        monkeypatch.setenv("DSS_REM_P50_CALIB", v)
        eta, used = _unified(t, mode="shift")
        assert used is True
        assert eta == T0 + int(round(base)) + 50


# ---------- 分支 A（eff ∈ {1,2} 环内）：loop_rem / loop_dur mean ↔ p50 ----------

def test_branch_a_loop_rem_mean_off_p50_on(monkeypatch):
    """环内车：off → loop_rem mean 列；on → p50 列。"""
    t = _tables(loop_rem_row=(500.0, 1500.0, 2500.0, 100))
    monkeypatch.setenv("DSS_REM_P50_CALIB", "0")
    eta_off, _ = _unified(t, mode="shift", station="16IS200", eff="2")
    assert eta_off == T0 + 1500  # mean，C8：不叠 delay
    monkeypatch.setenv("DSS_REM_P50_CALIB", "1")
    eta_on, _ = _unified(t, mode="shift", station="16IS200", eff="2")
    assert eta_on == T0 + 500    # p50


def test_branch_a_loop_dur_fallback_mean_off_l_on(monkeypatch):
    """loop_rem 缺 → loop_dur 兜底：off → l_mean；on → l（P50 兼容名）。"""
    t = _tables(loop_rem_row=None, loop_dur_row=(800.0, 1800.0, 2800.0, 100))
    monkeypatch.setenv("DSS_REM_P50_CALIB", "0")
    assert _unified(t, mode="shift", station="16IS200", eff="2")[0] == T0 + 1800
    monkeypatch.setenv("DSS_REM_P50_CALIB", "1")
    assert _unified(t, mode="shift", station="16IS200", eff="2")[0] == T0 + 800
    # vehicle 模式两态均取 l（row[0]）
    for v in ("0", "1"):
        monkeypatch.setenv("DSS_REM_P50_CALIB", v)
        assert _unified(t, mode="vehicle", station="16IS200", eff="2")[0] == T0 + 800


# ---------- G1 零 diff 回归钉（默认 off，逐位现状） ----------

def test_default_off_full_shift_semantics_unchanged(monkeypatch):
    """默认 off：shift 全语义回归钉——rem mean + delay p50 + cohort p50 混合 + 环内 mean。
    任何后续改动不得静默移动这些值（现网正负抵消基线的消费端锚点）。"""
    monkeypatch.delenv("DSS_REM_P50_CALIB", raising=False)
    assert _unified(_tables(), mode="shift")[0] == T0 + 7250           # rem mean 7200 + delay 50
    t = _tables(loop_rem_row=(500.0, 1500.0, 2500.0, 100))
    assert _unified(t, mode="shift", station="16IS200", eff="2")[0] == T0 + 1500  # 环内 mean（loop_rem 行 eff='2'）
    # rem 三层回退仍按 mean 列（前缀行）
    t2 = _tables(rem_row=None)
    t2["rem"][("17IS200", "ALL")] = (111.0, 222.0, 333.0, 100)
    assert _unified(t2, mode="shift")[0] == T0 + 222 + 50


def test_2d_gate_off_isolation(monkeypatch):
    """2D 门控 off（默认）时校准只动 rem 回退链：quad='direct'，cohort miss → rem 回退。"""
    monkeypatch.delenv("DSS_2D_GATE_ENABLED", raising=False)
    monkeypatch.setenv("DSS_REM_P50_CALIB", "1")
    eta, _ = _unified(_tables(), mode="shift")
    assert eta == T0 + 3650  # 与 2D 无关，rem p50 + delay p50


def test_path_prior_isolation_identical_across_calib_states(monkeypatch):
    """L-2③：路径先验命中（skiddest 准入 → 查表 → 返回 t+rem_path、delay=0）时，校准开关两态逐位一致
    （resolve_path_hierarchical 传原始 mode，不走 rem_mode 映射——封存层隔离钉）。"""
    # 行形状七元组：(p50_sec, mean_sec, p25_sec, p75_sec, n_cars, n_events, n_censored)
    tables = {"path_rem": {(MODEL, "17IS200", "22410", "0"): (700.0, 800.0, 600.0, 900.0, 100, 100, 0)}}
    for v in ("0", "1"):
        monkeypatch.setenv("DSS_REM_P50_CALIB", v)
        monkeypatch.setenv("DSS_PATH_PRIOR_ENABLED", "1")
        eta, _ = E.estimate_event_unified(
            T0, "17IS200", None, None, MODEL, WEEK, tables, mode="shift",
            effective_flag="0", skiddest="22410")
        assert eta == T0 + 800  # shift 模式消费 mean_sec=800；两态同值 = 隔离成立
    monkeypatch.delenv("DSS_PATH_PRIOR_ENABLED", raising=False)


def test_2d_gate_on_original_table_fallback_consumes_p50_when_on(monkeypatch):
    """L-2①：2D 门开 + 非 direct 象限 + 2D 表全空（服务链①②miss）→ resolve_2d_base ③ 原表兜底
    消费列随校准开关注定：off=mean(1000)、on=p50(500)。键 = (station, model)。"""
    tables = {
        "rem": {("17IS200", MODEL): (500.0, 1000.0, 500.0, 100)},  # (p50, mean, p90, n)
        "purple_whitelist": {MODEL},  # 紫白名单含 model + flag137='1' → two_color_purple 象限
    }
    monkeypatch.setenv("DSS_2D_GATE_ENABLED", "1")
    for v, expect in (("0", T0 + 1000), ("1", T0 + 500)):
        monkeypatch.setenv("DSS_REM_P50_CALIB", v)
        eta, _ = E.estimate_event_unified(
            T0, "17IS200", "1", None, MODEL, WEEK, tables, mode="shift", effective_flag="0")
        assert eta == expect, f"calib={v}: {eta} != {expect}"
    monkeypatch.delenv("DSS_2D_GATE_ENABLED", raising=False)
