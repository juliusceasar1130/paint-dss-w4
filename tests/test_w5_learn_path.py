# -*- coding: utf-8 -*-
"""W5.3b 契约测试：05_learn_path 学表脚本（dim_remaining_time_by_path）契约层。

口径源：docs/27 v1.3 §P2（任务 2.1~2.12 + 学习窗定案）+ docs/26 v1.4（域映射 §3 /
收录铁律 / 纯分支规则 / 4 法定下线口）。纯契约测试（无 DB）：DDL 形状 + 学习 SQL 形状
+ 纯度/码发现/收录/基线不变性纯函数 + C3 相干断言。先例：tests/test_w4_learn_v2.py。
"""
from __future__ import annotations

import importlib
from datetime import datetime

lp = importlib.import_module("spike_w3.05_learn_path")
from spike_w2 import eta_v2


# ---------- A. DDL 形状（任务 2.1/2.2：单位秒 + PK 四元组 + 只写本表） ----------

def test_ddl_path_rem_columns():
    ddl = lp.DDL
    i = ddl.index("CREATE TABLE dss.dim_remaining_time_by_path")
    j = ddl.index(";", i)
    block = ddl[i:j]
    # 单位秒铁律（M3）：4 统计列一律 *_sec
    for col in ("p50_sec", "mean_sec", "p25_sec", "p75_sec"):
        assert col in block, col
    # PK 四元组（一张表统一三域，path_key 码值天然分域）
    assert "PRIMARY KEY (body_type, station, path_key, eff)" in block
    # 报告列：N = distinct 车 + 事件数（辅助）+ 删失计数
    assert "n_cars" in block and "n_events" in block and "n_censored" in block
    assert "DROP TABLE IF EXISTS dss.dim_remaining_time_by_path;" in ddl


def test_ddl_only_own_table():
    ddl = lp.DDL
    for own in ("dim_remaining_time_by_path",):
        assert f"dss.{own}" in ddl
    # 防篡改：不 DROP/CREATE 任何别的表
    for banned in ("dss.dim_remaining_time\b", "dss.v2_future_flag",
                   "dss.v2_cohort_remaining", "dss.dim_expected_delay"):
        import re
        assert not re.search(r"DROP TABLE IF EXISTS " + banned.replace("\\b", r"\b"), ddl), banned
    assert ddl.count("CREATE TABLE") == 1


# ---------- B. 常量 / 铁律 ----------

def test_exit_stations_4():
    # docs/26 L60：4 法定下线口
    assert set(lp.EXIT_STATIONS) == {"K3IS140", "1J440RB", "K2IS075", "K1IS135"}


def test_dual_and_eff0_excluded():
    # 对偶码（docs/26 §3：16001 TC1 一线返 / 17001 TC2 二线返 / 18001 TC3 三线返）+ 14130/14120：
    # eff=0 严禁入表（G1 护栏）。D1 修复（2026-10-20 双审复审 cc/agy 共识 Major）：18001 原漏出，
    # 学表实存 eff=0 行 256/9,852 车；实测 65% 为真主线（翻转率 35.1%）→ 改等值断言防再漏。
    assert lp.DUAL_CODES == frozenset({"17001", "16001", "18001"})
    assert {"14130", "14120"} <= lp.EFF0_EXCLUDED
    assert lp.EFF0_NEVER == frozenset({"17001", "16001", "18001", "14130", "14120"})


def test_admission_18001_eff0_rejected():
    # D1：18001（TC3 三线返）对偶码 eff=0 拒收（即使混进白名单）；eff∈{1,2} 正常准入
    wl = frozenset(lp.DOMAIN_MAP["B"])
    assert lp.admission("18001", "1", wl) is True
    assert lp.admission("18001", "2", wl) is True
    assert lp.admission("18001", "0", wl) is False


def test_domain_map_20_codes():
    # docs/26 §3 显式域映射（不再三选一）
    assert lp.DOMAIN_MAP["A"] == {"22410", "22460", "23410", "23360",
                                  "24390", "24440", "24490"}
    assert lp.DOMAIN_MAP["B"] == {"16001", "17001", "18001", "14130",
                                  "14120", "13025", "15025"}
    assert lp.DOMAIN_MAP["C"] == {"42290", "42280", "30430", "41240",
                                  "42145", "31015"}


def test_learn_window_defaults():
    # 学习窗定案（M4 + 用户拍板）：04-14~09-30 全史，事件时间纳入
    assert lp.LEARN_START == "2026-04-14"
    assert lp.LEARN_END == "2026-09-30"
    # 定窗规则①：末端 = 回放窗起点 − 缓冲天（定案 buffer = 10 天 → 09-30，硬约束末端样本外）
    assert lp.validate_learn_window(datetime(2026, 9, 30), datetime(2026, 10, 10)) is None
    assert lp.validate_learn_window(datetime(2026, 10, 1), datetime(2026, 10, 10)) is not None
    assert lp.validate_learn_window(datetime(2026, 10, 10), datetime(2026, 10, 10)) is not None


