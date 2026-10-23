# -*- coding: utf-8 -*-
"""W5 第三层 Phase 2 联合学表：dim_remaining_time_by_path（单位秒 + 三层回退 + 全史窗）。

一次学全三大域（A 点修补 / B 返修·黑顶·大打磨 / C bypass 黑顶），产出统一学表：
PK (body_type, station, path_key, eff)，p50/mean/p25/p75 一律存秒（单位秒铁律 M3），
三层行（车型 / LEFT(body_type,2) 前缀 / ALL）与基线学习表同构，学习窗 04-14~09-30
全史（事件时间纳入，末端硬约束 < 回放窗起点）。

口径源：docs/27 v1.3 §P2（任务 2.1~2.12 + 学习窗定案）+ docs/26 v1.4（域映射 §3 /
收录铁律 / 纯分支规则 / 4 法定下线口）。
C3 铁律：eff 解析复用与在线完全相同的 spike_w2.eta_v2.resolve_effective_flag
（同源 import，离线 eff 与在线相干，杜绝系统性 miss）。
防篡改：只写 dss.dim_remaining_time_by_path（DROP+CREATE 仅限本表）；基线表只读。

用法：python spike_w3\\05_learn_path.py [--learn-start 2026-04-14] [--learn-end 2026-09-30]
      [--replay-start 2026-10-10]
票1 = 契约层（本文件常量/DDL/SQL/纯函数 + tests/test_w5_learn_path.py 纯契约矩阵）；
票2 = 真库学习跑 + 退出门 + S5 溯源报告（main() 的 DB 流程）。
"""
from __future__ import annotations

import argparse
import os
import re
import sys
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from spike_w1 import common  # noqa: E402  （票2 DB 流程用；票1 契约层不连库）
from spike_w3 import version_lock as vlock  # noqa: E402  学表版本锁定（精简版）

LOG_PATH = ROOT / "docs" / "learn_version_log.md"  # 学表版本日志（精简版：快照 + 一行）
from spike_w2.eta_v2 import (resolve_effective_flag,  # noqa: F401  C3 铁律：同源 re-export
                             OVEN_OUT_STATIONS, LOOP_EXIT_GATEWAYS,  # noqa: F401
                             DUAL_CODES, EFF0_EXCLUDED, EFF0_NEVER,  # noqa: F401  Phase 3 同源常量
                             DOMAIN_MAP)  # noqa: F401

# ---------- 常量（docs/26 §3 / L60 / 收录铁律） ----------
# 域映射/对偶码/黑顶码/e0 永不集合已上移至 spike_w2.eta_v2（单一事实源，引擎与学表共用；
# 本处 re-export 保持 lp.DOMAIN_MAP 等模块属性不破——契约测试零改动）。

# 4 法定下线口（docs/26 L60）：全表剩余时间统一度量终点，端到端天然计入环内/多圈/后续主线段
EXIT_STATIONS: tuple[str, ...] = ("K3IS140", "1J440RB", "K2IS075", "K1IS135")

_ALL_KNOWN: frozenset[str] = frozenset().union(*DOMAIN_MAP.values())

# 学习窗定案（M4 + 用户拍板）：04-14~09-30 全史（~24 周/169 天），事件时间纳入
LEARN_START: str = "2026-04-14"
LEARN_END: str = "2026-09-30"

# 分位数消费列语义：vehicle 模式取 p50_sec，shift 模式取 mean_sec（docs/27 §P3 单消费点）
VEHICLE_COL = "p50_sec"
SHIFT_COL = "mean_sec"


def validate_learn_window(learn_end: datetime, replay_start: datetime,
                          buffer_days: int = 10) -> str | None:
    """定窗规则①（硬约束）：学习窗末端 ≤ 回放窗起点 − 缓冲天（定案 buffer = 10 天：
    09-30 = 10-10 − 10 天，与五件套基线窗末端 09-30 同构；标签时间长尾需要余量，
    docs/27 的「− 1 天」措辞与定案值 09-30 不符，以定案值为准，文档差异已记复审任务书）。

    返回 None = 合规；否则返回违规原因。样本按事件时间纳入（不按出口时间截断——
    截断引入右删失、长尾 mean 系统性偏低，违反 docs/26 §4.4 严禁截断纪律）。
    """
    if learn_end > replay_start - timedelta(days=buffer_days):
        return (f"学习窗末端 {learn_end.date()} 晚于 回放窗起点 {replay_start.date()}"
                f" − {buffer_days} 天（硬约束：末端必须样本外，标签泄漏由末端决定）")
    return None


# ---------- DDL（任务 2.1/2.2：单位秒 + PK 四元组；只写本表） ----------

DDL = """
CREATE SCHEMA IF NOT EXISTS dss;
DROP TABLE IF EXISTS dss.dim_remaining_time_by_path;
CREATE TABLE dss.dim_remaining_time_by_path (
    body_type    TEXT NOT NULL,         -- 车型层级：精确车型 / 2 字符前缀 / 'ALL'（三层回退）
    station      TEXT NOT NULL,         -- 锚点站（携带该码的过站事件）
    path_key     VARCHAR(32) NOT NULL,  -- SkidDest 码（MDS_DATA 209..213 原始 5 字符）
    eff          SMALLINT NOT NULL,     -- effective flag 0/1/2（C3 同源 resolve_effective_flag）
    p50_sec      BIGINT,                -- 单位秒铁律（M3）：一律存秒，非小时（h→s ×3600）
    mean_sec     BIGINT,
    p25_sec      BIGINT,
    p75_sec      BIGINT,
    n_cars       INT,                   -- N = distinct BODY_ID（按车准入 N≥10 / 高置信 N≥100）
    n_events     INT,                   -- 事件数（辅助报告，不作 N 口径）
    n_censored   INT,                   -- never_exit 右删失车数（不进分位数，单独披露）
    PRIMARY KEY (body_type, station, path_key, eff));
"""


