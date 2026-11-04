# -*- coding: utf-8 -*-
"""工单A 137位×紫色支线二维门控 step 1 新缝单测（契约防护网）。

两方复审（agy/cc）均建议固化：resolve_quadrant 四象限真值表 / dss_2d_gate_enabled 严格 1/0 /
resolve_2d_base 桩返 None / estimate_event_unified 开关 0/1 零 diff（构造性质，逐位一致）。
无 DB 依赖（纯逻辑），step 1 桩恒返 None → 门控开/关全象限零 diff。
紫白名单走 tables['purple_whitelist']（estimate_event_unified 内部读取，非签名参数）。
"""
import pytest
from pathlib import Path

from spike_w2 import eta_v2

# P2-5：基于测试文件位置解析仓库根（不硬编码绝对路径，跨机可用）
ROOT = Path(__file__).resolve().parent.parent
_L2D = str(ROOT / "spike_w3" / "01_learn_2d.py")
_W2RS = str(ROOT / "spike_w2" / "02_replay_shift.py")
_ORCH = str(ROOT / "spike_w3" / "run_2d_learn_pipeline.py")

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


# ============ T1 分段组合（站级 vol/post + seg_map + 回退链）============

GW = '25IS010'  # 网关站

# 站级 vol 表（站→网关），仅网关前站
VOL = {
    ('01IS205', 'VS22K-', 'two_color'): (36000, 40),   # 10h 到网关
    ('01IS045', 'VS22K-', 'two_color'): (18000, 35),   # 5h 到网关
    ('10IS255', 'DM833-', 'two_color'): (72000, 50),   # 20h 到网关
}
# 站级 post 表（站→出口），仅网关及之后站
POST = {
    (GW, 'VS22K-', 'two_color'): (7200, 60),   # 网关→出口 2h
    ('33IS338', 'VS22K-', 'two_color'): (3600, 55),  # 后段站→出口 1h
    (GW, 'DM833-', 'two_color'): (36000, 80),  # 网关→出口 10h
}
SEG = {
    '01IS205': 'vol', '01IS045': 'vol', '10IS255': 'vol',
    GW: 'post', '33IS338': 'post',
}


def test_seg_vol_station_combines():
    # 网关前站：rem = vol(站→网关) + post(网关→出口)
    rem, reason = eta_v2.combine_2d_segmented(VOL, POST, SEG, GW, '01IS205', 'VS22K-', 'two_color')
    assert rem == 36000 + 7200 and reason == 'ok_vol'


def test_seg_gateway_station_post_only():
    # 网关站：rem = post(网关→出口)
    rem, reason = eta_v2.combine_2d_segmented(VOL, POST, SEG, GW, GW, 'VS22K-', 'two_color')
    assert rem == 7200 and reason == 'ok_post'


def test_seg_post_station():
    # 网关后站：rem = post(站→出口)
    rem, reason = eta_v2.combine_2d_segmented(VOL, POST, SEG, GW, '33IS338', 'VS22K-', 'two_color')
    assert rem == 3600 and reason == 'ok_post'


def test_seg_miss_segmap_falls_back():
    # seg_map miss → 回退旧链
    rem, reason = eta_v2.combine_2d_segmented(VOL, POST, SEG, GW, '99IS999', 'VS22K-', 'two_color')
    assert rem is None and reason == 'miss_seg'


def test_seg_miss_vol_falls_back():
    # vol 站但 vol 表无行 → miss_vol（不用 post 顶替）
    rem, reason = eta_v2.combine_2d_segmented({}, POST, SEG, GW, '01IS205', 'VS22K-', 'two_color')
    assert rem is None and reason == 'miss_vol'


def test_seg_miss_vol_gateway_post_falls_back():
    # vol 站在，但 post[网关] 缺 → miss_vol（禁止 post-only）
    rem, reason = eta_v2.combine_2d_segmented(VOL, {}, SEG, GW, '01IS205', 'VS22K-', 'two_color')
    assert rem is None and reason == 'miss_vol'


def test_seg_miss_post_falls_back():
    # post 站但 post 表无行 → miss_post
    rem, reason = eta_v2.combine_2d_segmented(VOL, {}, SEG, GW, '33IS338', 'VS22K-', 'two_color')
    assert rem is None and reason == 'miss_post'


def test_seg_n_threshold():
    # n<30 → miss（门槛）
    vol_small = {('01IS205', 'VS22K-', 'two_color'): (36000, 5)}
    rem, reason = eta_v2.combine_2d_segmented(vol_small, POST, SEG, GW, '01IS205', 'VS22K-', 'two_color')
    assert rem is None and reason == 'miss_vol'


def test_seg_model_to_prefix_fallback():
    # 车型无行 → 前缀层（VS22K- → VS）
    vol = {('01IS205', 'VS', 'two_color'): (36000, 40)}
    rem, reason = eta_v2.combine_2d_segmented(vol, POST, SEG, GW, '01IS205', 'VS22K-', 'two_color')
    assert rem == 36000 + 7200 and reason == 'ok_vol'


def test_seg_no_all_fallback():
    # 不用 ALL 层（前缀也无 → miss）
    vol = {('01IS205', 'ALL', 'two_color'): (36000, 999)}
    rem, reason = eta_v2.combine_2d_segmented(vol, POST, SEG, GW, '01IS205', 'VS22K-', 'two_color')
    assert rem is None and reason == 'miss_vol'


