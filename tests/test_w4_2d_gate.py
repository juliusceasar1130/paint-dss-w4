# -*- coding: utf-8 -*-
"""工单A 137位×紫色支线二维门控 step 1 新缝单测（契约防护网）。

两方复审（agy/cc）均建议固化：resolve_quadrant 四象限真值表 / dss_2d_gate_enabled 严格 1/0 /
resolve_2d_base 桩返 None / estimate_event_unified 开关 0/1 零 diff（构造性质，逐位一致）。
无 DB 依赖（纯逻辑），step 1 桩恒返 None → 门控开/关全象限零 diff。
紫白名单走 tables['purple_whitelist']（estimate_event_unified 内部读取，非签名参数）。
"""
import pytest

from spike_w2 import eta_v2

T0 = 1_700_000_000  # 任意锚点 epoch 秒
WL = frozenset({"YM33J-", "XV38W-"})  # 紫白名单（示意）


def _tables(**kw):
    base = {"rem": {('10IS255', 'DM833-'): (30000, 30000, 30000, 50)},
            "loop_rem": {}, "loop_dur": {}, "takt": {},
            "fut_week": {}, "fut_all": {}, "cohort": {}, "lineprob": {},
            "quality": {}, "expected_delay": {},
            "purple_whitelist": WL}
    base.update(kw)
    return base


# ================= resolve_quadrant 四象限真值表（纯函数，唯一新缝） =================

def test_quad_q1_direct():
    assert eta_v2.resolve_quadrant('0', '2N54Y-', WL) == 'direct'


def test_quad_q2_purple():
    assert eta_v2.resolve_quadrant('0', 'YM33J-', WL) == 'purple'


def test_quad_q3_two_color():
    assert eta_v2.resolve_quadrant('1', 'DM833-', WL) == 'two_color'


def test_quad_q4_two_color_purple():
    assert eta_v2.resolve_quadrant('1', 'XV38W-', WL) == 'two_color_purple'


def test_quad_flag137_none_not_two_color():
    # 在线默认 None → 非双色
    assert eta_v2.resolve_quadrant(None, 'DM833-', WL) == 'direct'


def test_quad_flag137_invalid_not_two_color():
    # 非法值 '-' 不触发双色
    assert eta_v2.resolve_quadrant('-', 'DM833-', WL) == 'direct'


def test_quad_empty_whitelist_no_purple():
    assert eta_v2.resolve_quadrant('0', 'YM33J-', frozenset()) == 'direct'


def test_quad_none_whitelist_no_purple():
    # 白名单 None（缺失）→ 无紫，不崩
    assert eta_v2.resolve_quadrant('0', 'YM33J-', None) == 'direct'
    assert eta_v2.resolve_quadrant('1', 'DM833-', None) == 'two_color'


# ================= dss_2d_gate_enabled 严格 1/0（_strict01 纪律） =================

def test_gate_enabled_default_off(monkeypatch):
    monkeypatch.delenv('DSS_2D_GATE_ENABLED', raising=False)
    assert eta_v2.dss_2d_gate_enabled() is False


def test_gate_enabled_on(monkeypatch):
    monkeypatch.setenv('DSS_2D_GATE_ENABLED', '1')
    assert eta_v2.dss_2d_gate_enabled() is True


def test_gate_enabled_off(monkeypatch):
    monkeypatch.setenv('DSS_2D_GATE_ENABLED', '0')
    assert eta_v2.dss_2d_gate_enabled() is False


def test_gate_enabled_invalid_raises(monkeypatch):
    # D6 纪律：非法值报错（严格 1/0）
    monkeypatch.setenv('DSS_2D_GATE_ENABLED', '2')
    with pytest.raises(ValueError):
        eta_v2.dss_2d_gate_enabled()


# ================= resolve_2d_base 全链（step 3：cohort_2d 抢占 → rem_2d → 原表） =================