# ---------- 出口事件预物化（全史 4 下线口小表 + 索引：学习 SQL 的关联搜索走索引，
# 不直接扫 760 万行 ods.carbody_history——无统计信息临时表上的关联子查询会退化成全表扫描
# 死锁（2026-10-20 实测 30+ 分钟未返回，已重构）） ----------
SQL_BUILD_EXIT_EV = """
DROP TABLE IF EXISTS tmp_exit_ev;
CREATE TEMP TABLE tmp_exit_ev AS
SELECT "BODY_ID", "DATE_EVT" AS t FROM ods.carbody_history
WHERE "RW_STATION_ID" IN ('K3IS140', '1J440RB', 'K2IS075', 'K1IS135');
CREATE INDEX ON tmp_exit_ev ("BODY_ID", t);
ANALYZE tmp_exit_ev;
ANALYZE tmp_path_anchor;
"""


# ---------- 学习 SQL（任务 2.5/2.6/2.8：不截断 + 4 下线口 + 三层行 + N=distinct 车） ----------
# 码值/eff 不在本 SQL 写死（码漂移自愈：码白名单与收录谓词由 Python 侧 admission() 在
# 灌 tmp_path_anchor 前执行，SQL 只收已过滤的锚点）；4 法定下线口是拓扑常量（固定）。
SQL_LEARN_PATH = """
WITH anchor AS (
    SELECT a."BODY_ID", a.body_type, a.station, a.path_key, a.eff, a.t,
           (SELECT MIN(e.t) FROM tmp_exit_ev e
            WHERE e."BODY_ID" = a."BODY_ID" AND e.t >= a.t) AS exit_t
    FROM tmp_path_anchor a
),
rem AS (   -- never_exit（exit_t IS NULL）右删失：不进分位数人群
    SELECT "BODY_ID", body_type, station, path_key, eff,
           EXTRACT(EPOCH FROM (exit_t - t))::BIGINT AS rem_sec
    FROM anchor WHERE exit_t IS NOT NULL
),
censored AS (   -- never_exit 右删失人群（单独计数披露，不进分位数）
    SELECT "BODY_ID", body_type, station, path_key, eff
    FROM anchor WHERE exit_t IS NULL
),
tiers AS (   -- 任务 2.2 三层行：精确车型 / 2 字符前缀 / ALL（与基线学习表同构；len<2 车型无前缀层）
    SELECT DISTINCT body_type AS tier FROM rem
    UNION ALL SELECT DISTINCT LEFT(body_type, 2) AS tier FROM rem WHERE LENGTH(body_type) >= 2
    UNION ALL SELECT 'ALL' AS tier
)
INSERT INTO dss.dim_remaining_time_by_path
SELECT t.tier, r.station, r.path_key, r.eff,
       round(percentile_cont(0.50) WITHIN GROUP (ORDER BY r.rem_sec))::BIGINT,
       round(avg(r.rem_sec))::BIGINT,
       round(percentile_cont(0.25) WITHIN GROUP (ORDER BY r.rem_sec))::BIGINT,
       round(percentile_cont(0.75) WITHIN GROUP (ORDER BY r.rem_sec))::BIGINT,
       count(DISTINCT r."BODY_ID")::INT,
       count(*)::INT,
       (SELECT count(DISTINCT c."BODY_ID") FROM censored c
        WHERE c.station = r.station AND c.path_key = r.path_key AND c.eff = r.eff
          AND (t.tier = c.body_type OR t.tier = 'ALL'
               OR (t.tier = LEFT(c.body_type, 2) AND LENGTH(c.body_type) >= 2)))::INT
FROM rem r JOIN tiers t
  ON t.tier = r.body_type OR t.tier = 'ALL'
     OR (t.tier = LEFT(r.body_type, 2) AND LENGTH(r.body_type) >= 2)
GROUP BY t.tier, r.station, r.path_key, r.eff
"""


# ---------- 纯度判定纯函数（任务 2.4：双信号轨迹签名 + 双条件判据 + ε 敏感性） ----------

def classify_trajectory(traj: list[tuple[str, str]],
                        branch_stations: set[str] | frozenset[str]) -> str:
    """轨迹签名分类（双信号，任一命中即分支车）：① 后续 eff 翻转为 '1'/'2'（跟同源
    resolve_effective_flag，非裸 flag139）；② 后续经过该码的分支/环站（返工区/黑顶
    复走站/bypass 黑顶站，按域传入）。两者都不命中 = 主线车。

    traj = 码携带事件之后的 (station, eff) 序列（eff 已由 C3 同源状态机解析）。
    """
    for station, eff in traj:
        if eff in ("1", "2"):
            return "branch"
        if station in branch_stations:
            return "branch"
    return "mainline"


def purity_stats(cars: dict[str, str], eps: float = 0.01) -> dict:
    """纯度双条件判据：主线携带占比 ≤ eps 且 主线绝对车数 ≤ 2（ε=1% 定值）。

    cars = {BODY_ID: 'branch'|'mainline'}（classify_trajectory 的输出聚合）。
    """
    mainline_count = sum(1 for v in cars.values() if v == "mainline")
    total = len(cars)
    ratio = mainline_count / total if total else 0.0
    return {
        "mainline_ratio": ratio,
        "mainline_count": mainline_count,
        "total": total,
        "eps": eps,
        "is_pure": ratio <= eps and mainline_count <= 2,
    }