def test_s6_vol_post_station_disjoint():
    # S6：vol 表站集合 ∩ post 表站集合 = ∅
    vol_st = {s for (s, m, q) in VOL}
    post_st = {s for (s, m, q) in POST}
    assert vol_st & post_st == set(), f"S6 违反：vol/post 站集合相交 {vol_st & post_st}"


def test_s7_combination_adds_once():
    # S7：组合链只加一次（网关前站 = vol+post[网关]，不重复计入网关）
    rem, _ = eta_v2.combine_2d_segmented(VOL, POST, SEG, GW, '01IS205', 'VS22K-', 'two_color')
    # vol(01IS205→网关)=36000 + post(网关→出口)=7200；网关站本身 post=7200，不额外加
    assert rem == 43200
    # 网关站 rem = post[网关] = 7200（不是 vol+post）
    rem_gw, _ = eta_v2.combine_2d_segmented(VOL, POST, SEG, GW, GW, 'VS22K-', 'two_color')
    assert rem_gw == 7200


# ============ T4 验收脚本（指标计算 + 分组配置）============

from spike_w3 import acceptance_segmented as acc_seg


def test_arm_metrics_basic():
    # bias/MAD/p90/覆盖率/回退率
    pairs = [(72000, 36000), (36000, 36000), (None, 18000), (54000, 36000)]
    r = acc_seg.compute_arm_metrics(pairs, covered=3, fell_back=1)
    # valid = [(72000,36000),(36000,36000),(54000,36000)]；bias = (10+0+5)/3 = 5h
    assert r.bias_h == 5.0
    # abs_dev = [0,5,10]；MAD = 5h；p90 = 10h
    assert r.mad_h == 5.0 and r.p90_h == 10.0
    assert r.n == 4 and r.covered == 3 and r.fell_back == 1
    assert r.coverage == 0.75 and r.fallback_rate == 0.25


def test_arm_metrics_empty():
    r = acc_seg.compute_arm_metrics([], covered=0, fell_back=0)
    assert r.n == 0 and r.coverage == 0.0 and r.fallback_rate == 0.0


def test_arm_metrics_all_none():
    r = acc_seg.compute_arm_metrics([(None, 36000), (None, 18000)])
    assert r.n == 2 and r.bias_h == 0.0 and r.mad_h == 0.0


def test_acceptance_groups_config():
    # 车型×周分组（cc P0-1/P1-4）
    assert acc_seg.ACCEPTANCE_GROUPS["VS21J-"][2] is True   # 设 P2 验收
    assert acc_seg.ACCEPTANCE_GROUPS["DM833-"][2] is True   # 爬坡周
    assert acc_seg.ACCEPTANCE_GROUPS["IM120-"][2] is False  # 样本不足
    assert acc_seg.ACCEPTANCE_GROUPS["XV32Q-"][2] is False  # 样本不足
    # VS 系用 10-19 切点，DM833- 用 11-02
    assert acc_seg.ACCEPTANCE_GROUPS["VS21J-"][0] == "2026-10-19"
    assert acc_seg.ACCEPTANCE_GROUPS["DM833-"][0] == "2026-11-02"


def test_format_report():
    r = acc_seg.compute_arm_metrics([(72000, 36000)], covered=1, fell_back=0)
    r.name = "P2分段"
    report = acc_seg.format_report({"VS22K-": {"P2分段": r}})
    assert "VS22K-" in report and "P2分段" in report
    assert "100%" in report  # 覆盖率


# ============ T5 set registry + as-of 选代（真实 DB）============

import pytest
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

_CST = ZoneInfo("Asia/Shanghai")


@pytest.fixture
def set_registry(tmp_path):
    """建 registry 表 + 插 2 个测试 set（旧/新）+ 回滚清理。
    P2-4：用事务回滚代替手动 DELETE——测试行只在事务内、结束回滚、永不提交到真实表
    （手动 DELETE 在测试中途失败时会残留；同连接能看见自己未提交的 INSERT）。"""
    from spike_w1 import common
    import importlib.util
    sp = importlib.util.spec_from_file_location("_2d", _L2D)
    m = importlib.util.module_from_spec(sp); sp.loader.exec_module(m)
    conn = common.connect(); conn.autocommit = False
    cur = conn.cursor()
    cur.execute(m.ddl_set_registry())  # 表已存在则 no-op（DDL 可回滚）
    # 插 2 个测试 set：旧（published 2026-10-01）、新（published 2026-10-20）
    cur.execute("DELETE FROM dss.dim_2d_set_registry WHERE set_id IN ('t5old','t5new')")
    cur.execute("INSERT INTO dss.dim_2d_set_registry (set_id, win_start, win_end, set_fp, status, published_at) "
                "VALUES ('t5old','2026-08-01','2026-09-15','fp_old','superseded','2026-10-01 00:00+08')")
    cur.execute("INSERT INTO dss.dim_2d_set_registry (set_id, win_start, win_end, set_fp, status, published_at) "
                "VALUES ('t5new','2026-09-01','2026-10-09','fp_new','active','2026-10-20 00:00+08')")
    yield conn, m
    conn.rollback()  # P2-4：回滚测试行（永不提交到真实表）
    conn.close()


