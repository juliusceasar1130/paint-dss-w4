# -*- coding: utf-8 -*-
"""工单A 独立 2D 学习模块（137位×紫色支线二维门控，v3.2 §2；Step 2 复审后修订版）。

学出 6 张 *_2d 伴随表（原表零改动，N9）：
  dim_remaining_time_2d / v2_cohort_remaining_2d / v2_line_prob_2d /
  v2_future_flag_2d / dim_expected_delay_2d / dim_expected_delay_shift_2d
+ 元数据 dim_2d_meta（紫白名单/学习窗/set_id/active set_id/原表基线指纹）
+ 降级计数 dim_2d_gate_stats（append-only，唯一落点，Step 3 消费侧才写）。

DDL 只 CREATE/DROP *_2d 表 + dim_2d_meta/dim_2d_gate_stats，**绝不触碰原表 DDL**。

回退链（v3.2 §2.3 定死，复审 P1-2 修订）：
  rem:  (bt,st,quad) → (prefix,st,quad) → 原 dim_remaining_time（model→prefix→ALL）
  —— 删 2D ALL 层当兜底（7× 离散，轻重双色混杂），前缀层恢复。
  cohort: 逐 cohort model→ALL（复审 P1-5 修订，逐位对齐服务端 resolve_cohort_p50）。
  base（delay 用）= COALESCE(cohort 抢占[双 cohort 逐层解析 + w08 model→ALL 加权],
                          rem_2d 车型, rem_2d 前缀, 原表 model, 原表 prefix, 原表 ALL)
  —— N4 学-服链一致不变量（缺 cohort 抢占 = DM833- 引擎 −52.8h 成因）。

clean_suffix → last_rework_t：谓词只剔返修（flag='1'），保留双色黑顶前环样本。
紫白名单：经 1L360RB 的 body_type，guard = share≥0.9 ∧ (n_360≥30 ∨ n_cars<30)，
双子查询 JOIN（避开相关子查询自引用作用域 bug）。

用法：python spike_w3\\01_learn_2d.py --stage（默认，学入 *_2d_stage，安全，不发布 active）
      生产发布走编排器 run_2d_learn_pipeline.py（单入口，含指纹门/守恒门/原子交换/治理三件套）。
      --live 仅提示走编排器（不在此入口绕过门直接覆盖 live 表）。
学表版本锁定：覆盖前 fingerprint + snapshot + append_log（docs/learn_version_log.md）。
"""
import argparse
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from spike_w1 import common, sqlbase
from spike_w3 import version_lock as vlock

CST = ZoneInfo("Asia/Shanghai")
LOG_PATH = ROOT / "docs" / "learn_version_log.md"

QUADRANTS = ("purple", "two_color", "two_color_purple")   # 只学 Q2/Q3/Q4（Q1 direct 不进门控）


def _qd() -> str:
    return ", ".join(f"'{q}'" for q in QUADRANTS)


def table_names(stage: bool = False) -> dict:
    """6 张 *_2d 表名（stage=True → *_2d_stage 暂存表，供编排器原子交换）。"""
    s = "_stage" if stage else ""
    return {
        "rem_2d": f"dss.dim_remaining_time_2d{s}",
        "cohort_2d": f"dss.v2_cohort_remaining_2d{s}",
        "line_prob_2d": f"dss.v2_line_prob_2d{s}",
        "future_flag_2d": f"dss.v2_future_flag_2d{s}",
        "delay_2d": f"dss.dim_expected_delay_2d{s}",
        "delay_shift_2d": f"dss.dim_expected_delay_shift_2d{s}",
    }


def ddl_2d(stage: bool = False) -> str:
    """6 张 *_2d 表 + dim_2d_meta + dim_2d_gate_stats 的 DDL（只碰 *_2d/meta/gate_stats）。"""
    tn = table_names(stage)
    return f"""
CREATE SCHEMA IF NOT EXISTS dss;
DROP TABLE IF EXISTS {tn['rem_2d']};
DROP TABLE IF EXISTS {tn['cohort_2d']};
DROP TABLE IF EXISTS {tn['line_prob_2d']};
DROP TABLE IF EXISTS {tn['future_flag_2d']};
DROP TABLE IF EXISTS {tn['delay_2d']};
DROP TABLE IF EXISTS {tn['delay_shift_2d']};
CREATE TABLE {tn['rem_2d']} (
    body_type TEXT NOT NULL, station TEXT NOT NULL, quadrant TEXT NOT NULL,
    p50 BIGINT, mean BIGINT, p90 BIGINT, n INT, set_id TEXT,
    PRIMARY KEY (body_type, station, quadrant));
CREATE TABLE {tn['cohort_2d']} (
    body_type TEXT NOT NULL, station TEXT NOT NULL, cohort TEXT NOT NULL, quadrant TEXT NOT NULL,
    p50 BIGINT, mean BIGINT, p90 BIGINT, n INT, set_id TEXT,
    PRIMARY KEY (body_type, station, cohort, quadrant));
CREATE TABLE {tn['line_prob_2d']} (
    body_type TEXT NOT NULL, week TEXT NOT NULL, quadrant TEXT NOT NULL,
    w08 DOUBLE PRECISION, n INT, set_id TEXT,
    PRIMARY KEY (body_type, week, quadrant));
CREATE TABLE {tn['future_flag_2d']} (
    body_type TEXT NOT NULL, station TEXT NOT NULL, quadrant TEXT NOT NULL,
    p1 DOUBLE PRECISION, p2 DOUBLE PRECISION, n INT, set_id TEXT,
    PRIMARY KEY (body_type, station, quadrant));
CREATE TABLE {tn['delay_2d']} (
    body_type TEXT NOT NULL, station TEXT NOT NULL, quadrant TEXT NOT NULL,
    delay_mean_s BIGINT, delay_p50_s BIGINT, sample_n INT, sample_n_clean INT, set_id TEXT,
    PRIMARY KEY (body_type, station, quadrant));
CREATE TABLE {tn['delay_shift_2d']} (
    body_type TEXT NOT NULL, station TEXT NOT NULL, shift_type TEXT NOT NULL, quadrant TEXT NOT NULL,
    delay_mean_s BIGINT, delay_p50_s BIGINT, sample_n INT, sample_n_clean INT, set_id TEXT,
    PRIMARY KEY (body_type, station, shift_type, quadrant));
CREATE TABLE IF NOT EXISTS dss.dim_2d_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS dss.dim_2d_gate_stats (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    ts TIMESTAMPTZ NOT NULL DEFAULT now(),
    quadrant TEXT NOT NULL, model TEXT NOT NULL, station TEXT NOT NULL,
    fell_to_original BOOLEAN NOT NULL, segment TEXT, note TEXT);
-- P2-1：segment = 回退发生在哪一段（vol/post/direct），可空（旧行无值，向前兼容）。
-- 已存在的库需手动 ALTER TABLE dss.dim_2d_gate_stats ADD COLUMN segment TEXT;（IF NOT EXISTS 不重跑 DDL）
"""


def table_names_segmented(stage: bool = False) -> dict:
    """T1 分段表名（vol/post/seg_map；stage=True → _stage 暂存表）。"""
    s = "_stage" if stage else ""
    return {
        "vol_2d": f"dss.dim_remaining_time_2d_vol{s}",
        "post_2d": f"dss.dim_remaining_time_2d_post{s}",
        "seg_map": f"dss.dim_2d_seg_map{s}",
    }


def table_names_cohort_segmented(stage: bool = False) -> dict:
    """T3 分段 cohort 表名（vol/post cohort；防 cohort 抢占绕过分段，cc P0-3）。"""
    s = "_stage" if stage else ""
    return {
        "cohort_vol_2d": f"dss.v2_cohort_remaining_2d_vol{s}",
        "cohort_post_2d": f"dss.v2_cohort_remaining_2d_post{s}",
    }


GATEWAY_STATIONS = ('25IS010', '25IS110', '25IS210')


def ddl_2d_segmented(stage: bool = False) -> str:
    """T1 分段表 DDL（站级 vol/post + seg_map；只碰新表，不碰原表）。"""
    tn = table_names_segmented(stage)
    return f"""
DROP TABLE IF EXISTS {tn['vol_2d']};
DROP TABLE IF EXISTS {tn['post_2d']};
DROP TABLE IF EXISTS {tn['seg_map']};
CREATE TABLE {tn['vol_2d']} (
    body_type TEXT NOT NULL, station TEXT NOT NULL, quadrant TEXT NOT NULL,
    p50 BIGINT, mean BIGINT, p90 BIGINT, n INT, set_id TEXT,
    PRIMARY KEY (body_type, station, quadrant));
CREATE TABLE {tn['post_2d']} (
    body_type TEXT NOT NULL, station TEXT NOT NULL, quadrant TEXT NOT NULL,
    p50 BIGINT, mean BIGINT, p90 BIGINT, n INT, set_id TEXT,
    PRIMARY KEY (body_type, station, quadrant));
CREATE TABLE {tn['seg_map']} (
    station TEXT NOT NULL, segment TEXT NOT NULL,
    n_vol INT, n_post INT, learned_at TIMESTAMPTZ NOT NULL DEFAULT now(), set_id TEXT,
    PRIMARY KEY (station, set_id));
"""


def ddl_cohort_segmented(stage: bool = False) -> str:
    """T3 分段 cohort 表 DDL（vol/post cohort，带 cohort 维）。"""
    tn = table_names_cohort_segmented(stage)
    return f"""
DROP TABLE IF EXISTS {tn['cohort_vol_2d']};
DROP TABLE IF EXISTS {tn['cohort_post_2d']};
CREATE TABLE {tn['cohort_vol_2d']} (
    body_type TEXT NOT NULL, station TEXT NOT NULL, cohort TEXT NOT NULL, quadrant TEXT NOT NULL,
    p50 BIGINT, mean BIGINT, p90 BIGINT, n INT, set_id TEXT,
    PRIMARY KEY (body_type, station, cohort, quadrant));
CREATE TABLE {tn['cohort_post_2d']} (
    body_type TEXT NOT NULL, station TEXT NOT NULL, cohort TEXT NOT NULL, quadrant TEXT NOT NULL,
    p50 BIGINT, mean BIGINT, p90 BIGINT, n INT, set_id TEXT,
    PRIMARY KEY (body_type, station, cohort, quadrant));
"""