def purity_sensitivity(cars: dict[str, str]) -> dict:
    """ε 0.5%~1% 敏感性区间报告（M5/R7.3）：两个判据值都要输出。"""
    return {0.005: purity_stats(cars, 0.005), 0.01: purity_stats(cars, 0.01)}


# ---------- 收录谓词 + 码域边界（任务 2.5/2.10） ----------

def admission(code: str, eff: str, whitelist: set[str] | frozenset[str]) -> bool:
    """(code, eff) 联合收录谓词（G1 护栏）：eff∈{1,2} 准入；eff=0 仅纯分支白名单；
    对偶码 + 14130/14120 的 eff=0 严禁入表（即使混进白名单也拒）；哨兵/空值 eff 拒。"""
    if eff in ("1", "2"):
        return True
    if eff == "0":
        return code in whitelist and code not in EFF0_NEVER
    return False


# ---------- 纯码定义规则 v2（D2-A，2026-10-20 用户拍板；术语见 GLOSSARY.md） ----------
# (码,站) 纯 ⇔ 按站翻转率 ≥ 90% 且携码车数 ≥ 30。旧定义（码级主线携带比≈0、全轨迹布尔）
# 因 99.55% 车经 branch 站信号恒真已退役（DS-1/P28）。EFF0_NEVER 仍由 admission() 作硬底线。
FLIP_THRESHOLD: float = float(os.getenv("DSS_LEARN_FLIP_THRESHOLD", "0.9"))
FLIP_MIN_N: int = int(os.getenv("DSS_LEARN_FLIP_MIN_N", "30"))


def eff0_admissible(code: str, station: str, flip_table: dict,
                    threshold: float = FLIP_THRESHOLD, min_n: int = FLIP_MIN_N) -> bool:
    """纯码规则 v2：(码,站) eff=0 准入门。flip_table {(code, station): (flipped, total)}。
    未知 (码,站) 默认拒（与未知码「不启用」同纪律，安全侧）；total < min_n 拒（小样本防误判）；
    flipped/total < threshold 拒。"""
    if (code, station) not in flip_table:
        return False
    flipped, total = flip_table[(code, station)]
    if total < min_n:
        return False
    return flipped / total >= threshold


def filter_eff0_anchors(anchors: list, flip_table: dict,
                        threshold: float = FLIP_THRESHOLD, min_n: int = FLIP_MIN_N) -> list:
    """D2-A 站条件化 eff=0 过滤：锚点元组 (code, station, eff, ts, btype)。
    仅 eff='0' 过站翻转率门；eff∈{1,2} 不受影响（已翻转 = 分支，无纯度问题）。
    flip_table 空 → 全部 eff=0 拒收（安全侧：宁可不学不可错学）。"""
    return [a for a in anchors if a[2] != "0"
            or eff0_admissible(a[0], a[1], flip_table, threshold, min_n)]


def domain_coverage(discovered: set[str],
                    expected: dict[str, set[str]] | dict[str, frozenset[str]]) -> dict:
    """码值漂移覆盖报告（S9/R5-1）：发现集合 vs docs/26 §3 预期集合，
    新增/缺失码都要解释（缺失 = 漂移或数据缺；新增 = 新码，默认不启用）。"""
    expected_all = set().union(*expected.values())
    return {"missing": expected_all - discovered, "new": discovered - expected_all}


def is_enabled(code: str) -> bool:
    """未知新码（不在 §1 域映射内）默认"不启用"（安全，避免盲区与跨域污染）；
    重训时加入域映射（Task 3.5）并在 S5 列示后启用。"""
    return code in _ALL_KNOWN


def whitelist_check(whitelist: set[str],
                    domain_map: dict[str, set[str]] | dict[str, frozenset[str]]) -> dict:
    """Phase 2 Gate 检查：发现白名单 ⊆ 域映射，差集必须解释；对偶码/eff=0 永禁码
    混进白名单 = 结构性违规，必须报出。"""
    known = set().union(*domain_map.values())
    return {
        "unexplained": whitelist - known,
        "dual_in_whitelist": whitelist & EFF0_NEVER,
    }


# ---------- 基线不变性（任务 2.12：防篡改双保险的代码层守卫） ----------

def baseline_invariant(before: dict, after: dict) -> bool:
    """脚本末尾核验基线 meta/行数未变（S3）。before/after = {"meta": {...}, "rows": int}。"""
    return before.get("meta") == after.get("meta") and before.get("rows") == after.get("rows")


# ---------- 分支/环站集合（任务 2.4 信号②：后续经过该码的分支/环站） ----------
# 域 A 点修补域入口/区（docs/26 §3）；域 B 返修入口 + 报交出口道岔/6 出口站（docs/26 §3 + docs/23 L79）；
# 域 C bypass 黑顶（42 回路）入口（docs/26 §3）。
BRANCH_STATIONS: dict[str, frozenset[str]] = {
    "A": frozenset({"23IS470", "22IS520", "24IS540", "23IS340", "22IS340"}),
    "B": frozenset({"13IS065", "14IS065", "15IS065", "14IS260",
                    "22IS110", "22IS170", "23IS110", "23IS170", "24IS115", "24IS185"}),
    "C": frozenset({"42IS230", "41IS315", "42IS050"}),
}
_ALL_BRANCH_STATIONS: frozenset[str] = frozenset().union(*BRANCH_STATIONS.values())


def vehicle_is_branch(eff_branch_seen: bool, branch_station_seen: bool) -> bool:
    """车辆级全轨迹双信号签名（classify_trajectory 对全轨迹调用的流式等价）：
    信号① eff 曾翻转 1/2（C3 同源状态机解析，非裸 flag139）或 信号② 曾经过分支/环站，
    任一命中即分支车；都不命中 = 主线车（常规主线直通车绝不携带纯分支码，G1 护栏）。
    """
    return eff_branch_seen or branch_station_seen