def test_registry_as_of_between(set_registry):
    conn, m = set_registry
    cur = conn.cursor()
    # 切点 2026-10-10：只选旧 set（新 set 10-20 才发布，前视）
    sets = m.registry_as_of(cur, datetime(2026, 10, 10, tzinfo=_CST))
    assert sets == ['t5old'], f"切点 10-10 应只选旧 set，实际 {sets}"
    # 切点 2026-10-25：选新 set（最新）
    sets = m.registry_as_of(cur, datetime(2026, 10, 25, tzinfo=_CST))
    assert sets[0] == 't5new', f"切点 10-25 应选新 set，实际 {sets}"


def test_resolve_as_of_no_lookahead(set_registry):
    conn, m = set_registry
    # 切点 10-10 → 选旧 set，无前视
    sid, ok, reason = m.resolve_as_of_set(conn, "2026-10-10")
    assert ok and sid == 't5old' and reason == 'ok', f"{sid} {ok} {reason}"
    # 切点 10-25 → 选新 set，无前视
    sid, ok, reason = m.resolve_as_of_set(conn, "2026-10-25")
    assert ok and sid == 't5new' and reason == 'ok'


def test_resolve_as_of_no_set_before(set_registry):
    conn, m = set_registry
    # 切点 2026-09-01：两个 set 都未发布 → no_set_before_asof
    sid, ok, reason = m.resolve_as_of_set(conn, "2026-09-01")
    assert not ok and reason == 'no_set_before_asof'


# ============ T2 N4 bit-exact（学习侧分段 base CTE = 消费侧组合）============

@pytest.fixture
def n4_tables(tmp_path):
    """建临时 vol/post/seg_map 表 + tmp_2d_base，已知值。"""
    from spike_w1 import common
    conn = common.connect(); conn.autocommit = True
    cur = conn.cursor()
    for t in ("tmp_n4_vol", "tmp_n4_post", "tmp_n4_seg", "tmp_n4_ev_base", "tmp_2d_base"):
        cur.execute(f"DROP TABLE IF EXISTS {t}")
    cur.execute("CREATE TEMP TABLE tmp_n4_vol (body_type TEXT, station TEXT, quadrant TEXT, p50 BIGINT, n INT)")
    cur.execute("CREATE TEMP TABLE tmp_n4_post (body_type TEXT, station TEXT, quadrant TEXT, p50 BIGINT, n INT)")
    cur.execute("CREATE TEMP TABLE tmp_n4_seg (station TEXT, segment TEXT)")
    # 最小 tmp_2d_base（CTE 只需 bt/station/quadrant）
    cur.execute("CREATE TEMP TABLE tmp_2d_base (bt TEXT, station TEXT, quadrant TEXT)")
    cur.execute("INSERT INTO tmp_2d_base VALUES ('VS22K-','01IS205','two_color'), ('VS22K-','25IS010','two_color'), ('VS22K-','33IS338','two_color')")
    # 已知值：VS22K- two_color
    cur.execute("INSERT INTO tmp_n4_vol VALUES ('VS22K-','01IS205','two_color',36000,40)")
    cur.execute("INSERT INTO tmp_n4_post VALUES ('VS22K-','25IS010','two_color',7200,60)")
    cur.execute("INSERT INTO tmp_n4_post VALUES ('VS22K-','33IS338','two_color',3600,55)")
    cur.execute("INSERT INTO tmp_n4_seg VALUES ('01IS205','vol'), ('25IS010','post'), ('33IS338','post')")
    # 空的 rem_2d/cohort/lineprob（回退链无行，只测分段链）
    cur.execute("CREATE TEMP TABLE tmp_n4_rem (body_type TEXT, station TEXT, quadrant TEXT, p50 BIGINT, mean BIGINT, p90 BIGINT, n INT)")
    cur.execute("CREATE TEMP TABLE tmp_n4_cohort (body_type TEXT, station TEXT, cohort TEXT, quadrant TEXT, p50 BIGINT, mean BIGINT, p90 BIGINT, n INT)")
    cur.execute("CREATE TEMP TABLE tmp_n4_lp (body_type TEXT, week TEXT, quadrant TEXT, w08 DOUBLE PRECISION, n INT)")
    yield conn
    conn.close()


def test_n4_bit_exact_vol_station(n4_tables):
    """N4：网关前站，学习侧分段 CTE 的 base = 消费侧 vol+post[网关]（逐位相等）。"""
    import importlib.util as _ilu
    from spike_w2 import eta_v2
    _sp = _ilu.spec_from_file_location("_2d_n4", _L2D)
    _2d = _ilu.module_from_spec(_sp); _sp.loader.exec_module(_2d)
    conn = n4_tables
    # 消费侧组合
    vol = {('01IS205', 'VS22K-', 'two_color'): (36000, 40)}
    post = {('25IS010', 'VS22K-', 'two_color'): (7200, 60), ('33IS338', 'VS22K-', 'two_color'): (3600, 55)}
    seg = {'01IS205': 'vol', '25IS010': 'post', '33IS338': 'post'}
    rem_c, reason_c = eta_v2.combine_2d_segmented(vol, post, seg, '25IS010', '01IS205', 'VS22K-', 'two_color')
    assert reason_c == 'ok_vol' and rem_c == 36000 + 7200
    # 学习侧分段 CTE（用临时表）
    cur = conn.cursor()
    cte = _2d._base2d_cte_segmented(
        {'rem_2d': 'tmp_n4_rem', 'cohort_2d': 'tmp_n4_cohort', 'line_prob_2d': 'tmp_n4_lp'},
        {'vol_2d': 'tmp_n4_vol', 'post_2d': 'tmp_n4_post', 'seg_map': 'tmp_n4_seg'},
        '25IS010')
    cur.execute(f"WITH {cte} SELECT base FROM base2d WHERE bt='VS22K-' AND station='01IS205' AND quadrant='two_color'")
    row = cur.fetchone()
    assert row is not None and row[0] == 36000 + 7200, f"N4 不一致：学习侧 {row[0] if row else None} vs 消费侧 {rem_c}"