# ---------- C. 学习 SQL 形状（任务 2.5/2.6/2.8 + 码漂移自愈） ----------

def test_sql_rem_no_truncation():
    # 任务 2.8：不截断 72h/96h（返修重尾 12~56%）——rem 计算里不得出现任何时长截断常量
    s = lp.SQL_LEARN_PATH
    for banned in ("259200", "345600", "72 * 3600", "96 * 3600", "INTERVAL '72", "INTERVAL '96"):
        assert banned not in s, banned


def test_sql_4_exits():
    # 4 法定下线口预物化小表（全史 + 索引；学习 SQL 不直扫 760 万行 ods 表——
    # 无统计信息临时表上的关联子查询会退化全表扫描，2026-10-20 实测 30+ min 未返回）
    for st in ("K3IS140", "1J440RB", "K2IS075", "K1IS135"):
        assert st in lp.SQL_BUILD_EXIT_EV, st
    assert "tmp_exit_ev" in lp.SQL_LEARN_PATH
    assert "ods.carbody_history" not in lp.SQL_LEARN_PATH  # 学习 SQL 只查预物化小表


def test_sql_never_exit_censored():
    # 仅 never_exit 右删失：exit 为 NULL 的行不进分位数、单独计数
    s = lp.SQL_LEARN_PATH
    assert "IS NOT NULL" in s  # 分位数人群排除 never_exit
    assert "censored" in s.lower() or "n_censored" in s  # 删失计数列


def test_sql_three_tiers():
    # 任务 2.2：三层行（车型 / LEFT(body_type,2) 前缀 / ALL），与基线学习表同构
    s = lp.SQL_LEARN_PATH
    assert "LEFT(" in s and "body_type" in s
    assert "'ALL'" in s


def test_sql_n_distinct():
    # 任务 2.6：N = distinct BODY_ID（事件数仅辅助）
    assert "COUNT(DISTINCT" in lp.SQL_LEARN_PATH.upper() or "count(distinct" in lp.SQL_LEARN_PATH


def test_sql_epoch_seconds():
    # 单位秒铁律：EXTRACT(EPOCH ...)::BIGINT
    s = lp.SQL_LEARN_PATH
    assert "EXTRACT(EPOCH" in s.upper().replace("  ", " ") or "extract(epoch" in s.lower()
    assert "::BIGINT" in s


def test_sql_whitelist_parametrized():
    # 码漂移自愈（S9/R5-1）：码值走 %s 参数，SQL 里不得写死任何 5 位码常量
    import re
    s = lp.SQL_LEARN_PATH
    assert not re.search(r"'[0-9]{5}'", s), "SQL 写死码值 = 码漂移后失效、重引入盲区"


# ---------- D. 纯度判定纯函数（任务 2.4：双信号轨迹签名 + 双条件判据 + ε 敏感性） ----------

def test_classify_trajectory_eff_flip():
    # 信号①：后续 resolve_effective_flag 翻转为 '1'/'2'（跟同源状态机，非裸 flag139）
    traj = [("10IS255", "0"), ("14IS015", "1"), ("15IS065", "0")]
    assert lp.classify_trajectory(traj, branch_stations=set()) == "branch"
    traj2 = [("10IS255", "0"), ("14IS015", "2")]
    assert lp.classify_trajectory(traj2, branch_stations=set()) == "branch"


def test_classify_trajectory_branch_station():
    # 信号②：后续经过该码的分支/环站（返工区/黑顶复走站/bypass 黑顶站）
    traj = [("10IS255", "0"), ("13IS065", "0"), ("14IS065", "0")]
    assert lp.classify_trajectory(traj, branch_stations={"13IS065", "14IS065"}) == "branch"


def test_classify_trajectory_mainline():
    # 双信号都不命中 = 主线车
    traj = [("10IS255", "0"), ("14IS015", "0"), ("20IS010", "0")]
    assert lp.classify_trajectory(traj, branch_stations={"13IS065"}) == "mainline"
    assert lp.classify_trajectory([], branch_stations={"13IS065"}) == "mainline"