def _gw_cte() -> str:
    """每车首个网关事件（25IS010/110/210，象限内）。"""
    return f"""
WITH gw AS (
    SELECT body, min(t) AS t_gw
    FROM tmp_2d_base
    WHERE station IN ('25IS010','25IS110','25IS210')
      AND quadrant IN ({_qd()})
    GROUP BY body
)"""


def vol_2d_sql(tn, vol_win_start=None) -> str:
    """T1 vol_2d：站→网关（仅网关前站）车型 + 前缀 + ALL 行 × 象限。
    P1-4 双窗：vol 段只取 [vol_win_start, win_end] 的近期事件（默认 14d，波动段要新鲜）。
    口径（cc 复审 2026-11-04 修正，区别于 post）：vol 段用 `flag='0'`（只主线）——two_color 车
    网关前既有 flag='0'（主线，14.2h）也有 flag='2'（黑顶窗，2.5h）事件，混入 flag2 会把 vol p50
    拉低 → 系统性估早（cc 实测 +1.4h）。post 段则保持 `flag<>'1'`（剔返修留黑顶），因为 post[网关]
    对 two_color 的样本就是 flag='2'（黑顶窗），剔了就零样本（N1 原问题）。
    P2-3：ALL 行（body_type='ALL'）当前消费侧不用（_seg_p50 只走 model→前缀），
    保留为 reserved（与旧 2D 表一致、供未来兑底/调试），非死数据。"""
    win_filter = (f"AND e.t >= TIMESTAMP '{vol_win_start:%Y-%m-%d %H:%M:%S}'"
                  if vol_win_start is not None else "")
    base_sub = (f"SELECT e.bt, e.station, e.quadrant, "
                f"EXTRACT(EPOCH FROM (g.t_gw - e.t))::BIGINT AS vol "
                f"FROM tmp_2d_base e JOIN gw g USING (body) "
                f"WHERE e.quadrant IN ({_qd()}) AND e.flag = '0' AND e.t < g.t_gw "
                f"{win_filter} "
                f"AND (e.last_rework_t IS NULL OR e.t > e.last_rework_t)")
    return f"""
{_gw_cte()}
INSERT INTO {tn['vol_2d']} (body_type, station, quadrant, p50, mean, p90, n, set_id)
SELECT bt, station, quadrant,
       round(percentile_cont(0.5) WITHIN GROUP (ORDER BY vol))::BIGINT,
       round(avg(vol))::BIGINT, round(percentile_cont(0.9) WITHIN GROUP (ORDER BY vol))::BIGINT,
       count(*)::INT, %s
FROM ({base_sub}) s GROUP BY bt, station, quadrant
UNION ALL
SELECT LEFT(bt, 2), station, quadrant,
       round(percentile_cont(0.5) WITHIN GROUP (ORDER BY vol))::BIGINT,
       round(avg(vol))::BIGINT, round(percentile_cont(0.9) WITHIN GROUP (ORDER BY vol))::BIGINT,
       count(*)::INT, %s
FROM ({base_sub}) s GROUP BY LEFT(bt, 2), station, quadrant
UNION ALL
SELECT 'ALL', station, quadrant,
       round(percentile_cont(0.5) WITHIN GROUP (ORDER BY vol))::BIGINT,
       round(avg(vol))::BIGINT, round(percentile_cont(0.9) WITHIN GROUP (ORDER BY vol))::BIGINT,
       count(*)::INT, %s
FROM ({base_sub}) s GROUP BY station, quadrant;
"""


def post_2d_sql(tn, post_win_start=None) -> str:
    """T1 post_2d：站→出口（仅网关及之后站）车型 + 前缀 + ALL 行 × 象限。
    P1-4 双窗：post 段取 [post_win_start, win_end]（默认 28d，稳定段用更宽窗提样本量）。
    N1 修（复审 P0）：flag 过滤从 `flag='0'` 改为 `flag <> '1'`——two_color 车在网关站事件
    flag='2'（黑顶窗），`flag='0'` 会把 post[网关] 对 two_color 的样本全剔（n≤7<30）→ 分段永远
    miss → Q3 零生效。改后 two_color 的 post[网关] 有样本，分段才真正生效。purple 无影响。
    P2-3：ALL 行当前消费侧不用（reserved，与旧 2D 表一致、供未来兑底/调试），非死数据。"""
    win_filter = (f"AND e.t >= TIMESTAMP '{post_win_start:%Y-%m-%d %H:%M:%S}'"
                  if post_win_start is not None else "")
    base_sub = (f"SELECT e.bt, e.station, e.quadrant, "
                f"EXTRACT(EPOCH FROM (e.exit_t - e.t))::BIGINT AS post "
                f"FROM tmp_2d_base e JOIN gw g USING (body) "
                f"WHERE e.quadrant IN ({_qd()}) AND e.flag <> '1' "
                f"AND e.t >= g.t_gw AND e.t < e.exit_t "
                f"{win_filter} "
                f"AND (e.last_rework_t IS NULL OR e.t > e.last_rework_t)")
    return f"""
{_gw_cte()}
INSERT INTO {tn['post_2d']} (body_type, station, quadrant, p50, mean, p90, n, set_id)
SELECT bt, station, quadrant,
       round(percentile_cont(0.5) WITHIN GROUP (ORDER BY post))::BIGINT,
       round(avg(post))::BIGINT, round(percentile_cont(0.9) WITHIN GROUP (ORDER BY post))::BIGINT,
       count(*)::INT, %s
FROM ({base_sub}) s GROUP BY bt, station, quadrant
UNION ALL
SELECT LEFT(bt, 2), station, quadrant,
       round(percentile_cont(0.5) WITHIN GROUP (ORDER BY post))::BIGINT,
       round(avg(post))::BIGINT, round(percentile_cont(0.9) WITHIN GROUP (ORDER BY post))::BIGINT,
       count(*)::INT, %s
FROM ({base_sub}) s GROUP BY LEFT(bt, 2), station, quadrant
UNION ALL
SELECT 'ALL', station, quadrant,
       round(percentile_cont(0.5) WITHIN GROUP (ORDER BY post))::BIGINT,
       round(avg(post))::BIGINT, round(percentile_cont(0.9) WITHIN GROUP (ORDER BY post))::BIGINT,
       count(*)::INT, %s
FROM ({base_sub}) s GROUP BY station, quadrant;
"""


def seg_map_2d_sql(tn) -> str:
    """T1 seg_map：站→段（vol/post，按事件多数决；n≥100 事件才分类）。"""
    return f"""
{_gw_cte()}
INSERT INTO {tn['seg_map']} (station, segment, n_vol, n_post, learned_at, set_id)
SELECT e.station,
       CASE WHEN count(*) FILTER (WHERE e.t < g.t_gw)
                   >= count(*) FILTER (WHERE e.t >= g.t_gw)
            THEN 'vol' ELSE 'post' END,
       count(*) FILTER (WHERE e.t < g.t_gw)::INT,
       count(*) FILTER (WHERE e.t >= g.t_gw)::INT,
       now(), %s
FROM tmp_2d_base e JOIN gw g USING (body)
WHERE e.quadrant IN ({_qd()})
GROUP BY e.station
HAVING count(*) >= 100;
"""