def test_2d_base_no_2d_row_falls_to_original():
    # 无 2D 行 → 落原 dim_remaining_time（fell_to_original=True）
    tables = _tables(rem={('10IS255', 'DM833-'): (30000, 30000, 30000, 50)})
    base, used_cohort, fell = eta_v2.resolve_2d_base(tables, 'two_color', '10IS255', 'DM833-', 'vehicle', 'W42')
    assert base == 30000
    assert used_cohort is False
    assert fell is True


def test_2d_base_rem2d_model_row():
    # rem_2d 车型行(n≥30) → 用 2D（fell_to_original=False）
    tables = _tables(rem_2d={('10IS255', 'DM833-', 'two_color'): (69000, 69000, 69000, 169)})
    base, used_cohort, fell = eta_v2.resolve_2d_base(tables, 'two_color', '10IS255', 'DM833-', 'vehicle', 'W42')
    assert base == 69000
    assert used_cohort is False
    assert fell is False


def test_2d_base_rem2d_prefix_fallback():
    # rem_2d 车型无行、前缀行有 → 用前缀（N4 前缀层）
    tables = _tables(rem_2d={('10IS255', 'DM', 'two_color'): (50000, 50000, 50000, 200)})
    base, used_cohort, fell = eta_v2.resolve_2d_base(tables, 'two_color', '10IS255', 'DM833-', 'vehicle', 'W42')
    assert base == 50000
    assert fell is False


def test_2d_base_cohort_preemption():
    # cohort_2d 双 cohort 齐全 → 抢占（used_cohort=True），w08 加权
    tables = _tables(
        cohort_2d={('10IS255', 'DM833-', '08', 'two_color'): (70000, 70000, 70000, 50),
                   ('10IS255', 'DM833-', '09', 'two_color'): (80000, 80000, 80000, 50)},
        lineprob_2d={('DM833-', 'two_color'): (0.8, 1000)})
    base, used_cohort, fell = eta_v2.resolve_2d_base(tables, 'two_color', '10IS255', 'DM833-', 'vehicle', 'W42')
    assert used_cohort is True
    assert fell is False
    assert abs(base - (0.8 * 70000 + 0.2 * 80000)) < 1e-6


def test_2d_base_cohort_partial_no_preemption():
    # 双 cohort 不齐（仅 08）→ 不抢占，落 rem_2d/原表
    tables = _tables(
        cohort_2d={('10IS255', 'DM833-', '08', 'two_color'): (70000, 70000, 70000, 50)},
        rem_2d={('10IS255', 'DM833-', 'two_color'): (69000, 69000, 69000, 169)})
    base, used_cohort, fell = eta_v2.resolve_2d_base(tables, 'two_color', '10IS255', 'DM833-', 'vehicle', 'W42')
    assert base == 69000
    assert used_cohort is False
    assert fell is False


# ================= estimate_event_unified 开关 0/1 零 diff（构造性质） =================

@pytest.mark.parametrize("f137,model,quad", [
    ('0', '2N54Y-', 'direct'),           # Q1
    ('0', 'YM33J-', 'purple'),           # Q2
    ('1', 'DM833-', 'two_color'),        # Q3
    ('1', 'XV38W-', 'two_color_purple'), # Q4
])
def test_gate_on_off_zero_diff_all_quadrants(monkeypatch, f137, model, quad):
    # step 1 桩恒返 None → 门控开/关全象限走原路径，逐位一致
    tables = _tables(rem={('10IS255', model): (30000, 30000, 30000, 50)})
    pos = (T0, '10IS255', f137, '0', model, 'W42', tables, 'vehicle')
    kw = dict(effective_flag='0')
    monkeypatch.setenv('DSS_2D_GATE_ENABLED', '0')
    off = eta_v2.estimate_event_unified(*pos, **kw)
    monkeypatch.setenv('DSS_2D_GATE_ENABLED', '1')
    on = eta_v2.estimate_event_unified(*pos, **kw)
    assert off == on, f"gate 0/1 零 diff 破坏（{quad}）: {off} != {on}"