# ---------- 基线快照（任务 2.12：防篡改双保险——脚本内 meta/行数不变性断言） ----------

def _baseline_snapshot(cur) -> dict:
    """基线表快照：dss.dim_learner_meta 全量 + dss.dim_remaining_time 行数（只读）。"""
    cur.execute("SELECT key, value FROM dss.dim_learner_meta")
    meta = {k: v for k, v in cur.fetchall()}
    cur.execute("SELECT count(*) FROM dss.dim_remaining_time")
    rows = cur.fetchone()[0]
    return {"meta": meta, "rows": rows}


# ---------- 学习主流程（票2：真库学习跑） ----------

def _stream_events(cur, start, end):
    """单遍事件流（学习窗内 ID 序 = ts 序，主键分页），只取学习所需瘦字段。
    切片铁律（M1）：skiddest = MDS_DATA[209..213]（FROM 209 FOR 5）。
    时间窗硬约束：只扫窗内事件（防标签泄漏——回放窗事件严禁进学习状态机）。
    """
    cur.execute("SELECT min(\"ID\"), max(\"ID\") FROM ods.carbody_history\n"
                "WHERE \"DATE_EVT\" >= %s AND \"DATE_EVT\" < %s", (start, end))
    lo, hi = cur.fetchone()
    if lo is None:
        return
    last_id = lo - 1
    while last_id < hi:
        cur.execute(
            "SELECT \"ID\", \"BODY_ID\", \"BODY_TYPE\", \"RW_STATION_ID\",\n"
            "       SUBSTRING(\"MDS_DATA\" FROM 139 FOR 1),\n"
            "       SUBSTRING(\"MDS_DATA\" FROM 137 FOR 1),\n"
            "       SUBSTRING(\"MDS_DATA\" FROM 209 FOR 5),\n"
            "       \"DATE_EVT\"\n"
            "FROM ods.carbody_history\n"
            "WHERE \"ID\" > %s AND \"ID\" <= %s ORDER BY \"ID\" LIMIT 100000",
            (last_id, hi))
        rows = cur.fetchall()
        if not rows:
            break
        last_id = rows[-1][0]
        yield from rows


def _pass_state_machine(conn, start, end) -> tuple[dict, set]:
    """单遍 C3 同源状态机（镜像 stream_pipeline._ingest_core 的 eff 相关语义）：
    flag139 无效继承（R2）、137 位最新事件值（'-'→'0'）、烘房出口单调、25IS 出环/入口新周期、
    eff = resolve_effective_flag（同源 import）。产出：per-vehicle 状态 + 已知码锚点 + 发现码集。

    返回 (state, discovered)：state[body_id] = [flag139, flag137, oven, loop,
    eff_branch_seen, branch_station_seen, body_type, known_codes:set, anchors:list]；
    discovered = 全库发现码集合（含哨兵/非域码，供码漂移覆盖报告）。
    """
    from spike_w1.common import ENTRY_STATIONS as _ENTRY
    state: dict[str, list] = {}
    discovered: set[str] = set()
    known = _ALL_KNOWN
    for _id, body, btype, station, f139, f137, skid, ts in _stream_events(conn.cursor(), start, end):
        st = state.get(body)
        if st is None:
            st = state[body] = ["0", "0", False, False, False, False, "", set(), []]
        if f139 in ("0", "1", "2"):
            st[0] = f139
        st[1] = f137 if f137 in ("0", "1") else "0"
        if btype:
            st[6] = btype
        if station in OVEN_OUT_STATIONS:
            st[2] = True
        if station in LOOP_EXIT_GATEWAYS:
            st[3] = True
        elif station in _ENTRY:
            st[3] = False
        eff = resolve_effective_flag(station, st[1], st[0], st[2], st[3])
        if eff in ("1", "2"):
            st[4] = True
        if station in _ALL_BRANCH_STATIONS:
            st[5] = True
        if skid:
            discovered.add(skid)
            if skid in known:
                st[7].add(skid)
                st[8].append((skid, station, eff, ts, st[6]))
    return state, discovered


def _purity_and_whitelist(state: dict, codes: set) -> tuple[dict, set]:
    """纯度判定（任务 2.4）：per 码主线携带比 + 双条件判据 + ε 敏感性；
    白名单 = 纯分支码（主线车绝不携带之码）。返回 (per_code_stats, whitelist)。"""
    per_code: dict[str, dict] = {}
    for code in codes:
        carriers = {b: st for b, st in state.items() if code in st[7]}
        mainline = [b for b in carriers if not vehicle_is_branch(*carriers[b][4:6])]
        # per (station, code) 细分（S5 报告用）
        per_station: dict[str, tuple[int, int]] = {}
        for b, st in carriers.items():
            for _c, station, _e, _t, _bt in st[8]:
                if _c != code:
                    continue
                m, n = per_station.get(station, (0, 0))
                per_station[station] = (m + (0 if vehicle_is_branch(*st[4:6]) else 1), n + 1)
        stats = purity_stats({b: ("mainline" if not vehicle_is_branch(*carriers[b][4:6])
                                  else "branch") for b in carriers})
        per_code[code] = {
            **stats,
            "sensitivity": purity_sensitivity({b: ("mainline" if not vehicle_is_branch(*carriers[b][4:6])
                                                   else "branch") for b in carriers}),
            "per_station": per_station,
        }
    whitelist = {c for c, s in per_code.items() if s["is_pure"]}
    return per_code, whitelist