def cohort_vol_post_2d_sql(tn_seg, vol_win_start=None, post_win_start=None) -> str:
    """T3 分段 cohort 学习：vol（站→网关，仅网关前站）+ post（站→出口，仅网关及之后站），
    带 cohort 维（车型+前缀+ALL）。防 cohort 抢占绕过分段（cc P0-3）。
    P1-4：vol 子查询取 [vol_win_start, win_end]（默认 14d）、post 子查询取 [post_win_start, win_end]
    （默认 28d），与 vol_2d/post_2d 同源双窗（否则消费优先 cohort 分段会旁路近窗机制）。
    P2-3：ALL 行 = 车型缺失时的 model→ALL 兑底层（_cohort_2d_p50_segmented 的 for m in (model, ALL)），
    会被消费，非死数据；保留。"""
    cd = tn_seg['cohort_vol_2d']
    cp = tn_seg['cohort_post_2d']
    vol_win = (f"AND e.t >= TIMESTAMP '{vol_win_start:%Y-%m-%d %H:%M:%S}'"
               if vol_win_start is not None else "")
    post_win = (f"AND e.t >= TIMESTAMP '{post_win_start:%Y-%m-%d %H:%M:%S}'"
                if post_win_start is not None else "")
    vol_sub = (f"SELECT e.bt, e.station, e.cohort, e.quadrant, "
               f"EXTRACT(EPOCH FROM (g.t_gw - e.t))::BIGINT AS vol "
               f"FROM tmp_2d_base e JOIN gw g USING (body) "
               f"WHERE e.quadrant IN ({_qd()}) AND e.cohort IS NOT NULL "
               f"AND e.station NOT LIKE '08IS%%' AND e.station NOT LIKE '09IS%%' "
               f"AND e.flag = '0' AND e.t < g.t_gw {vol_win} "
               f"AND (e.last_rework_t IS NULL OR e.t > e.last_rework_t)")
    post_sub = (f"SELECT e.bt, e.station, e.cohort, e.quadrant, "
                f"EXTRACT(EPOCH FROM (e.exit_t - e.t))::BIGINT AS post "
                f"FROM tmp_2d_base e JOIN gw g USING (body) "
                f"WHERE e.quadrant IN ({_qd()}) AND e.cohort IS NOT NULL "
                f"AND e.station NOT LIKE '08IS%%' AND e.station NOT LIKE '09IS%%' "
                f"AND e.flag <> '1' AND e.t >= g.t_gw AND e.t < e.exit_t {post_win} "
                f"AND (e.last_rework_t IS NULL OR e.t > e.last_rework_t)")
    return f"""
{_gw_cte()}
INSERT INTO {cd} (body_type, station, cohort, quadrant, p50, mean, p90, n, set_id)
SELECT bt, station, cohort, quadrant,
       round(percentile_cont(0.5) WITHIN GROUP (ORDER BY vol))::BIGINT,
       round(avg(vol))::BIGINT, round(percentile_cont(0.9) WITHIN GROUP (ORDER BY vol))::BIGINT,
       count(*)::INT, %s
FROM ({vol_sub}) s GROUP BY bt, station, cohort, quadrant
UNION ALL
SELECT LEFT(bt, 2), station, cohort, quadrant,
       round(percentile_cont(0.5) WITHIN GROUP (ORDER BY vol))::BIGINT,
       round(avg(vol))::BIGINT, round(percentile_cont(0.9) WITHIN GROUP (ORDER BY vol))::BIGINT,
       count(*)::INT, %s
FROM ({vol_sub}) s GROUP BY LEFT(bt, 2), station, cohort, quadrant
UNION ALL
SELECT 'ALL', station, cohort, quadrant,
       round(percentile_cont(0.5) WITHIN GROUP (ORDER BY vol))::BIGINT,
       round(avg(vol))::BIGINT, round(percentile_cont(0.9) WITHIN GROUP (ORDER BY vol))::BIGINT,
       count(*)::INT, %s
FROM ({vol_sub}) s GROUP BY station, cohort, quadrant;
{_gw_cte()}
INSERT INTO {cp} (body_type, station, cohort, quadrant, p50, mean, p90, n, set_id)
SELECT bt, station, cohort, quadrant,
       round(percentile_cont(0.5) WITHIN GROUP (ORDER BY post))::BIGINT,
       round(avg(post))::BIGINT, round(percentile_cont(0.9) WITHIN GROUP (ORDER BY post))::BIGINT,
       count(*)::INT, %s
FROM ({post_sub}) s GROUP BY bt, station, cohort, quadrant
UNION ALL
SELECT LEFT(bt, 2), station, cohort, quadrant,
       round(percentile_cont(0.5) WITHIN GROUP (ORDER BY post))::BIGINT,
       round(avg(post))::BIGINT, round(percentile_cont(0.9) WITHIN GROUP (ORDER BY post))::BIGINT,
       count(*)::INT, %s
FROM ({post_sub}) s GROUP BY LEFT(bt, 2), station, cohort, quadrant
UNION ALL
SELECT 'ALL', station, cohort, quadrant,
       round(percentile_cont(0.5) WITHIN GROUP (ORDER BY post))::BIGINT,
       round(avg(post))::BIGINT, round(percentile_cont(0.9) WITHIN GROUP (ORDER BY post))::BIGINT,
       count(*)::INT, %s
FROM ({post_sub}) s GROUP BY station, cohort, quadrant;
"""


SET_REGISTRY = "dss.dim_2d_set_registry"


def ddl_set_registry() -> str:
    """T5 set registry（P3 用）：记录每个 set 的窗口/指纹/发布时/状态，供回放 as-of 选代。"""
    return f"""
CREATE TABLE IF NOT EXISTS {SET_REGISTRY} (
    set_id TEXT PRIMARY KEY,
    win_start DATE NOT NULL, win_end DATE NOT NULL,
    stab_start DATE, stab_end DATE,
    set_fp TEXT, published_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    status TEXT NOT NULL DEFAULT 'active',
    superseded_by TEXT);
"""


def upsert_set_registry(cur, set_id, win_start, win_end, stab_start, stab_end,
                        set_fp, supersede_previous: bool = True) -> None:
    """T5 发布 set 时写 registry（同一事务内，由调用方控制 commit）。
    收 cursor（非连接）——swap 在事务内用专用 cursor 调用（N1 全链实跑发现的 bug：
    原收连接、内部 conn.cursor()，swap 传 cursor 会崩 'cursor' object has no attribute 'cursor'）。
    supersede_previous=True 把旧 active 行标记 superseded_by=set_id。"""
    if supersede_previous:
        cur.execute(
            f"UPDATE {SET_REGISTRY} SET status='superseded', superseded_by=%s "
            f"WHERE status='active'", (set_id,))
    cur.execute(
        f"INSERT INTO {SET_REGISTRY} (set_id, win_start, win_end, stab_start, stab_end, "
        f"set_fp, status) VALUES (%s,%s,%s,%s,%s,%s,'active') "
        f"ON CONFLICT (set_id) DO UPDATE SET status='active', superseded_by=NULL",
        (set_id, win_start, win_end, stab_start, stab_end, set_fp))


def registry_as_of(cur, as_of_ts) -> list:
    """T5 回放 as-of：返回切点前已发布且未被取代的 set_id 列表（按 published_at 降序）。
    验收断言“回放用切点前已发布的 set”（无前视/泄漏）。"""
    cur.execute(
        f"SELECT set_id FROM {SET_REGISTRY} "
        f"WHERE published_at <= %s AND status IN ('active','superseded') "
        f"ORDER BY published_at DESC", (as_of_ts,))
    return [r[0] for r in cur.fetchall()]


def resolve_as_of_set(conn, as_of_date_str: str) -> tuple:
    """T5 回放 as-of 选代 + 无前视断言。
    as_of_date_str = 'YYYY-MM-DD'（切点）。返回 (set_id|None, ok bool, reason str)。
    - 选切点前已发布的最新 set（registry_as_of）。
    - 无前视断言：选中的 set 的 published_at <= 切点（否则 ok=False）。
    - registry 空/无切点前 set → (None, False, 'no_set_before_asof')。
    """
    from datetime import datetime
    cur = conn.cursor()
    # 确保 registry 表存在
    cur.execute("SELECT to_regclass('dss.dim_2d_set_registry')")
    if cur.fetchone()[0] is None:
        return None, False, 'registry_absent'
    as_of_dt = datetime.strptime(as_of_date_str, "%Y-%m-%d").replace(tzinfo=ZoneInfo("Asia/Shanghai"))
    sets = registry_as_of(cur, as_of_dt)
    if not sets:
        return None, False, 'no_set_before_asof'
    chosen = sets[0]
    # 无前视断言：选中的 set published_at <= 切点
    cur.execute(f"SELECT published_at FROM {SET_REGISTRY} WHERE set_id=%s", (chosen,))
    pub_at = cur.fetchone()[0]
    if pub_at > as_of_dt:
        return chosen, False, 'lookahead_violation'
    return chosen, True, 'ok'


# ---------------------------------------------------------------------------
# tmp_2d_base（TEMP 表，物化象限 + clean_suffix 辅助列）
#   quadrant      = flag_137 × 紫白名单（guard: share≥0.9 ∧ (n_360≥30 ∨ n_cars<30)）
#   last_rework_t = max(t) FILTER (flag='1')（只剔返修，保留双色黑顶前环样本）
#   f1 / f2       = 首个返修/黑顶事件（⑥a 前环人群用）
#   cohort        = 线别（08/09，XOR 单线车；双线车 c08∧c09 → NULL，P2-1 修订）
#   shift         = 入口事件班次（DAY [04:45,16:30) / MID，与原 SQL_EXPECTED_DELAY_SHIFT 同口径）
# ---------------------------------------------------------------------------
SQL_BUILD_2D_BASE = """
DROP TABLE IF EXISTS tmp_2d_base;
CREATE TEMP TABLE tmp_2d_base AS
WITH wl AS (
    SELECT t1.bt FROM (
        SELECT bt, count(DISTINCT body) AS n_360 FROM tmp_ev_base
        WHERE station = '1L360RB' GROUP BY bt
    ) t1
    JOIN (SELECT bt, count(DISTINCT body) AS n_cars FROM tmp_ev_base GROUP BY bt) t2
        USING (bt)
    WHERE t1.n_360::numeric / t2.n_cars >= 0.9
      AND (t1.n_360 >= 30 OR t2.n_cars < 30)
),
rework AS (
    SELECT body, max(t) FILTER (WHERE flag = '1') AS last_rework_t
    FROM tmp_ev_base GROUP BY body
),
ff AS (
    SELECT body,
           min(t) FILTER (WHERE flag = '1') AS f1,
           min(t) FILTER (WHERE flag = '2') AS f2
    FROM tmp_ev_base GROUP BY body
),
cohort AS (
    SELECT body, bool_or(station LIKE '08IS%%') AS c08, bool_or(station LIKE '09IS%%') AS c09
    FROM tmp_ev_base GROUP BY body
)
SELECT e.bt, e.station, e.t, e.flag, e.exit_t, e.body, e.flag_137,
       EXTRACT(EPOCH FROM (e.exit_t - e.t))::BIGINT AS rem,
       CASE
           WHEN e.flag_137 = '1' AND wl.bt IS NOT NULL THEN 'two_color_purple'
           WHEN e.flag_137 = '1' THEN 'two_color'
           WHEN wl.bt IS NOT NULL THEN 'purple'
           ELSE 'direct'
       END AS quadrant,
       r.last_rework_t, ff.f1, ff.f2,
       CASE WHEN c.c08 AND NOT c.c09 THEN '08'
            WHEN c.c09 AND NOT c.c08 THEN '09'
            ELSE NULL END AS cohort,
       CASE WHEN (EXTRACT(HOUR FROM (e.entry_t AT TIME ZONE 'Asia/Shanghai')) * 60
                + EXTRACT(MINUTE FROM (e.entry_t AT TIME ZONE 'Asia/Shanghai')))::INT
                 BETWEEN 285 AND 989 THEN 'DAY' ELSE 'MID' END AS shift
FROM tmp_ev_base e
LEFT JOIN wl ON wl.bt = e.bt
LEFT JOIN rework r USING (body)
LEFT JOIN ff USING (body)
LEFT JOIN cohort c USING (body);
CREATE INDEX tmp_2d_base_body ON tmp_2d_base (body);
CREATE INDEX tmp_2d_base_quad ON tmp_2d_base (quadrant);
"""