def test_purity_stats_double_condition():
    # 双条件判据：主线携带占比 ≤1% 且 主线绝对车数 ≤2（ε=1% 定值）
    # 占比 1%（3/300）但主线车 = 3 > 2 → 不纯（计数违反）
    cars3 = {"B%d" % i: "mainline" for i in range(3)}
    cars3.update({"C%d" % i: "branch" for i in range(297)})
    assert lp.purity_stats(cars3)["is_pure"] is False
    # 占比 4%（2/50）> 1% 但主线车 = 2 ≤ 2 → 不纯（占比违反）
    cars1 = {"B0": "mainline", "B1": "mainline"}
    cars1.update({"C%d" % i: "branch" for i in range(48)})
    assert lp.purity_stats(cars1)["is_pure"] is False
    # 占比 1%（1/100）且主线车 = 1 → 纯
    cars_ok = {"B0": "mainline"}
    cars_ok.update({"C%d" % i: "branch" for i in range(99)})
    assert lp.purity_stats(cars_ok)["is_pure"] is True
    # 0 主线车 → 纯（占比 0 ≤ 1% 且 0 ≤ 2）
    assert lp.purity_stats({"C0": "branch", "C1": "branch"})["is_pure"] is True


def test_purity_sensitivity_band():
    # ε 0.5%~1% 敏感性区间报告：两个判据值都要输出
    cars = {"B0": "mainline"}
    cars.update({"C%d" % i: "branch" for i in range(199)})  # 占比 0.5%
    band = lp.purity_sensitivity(cars)
    assert set(band) == {0.005, 0.01}
    assert band[0.005]["is_pure"] is True and band[0.01]["is_pure"] is True
    cars2 = {"B0": "mainline", "B1": "mainline"}
    cars2.update({"C%d" % i: "branch" for i in range(198)})  # 占比 1%
    band2 = lp.purity_sensitivity(cars2)
    assert band2[0.005]["is_pure"] is False and band2[0.01]["is_pure"] is True


# ---------- E. 收录谓词 + 码域边界（任务 2.5/2.10） ----------

def test_admission_eff12():
    # eff∈{1,2} 准入（不论码是否在白名单）
    assert lp.admission("16001", "1", whitelist=set()) is True
    assert lp.admission("14130", "2", whitelist=set()) is True
    assert lp.admission("22410", "2", whitelist=set()) is True


def test_admission_eff0_whitelist_only():
    # eff=0 仅纯分支白名单
    assert lp.admission("22410", "0", whitelist={"22410"}) is True
    assert lp.admission("22410", "0", whitelist=set()) is False
    assert lp.admission("99999", "0", whitelist={"99999"}) is True  # 白名单内即准入（域归属另行报告）


def test_admission_dual_eff0_rejected():
    # 对偶码 + 14130/14120 的 eff=0 严禁入表——即使混进白名单也拒
    for code in ("17001", "16001", "14130", "14120"):
        assert lp.admission(code, "0", whitelist={code}) is False, code
    # 哨兵/空值 eff 一律拒
    assert lp.admission("22410", "-", whitelist={"22410"}) is False
    assert lp.admission("22410", "", whitelist={"22410"}) is False


def test_domain_coverage_diff():
    # 发现集合 vs docs/26 §3 预期集合：新增/缺失码都要解释
    all_expected = set().union(*lp.DOMAIN_MAP.values())
    cov = lp.domain_coverage(discovered=all_expected, expected=lp.DOMAIN_MAP)
    assert cov["missing"] == set() and cov["new"] == set()
    cov2 = lp.domain_coverage(discovered=all_expected | {"41241"},
                              expected=lp.DOMAIN_MAP)
    assert cov2["new"] == {"41241"}
    cov3 = lp.domain_coverage(discovered=all_expected - {"30430"},
                              expected=lp.DOMAIN_MAP)
    assert cov3["missing"] == {"30430"}


def test_unknown_code_default_disabled():
    # 未知新码（不在 §1 域映射内）默认"不启用"（安全，避免盲区与跨域污染）
    assert lp.is_enabled("22410") is True
    assert lp.is_enabled("41241") is False  # 发现但未入域映射 → 不启用


def test_whitelist_subset_check():
    # Phase 2 Gate：发现白名单 ⊆ 域映射，差集必须解释
    ok = lp.whitelist_check({"22410", "16001"}, lp.DOMAIN_MAP)
    assert ok["unexplained"] == set()
    bad = lp.whitelist_check({"22410", "41241"}, lp.DOMAIN_MAP)
    assert bad["unexplained"] == {"41241"}
    # 对偶码混进白名单 = 结构性违规，必须报出
    dual = lp.whitelist_check({"17001"}, lp.DOMAIN_MAP)
    assert "17001" in dual["dual_in_whitelist"]


# ---------- F. 基线不变性 + C3 相干（任务 2.12/2.3） ----------

def test_baseline_invariant():
    before = {"meta": {"learned_at": "2026-10-17 10:40:00"}, "rows": 12345}
    assert lp.baseline_invariant(before, dict(before)) is True
    after = {"meta": dict(before["meta"]), "rows": before["rows"] + 1}
    assert lp.baseline_invariant(before, after) is False
    after2 = {"meta": {"learned_at": "2026-10-18 09:00:00"}, "rows": before["rows"]}
    assert lp.baseline_invariant(before, after2) is False