SQL_BUILD_FLIP_TABLE = """
-- D2-A 纯码规则 v2：按站翻转率预物化（P26：临时表 + 索引 + ANALYZE，不直接关联 760 万行主表）。
-- 锚点 = 白名单码 × 当刻 139='0' 事件；翻转 = 同车之后（ID 序 > 锚点 ID）出现 139='1' 或 '2'。
-- 翻转事件限定学习窗内（窗末后翻转 = 右删失，不计入翻转，与删失口径一致）。
DROP TABLE IF EXISTS tmp_flip_anchor;
CREATE TEMP TABLE tmp_flip_anchor ("BODY_ID" TEXT, station TEXT, code TEXT, anchor_id BIGINT);
INSERT INTO tmp_flip_anchor
SELECT "BODY_ID", "RW_STATION_ID", SUBSTRING("MDS_DATA" FROM 209 FOR 5), "ID"
FROM ods.carbody_history
WHERE "DATE_EVT" >= %(start)s AND "DATE_EVT" <= %(end)s
  AND SUBSTRING("MDS_DATA" FROM 209 FOR 5) IN ({codes})
  AND SUBSTRING("MDS_DATA" FROM 139 FOR 1) = '0'
  AND "BODY_ID" LIKE '78202%%';
CREATE INDEX ON tmp_flip_anchor ("BODY_ID", anchor_id);
ANALYZE tmp_flip_anchor;
DROP TABLE IF EXISTS tmp_flip_event;
CREATE TEMP TABLE tmp_flip_event ("BODY_ID" TEXT, id BIGINT);
INSERT INTO tmp_flip_event
SELECT DISTINCT "BODY_ID", "ID" FROM ods.carbody_history
WHERE "DATE_EVT" >= %(start)s AND "DATE_EVT" <= %(end)s
  AND SUBSTRING("MDS_DATA" FROM 139 FOR 1) IN ('1','2');
CREATE INDEX ON tmp_flip_event ("BODY_ID", id);
ANALYZE tmp_flip_event;
SELECT a.code, a.station,
       COUNT(DISTINCT a."BODY_ID")::bigint AS total,
       COUNT(DISTINCT f."BODY_ID")::bigint AS flipped
FROM tmp_flip_anchor a
LEFT JOIN tmp_flip_event f ON f."BODY_ID" = a."BODY_ID" AND f.id > a.anchor_id
GROUP BY a.code, a.station
"""

# C 域（黑顶 bypass）码的翻转信号 = bypass 出口通过（41IS315/42IS455）——C 域车不进
# 返修/黑顶环，139 永不翻转（实测 0.01%），用 139 信号会把真 bypass 车全滤掉。
# 2026-10-20 实测：C 域码在 35IS025/33IS025/42IS245 等主线站位被 1.2~1.4 万辆主线车携带
# （139 翻转 0.01%），bypass 出口通过率在 42IS230/41IS315/42IS455 ≈100%——按站区分成立。
SQL_BUILD_FLIP_TABLE_C = SQL_BUILD_FLIP_TABLE.replace(
    "AND SUBSTRING(\"MDS_DATA\" FROM 139 FOR 1) IN ('1','2')",
    "AND \"RW_STATION_ID\" IN ('41IS315','42IS455')")

C_DOMAIN_FLIP_STATIONS = frozenset({"41IS315", "42IS455"})


def _compute_flip_table(cur, learn_start: str, learn_end: str, codes: list) -> dict:
    """D2-A：per-(码,站) 翻转表 {(code, station): (flipped, total)}（纯码规则 v2 的输入）。
    域感知翻转信号：A/B 域 = 139∈{1,2} 翻转；C 域 = bypass 出口通过（41IS315/42IS455）。
    IN 列表由 Python 渲染后 .format() 内联（与退出门 G1 同模式——预渲染片段不能作
    psycopg2 绑定参数，会被二次加引号变字面串）；日期走命名参数。"""
    table: dict = {}
    for sql, subset in ((SQL_BUILD_FLIP_TABLE,
                         [c for c in codes if c not in DOMAIN_MAP["C"]]),
                        (SQL_BUILD_FLIP_TABLE_C, [c for c in codes if c in DOMAIN_MAP["C"]])):
        if not subset:
            continue
        in_list = ",".join(repr(c) for c in sorted(subset))
        cur.execute(sql.format(codes=in_list), {"start": learn_start, "end": learn_end})
        table.update({(c, s): (int(flipped), int(total)) for c, s, total, flipped in cur.fetchall()})
    return table


def _write_anchors(cur, state: dict, whitelist: set, flip_table: dict) -> int:
    """已准入锚点灌临时表（admission：eff∈{1,2} / eff=0 仅白名单 / 永禁码拒；
    D2-A 纯码规则 v2：eff=0 再过按站翻转率门——低翻转站/小样本站的主线尾不入学）。"""
    from psycopg2.extras import execute_values
    cur.execute("DROP TABLE IF EXISTS tmp_path_anchor")
    cur.execute(
        "CREATE TEMP TABLE tmp_path_anchor (\"BODY_ID\" TEXT, body_type TEXT,\n"
        "station TEXT, path_key VARCHAR(32), eff SMALLINT, t TIMESTAMPTZ)")
    rows: list[tuple] = []
    n = 0
    for body, st in state.items():
        for code, station, eff, ts, bt in st[8]:
            if not admission(code, eff, whitelist):
                continue
            if eff == "0" and not eff0_admissible(code, station, flip_table):
                continue
            rows.append((body, bt or "ALL", station, code, int(eff), ts))
            n += 1
            if len(rows) >= 50000:
                execute_values(cur, "INSERT INTO tmp_path_anchor VALUES %s", rows)
                rows.clear()
    if rows:
        execute_values(cur, "INSERT INTO tmp_path_anchor VALUES %s", rows)
    return n