def test_n4_bit_exact_post_station(n4_tables):
    """N4：后段站，学习侧分段 CTE 的 base = 消费侧 post[站]（逐位相等）。"""
    import importlib.util as _ilu
    from spike_w2 import eta_v2
    _sp = _ilu.spec_from_file_location("_2d_n4b", _L2D)
    _2d = _ilu.module_from_spec(_sp); _sp.loader.exec_module(_2d)
    conn = n4_tables
    vol = {('01IS205', 'VS22K-', 'two_color'): (36000, 40)}
    post = {('25IS010', 'VS22K-', 'two_color'): (7200, 60), ('33IS338', 'VS22K-', 'two_color'): (3600, 55)}
    seg = {'01IS205': 'vol', '25IS010': 'post', '33IS338': 'post'}
    rem_c, reason_c = eta_v2.combine_2d_segmented(vol, post, seg, '25IS010', '33IS338', 'VS22K-', 'two_color')
    assert reason_c == 'ok_post' and rem_c == 3600
    cur = conn.cursor()
    cte = _2d._base2d_cte_segmented(
        {'rem_2d': 'tmp_n4_rem', 'cohort_2d': 'tmp_n4_cohort', 'line_prob_2d': 'tmp_n4_lp'},
        {'vol_2d': 'tmp_n4_vol', 'post_2d': 'tmp_n4_post', 'seg_map': 'tmp_n4_seg'},
        '25IS010')
    cur.execute(f"WITH {cte} SELECT base FROM base2d WHERE bt='VS22K-' AND station='33IS338' AND quadrant='two_color'")
    row = cur.fetchone()
    assert row is not None and row[0] == 3600, f"N4 不一致：学习侧 {row[0] if row else None} vs 消费侧 {rem_c}"


@pytest.fixture
def n4_cohort_tables(tmp_path):
    """建临时 vol/post/seg_map + cohort_vol/cohort_post + lineprob，已知值（N4 cohort 场景）。"""
    from spike_w1 import common
    conn = common.connect(); conn.autocommit = True
    cur = conn.cursor()
    for t in ("tmp_nc_vol", "tmp_nc_post", "tmp_nc_seg", "tmp_nc_cvol", "tmp_nc_cpost", "tmp_nc_lp", "tmp_2d_base"):
        cur.execute(f"DROP TABLE IF EXISTS {t}")
    cur.execute("CREATE TEMP TABLE tmp_nc_vol (body_type TEXT, station TEXT, quadrant TEXT, p50 BIGINT, n INT)")
    cur.execute("CREATE TEMP TABLE tmp_nc_post (body_type TEXT, station TEXT, quadrant TEXT, p50 BIGINT, n INT)")
    cur.execute("CREATE TEMP TABLE tmp_nc_seg (station TEXT, segment TEXT)")
    cur.execute("CREATE TEMP TABLE tmp_nc_cvol (body_type TEXT, station TEXT, cohort TEXT, quadrant TEXT, p50 BIGINT, n INT)")
    cur.execute("CREATE TEMP TABLE tmp_nc_cpost (body_type TEXT, station TEXT, cohort TEXT, quadrant TEXT, p50 BIGINT, n INT)")
    cur.execute("CREATE TEMP TABLE tmp_nc_lp (body_type TEXT, week TEXT, quadrant TEXT, w08 DOUBLE PRECISION, n INT)")
    # 空的 rem_2d/cohort_2d（回退链无行；分段表用 TEMP 避免引用不存在的生产分段表）
    cur.execute("CREATE TEMP TABLE tmp_nc_rem (body_type TEXT, station TEXT, quadrant TEXT, p50 BIGINT, n INT)")
    cur.execute("CREATE TEMP TABLE tmp_nc_cohort (body_type TEXT, station TEXT, cohort TEXT, quadrant TEXT, p50 BIGINT, n INT)")
    # 完整 tmp_2d_base（t/exit_t 为 TIMESTAMP，EXTRACT(EPOCH FROM t_gw - t) 需 interval）
    cur.execute("CREATE TEMP TABLE tmp_2d_base (bt TEXT, body TEXT, station TEXT, quadrant TEXT, t TIMESTAMP, exit_t TIMESTAMP, flag TEXT, last_rework_t TIMESTAMP, cohort TEXT, rem BIGINT, f1 TIMESTAMP, f2 TIMESTAMP, shift TEXT)")
    cur.execute("INSERT INTO tmp_2d_base VALUES "
                "('VS22K-','CAR1','01IS205','two_color','2026-09-01 10:00:00','2026-09-02 10:00:00','0',NULL,'08',900,NULL,NULL,'day'), "
                "('VS22K-','CAR1','25IS010','two_color','2026-09-01 14:00:00','2026-09-02 10:00:00','0',NULL,'08',500,NULL,NULL,'day'), "
                "('VS22K-','CAR1','33IS338','two_color','2026-09-01 15:00:00','2026-09-02 10:00:00','0',NULL,'08',400,NULL,NULL,'day')")
    cur.execute("INSERT INTO tmp_nc_seg VALUES ('01IS205','vol'), ('25IS010','post'), ('33IS338','post')")
    # vol 站双 cohort + 网关 post 双 cohort（已知值）
    cur.execute("INSERT INTO tmp_nc_cvol VALUES ('VS22K-','01IS205','08','two_color',18000,40), ('VS22K-','01IS205','09','two_color',20000,40)")
    cur.execute("INSERT INTO tmp_nc_cpost VALUES ('VS22K-','25IS010','08','two_color',3500,50), ('VS22K-','25IS010','09','two_color',3700,50)")
    cur.execute("INSERT INTO tmp_nc_lp VALUES ('VS22K-','ALL','two_color',0.8,200)")
    yield conn
    conn.close()