def test_c3_same_resolve():
    # C3 铁律：学习脚本复用与在线完全相同的 resolve_effective_flag（同源 import，非重写）
    assert lp.resolve_effective_flag is eta_v2.resolve_effective_flag
    # 行为一致用例（Doc14 状态机语义）
    assert lp.resolve_effective_flag("10IS255", "1", "1", True, loop_exited=False) == "1"
    assert lp.resolve_effective_flag("10IS255", "1", "1", True, loop_exited=True) == "0"
    assert lp.resolve_effective_flag("10IS255", "0", "2", True, loop_exited=False) == "0"  # 单色车
    assert lp.resolve_effective_flag("25IS010", "1", "1", True, loop_exited=False) == "0"  # 通用出环网关


# ---------- G. 纯码定义规则 v2：按站翻转率门（D2-A，2026-10-20 用户拍板） ----------
# (码,站) 纯 ⇔ 翻转率 ≥ 90% 且携码车数 ≥ 30；flip_table 形状 {(code, station): (flipped, total)}。


def test_eff0_admissible_high_flip_station():
    ft = {("13025", "22IS340"): (3729, 3752)}  # 99.39%
    assert lp.eff0_admissible("13025", "22IS340", ft) is True


def test_eff0_admissible_low_flip_station():
    # 13IS015 实测 57.05%（主线尾 4,085 辆）→ 拒
    ft = {("13025", "13IS015"): (5426, 9511)}
    assert lp.eff0_admissible("13025", "13IS015", ft) is False


def test_eff0_admissible_small_sample_rejected():
    # 14IS075 实测 1 车 100% → 小样本防误判（n<30 拒）
    ft = {("13025", "14IS075"): (1, 1)}
    assert lp.eff0_admissible("13025", "14IS075", ft) is False


def test_eff0_admissible_threshold_boundary():
    # ≥ 语义：0.90 过、0.899 拒（n 足够大时小数区分生效）
    ft_pass = {("c", "s"): (90, 100)}
    ft_fail = {("c", "s"): (899, 1000)}
    assert lp.eff0_admissible("c", "s", ft_pass) is True
    assert lp.eff0_admissible("c", "s", ft_fail) is False


def test_eff0_admissible_unknown_station_rejected():
    # 未知 (码,站) 默认拒（与未知码「不启用」同纪律——安全侧）
    ft = {("13025", "22IS340"): (3729, 3752)}
    assert lp.eff0_admissible("13025", "99ZZ999", ft) is False
    assert lp.eff0_admissible("99999", "22IS340", ft) is False


def test_filter_eff0_anchors_station_gate():
    # 锚点元组形状 = (code, station, eff, ts, btype)（与 state[8] 一致）
    ft = {("13025", "22IS340"): (3729, 3752), ("13025", "13IS015"): (5426, 9511)}
    anchors = [
        ("13025", "22IS340", "0", "2026-08-01 10:00:00", "2N54Y-"),  # 高翻转站 eff=0 → 留
        ("13025", "13IS015", "0", "2026-08-01 11:00:00", "2N54Y-"),  # 低翻转站 eff=0 → 滤
        ("13025", "22IS340", "1", "2026-08-01 12:00:00", "2N54Y-"),  # eff=1 不受门影响 → 留
        ("13025", "13IS015", "2", "2026-08-01 13:00:00", "2N54Y-"),  # eff=2 不受门影响 → 留
    ]
    kept = lp.filter_eff0_anchors(anchors, ft)
    assert kept == [anchors[0], anchors[2], anchors[3]]


def test_filter_eff0_anchors_empty_flip_table_rejects_all_eff0():
    # flip_table 空（计算失败/无数据）→ 全部 eff=0 拒收（安全侧：宁可不学不可错学）
    anchors = [("13025", "22IS340", "0", "2026-08-01 10:00:00", "2N54Y-"),
              ("13025", "22IS340", "1", "2026-08-01 12:00:00", "2N54Y-")]
    assert lp.filter_eff0_anchors(anchors, {}) == [anchors[1]]


def test_flip_table_c_domain_sql_uses_bypass_exit():
    # C 域（黑顶 bypass）码翻转信号 = bypass 出口通过（41IS315/42IS455），非 139 翻转
    #（C 域车 139 永不翻转，实测 0.01%；2026-10-20 数据驱动修复）
    c_sql = lp.SQL_BUILD_FLIP_TABLE_C
    assert "'41IS315','42IS455'" in c_sql
    assert "FROM 139 FOR 1) IN ('1','2')" not in c_sql
    # A/B 域 SQL 保持 139 信号
    assert "FROM 139 FOR 1) IN ('1','2')" in lp.SQL_BUILD_FLIP_TABLE