def _exit_gate(cur, flip_table: dict | None = None) -> list[tuple[str, bool, str]]:
    """退出门断言（docs/27 §P2 退出门）：逐条返回 (名, 过否, 详情)。"""
    gates: list[tuple[str, bool, str]] = []
    # G1：对偶码/14130/14120 eff=0 零入表（D1 修复：改用 EFF0_NEVER 派生——原硬编码列表漏 18001，
    # 常量变化后门不跟随；IM-10 同源根因）
    in_list = ",".join(repr(c) for c in sorted(EFF0_NEVER))
    cur.execute("SELECT count(*) FROM dss.dim_remaining_time_by_path WHERE eff = 0\n"
                f"AND path_key IN ({in_list})")
    c = cur.fetchone()[0]
    gates.append(("G1 对偶码/黑顶码 eff=0 零入表", c == 0, f"违规行数 = {c}"))
    # G2：主力码三层行——「有行但缺 ALL 层」= 结构性 bug；「窗内无行」= 覆盖问题（报告列示，非结构缺陷）
    missing_tier, no_rows = [], []
    for code in sorted(_ALL_KNOWN):
        cur.execute("SELECT DISTINCT body_type FROM dss.dim_remaining_time_by_path\n"
                    "WHERE path_key = %s", (code,))
        tiers = {r[0] for r in cur.fetchall()}
        if not tiers:
            no_rows.append(code)
        elif "ALL" not in tiers or not any(len(t) == 2 for t in tiers):
            missing_tier.append(code)
    gates.append(("G2 三层行结构", not missing_tier,
                  f"缺层码: {missing_tier or '无'} / 窗内无行码: {no_rows or '无'}"))
    # G3：主力码按车 N≥100（降置信码 = N<100，列示不进门判）
    cur.execute("SELECT path_key, max(n_cars) FROM dss.dim_remaining_time_by_path GROUP BY path_key")
    maxn = dict(cur.fetchall())
    low = sorted(c for c in _ALL_KNOWN if maxn.get(c, 0) < 100)
    gates.append(("G3 主力码 N≥100", True,  # 降置信码报告列示、不进门判（S5 纪律）
                  f"降置信码 N<100: {low if low else '无'}"))
    # G4：单位秒量级合理性 + 同窗重算值报告（分布真实性纪律：不逐位比对 docs/26 快照值——
    # 两窗两因素：窗口不同 × 纳入规则不同，同窗重算差异 10~19% 属正常；量级/方向在 S5 人工核对）
    cur.execute("SELECT p50_sec, mean_sec, n_cars FROM dss.dim_remaining_time_by_path\n"
                "WHERE body_type = 'ALL' AND station = '13IS065' AND path_key = '16001' AND eff = 1")
    r = cur.fetchone()
    ok4 = r is not None and 3600 <= r[0] <= 30 * 86400 and 3600 <= r[1] <= 30 * 86400  # 1h~30d 物理带
    gates.append(("G4 单位秒量级合理性（16001@13IS065 eff=1）",
                  bool(ok4), (f"同窗重算 p50 = {r[0] / 3600:.2f}h / mean = {r[1] / 3600:.2f}h / N = {r[2]}"
                               f"（docs/26 快照参照 42.03h/72.8h，两窗两因素不逐位比对）")
                  if r else "无行（窗内无该码 eff=1 锚点）"))
    # G5：零截断实证（16001 mean 快照 72.8h > 72h，若有行 mean 必超 72h → 证明未截断）
    cur.execute("SELECT max(mean_sec) FROM dss.dim_remaining_time_by_path WHERE path_key = '16001' AND eff = 1")
    m = cur.fetchone()[0]
    gates.append(("G5 零 72h/96h 截断实证", (m or 0) > 72 * 3600, f"16001 eff=1 max mean = {(m or 0) / 3600:.1f}h"))
    # G6：纯码规则 v2——eff=0 行只存留高翻转站（D2-A，2026-10-20 拍板）
    if flip_table is not None:
        cur.execute("SELECT DISTINCT path_key, station FROM dss.dim_remaining_time_by_path WHERE eff = 0")
        bad = [(c, s) for c, s in cur.fetchall() if not eff0_admissible(c, s, flip_table)]
        gates.append(("G6 eff=0 行仅高翻转站（纯码规则 v2）", not bad,
                      f"违规 (码,站) = {len(bad)} {sorted(bad)[:5] or '无'}"))
    return gates