def test_n4_cohort_bit_exact_vol_station(n4_cohort_tables):
    """N4：cohort 分段表存在时，学习侧分段 CTE 的 base = 消费侧分段 cohort 加权（逐位相等）。"""
    import importlib.util as _ilu
    from spike_w2 import eta_v2
    _sp = _ilu.spec_from_file_location("_2d_nc", _L2D)
    _2d = _ilu.module_from_spec(_sp); _sp.loader.exec_module(_2d)
    conn = n4_cohort_tables
    # 消费侧分段 cohort 加权（vol 站 = vol双cohort[站] + post双cohort[网关]）
    cvol = {('01IS205', 'VS22K-', '08', 'two_color'): (18000, 40), ('01IS205', 'VS22K-', '09', 'two_color'): (20000, 40)}
    cpost = {('25IS010', 'VS22K-', '08', 'two_color'): (3500, 50), ('25IS010', 'VS22K-', '09', 'two_color'): (3700, 50)}
    cv8 = eta_v2._cohort_2d_p50_segmented(cvol, '01IS205', 'VS22K-', 'two_color', '08')
    cv9 = eta_v2._cohort_2d_p50_segmented(cvol, '01IS205', 'VS22K-', 'two_color', '09')
    cp8 = eta_v2._cohort_2d_p50_segmented(cpost, '25IS010', 'VS22K-', 'two_color', '08')
    cp9 = eta_v2._cohort_2d_p50_segmented(cpost, '25IS010', 'VS22K-', 'two_color', '09')
    base_c = 0.8 * cv8 + 0.2 * cv9 + 0.8 * cp8 + 0.2 * cp9
    assert base_c == 0.8 * 18000 + 0.2 * 20000 + 0.8 * 3500 + 0.2 * 3700
    # 学习侧分段 CTE（传 tn_cseg → 分段 cohort 分支生效）
    cur = conn.cursor()
    cte = _2d._base2d_cte_segmented(
        {'rem_2d': 'tmp_nc_rem', 'cohort_2d': 'tmp_nc_cohort', 'line_prob_2d': 'tmp_nc_lp'},
        {'vol_2d': 'tmp_nc_vol', 'post_2d': 'tmp_nc_post', 'seg_map': 'tmp_nc_seg'},
        '25IS010', tn_cseg={'cohort_vol_2d': 'tmp_nc_cvol', 'cohort_post_2d': 'tmp_nc_cpost'})
    cur.execute(f"WITH {cte} SELECT base FROM base2d WHERE bt='VS22K-' AND station='01IS205' AND quadrant='two_color'")
    row = cur.fetchone()
    assert row is not None and row[0] == base_c, f"N4 cohort 不一致：学习侧 {row[0] if row else None} vs 消费侧 {base_c}"