# 紫白名单清单（dim_2d_meta 审计 + 消费侧装载）。双子查询 JOIN 避免相关子查询作用域 bug。
SQL_PURPLE_WHITELIST = """
SELECT t1.bt, t1.n_360, t1.n_360::numeric / t2.n_cars AS share, t2.n_cars
FROM (SELECT bt, count(DISTINCT body) AS n_360 FROM tmp_ev_base
      WHERE station = '1L360RB' GROUP BY bt) t1
JOIN (SELECT bt, count(DISTINCT body) AS n_cars FROM tmp_ev_base GROUP BY bt) t2
    USING (bt)
ORDER BY t1.n_360 DESC;
"""

# 原表 rem（非象限）——2D 回退链的终点（v3.2 §2.3）。只读。
_ORIG_REM = "dss.dim_remaining_time"


def rem_2d_sql(tn) -> str:
    """rem_2d：主分布（clean_suffix → last_rework_t）车型 + 前缀 + ALL 行 × 象限（P1-2 恢复前缀层）。"""
    base_sub = (f"SELECT bt, station, quadrant, rem FROM tmp_2d_base "
                f"WHERE quadrant IN ({_qd()}) AND flag = '0' AND t < exit_t "
                f"AND (last_rework_t IS NULL OR t > last_rework_t)")
    return f"""
INSERT INTO {tn['rem_2d']} (body_type, station, quadrant, p50, mean, p90, n, set_id)
SELECT bt, station, quadrant,
       round(percentile_cont(0.5) WITHIN GROUP (ORDER BY rem))::BIGINT,
       round(avg(rem))::BIGINT,
       round(percentile_cont(0.9) WITHIN GROUP (ORDER BY rem))::BIGINT,
       count(*)::INT, %s
FROM ({base_sub}) s GROUP BY bt, station, quadrant
UNION ALL
SELECT LEFT(bt, 2), station, quadrant,
       round(percentile_cont(0.5) WITHIN GROUP (ORDER BY rem))::BIGINT,
       round(avg(rem))::BIGINT,
       round(percentile_cont(0.9) WITHIN GROUP (ORDER BY rem))::BIGINT,
       count(*)::INT, %s
FROM ({base_sub}) s GROUP BY LEFT(bt, 2), station, quadrant
UNION ALL
SELECT 'ALL', station, quadrant,
       round(percentile_cont(0.5) WITHIN GROUP (ORDER BY rem))::BIGINT,
       round(avg(rem))::BIGINT,
       round(percentile_cont(0.9) WITHIN GROUP (ORDER BY rem))::BIGINT,
       count(*)::INT, %s
FROM (SELECT station, quadrant, rem FROM tmp_2d_base
      WHERE quadrant IN ({_qd()}) AND flag = '0' AND t < exit_t
        AND (last_rework_t IS NULL OR t > last_rework_t)) s
GROUP BY station, quadrant;
"""


def cohort_2d_sql(tn) -> str:
    """cohort_2d：线别 cohort 剩余（共享站 × XOR 单线车）车型 + 前缀 + ALL 行 × 象限。"""
    base_sub = (f"SELECT bt, station, cohort, quadrant, rem FROM tmp_2d_base "
                f"WHERE quadrant IN ({_qd()}) AND cohort IS NOT NULL "
                f"AND station NOT LIKE '08IS%%' AND station NOT LIKE '09IS%%' "
                f"AND flag = '0' AND t < exit_t "
                f"AND (last_rework_t IS NULL OR t > last_rework_t)")
    return f"""
INSERT INTO {tn['cohort_2d']} (body_type, station, cohort, quadrant, p50, mean, p90, n, set_id)
SELECT bt, station, cohort, quadrant,
       round(percentile_cont(0.5) WITHIN GROUP (ORDER BY rem))::BIGINT,
       round(avg(rem))::BIGINT,
       round(percentile_cont(0.9) WITHIN GROUP (ORDER BY rem))::BIGINT,
       count(*)::INT, %s
FROM ({base_sub}) s GROUP BY bt, station, cohort, quadrant
UNION ALL
SELECT LEFT(bt, 2), station, cohort, quadrant,
       round(percentile_cont(0.5) WITHIN GROUP (ORDER BY rem))::BIGINT,
       round(avg(rem))::BIGINT,
       round(percentile_cont(0.9) WITHIN GROUP (ORDER BY rem))::BIGINT,
       count(*)::INT, %s
FROM ({base_sub}) s GROUP BY LEFT(bt, 2), station, cohort, quadrant
UNION ALL
SELECT 'ALL', station, cohort, quadrant,
       round(percentile_cont(0.5) WITHIN GROUP (ORDER BY rem))::BIGINT,
       round(avg(rem))::BIGINT,
       round(percentile_cont(0.9) WITHIN GROUP (ORDER BY rem))::BIGINT,
       count(*)::INT, %s
FROM (SELECT station, cohort, quadrant, rem FROM tmp_2d_base
      WHERE quadrant IN ({_qd()}) AND cohort IS NOT NULL
        AND station NOT LIKE '08IS%%' AND station NOT LIKE '09IS%%'
        AND flag = '0' AND t < exit_t
        AND (last_rework_t IS NULL OR t > last_rework_t)) s
GROUP BY station, cohort, quadrant;
"""


def line_prob_2d_sql(week, tn) -> str:
    """line_prob_2d：周度线概率 w08（08IS 占比）车型+ALL × 象限（cohort 加权，P2-2 只学 ALL）。"""
    return f"""
INSERT INTO {tn['line_prob_2d']} (body_type, week, quadrant, w08, n, set_id)
WITH cohort AS (
    SELECT body, bt, quadrant,
           bool_or(station LIKE '08IS%%') AS c08,
           bool_or(station LIKE '09IS%%') AS c09
    FROM tmp_2d_base GROUP BY body, bt, quadrant
)
SELECT bt, %s, quadrant,
       AVG(CASE WHEN c08 THEN 1.0 ELSE 0.0 END),
       count(*)::INT, %s
FROM cohort WHERE c08 <> c09 AND quadrant IN ({_qd()})
GROUP BY bt, quadrant
UNION ALL
SELECT 'ALL', %s, quadrant,
       AVG(CASE WHEN c08 THEN 1.0 ELSE 0.0 END),
       count(*)::INT, %s
FROM cohort WHERE c08 <> c09 AND quadrant IN ({_qd()})
GROUP BY quadrant;
"""


def future_flag_2d_sql(tn) -> str:
    """future_flag_2d：前决策概率 p1/p2（⑥a 前环人群）车型+ALL × 象限。第 6 表，纳入指纹门。"""
    base_sub = (f"SELECT bt, station, quadrant, t, f1, f2 FROM tmp_2d_base "
                f"WHERE quadrant IN ({_qd()}) AND flag = '0' AND t < exit_t "
                f"AND (f1 IS NULL OR t < f1) AND (f2 IS NULL OR t < f2)")
    return f"""
INSERT INTO {tn['future_flag_2d']} (body_type, station, quadrant, p1, p2, n, set_id)
SELECT bt, station, quadrant,
       AVG(CASE WHEN f1 IS NOT NULL AND f1 > t THEN 1.0 ELSE 0.0 END),
       AVG(CASE WHEN f2 IS NOT NULL AND f2 > t THEN 1.0 ELSE 0.0 END),
       count(*)::INT, %s
FROM ({base_sub}) s GROUP BY bt, station, quadrant
UNION ALL
SELECT 'ALL', station, quadrant,
       AVG(CASE WHEN f1 IS NOT NULL AND f1 > t THEN 1.0 ELSE 0.0 END),
       AVG(CASE WHEN f2 IS NOT NULL AND f2 > t THEN 1.0 ELSE 0.0 END),
       count(*)::INT, %s
FROM (SELECT station, quadrant, t, f1, f2 FROM tmp_2d_base
      WHERE quadrant IN ({_qd()}) AND flag = '0' AND t < exit_t
        AND (f1 IS NULL OR t < f1) AND (f2 IS NULL OR t < f2)) s
GROUP BY station, quadrant;
"""