def learn(conn, learn_start: str, learn_end: str, reason: str = "retrain",
          approved_by: str = "user") -> dict:
    """完整学习流程：窗校验 → 基线快照 → 单遍状态机 → 纯度/白名单 → 灌锚点 → [版本锁定] DDL+学习 SQL
    → 退出门 → S5 报告 → 基线不变性断言。reason/approved_by 记入学表版本日志。"""
    cur = conn.cursor()
    before = _baseline_snapshot(cur)
    print(f"[1/7] 基线快照：meta {len(before['meta'])} 键 / dim_remaining_time {before['rows']} 行")
    state, discovered = _pass_state_machine(conn, learn_start, learn_end)
    print(f"[2/7] 单遍状态机：{len(state)} 车 / 发现 {len(discovered)} 码")
    per_code, whitelist = _purity_and_whitelist(state, set(_ALL_KNOWN))
    print(f"[3/7] 纯度：白名单 {sorted(whitelist)} / 不纯 {sorted(set(_ALL_KNOWN) - whitelist)}")
    flip_table = _compute_flip_table(cur, learn_start, learn_end, sorted(whitelist))
    n_ok = sum(1 for (c, s), (fl, tot) in flip_table.items() if eff0_admissible(c, s, flip_table))
    print(f"[3b/7] 纯码规则 v2 翻转表：{len(flip_table)} 个 (码,站) 条目 / 过门 {n_ok}"
          f"（阈值 {FLIP_THRESHOLD} / n≥{FLIP_MIN_N}）")
    n_anchors = _write_anchors(cur, state, whitelist, flip_table)
    conn.commit()
    print(f"[4/7] 准入锚点 {n_anchors} 条已灌 tmp_path_anchor")
    cur.execute(SQL_BUILD_EXIT_EV)  # 出口事件预物化（全史 4 下线口 + 索引 + ANALYZE）
    # --- 版本锁定（精简版）：覆盖前快照当前学表 + 记一行 before ---
    _v_before = vlock.fingerprint(conn, "dim_remaining_time_by_path")
    if _v_before[1] > 0:  # 表已存在 → 快照旧版（tag = 旧哈希前10位，同内容不重复备份）
        _bak = vlock.snapshot(conn, "dim_remaining_time_by_path", _v_before[0][:10])
        print(f"[V1] 版本锁定：旧版快照 dss.{_bak}（hash {_v_before[0][:12]} / {_v_before[1]} 行）")
    else:
        print("[V1] 版本锁定：无既有学表（首跑），跳过快照")
    vlock.append_log(LOG_PATH, "dim_remaining_time_by_path", _v_before, "before_retrain",
                     reason, approved_by)
    cur.execute(DDL)
    cur.execute(SQL_LEARN_PATH)
    conn.commit()
    cur.execute("SELECT count(*), count(DISTINCT path_key) FROM dss.dim_remaining_time_by_path")
    n_rows, n_codes = cur.fetchone()
    print(f"[5/7] 学表产出：{n_rows} 行 / {n_codes} 码")
    # --- 版本锁定（精简版）：记一行 after ---
    _v_after = vlock.fingerprint(conn, "dim_remaining_time_by_path")
    vlock.append_log(LOG_PATH, "dim_remaining_time_by_path", _v_after, "after_retrain",
                     reason, approved_by)
    print(f"[V2] 版本锁定：新版已记（hash {_v_after[0][:12]} / {_v_after[1]} 行）")
    gates = _exit_gate(cur, flip_table)
    print("[6/7] 退出门：")
    for name, ok, detail in gates:
        print(f"  [{'PASS' if ok else 'FAIL'}] {name}: {detail}")
    after = _baseline_snapshot(cur)
    inv = baseline_invariant(before, after)
    print(f"[7/7] 基线不变性：{'PASS' if inv else 'FAIL'}")
    return {"before": before, "after": after, "invariant": inv, "state": state,
            "discovered": discovered, "per_code": per_code, "whitelist": whitelist,
            "flip_table": flip_table,
            "n_anchors": n_anchors, "n_rows": n_rows, "n_codes": n_codes, "gates": gates,
            "learn_start": learn_start, "learn_end": learn_end}


# ---------- S5 溯源报告（docs/27 §P2 溯源报告要求清单） ----------