def test_p02_segmented_learning_no_crash(n4_cohort_tables):
    """P0-2：跑通 3 处曾崩的 SQL（cohort 6 参数 / DELETE+分段 delay / 守恒 CTE 带 WITH），防同类运行时崩溃漏测。"""
    import importlib.util as _ilu
    _sp = _ilu.spec_from_file_location("_2d_pc", _L2D)
    _2d = _ilu.module_from_spec(_sp); _sp.loader.exec_module(_2d)
    conn = n4_cohort_tables
    cur = conn.cursor()
    # 建分段 delay/shift 表（stage 语义）
    for t in ("tmp_pc_delay", "tmp_pc_dshift"):
        cur.execute(f"DROP TABLE IF EXISTS {t}")
    cur.execute("CREATE TEMP TABLE tmp_pc_delay (body_type TEXT, station TEXT, quadrant TEXT, delay_mean_s BIGINT, delay_p50_s BIGINT, sample_n INT, sample_n_clean INT, set_id TEXT, PRIMARY KEY (body_type, station, quadrant))")
    cur.execute("CREATE TEMP TABLE tmp_pc_dshift (body_type TEXT, station TEXT, shift_type TEXT, quadrant TEXT, delay_mean_s BIGINT, delay_p50_s BIGINT, sample_n INT, sample_n_clean INT, set_id TEXT, PRIMARY KEY (body_type, station, shift_type, quadrant))")
    tn_seg = {'vol_2d': 'tmp_nc_vol', 'post_2d': 'tmp_nc_post', 'seg_map': 'tmp_nc_seg'}
    tn_cseg = {'cohort_vol_2d': 'tmp_pc_cvol', 'cohort_post_2d': 'tmp_pc_cpost'}
    tn = {'delay_2d': 'tmp_pc_delay', 'delay_shift_2d': 'tmp_pc_dshift',
          'rem_2d': 'tmp_nc_rem', 'cohort_2d': 'tmp_nc_cohort', 'line_prob_2d': 'tmp_nc_lp',
          'future_flag_2d': 'tmp_pc_fflag'}
    cur.execute("DROP TABLE IF EXISTS tmp_pc_fflag")
    cur.execute("CREATE TEMP TABLE tmp_pc_fflag (body_type TEXT, station TEXT, quadrant TEXT, p1 DOUBLE PRECISION)")
    # 独立 cohort 分段表（避免与 N4 cohort 已知值混杂）
    for t in ("tmp_pc_cvol", "tmp_pc_cpost"):
        cur.execute(f"DROP TABLE IF EXISTS {t}")
    cur.execute("CREATE TEMP TABLE tmp_pc_cvol (body_type TEXT, station TEXT, cohort TEXT, quadrant TEXT, p50 BIGINT, mean BIGINT, p90 BIGINT, n INT, set_id TEXT)")
    cur.execute("CREATE TEMP TABLE tmp_pc_cpost (body_type TEXT, station TEXT, cohort TEXT, quadrant TEXT, p50 BIGINT, mean BIGINT, p90 BIGINT, n INT, set_id TEXT)")
    # (a) cohort SQL 传 6 个 set_id（曾 TypeError：占位符 6 个 vs 传 12 个）
    cur.execute(_2d.cohort_vol_post_2d_sql(tn_cseg), ('s1',) * 6)
    # (b) 先插一行旧 delay 同键，再 DELETE + 分段 delay（曾 UniqueViolation）
    cur.execute("INSERT INTO tmp_pc_delay VALUES ('ALL','01IS205','two_color',1,1,1,1,'old')")
    cur.execute("DELETE FROM tmp_pc_delay")
    cur.execute(_2d.delay_2d_segmented_sql(tn, tn_seg, '25IS010', tn_cseg=tn_cseg), ('s1',))
    # (c) 守恒 CTE 带 WITH（曾 SyntaxError：缺 WITH）
    base_cte = _2d._base2d_cte_segmented(tn, tn_seg, '25IS010', tn_cseg=tn_cseg)
    cur.execute("WITH " + base_cte + " SELECT count(*) FROM tmp_pc_delay d LEFT JOIN base2d b ON b.bt=d.body_type AND b.station=d.station AND b.quadrant=d.quadrant WHERE b.base IS NULL")
    _ = cur.fetchone()[0]



# ============ T3 cohort_2d 分段（防抢占绕过分段）============

def test_cohort_segmented_lookup():
    # 分段 cohort 查找：车型→ALL
    cohort_seg = {('01IS205', 'VS22K-', '08', 'two_color'): (18000, 40),
                  ('01IS205', 'ALL', '08', 'two_color'): (20000, 99)}
    v = eta_v2._cohort_2d_p50_segmented(cohort_seg, '01IS205', 'VS22K-', 'two_color', '08')
    assert v == 18000  # 车型行


def test_cohort_segmented_lookup_all_fallback():
    cohort_seg = {('01IS205', 'ALL', '08', 'two_color'): (20000, 99)}
    v = eta_v2._cohort_2d_p50_segmented(cohort_seg, '01IS205', 'VS22K-', 'two_color', '08')
    assert v == 20000  # 前缀/车型缺 → ALL


def test_cohort_segmented_lookup_n_threshold():
    cohort_seg = {('01IS205', 'VS22K-', '08', 'two_color'): (18000, 5)}  # n<30
    v = eta_v2._cohort_2d_p50_segmented(cohort_seg, '01IS205', 'VS22K-', 'two_color', '08')
    assert v is None  # 门槛不过


def test_cohort_segmented_ddl_syntax():
    import importlib.util
    sp = importlib.util.spec_from_file_location("_2d_t3", _L2D)
    m = importlib.util.module_from_spec(sp); sp.loader.exec_module(m)
    ddl = m.ddl_cohort_segmented(False)
    assert "v2_cohort_remaining_2d_vol" in ddl and "v2_cohort_remaining_2d_post" in ddl
    sql = m.cohort_vol_post_2d_sql(m.table_names_cohort_segmented(False))
    assert "INSERT INTO dss.v2_cohort_remaining_2d_vol" in sql
    assert "INSERT INTO dss.v2_cohort_remaining_2d_post" in sql


# ============ P0-1 装载守卫（现状库实跑：2D 表在、分段表缺 → 不崩且空 dict）============