def _base2d_cte_segmented(tn, tn_seg, gateway: str, with_shift: bool = False,
                         tn_cseg=None) -> str:
    """T2 分段 base CTE（N4 学-服链一致不变量的分段版，cc P0-2）。

    base_seg = COALESCE(
        分段 cohort 抢占[seg_map 判段：vol 站 = vol双cohort[站]+post双cohort[网关]；post 站 = post双cohort[站]],
        分段链[seg_map 判段：vol 站 = vol(站→网关)+post(网关→出口)；post 站 = post(站→出口)],
        旧链[cohort 抢占 + rem_2d 车型→前缀 + 原表 model→前缀→ALL])
    —— 分段 miss（seg_map/vol/post 缺行或 n<30）回退旧链（构造性零漂移）。
    网关站 = 参数 gateway（vol 组合用 post[gateway]）。tn_cseg 提供分段 cohort 表名。
    """
    shift_sel = ", s.shift" if with_shift else ""
    shift_q = ", shift" if with_shift else ""
    cd = tn['cohort_2d']
    lp = tn['line_prob_2d']
    vol = tn_seg['vol_2d']
    post = tn_seg['post_2d']
    segm = tn_seg['seg_map']
    # P1-2：分段 cohort 标量子查询（model→ALL 双层，与消费 _cohort_2d_p50_segmented 逐位一致）
    cvd = tn_cseg.get('cohort_vol_2d', 'dss.v2_cohort_remaining_2d_vol') if tn_cseg else None
    cpd = tn_cseg.get('cohort_post_2d', 'dss.v2_cohort_remaining_2d_post') if tn_cseg else None
    def _segc(tbl, cohort, station_expr):
        return (f"(SELECT COALESCE("
                f"(SELECT p50 FROM {tbl} WHERE body_type=q.bt AND station={station_expr} AND quadrant=q.quadrant AND cohort='{cohort}' AND n>=30), "
                f"(SELECT p50 FROM {tbl} WHERE body_type='ALL' AND station={station_expr} AND quadrant=q.quadrant AND cohort='{cohort}' AND n>=30)))")
    cvol08 = _segc(cvd, '08', 'q.station') if cvd else "NULL::BIGINT"
    cvol09 = _segc(cvd, '09', 'q.station') if cvd else "NULL::BIGINT"
    cpost08_gw = _segc(cpd, '08', f"'{gateway}'") if cpd else "NULL::BIGINT"
    cpost09_gw = _segc(cpd, '09', f"'{gateway}'") if cpd else "NULL::BIGINT"
    cpost08_st = _segc(cpd, '08', 'q.station') if cpd else "NULL::BIGINT"
    cpost09_st = _segc(cpd, '09', 'q.station') if cpd else "NULL::BIGINT"
    c08r = (f"(SELECT COALESCE("
            f"(SELECT p50 FROM {cd} WHERE body_type=q.bt AND station=q.station AND quadrant=q.quadrant AND cohort='08' AND n>=30), "
            f"(SELECT p50 FROM {cd} WHERE body_type='ALL' AND station=q.station AND quadrant=q.quadrant AND cohort='08' AND n>=30)))")
    c09r = (f"(SELECT COALESCE("
            f"(SELECT p50 FROM {cd} WHERE body_type=q.bt AND station=q.station AND quadrant=q.quadrant AND cohort='09' AND n>=30), "
            f"(SELECT p50 FROM {cd} WHERE body_type='ALL' AND station=q.station AND quadrant=q.quadrant AND cohort='09' AND n>=30)))")
    w08 = (f"(SELECT COALESCE("
           f"(SELECT w08 FROM {lp} WHERE body_type=q.bt AND week='ALL' AND quadrant=q.quadrant), "
           f"(SELECT w08 FROM {lp} WHERE body_type='ALL' AND week='ALL' AND quadrant=q.quadrant), 0.5))")
    return f"""
base2d AS (
    SELECT s.bt, s.station, s.quadrant{shift_sel},
           COALESCE(
               CASE WHEN sm.segment = 'vol'
                    THEN (CASE WHEN s.cvol08 IS NOT NULL AND s.cvol09 IS NOT NULL
                                  AND s.cpost08_gw IS NOT NULL AND s.cpost09_gw IS NOT NULL
                             THEN s.w08*s.cvol08 + (1-s.w08)*s.cvol09
                                  + s.w08*s.cpost08_gw + (1-s.w08)*s.cpost09_gw END)
                    WHEN sm.segment = 'post'
                    THEN (CASE WHEN s.cpost08_st IS NOT NULL AND s.cpost09_st IS NOT NULL
                             THEN s.w08*s.cpost08_st + (1-s.w08)*s.cpost09_st END)
                    ELSE NULL END,
               CASE WHEN sm.segment = 'vol'
                    THEN (COALESCE(vm.p50, vpm.p50) + COALESCE(pgm.p50, pgp.p50))
                    WHEN sm.segment = 'post'
                    THEN COALESCE(pm.p50, pmp.p50)
                    ELSE NULL END,
               CASE WHEN s.c08r IS NOT NULL AND s.c09r IS NOT NULL
                    THEN s.w08 * s.c08r + (1 - s.w08) * s.c09r END,
               rm.p50, rp.p50, om.p50, op.p50, oa.p50
           ) AS base
    FROM (
        SELECT q.bt, q.station, q.quadrant{shift_q},
               {c08r} AS c08r, {c09r} AS c09r, {w08} AS w08,
               {cvol08} AS cvol08, {cvol09} AS cvol09,
               {cpost08_gw} AS cpost08_gw, {cpost09_gw} AS cpost09_gw,
               {cpost08_st} AS cpost08_st, {cpost09_st} AS cpost09_st
        FROM (SELECT DISTINCT bt, station, quadrant{shift_q} FROM tmp_2d_base
              WHERE quadrant IN ({_qd()})) q
    ) s
    LEFT JOIN {segm} sm ON sm.station = s.station
    LEFT JOIN {vol} vm ON vm.body_type = s.bt AND vm.station = s.station AND vm.quadrant = s.quadrant AND vm.n >= 30
    LEFT JOIN {vol} vpm ON vpm.body_type = LEFT(s.bt, 2) AND vpm.station = s.station AND vpm.quadrant = s.quadrant AND vpm.n >= 30
    LEFT JOIN {post} pm ON pm.body_type = s.bt AND pm.station = s.station AND pm.quadrant = s.quadrant AND pm.n >= 30
    LEFT JOIN {post} pmp ON pmp.body_type = LEFT(s.bt, 2) AND pmp.station = s.station AND pmp.quadrant = s.quadrant AND pmp.n >= 30
    LEFT JOIN {post} pgm ON pgm.body_type = s.bt AND pgm.station = '{gateway}' AND pgm.quadrant = s.quadrant AND pgm.n >= 30
    LEFT JOIN {post} pgp ON pgp.body_type = LEFT(s.bt, 2) AND pgp.station = '{gateway}' AND pgp.quadrant = s.quadrant AND pgp.n >= 30
    LEFT JOIN {tn['rem_2d']} rm ON rm.body_type = s.bt AND rm.station = s.station
                                AND rm.quadrant = s.quadrant AND rm.n >= 30
    LEFT JOIN {tn['rem_2d']} rp ON rp.body_type = LEFT(s.bt, 2) AND rp.station = s.station
                                AND rp.quadrant = s.quadrant AND rp.n >= 30
    LEFT JOIN {_ORIG_REM} om ON om.body_type = s.bt AND om.station = s.station AND om.n >= 30
    LEFT JOIN {_ORIG_REM} op ON op.body_type = LEFT(s.bt, 2) AND op.station = s.station AND op.n >= 30
    LEFT JOIN {_ORIG_REM} oa ON oa.body_type = 'ALL' AND oa.station = s.station
)"""


def _base2d_cte(tn, with_shift: bool = False) -> str:
    """base2d CTE（N4 学-服链一致不变量，复审 P1-2/P1-5/P2-3 修订）：
      base = COALESCE(
        cohort 抢占[双 cohort 逐层 model→ALL 解析 + w08 model→ALL 加权],
        rem_2d 车型, rem_2d 前缀, 原表 model, 原表 prefix, 原表 ALL)
    per-cohort 解析用标量子查询（model n≥30 用 model 行，否则 ALL n≥30 行，否则 NULL），
    与客户端 resolve_cohort_p50 逐位一致（旧 COALESCE(n) 写法在 model n<30 时整段跳过，P1-5）。
    回退链终点 = 原 dim_remaining_time（非 2D ALL，删 2D ALL 兜底，P1-2）。
    """
    shift_sel = ", s.shift" if with_shift else ""
    shift_q = ", shift" if with_shift else ""
    cd = tn['cohort_2d']
    lp = tn['line_prob_2d']
    c08r = (f"(SELECT COALESCE("
            f"(SELECT p50 FROM {cd} WHERE body_type=q.bt AND station=q.station AND quadrant=q.quadrant AND cohort='08' AND n>=30), "
            f"(SELECT p50 FROM {cd} WHERE body_type='ALL' AND station=q.station AND quadrant=q.quadrant AND cohort='08' AND n>=30)))")
    c09r = (f"(SELECT COALESCE("
            f"(SELECT p50 FROM {cd} WHERE body_type=q.bt AND station=q.station AND quadrant=q.quadrant AND cohort='09' AND n>=30), "
            f"(SELECT p50 FROM {cd} WHERE body_type='ALL' AND station=q.station AND quadrant=q.quadrant AND cohort='09' AND n>=30)))")
    w08 = (f"(SELECT COALESCE("
           f"(SELECT w08 FROM {lp} WHERE body_type=q.bt AND week='ALL' AND quadrant=q.quadrant), "
           f"(SELECT w08 FROM {lp} WHERE body_type='ALL' AND week='ALL' AND quadrant=q.quadrant), 0.5))")
    return f"""
base2d AS (
    SELECT s.bt, s.station, s.quadrant{shift_sel},
           COALESCE(
               CASE WHEN s.c08r IS NOT NULL AND s.c09r IS NOT NULL
                    THEN s.w08 * s.c08r + (1 - s.w08) * s.c09r
               END,
               rm.p50, rp.p50, om.p50, op.p50, oa.p50
           ) AS base
    FROM (
        SELECT q.bt, q.station, q.quadrant{shift_q},
               {c08r} AS c08r, {c09r} AS c09r, {w08} AS w08
        FROM (SELECT DISTINCT bt, station, quadrant{shift_q} FROM tmp_2d_base
              WHERE quadrant IN ({_qd()})) q
    ) s
    LEFT JOIN {tn['rem_2d']} rm ON rm.body_type = s.bt AND rm.station = s.station
                                AND rm.quadrant = s.quadrant AND rm.n >= 30
    LEFT JOIN {tn['rem_2d']} rp ON rp.body_type = LEFT(s.bt, 2) AND rp.station = s.station
                                AND rp.quadrant = s.quadrant AND rp.n >= 30
    LEFT JOIN {_ORIG_REM} om ON om.body_type = s.bt AND om.station = s.station AND om.n >= 30
    LEFT JOIN {_ORIG_REM} op ON op.body_type = LEFT(s.bt, 2) AND op.station = s.station AND op.n >= 30
    LEFT JOIN {_ORIG_REM} oa ON oa.body_type = 'ALL' AND oa.station = s.station
)"""