def write_report(res: dict, out_path: Path) -> None:
    per_code = res["per_code"]
    discovered = res["discovered"]
    cov = domain_coverage(discovered, DOMAIN_MAP)
    wl_check = whitelist_check(res["whitelist"], DOMAIN_MAP)
    lines = [
        "# W5 第三层 Phase 2 联合学表溯源报告（dim_remaining_time_by_path）",
        "",
        f"- 学习窗：{res['learn_start']} ~ {res['learn_end']}（全史 ~24 周，事件时间纳入；"
        f"末端 ≤ 回放窗起点 2026-10-10 − 10 天缓冲）",
        f"- 产出：`dss.dim_remaining_time_by_path` {res['n_rows']} 行 / {res['n_codes']} 码 / "
        f"准入锚点 {res['n_anchors']} 条",
        "- 度量终点：4 法定下线口（K3IS140 / 1J440RB / K2IS075 / K1IS135），端到端剩余时间，单位秒",
        "",
        "## 退出门",
        "",
        "| 门 | 结果 | 详情 |",
        "|:--|:--|:--|",
    ]
    lines += [f"| {name} | {'PASS' if ok else 'FAIL'} | {detail} |" for name, ok, detail in res["gates"]]
    lines += ["", "## 纯度白名单（每码主线携带比 + ε 0.5%/1% 敏感性）", "",
              "| 码 | 域 | 总携带车 | 主线车 | 主线比 | ε=0.5% | ε=1% | 判定 |",
              "|:--|:--|:--|:--|:--|:--|:--|:--|"]
    dom = {c: d for d, cs in DOMAIN_MAP.items() for c in cs}
    for code in sorted(per_code):
        s = per_code[code]
        lines.append(f"| {code} | {dom.get(code, '?')} | {s['total']} | {s['mainline_count']} "
                     f"| {s['mainline_ratio'] * 100:.2f}% | {s['sensitivity'][0.005]['is_pure']} "
                     f"| {s['sensitivity'][0.01]['is_pure']} | {'纯' if s['is_pure'] else '不纯'} |")
    lines += ["", f"白名单：{sorted(res['whitelist'])}", "",
              "## 纯码规则 v2：按站翻转率（D2-A，2026-10-20 拍板）", "",
              f"- 阈值：翻转率 ≥ {res.get('flip_threshold', FLIP_THRESHOLD)} 且携码车数 ≥ {FLIP_MIN_N}；"
              "未知 (码,站) 默认拒；EFF0_NEVER 硬底线不受翻转率影响",
              "- 上节「主线携带比」为退役信号（全轨迹布尔，99.55% 车经 branch 站 → 恒 0.00% 伪信号），仅作参考",
              "",
              "| 码 | 站位 | 携码车 | 翻转车 | 翻转率 | 判定 |",
              "|:--|:--|:--|:--|:--|:--|"]
    ft = res.get("flip_table") or {}
    for (code, station) in sorted(ft):
        flipped, total = ft[(code, station)]
        ok = eff0_admissible(code, station, ft)
        lines.append(f"| {code} | {station} | {total} | {flipped} "
                     f"| {100.0 * flipped / total:.2f}% | {'纯' if ok else '不纯（eff=0 不学）'} |")
    lines += ["", f"过门 (码,站) 数：{sum(1 for (c, s) in ft if eff0_admissible(c, s, ft))} / {len(ft)}", ""]
    lines += ["## 码漂移覆盖报告（发现集合 vs docs/26 §3 预期集合）", "",
              f"- 发现码总数：{len(discovered)}（含哨兵 00000/----- 与主线码）",
              f"- 缺失（预期有、库里无）：{sorted(cov['missing']) or '无'}",
              f"- 新增（库里有、预期无，默认不启用）：{sorted(cov['new'])[:40]}（共 {len(cov['new'])} 个）",
              f"- 白名单⊆域映射检查：未解释差集 = {sorted(wl_check['unexplained']) or '无'}；"
              f"eff=0 永禁码 ∩ 白名单 = {sorted(wl_check['dual_in_whitelist']) or '无'}"
              "（设计内：纯度统计照常算，eff=0 行仍被 admission() 永禁集拒收——双保险，非违规）", "",
              "## 基线不变性", "",
              f"- meta 键数：{len(res['before']['meta'])} → {len(res['after']['meta'])}",
              f"- dim_remaining_time 行数：{res['before']['rows']} → {res['after']['rows']}",
              f"- 不变性断言：{'PASS' if res['invariant'] else 'FAIL'}", "",
              "## 两窗两因素归因披露", "",
              "- docs/26 §3 参考值（34.12/21.81/42.03h 等）为 10-18 全库快照口径（事件+出口时间纳入、无窗）；",
              "- 本表为 04-14~09-30 事件窗口径（末端样本外、事件时间纳入、无截断）。两窗两因素：",
              "  窗口不同（全史 vs 快照）× 纳入规则不同（事件时间 vs 出口时间）→ P50 差异 10~19% 属正常，",
              "  退出门 G4 只核量级与方向，不逐位比对快照值（分布真实性纪律）。", "",
              "- 同窗重算实测发现（2026-10-20 诊断）：09-28 晚返工批次在 19IS010 后停车排队区真实滞留",
              "  （全史同路段 P50 = 0.83h，09-28 锚点人群 P50 = 4.22h、max 238.8h）——晚九月返工排队积压",
              "  使 16001@13IS065 eff=1 同窗 P50 远超快照 42.03h，属真实信号（学习窗学到了积压期的真实分布），",
              "  非度量错误：37h 车与 248h 车轨迹对照证实两段均为物理排队（非数据盲区，全史 P50 0.83h",
              "  证明路段事件通路正常）。", "",
              "## S11 敏感性数据（shift 模式 censoring 处置待拍板，只产数据不预设）", "",
              "- 每路径 never_exit 删失率见表 n_censored 列（vehicle 模式 p50 对删失免疫，shift 模式 mean 敏感）。",
              ]
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text("\n".join(lines), encoding="utf-8")


# ---------- 主流程 ----------

def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="W5 第三层 Phase 2 联合学表（dim_remaining_time_by_path）")
    ap.add_argument("--learn-start", default=LEARN_START)
    ap.add_argument("--learn-end", default=LEARN_END)
    ap.add_argument("--replay-start", default="2026-10-10")
    ap.add_argument("--reason", default="retrain", help="重训理由（记入学表版本日志）")
    ap.add_argument("--approved-by", default="user",
                    help="批准人（约定：覆盖学表前须用户显式批准；默认 user）")
    args = ap.parse_args(argv)

    learn_end = datetime.strptime(args.learn_end, "%Y-%m-%d")
    replay_start = datetime.strptime(args.replay_start, "%Y-%m-%d")
    violation = validate_learn_window(learn_end, replay_start)
    if violation is not None:
        print(f"[FAIL] 学习窗违规：{violation}")
        return 2
    print(f"[OK] 学习窗 {args.learn_start} ~ {args.learn_end}（事件时间纳入，"
          f"末端 ≤ 回放窗起点 {args.replay_start} − 10 天缓冲）")

    conn = common.connect()
    try:
        # Minor①（agy 复审 2026-10-20）：末端传次日零点配合 < 谓词，闭合 23:59:59.999 边界缝隙
        learn_end_ts = datetime.strptime(args.learn_end, "%Y-%m-%d") + timedelta(days=1)
        res = learn(conn, f"{args.learn_start} 00:00:00+08", f"{learn_end_ts:%Y-%m-%d} 00:00:00+08",
                    reason=args.reason, approved_by=args.approved_by)
    finally:
        conn.close()

    report = ROOT / "output" / f"w5-第3层-phase2-学表溯源-研究报告_{datetime.now():%Y%m%d}.md"
    write_report(res, report)
    print(f"[报告] {report}")
    if not res["invariant"] or any(not ok for _n, ok, _d in res["gates"]):
        print("[门] FAIL——如实上报，不进入 Phase 3")
        return 1
    print("[门] 全 PASS——学表可被 Phase 3 消费")
    return 0


if __name__ == "__main__":
    sys.exit(main())