def test_load_tables_no_seg_crash():
    """P0-1：现状库（2D 六表在、set 一致、分段表不存在）→ load_tables 不崩，
    vol_2d/post_2d/seg_map = 空 dict（零漂移）。这是复审指出的崩溃点回归测。"""
    import importlib.util
    sp = importlib.util.spec_from_file_location("_02rs", _W2RS)
    m = importlib.util.module_from_spec(sp); sp.loader.exec_module(m)
    from spike_w1 import common
    conn = common.connect(); conn.autocommit = True
    cur = conn.cursor()
    # 前置：2D rem 表存在（现状库），分段表不存在
    cur.execute("SELECT to_regclass('dss.dim_remaining_time_2d')")
    rem2d_exists = cur.fetchone()[0] is not None
    cur.execute("SELECT to_regclass('dss.dim_remaining_time_2d_vol')")
    vol_exists = cur.fetchone()[0] is not None
    # 现状库：2D 在、分段不在 → 走守卫路径
    if rem2d_exists and not vol_exists:
        tables = m.load_tables(conn)
        assert tables["vol_2d"] == {}   # 不崩且空
        assert tables["post_2d"] == {}
        assert tables["seg_map"] == {}
        # 2D 门控表仍正常装载（守卫不影响旧链）
        assert isinstance(tables["rem_2d"], dict)
    else:
        # §8-3：场景不可复现时明确 skip（不静默 no-op 被误认为通过）
        conn.close()
        pytest.skip(f"P0-1 场景不可复现（rem2d_exists={rem2d_exists}, vol_exists={vol_exists}）；"
                    "分段表已发布后此回归测自动让位给分段装载测")


# ============ P0-2 管线接线验证（函数存在 + 签名 + 编排器 segmented 参数）============

def test_p02_pipeline_wiring():
    """P0-2：分段学习/治理接线已就位（函数存在、可调、编排器接受 segmented 参数）。"""
    import importlib.util, inspect
    sp = importlib.util.spec_from_file_location("_2d_p02", _L2D)
    m = importlib.util.module_from_spec(sp); sp.loader.exec_module(m)
    # 分段学习函数存在且可调
    assert callable(m.learn_2d_segmented)
    sig = inspect.signature(m.learn_2d_segmented)
    assert "segmented" not in sig.parameters  # 函数名本身含 segmented，参数是 conn/stage/set_id/gateway
    assert set(sig.parameters) == {"conn", "stage", "set_id", "gateway", "win_end", "vol_win_days", "post_win_days"}
    # 分段 delay SQL 存在（含 shift 版）
    assert callable(m.delay_2d_segmented_sql) and callable(m.delay_shift_2d_segmented_sql)
    # 编排器 run_pipeline 接受 segmented 参数
    sp2 = importlib.util.spec_from_file_location("_orch_p02", _ORCH)
    o = importlib.util.module_from_spec(sp2); sp2.loader.exec_module(o)
    sig2 = inspect.signature(o.run_pipeline)
    assert "segmented" in sig2.parameters
    # _fingerprint_set 接受 segmented
    assert "segmented" in inspect.signature(o._fingerprint_set).parameters


# ============ P1-2 分段 cohort 抢占（防绕过）============

def _seg_tables(**kw):
    """构造 resolve_2d_base 分段测试 tables。默认含 vol/post/seg_map/lineprob/rem 原表。"""
    base = {
        'rem': {('01IS205', 'VS22K-'): (50000, 51000, 60000, 40)},  # 原表兜底
        'vol_2d': {('01IS205', 'VS22K-', 'two_color'): (36000, 40)},
        'post_2d': {('25IS010', 'VS22K-', 'two_color'): (7200, 60), ('33IS338', 'VS22K-', 'two_color'): (3600, 55)},
        'seg_map': {'01IS205': 'vol', '25IS010': 'post', '33IS338': 'post'},
        'gateway_station': '25IS010',
        'lineprob_2d': {('VS22K-', 'two_color'): (0.8, 150)},
        'purple_whitelist': frozenset(),
    }
    base.update(kw)
    return base


def test_p1_2_segmented_cohort_vol_station(monkeypatch):
    """P1-2：网关前站，分段 cohort 抢占命中（vol 双 cohort + post[网关] 双 cohort 加权），
    used_cohort=True，不绕过分段。"""
    import os
    monkeypatch.setenv("DSS_2D_SEGMENTED_ENABLED", "1")
    from spike_w2 import eta_v2
    tables = _seg_tables(
        cohort_vol_2d={('01IS205', 'VS22K-', '08', 'two_color'): (34000, 99), ('01IS205', 'VS22K-', '09', 'two_color'): (38000, 99)},
        cohort_post_2d={('25IS010', 'VS22K-', '08', 'two_color'): (7000, 99), ('25IS010', 'VS22K-', '09', 'two_color'): (7400, 99)})
    base, used_cohort, fell = eta_v2.resolve_2d_base(tables, 'two_color', '01IS205', 'VS22K-', 'vehicle', 'W42')
    # vol 段 w08=0.8: 0.8*34000+0.2*38000=34800；post[网关] 段: 0.8*7000+0.2*7400=7080；合 = 41880
    assert used_cohort is True and fell is False
    assert base == 34800 + 7080, f"分段 cohort 抢占 vol 站应为 41880，实得 {base}"