def _delay_agg_sql_segmented(tn, tn_seg, gateway: str, with_shift: bool, tn_cseg=None) -> str:
    """T2 分段 delay 聚合 CTE（用分段 base 链，cc P0-2）。与 _delay_agg_sql 同结构，
    只是 base 链换成 _base2d_cte_segmented（分段 cohort 抢占 + vol/post + 回退旧链）。"""
    shift_ev = ", shift" if with_shift else ""
    shift_eb = ", ev.shift" if with_shift else ""
    shift_agg = ", shift" if with_shift else ""
    qd = _qd()
    return f"""
WITH {_base2d_cte_segmented(tn, tn_seg, gateway, with_shift=with_shift, tn_cseg=tn_cseg)},
ev AS (
    SELECT bt, station, quadrant, rem{shift_ev},
           CASE WHEN f1 IS NOT NULL AND f1 > t THEN 1 ELSE 0 END AS fut
    FROM tmp_2d_base
    WHERE quadrant IN ({qd}) AND flag = '0' AND t < exit_t
      AND (f1 IS NULL OR t < f1) AND (f2 IS NULL OR t < f2)
),
eb AS (
    SELECT ev.bt, ev.station, ev.quadrant, ev.rem, ev.fut{shift_eb}, b.base
    FROM ev JOIN base2d b ON b.bt = ev.bt AND b.station = ev.station AND b.quadrant = ev.quadrant
           {'AND b.shift = ev.shift' if with_shift else ''}
    WHERE b.base IS NOT NULL
),
agg AS (
    SELECT bt AS lvl_key, station, quadrant{shift_agg},
           AVG(rem - base) FILTER (WHERE fut = 1) AS mean_diff,
           percentile_cont(0.5) WITHIN GROUP (ORDER BY (rem - base)) FILTER (WHERE fut = 1) AS p50_diff,
           count(*) FILTER (WHERE fut = 1) AS n_fut,
           AVG(rem) FILTER (WHERE fut = 0) AS mean_clean,
           percentile_cont(0.5) WITHIN GROUP (ORDER BY rem) FILTER (WHERE fut = 0) AS p50_clean,
           count(*) FILTER (WHERE fut = 0) AS n_clean
    FROM eb GROUP BY bt, station, quadrant{shift_agg}
    UNION ALL
    SELECT LEFT(bt, 2), station, quadrant{shift_agg},
           AVG(rem - base) FILTER (WHERE fut = 1),
           percentile_cont(0.5) WITHIN GROUP (ORDER BY (rem - base)) FILTER (WHERE fut = 1),
           count(*) FILTER (WHERE fut = 1),
           AVG(rem) FILTER (WHERE fut = 0),
           percentile_cont(0.5) WITHIN GROUP (ORDER BY rem) FILTER (WHERE fut = 0),
           count(*) FILTER (WHERE fut = 0)
    FROM eb GROUP BY LEFT(bt, 2), station, quadrant{shift_agg}
    UNION ALL
    SELECT 'ALL', station, quadrant{shift_agg},
           AVG(rem - base) FILTER (WHERE fut = 1),
           percentile_cont(0.5) WITHIN GROUP (ORDER BY (rem - base)) FILTER (WHERE fut = 1),
           count(*) FILTER (WHERE fut = 1),
           AVG(rem) FILTER (WHERE fut = 0),
           percentile_cont(0.5) WITHIN GROUP (ORDER BY rem) FILTER (WHERE fut = 0),
           count(*) FILTER (WHERE fut = 0)
    FROM eb GROUP BY station, quadrant{shift_agg}
),
p1s AS (SELECT body_type, station, quadrant, p1 FROM {tn['future_flag_2d']})"""


def delay_2d_segmented_sql(tn, tn_seg, gateway: str, tn_cseg=None) -> str:
    """T2 分段 delay_2d：以分段 base 为基准学净延误（cc P0-2）。与 delay_2d 同结构，base 链换分段。"""
    return _delay_agg_sql_segmented(tn, tn_seg, gateway, with_shift=False, tn_cseg=tn_cseg) + f"""
INSERT INTO {tn['delay_2d']} (body_type, station, quadrant, delay_mean_s, delay_p50_s,
                              sample_n, sample_n_clean, set_id)
SELECT a.lvl_key, a.station, a.quadrant,
       GREATEST(0, round(COALESCE(pm.p1, pa.p1, 0.0) * a.mean_diff
                         + (a.mean_clean - a.p50_clean)))::BIGINT,
       GREATEST(0, round(COALESCE(pm.p1, pa.p1, 0.0) * a.p50_diff))::BIGINT,
       a.n_fut::INT, a.n_clean::INT, %s
FROM agg a
LEFT JOIN p1s pm ON pm.body_type = a.lvl_key AND pm.station = a.station AND pm.quadrant = a.quadrant
LEFT JOIN p1s pa ON pa.body_type = 'ALL' AND pa.station = a.station AND pa.quadrant = a.quadrant
WHERE a.n_fut >= 30 AND a.n_clean >= 30;
"""


def delay_shift_2d_segmented_sql(tn, tn_seg, gateway: str, tn_cseg=None) -> str:
    """P0-2 补：分段 delay_shift_2d（班次型档，with_shift=True，base 链分段）。与 delay_shift_2d 同结构。"""
    return _delay_agg_sql_segmented(tn, tn_seg, gateway, with_shift=True, tn_cseg=tn_cseg) + f"""
INSERT INTO {tn['delay_shift_2d']} (body_type, station, shift_type, quadrant, delay_mean_s,
                                    delay_p50_s, sample_n, sample_n_clean, set_id)
SELECT a.lvl_key, a.station, a.shift, a.quadrant,
       GREATEST(0, round(COALESCE(pm.p1, pa.p1, 0.0) * a.mean_diff
                         + (a.mean_clean - a.p50_clean)))::BIGINT,
       GREATEST(0, round(COALESCE(pm.p1, pa.p1, 0.0) * a.p50_diff))::BIGINT,
       a.n_fut::INT, a.n_clean::INT, %s
FROM agg a
LEFT JOIN p1s pm ON pm.body_type = a.lvl_key AND pm.station = a.station AND pm.quadrant = a.quadrant
LEFT JOIN p1s pa ON pa.body_type = 'ALL' AND pa.station = a.station AND pa.quadrant = a.quadrant
WHERE a.n_fut >= 30 AND a.n_clean >= 30;
"""


def _delay_agg_sql(tn, with_shift: bool) -> str:
    """delay 聚合 CTE（⑥a 前环人群 + base 链）。with_shift=True 带 shift 维。"""
    shift_ev = ", shift" if with_shift else ""        # ev: 从 tmp_2d_base，不限定
    shift_eb = ", ev.shift" if with_shift else ""    # eb: 限定 ev.shift（b 也有 shift）
    shift_agg = ", shift" if with_shift else ""      # agg: 从 eb，不限定
    qd = _qd()
    return f"""
WITH {_base2d_cte(tn, with_shift=with_shift)},
ev AS (
    SELECT bt, station, quadrant, rem{shift_ev},
           CASE WHEN f1 IS NOT NULL AND f1 > t THEN 1 ELSE 0 END AS fut
    FROM tmp_2d_base
    WHERE quadrant IN ({qd}) AND flag = '0' AND t < exit_t
      AND (f1 IS NULL OR t < f1) AND (f2 IS NULL OR t < f2)
),
eb AS (
    SELECT ev.bt, ev.station, ev.quadrant, ev.rem, ev.fut{shift_eb}, b.base
    FROM ev JOIN base2d b ON b.bt = ev.bt AND b.station = ev.station AND b.quadrant = ev.quadrant
           {'AND b.shift = ev.shift' if with_shift else ''}
    WHERE b.base IS NOT NULL
),
agg AS (
    SELECT bt AS lvl_key, station, quadrant{shift_agg},
           AVG(rem - base) FILTER (WHERE fut = 1) AS mean_diff,
           percentile_cont(0.5) WITHIN GROUP (ORDER BY (rem - base)) FILTER (WHERE fut = 1) AS p50_diff,
           count(*) FILTER (WHERE fut = 1) AS n_fut,
           AVG(rem) FILTER (WHERE fut = 0) AS mean_clean,
           percentile_cont(0.5) WITHIN GROUP (ORDER BY rem) FILTER (WHERE fut = 0) AS p50_clean,
           count(*) FILTER (WHERE fut = 0) AS n_clean
    FROM eb GROUP BY bt, station, quadrant{shift_agg}
    UNION ALL
    SELECT LEFT(bt, 2), station, quadrant{shift_agg},
           AVG(rem - base) FILTER (WHERE fut = 1),
           percentile_cont(0.5) WITHIN GROUP (ORDER BY (rem - base)) FILTER (WHERE fut = 1),
           count(*) FILTER (WHERE fut = 1),
           AVG(rem) FILTER (WHERE fut = 0),
           percentile_cont(0.5) WITHIN GROUP (ORDER BY rem) FILTER (WHERE fut = 0),
           count(*) FILTER (WHERE fut = 0)
    FROM eb GROUP BY LEFT(bt, 2), station, quadrant{shift_agg}
    UNION ALL
    SELECT 'ALL', station, quadrant{shift_agg},
           AVG(rem - base) FILTER (WHERE fut = 1),
           percentile_cont(0.5) WITHIN GROUP (ORDER BY (rem - base)) FILTER (WHERE fut = 1),
           count(*) FILTER (WHERE fut = 1),
           AVG(rem) FILTER (WHERE fut = 0),
           percentile_cont(0.5) WITHIN GROUP (ORDER BY rem) FILTER (WHERE fut = 0),
           count(*) FILTER (WHERE fut = 0)
    FROM eb GROUP BY station, quadrant{shift_agg}
),
p1s AS (SELECT body_type, station, quadrant, p1 FROM {tn['future_flag_2d']})"""