def test_gate_on_off_eta_value(monkeypatch):
    # 具体值核验：base=30000 秒，delay=0 → eta = T0 + 30000（门控开，Q3 落原路径）
    tables = _tables()
    monkeypatch.setenv('DSS_2D_GATE_ENABLED', '1')
    eta, used_cohort = eta_v2.estimate_event_unified(
        T0, '10IS255', '1', '0', 'DM833-', 'W42', tables, 'vehicle', effective_flag='0')
    assert eta == T0 + 30000
    assert used_cohort is False


# ================= P1 护栏（稳定性分类器：nonstable/unknown/缺失→回退原路径，stable→2D 链） =================

REM2D = {('10IS255', 'DM833-', 'two_color'): (69000, 69000, 69000, 169)}  # 2D 行
REM_ORIG = {('10IS255', 'DM833-'): (30000, 30000, 30000, 50)}            # 原表行（值不同，可区分）


def _stab_tables(cls, monkeypatch):
    tables = _tables(rem=REM_ORIG, rem_2d=REM2D)
    if cls is not None:
        tables['model_stability'] = {('two_color', 'DM833-'): cls}
    monkeypatch.setenv('DSS_2D_GATE_ENABLED', '1')
    return tables


def test_guard_nonstable_falls_to_original(monkeypatch):
    # nonstable → 护栏回退原路径，用原表 rem(30000) 而非 2D(69000)
    tables = _stab_tables('nonstable', monkeypatch)
    eta, _ = eta_v2.estimate_event_unified(
        T0, '10IS255', '1', '0', 'DM833-', 'W42', tables, 'vehicle', effective_flag='0')
    assert eta == T0 + 30000, f"nonstable 应回退原表(30000)，实际 {eta-T0}"


def test_guard_stable_uses_2d(monkeypatch):
    # stable → 护栏不触发，走 2D 链用 rem_2d(69000)
    tables = _stab_tables('stable', monkeypatch)
    eta, _ = eta_v2.estimate_event_unified(
        T0, '10IS255', '1', '0', 'DM833-', 'W42', tables, 'vehicle', effective_flag='0')
    assert eta == T0 + 69000, f"stable 应走 2D 链(69000)，实际 {eta-T0}"


def test_guard_unknown_falls_to_original(monkeypatch):
    # unknown → 护栏回退原路径
    tables = _stab_tables('unknown', monkeypatch)
    eta, _ = eta_v2.estimate_event_unified(
        T0, '10IS255', '1', '0', 'DM833-', 'W42', tables, 'vehicle', effective_flag='0')
    assert eta == T0 + 30000


def test_guard_missing_falls_to_original(monkeypatch):
    # model_stability 有表（非空，含其他车型）但 DM833- 缺失 → 默认护栏回退原路径
    tables = _tables(rem=REM_ORIG, rem_2d=REM2D,
                     model_stability={('two_color', 'OTHER-'): 'stable'})
    monkeypatch.setenv('DSS_2D_GATE_ENABLED', '1')
    eta, _ = eta_v2.estimate_event_unified(
        T0, '10IS255', '1', '0', 'DM833-', 'W42', tables, 'vehicle', effective_flag='0')
    assert eta == T0 + 30000, f"非空表中缺失车型应默认护栏回退原表(30000)，实际 {eta-T0}"


def test_guard_empty_stability_no_guard(monkeypatch):
    # model_stability 空 dict = 无护栏（全走 2D 链，零漂移）
    tables = _tables(rem=REM_ORIG, rem_2d=REM2D, model_stability={})
    monkeypatch.setenv('DSS_2D_GATE_ENABLED', '1')
    eta, _ = eta_v2.estimate_event_unified(
        T0, '10IS255', '1', '0', 'DM833-', 'W42', tables, 'vehicle', effective_flag='0')
    assert eta == T0 + 69000, f"空 stability 应无护栏走 2D 链(69000)，实际 {eta-T0}"