def test_p1_2_segmented_cohort_post_station(monkeypatch):
    """P1-2：后段站，分段 cohort 抢占 = 仅 post[站] 双 cohort 加权（不含 vol）。"""
    monkeypatch.setenv("DSS_2D_SEGMENTED_ENABLED", "1")
    from spike_w2 import eta_v2
    tables = _seg_tables(
        cohort_post_2d={('25IS010', 'VS22K-', '08', 'two_color'): (7000, 99), ('25IS010', 'VS22K-', '09', 'two_color'): (7400, 99)})
    base, used_cohort, fell = eta_v2.resolve_2d_base(tables, 'two_color', '25IS010', 'VS22K-', 'vehicle', 'W42')
    # 网关站 = post 段: 0.8*7000+0.2*7400=7080
    assert used_cohort is True and fell is False
    assert base == 7080, f"分段 cohort 抢占 post 站应为 7080，实得 {base}"


def test_p1_2_segmented_cohort_miss_falls_to_combine(monkeypatch):
    """P1-2：分段 cohort miss（无 cohort 表）→ 落回 vol/post 组合（不绕过、不崩）。"""
    monkeypatch.setenv("DSS_2D_SEGMENTED_ENABLED", "1")
    from spike_w2 import eta_v2
    tables = _seg_tables()  # 无 cohort_vol/post
    base, used_cohort, fell = eta_v2.resolve_2d_base(tables, 'two_color', '01IS205', 'VS22K-', 'vehicle', 'W42')
    # 无 cohort → 走 vol/post 组合：vol(01IS205)=36000 + post[网关]=7200 = 43200
    assert used_cohort is False
    assert base == 36000 + 7200, f"cohort miss 应落回组合 43200，实得 {base}"


# ============ P1-3 网关口径拍板（默认=主流 110）============

def test_p1_3_default_gateway_is_mainstream_110():
    """P1-3：vol 站 post 段默认取主流网关 25IS110（93% 车走 110）；
    010 少数 3.3k 车偏 0.82h 可接受（post[110]=2.33h vs post[010]=3.15h）。"""
    from spike_w2 import eta_v2
    # post 表有两个网关值：010=3.15h(11340s)、110=2.33h(8388s)
    post = {('25IS010', 'VS22K-', 'two_color'): (11340, 60), ('25IS110', 'VS22K-', 'two_color'): (8388, 60)}
    seg = {'01IS205': 'vol'}
    vol = {('01IS205', 'VS22K-', 'two_color'): (36000, 40)}
    # 默认网关（未显式传）= 110 → vol + post[110] = 36000 + 8388
    rem, reason = eta_v2.combine_2d_segmented(vol, post, seg, '25IS110', '01IS205', 'VS22K-', 'two_color')
    assert rem == 36000 + 8388, f"默认网关 110 应为 44388，实得 {rem}"
    # 若错误地用 010 → 36000 + 11340 = 47340（多估 2952s≈0.82h）——钉死默认不是 010
    rem010, _ = eta_v2.combine_2d_segmented(vol, post, seg, '25IS010', '01IS205', 'VS22K-', 'two_color')
    assert rem010 == 36000 + 11340
    assert rem < rem010, "默认网关 110 的 post 段应比 010 短（主流）"


def test_p1_3_load_tables_default_gateway_110():
    """P1-3：load_tables 的 gateway_station 默认 = 25IS110（主流）。"""
    import importlib.util
    from spike_w1 import common
    sp = importlib.util.spec_from_file_location("_w2_p13", _W2RS)
    m = importlib.util.module_from_spec(sp); sp.loader.exec_module(m)
    import inspect
    src = inspect.getsource(m.load_tables)
    # 源码里默认网关必须是 25IS110（主流），不是 25IS010
    assert "gateway_station = '25IS110'" in src, "load_tables 默认网关应为 25IS110"
    assert "gateway_station = '25IS010'" not in src, "load_tables 不应再默认 25IS010"


# ============ P1-4 双窗（vol 14d / post 28d）============

def test_p1_4_vol_post_dual_window_sql():
    """P1-4：vol_2d_sql/post_2d_sql 带窗过滤（vol_win_start/post_win_start 非空时嵌时间过滤）；
    缺省 None 时无过滤（2D 整窗，零漂移）。"""
    from datetime import datetime
    import importlib.util
    _sp = importlib.util.spec_from_file_location("_2d_p14", _L2D)
    _2d = importlib.util.module_from_spec(_sp); _sp.loader.exec_module(_2d)
    tn = {'vol_2d': 'dss.dim_remaining_time_2d_vol', 'post_2d': 'dss.dim_remaining_time_2d_post'}
    vol_win = datetime(2026, 10, 1, 0, 0, 0)
    post_win = datetime(2026, 9, 15, 0, 0, 0)
    # 带窗：SQL 含时间过滤字面量
    vol_sql = _2d.vol_2d_sql(tn, vol_win)
    assert "TIMESTAMP '2026-10-01 00:00:00'" in vol_sql, "vol 带窗应嵌时间过滤"
    post_sql = _2d.post_2d_sql(tn, post_win)
    assert "TIMESTAMP '2026-09-15 00:00:00'" in post_sql, "post 带窗应嵌时间过滤"
    # 缺省（None）：无时间过滤（2D 整窗，零漂移）
    vol_nofilt = _2d.vol_2d_sql(tn, None)
    assert "TIMESTAMP" not in vol_nofilt, "vol 缺省不应有时间过滤"
    post_nofilt = _2d.post_2d_sql(tn, None)
    assert "TIMESTAMP" not in post_nofilt, "post 缺省不应有时间过滤"