def delay_2d_sql(tn) -> str:
    """delay_2d：站级双列净延误（⑥a 前环人群）车型+前缀+ALL × 象限。base 链含 cohort 抢占（N4）。"""
    return _delay_agg_sql(tn, with_shift=False) + f"""
INSERT INTO {tn['delay_2d']} (body_type, station, quadrant, delay_mean_s, delay_p50_s,
                              sample_n, sample_n_clean, set_id)
SELECT a.lvl_key, a.station, a.quadrant,
       GREATEST(0, round(COALESCE(pm.p1, pa.p1, 0.0) * a.mean_diff
                         + (a.mean_clean - a.p50_clean)))::BIGINT,
       GREATEST(0, round(COALESCE(pm.p1, pa.p1, 0.0) * a.p50_diff))::BIGINT,
       a.n_fut::INT, a.n_clean::INT, %s
FROM agg a
LEFT JOIN p1s pm ON pm.body_type = a.lvl_key AND pm.station = a.station AND pm.quadrant = a.quadrant
LEFT JOIN p1s pa ON pa.body_type = 'ALL' AND pa.station = a.station AND pa.quadrant = a.quadrant
WHERE a.n_fut >= 30 AND a.n_clean >= 30;
"""


def delay_shift_2d_sql(tn) -> str:
    """delay_shift_2d：班次型档净延误（入口事件班次 DAY/MID）车型+前缀+ALL × 象限。与 delay_2d 同源同纪律。"""
    return _delay_agg_sql(tn, with_shift=True) + f"""
INSERT INTO {tn['delay_shift_2d']} (body_type, station, shift_type, quadrant, delay_mean_s,
                                    delay_p50_s, sample_n, sample_n_clean, set_id)
SELECT a.lvl_key, a.station, a.shift, a.quadrant,
       GREATEST(0, round(COALESCE(pm.p1, pa.p1, 0.0) * a.mean_diff
                         + (a.mean_clean - a.p50_clean)))::BIGINT,
       GREATEST(0, round(COALESCE(pm.p1, pa.p1, 0.0) * a.p50_diff))::BIGINT,
       a.n_fut::INT, a.n_clean::INT, %s
FROM agg a
LEFT JOIN p1s pm ON pm.body_type = a.lvl_key AND pm.station = a.station AND pm.quadrant = a.quadrant
LEFT JOIN p1s pa ON pa.body_type = 'ALL' AND pa.station = a.station AND pa.quadrant = a.quadrant
WHERE a.n_fut >= 30 AND a.n_clean >= 30;
"""


def _scalar(cur, sql, params=None):
    cur.execute(sql, params or ())
    return cur.fetchone()[0]


def original_fingerprints(conn) -> dict:
    """原表指纹快照（N9 原表零改动断言基线）：dim_remaining_time + v2_cohort_remaining。"""
    return {t: vlock.fingerprint(conn, t)
            for t in ("dim_remaining_time", "v2_cohort_remaining")}


def learn_2d(conn, stage: bool, win_start, win_end, set_id=None) -> dict:
    """学 6 张 *_2d 表（stage → *_2d_stage，否则 *_2d），返回学习产物 dict。

    main()（独立跑）与编排器（run_2d_learn_pipeline.py）共用。做：原表指纹基线 →
    DDL → ev_base → tmp_2d_base → 6 表学习（rem/cohort/lineprob/futureflag 先，
    delay 后读它们）→ 原表指纹断言 → 紫白名单。不做 meta 写入（调用方负责）。
    返回 {tn, set_id, n_ev, quad_dist, row_counts, fp_before, fp_after, n9_ok, whitelist}。
    """
    cur = conn.cursor()
    tn = table_names(stage)
    fp_before = original_fingerprints(conn)
    cur.execute(ddl_2d(stage))
    cur.execute(sqlbase.ev_base_sql(win_start, win_end), (win_start, win_end))
    n_ev = _scalar(cur, "SELECT count(*) FROM tmp_ev_base")
    cur.execute(SQL_BUILD_2D_BASE)
    cur.execute("SELECT quadrant, count(*) FROM tmp_2d_base GROUP BY quadrant ORDER BY quadrant")
    quad_dist = cur.fetchall()
    set_id = set_id or f"{win_start:%Y%m%d}-{win_end:%Y%m%d}-{datetime.now(CST):%Y%m%d%H%M%S}"
    # 学习顺序：rem_2d + cohort_2d + line_prob_2d + future_flag_2d 先
    #           （delay_2d/delay_shift_2d 的 base 链读它们 + 原表）
    cur.execute(rem_2d_sql(tn), (set_id, set_id, set_id))
    cur.execute(cohort_2d_sql(tn), (set_id, set_id, set_id))
    cur.execute(line_prob_2d_sql("ALL", tn), ("ALL", set_id, "ALL", set_id))
    cur.execute(future_flag_2d_sql(tn), (set_id, set_id))
    cur.execute(delay_2d_sql(tn), (set_id,))
    cur.execute(delay_shift_2d_sql(tn), (set_id,))
    conn.commit()
    row_counts = {k: _scalar(cur, f"SELECT count(*) FROM {name}") for k, name in tn.items()}
    fp_after = original_fingerprints(conn)
    n9_ok = all(fp_before[k] == fp_after[k] for k in fp_before)
    cur.execute(SQL_PURPLE_WHITELIST)
    wl = cur.fetchall()
    whitelist = [bt for bt, n_360, share, n_cars in wl
                 if share is not None and share >= 0.9 and (n_360 >= 30 or n_cars < 30)]
    return {"tn": tn, "set_id": set_id, "n_ev": n_ev, "quad_dist": quad_dist,
            "row_counts": row_counts, "fp_before": fp_before, "fp_after": fp_after,
            "n9_ok": n9_ok, "whitelist": whitelist}


def learn_2d_segmented(conn, stage: bool, set_id, gateway: str = '25IS110',
                       win_end=None, vol_win_days: int = 14, post_win_days: int = 28) -> dict:
    """P0-2 分段学习（T1/T2/T3 接线）：DDL 分段表 + 学 vol/post/seg_map + cohort 分段
    + 分段 delay（覆盖旧整段 delay，N4 学-服链一致）。
    P1-4 双窗：vol 段取最近 vol_win_days(默认14d)、post 段取最近 post_win_days(默认28d)，
    窗止同为 win_end（需传 win_end 才启用双窗；缺省 = 2D 整窗，零漂移）。
    前提：tmp_2d_base 已由 learn_2d 建好（同源）。只写 dss 新表。返回分段 row_counts + 窗信息。"""
    from datetime import timedelta
    cur = conn.cursor()
    tn = table_names(stage)
    tn_seg = table_names_segmented(stage)
    tn_cseg = table_names_cohort_segmented(stage)
    cur.execute(ddl_2d_segmented(stage))
    cur.execute(ddl_cohort_segmented(stage))
    # P1-4 双窗：vol_win_start = win_end - vol_win_days，post_win_start = win_end - post_win_days
    vol_win_start = (win_end - timedelta(days=vol_win_days)) if win_end is not None else None
    post_win_start = (win_end - timedelta(days=post_win_days)) if win_end is not None else None
    # 学 vol/post/seg_map（set_id 参数；vol/post 带双窗过滤）
    cur.execute(vol_2d_sql(tn_seg, vol_win_start), (set_id, set_id, set_id))
    cur.execute(post_2d_sql(tn_seg, post_win_start), (set_id, set_id, set_id))
    cur.execute(seg_map_2d_sql(tn_seg), (set_id,))
    # 学 cohort 分段（车型+前缀+ALL × cohort，set_id 参数；P0-2a 修参数数=6；P1-4 加双窗）
    cur.execute(cohort_vol_post_2d_sql(tn_cseg, vol_win_start, post_win_start),
                (set_id, set_id, set_id, set_id, set_id, set_id))
    # 分段 delay（覆盖旧整段 delay，N4 学-服链一致：分段 base 与消费侧 combine 逐位相等）
    # P0-2b：旧 delay 已由 learn_2d 写入 stage 两表（PK (body_type,station,quadrant[,shift_type])），
    # 分段 delay 重写同键 → 先 DELETE 清空 stage delay 两表，防 UniqueViolation
    cur.execute(f"DELETE FROM {tn['delay_2d']}")
    cur.execute(f"DELETE FROM {tn['delay_shift_2d']}")
    cur.execute(delay_2d_segmented_sql(tn, tn_seg, gateway, tn_cseg=tn_cseg), (set_id,))
    cur.execute(delay_shift_2d_segmented_sql(tn, tn_seg, gateway, tn_cseg=tn_cseg), (set_id,))
    conn.commit()
    row_counts = {k: _scalar(cur, f"SELECT count(*) FROM {name}")
                  for k, name in {**tn_seg, **tn_cseg}.items()}
    # 分段 delay 行数（覆盖后）
    row_counts['delay_2d'] = _scalar(cur, f"SELECT count(*) FROM {tn['delay_2d']}")
    row_counts['delay_shift_2d'] = _scalar(cur, f"SELECT count(*) FROM {tn['delay_shift_2d']}")
    return {"tn_seg": tn_seg, "tn_cseg": tn_cseg, "row_counts": row_counts,
            "gateway": gateway, "vol_win_start": vol_win_start,
            "post_win_start": post_win_start, "win_end": win_end}


def sanity_checks(conn, tn) -> list:
    """2D 自校验（6 表非空 + 只学 Q2/Q3/Q4 + 前缀行存在 + set_id 一致，P2-5 覆盖 6 表）。"""
    cur = conn.cursor()
    checks = []
    for k, name in tn.items():
        n = _scalar(cur, f"SELECT count(*) FROM {name}")
        checks.append((f"S1-{k}", n > 0, f"{name} 行数 = {n:,}（要求 >0）"))
    # S2 六表象限 = 3（无 direct）
    for k in ("rem_2d", "cohort_2d", "delay_2d"):
        name = tn[k]
        col = "quadrant"
        n_quad = _scalar(cur, f"SELECT count(DISTINCT {col}) FROM {name}")
        n_direct = _scalar(cur, f"SELECT count(*) FROM {name} WHERE {col} = 'direct'")
        checks.append((f"S2-{k}-quad", n_quad == 3 and n_direct == 0,
                       f"{name} 象限数={n_quad}（要 3）direct 行={n_direct}（要 0）"))
    # S3 前缀行存在（P1-2 恢复）：rem_2d 有 2 位前缀行
    n_pref = _scalar(cur, f"SELECT count(*) FROM {tn['rem_2d']} "
                          f"WHERE length(body_type) = 2 AND body_type <> 'ALL'")
    checks.append(("S3-prefix", n_pref > 0,
                   f"rem_2d 前缀行数 = {n_pref}（要求 >0，P1-2 恢复前缀层）"))
    # S4 关键车型行（DM833- two_color / YM33J- purple，n≥30）
    n_dm = _scalar(cur, f"SELECT count(*) FROM {tn['rem_2d']} "
                        f"WHERE body_type = 'DM833-' AND quadrant = 'two_color' AND n >= 30")
    n_ym = _scalar(cur, f"SELECT count(*) FROM {tn['rem_2d']} "
                        f"WHERE body_type = 'YM33J-' AND quadrant = 'purple' AND n >= 30")
    checks.append(("S4-key-models", n_dm > 0 and n_ym > 0,
                   f"DM833- two_color n≥30 行 = {n_dm}；YM33J- purple n≥30 行 = {n_ym}"))
    # S5 六表 set_id 一致
    for k, name in tn.items():
        n_sets = _scalar(cur, f"SELECT count(DISTINCT set_id) FROM {name}")
        if n_sets != 1:
            checks.append((f"S5-{k}-setid", False, f"{name} set_id 数 = {n_sets}（要 1）"))
            break
    else:
        checks.append(("S5-setid", True, "6 表 set_id 均单值"))
    return checks


def sanity_segmented(conn, tn_seg) -> list:
    """T1 分段表自校验（S6 站集合不相交 + S7 组合只加一次）。表不存在则跳过（零漂移）。
    S7（spec：组合只加一次）的数据级验证：vol 用 e.t < t_gw 排除网关事件、post 用 e.t >= t_gw
    包含 → 网关事件只计一次 → 网关站只出现在 post 表（不在 vol）。若网关站同时进 vol 表，
    则 vol[S→gw]+post[gw] 会重复计网关段（违背“只加一次”）。"""
    cur = conn.cursor()
    checks = []
    for k, name in tn_seg.items():
        exists = _scalar(cur, f"SELECT count(*) FROM information_schema.tables "
                              f"WHERE table_schema='dss' AND table_name='{name.split('.')[-1]}'")
        if not exists:
            checks.append((f"S0-{k}-skip", True, f"{name} 不存在，跳过分段校验"))
            return checks
    n_vol = _scalar(cur, f"SELECT count(*) FROM {tn_seg['vol_2d']}")
    n_post = _scalar(cur, f"SELECT count(*) FROM {tn_seg['post_2d']}")
    n_seg = _scalar(cur, f"SELECT count(*) FROM {tn_seg['seg_map']}")
    checks.append(("S1-seg-nonempty", n_vol > 0 and n_post > 0 and n_seg > 0,
                   f"vol={n_vol:,} post={n_post:,} seg_map={n_seg:,}（要均 >0）"))
    # S6：vol 表站集合 ∩ post 表站集合 = ∅（N2 修：双侧 n>=30 门槛——n<30 的站反正回退旧链，
    # 不算真冲突；真实数据实测加门槛后交集=0，无门槛时 9 站 post 侧 n≤3 误报 FAIL）
    n_overlap = _scalar(cur,
        f"SELECT count(DISTINCT v.station) FROM {tn_seg['vol_2d']} v "
        f"JOIN {tn_seg['post_2d']} p USING (station) WHERE v.n >= 30 AND p.n >= 30")
    checks.append(("S6-disjoint", n_overlap == 0,
                   f"vol∩post 站交集 = {n_overlap}（要 0，cc P0-5 站级分段）"))
    # S7：组合只加一次（spec）——网关事件只计一次，故网关站只在 post 表（不在 vol）
    n_gw_in_vol = _scalar(cur,
        f"SELECT count(DISTINCT station) FROM {tn_seg['vol_2d']} "
        f"WHERE station IN ('25IS010','25IS110','25IS210')")
    n_gw_in_post = _scalar(cur,
        f"SELECT count(DISTINCT station) FROM {tn_seg['post_2d']} "
        f"WHERE station IN ('25IS010','25IS110','25IS210')")
    checks.append(("S7-combination-adds-once", n_gw_in_vol == 0 and n_gw_in_post > 0,
                   f"网关站在 vol = {n_gw_in_vol}（要 0，否则 vol+post 重复计网关段）"
                   f"在 post = {n_gw_in_post}（要 >0）"))
    return checks


def _meta_rows(cur, win_start, win_end, set_id, whitelist, fp_before, set_fp,
               publish_active: bool = False, stab_start=None, stab_end=None,
               vol_win_start=None, post_win_start=None):
    """向 dim_2d_meta 写键（不 commit，由调用方控制事务）。publish_active=True 才写 active_set_id。
    P2-6：stab_start/stab_end = 稳定性学习窗（宽起始+与 2D 同截止），与 2D 表学习窗（win_start/win_end）
    是两个不同的窗，不记则跨代审计断链（不知道现网 stability 表用哪个窗学的）。
    P1-4：vol_win_start/post_win_start = 分段双窗（vol 14d / post 28d，窗止同 win_end）。"""
    meta = {
        "learn_start": win_start.strftime("%Y-%m-%d"), "learn_end": win_end.strftime("%Y-%m-%d"),
        "set_id": set_id,
        "purple_whitelist": ",".join(whitelist),
        "original_fp_dim_remaining_time": f"{fp_before['dim_remaining_time'][0]}",
        "original_fp_v2_cohort_remaining": f"{fp_before['v2_cohort_remaining'][0]}",
        "learned_at": f"{datetime.now(CST):%Y-%m-%d %H:%M}",
    }
    if stab_start is not None:
        meta["stab_start"] = stab_start.strftime("%Y-%m-%d")
    if stab_end is not None:
        meta["stab_end"] = stab_end.strftime("%Y-%m-%d")
    # P1-4 分段双窗（vol 14d / post 28d，窗止同 win_end）
    if vol_win_start is not None:
        meta["vol_win_start"] = vol_win_start.strftime("%Y-%m-%d")
        meta["vol_win_end"] = win_end.strftime("%Y-%m-%d")
    if post_win_start is not None:
        meta["post_win_start"] = post_win_start.strftime("%Y-%m-%d")
        meta["post_win_end"] = win_end.strftime("%Y-%m-%d")
    if set_fp:
        meta["set_fp"] = set_fp
    if publish_active:
        meta["active_set_id"] = set_id
    cur.executemany("INSERT INTO dss.dim_2d_meta (key, value) VALUES (%s, %s) "
                    "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value", meta.items())


def _write_meta(conn, win_start, win_end, set_id, whitelist, fp_before,
                set_fp=None, publish_active: bool = False, stab_start=None, stab_end=None,
                vol_win_start=None, post_win_start=None):
    """写 dim_2d_meta（独立调用，自带 commit）。publish_active=True 才写 active_set_id（P1-1）。"""
    cur = conn.cursor()
    try:
        _meta_rows(cur, win_start, win_end, set_id, whitelist, fp_before, set_fp,
                   publish_active, stab_start, stab_end, vol_win_start, post_win_start)
        conn.commit()
    finally:
        cur.close()


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser()
    ap.add_argument("--win-start", default="2026-08-22")
    ap.add_argument("--win-end", default="2026-09-30")
    ap.add_argument("--stage", action="store_true", default=True,
                    help="学入 *_2d_stage 暂存表（默认，安全，不发布 active）")
    ap.add_argument("--live", action="store_true",
                    help="提示：生产发布走 run_2d_learn_pipeline.py（单入口，含门/交换/治理）")
    ap.add_argument("--set-id", default=None)
    a = ap.parse_args()
    if a.live:
        print("[main] --live：生产发布请走编排器 run_2d_learn_pipeline.py（单入口，"
              "含 6 表指纹门/Σ守恒/N9 断言/原子交换/治理三件套）。本入口不绕过门直接覆盖 live 表。")
        return 1
    win_start = datetime.fromisoformat(a.win_start).replace(tzinfo=CST)
    win_end = datetime.fromisoformat(a.win_end).replace(hour=23, minute=59, second=59, tzinfo=CST)

    conn = common.connect()
    out = learn_2d(conn, stage=True, win_start=win_start, win_end=win_end, set_id=a.set_id)
    tn, set_id = out["tn"], out["set_id"]
    print(f"[2d-learn] 目标 = *_2d_stage（安全暂存）；学习窗 {a.win_start}~{a.win_end}")
    print(f"[N9] 原表指纹基线: " +
          "；".join(f"{k}={v[0][:12]}/{v[1]}行" for k, v in out["fp_before"].items()))
    print(f"[ev_base] {out['n_ev']} 事件")
    print(f"[2d_base] 象限分布: {out['quad_dist']}")
    for k, name in tn.items():
        print(f"  {name}: {out['row_counts'][k]:,} 行")
    n9_ok = out["n9_ok"]
    print(f"[N9] 原表指纹{'不变 ✓' if n9_ok else '变化 ✗（违反零改动）'}")
    if not n9_ok:
        print("[main] N9 失败 → 不写 meta，退出")
        conn.close()
        return 1
    _write_meta(conn, win_start, win_end, set_id, out["whitelist"], out["fp_before"],
                publish_active=False)
    print(f"[白名单] {len(out['whitelist'])} 型: {','.join(out['whitelist']) or '（无）'}")
    checks = sanity_checks(conn, tn)
    conn.close()
    print("\n== 自校验 ==")
    for name, ok, detail in checks:
        print(f"  {name} {'PASS' if ok else 'FAIL'}  {detail}")
    return 0 if all(ok for _, ok, _ in checks) else 1


if __name__ == "__main__":
    sys.exit(main())
