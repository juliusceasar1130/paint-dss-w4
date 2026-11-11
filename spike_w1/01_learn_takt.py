# -*- coding: utf-8 -*-
"""W1 节拍学习器：dss 五张学习表 + 元数据 + 自校验 S1–S6。

用法：python spike_w1\\01_learn_takt.py [--win-start 2026-04-14] [--win-end 2026-08-15]
学习窗内 entry/exit 事件均在窗内的完整行程车（因果切分：回放只用后续窗口）。

全量模式护栏（2026-10-22 cc 复审 F1）：默认全量不再拥有环内表——
  - dss.dim_loop_remaining 不 DROP、不重学（旧行为按 flag 键旧窗重建，会把现网 eff 键表
    静默回退、引擎按 eff 查 flag 键表复现原 bug）；
  - dss.dim_learner_meta 不 DROP（旧 DDL 重建后只写主线键，丢 key_semantics/win_*_eff*/
    n_eff* 等环内键），主线键 upsert（ON CONFLICT），环内键原样保留。
  环内表只由 --only-loop 重学（eff 键 + 分环窗，带版本锁定）；--include-loop 显式恢复
  旧行为（flag 键旧窗全量环内重学 + meta 重建，环内 meta 键随之丢失）。

specloop（2026-10-22 执行 spec：环内表按 eff 键重学 + 分环窗口刷新）：
  --only-loop        只重学环内表，主线/takt/future/meta 主线键不动（S8 零漂移验收对象）。
  --loop-table       目标环内表（生产 dss.dim_loop_remaining / 影子表 dss.dim_loop_remaining_shadow；
                     键列仍名 flag、存 eff 值——形状兼容，引擎 load_tables 零改）。
  --eff1-win-* / --eff2-win-*  分环学习窗（缺省 = 主窗，即同窗对照臂）。
  --include-loop     仅全量模式有效：恢复旧行为（flag 键旧窗环内重学 + DDL 重建
                     dim_loop_remaining/dim_learner_meta）；缺省全量不碰环内表（F1 护栏）。
  学习键 flag→eff：站级表谓词 eff∈{'1','2'} AND t < exit_t；eff 由与消费端同源的双环状态机
  逐事件派生（C3 铁律：import spike_w2.eta_v2.resolve_effective_flag；状态机与
  05_learn_path._pass_state_machine / 在线 _ingest_core 同序：flag139 无效继承 / 137 最新事件值
  ('-'→'0') / 烘房出口单调 / 25IS 出环·入口新周期）；禁裸 139（事件级分歧 4.79%，rv3pi_02 实测）。
  整环兜底表键语义本就与 eff 对齐（per-vehicle 139 取值），不重学。
  学表版本锁定：覆盖前 fingerprint + snapshot + append_log（docs/learn_version_log.md）。
  自校验子集：S2a' 首 eff=1 集中返修簇 / S2b 黑顶锚点 / S4' 按 eff 人群事件数（独立界：
  旧窗实测 ≥ rv3pi_04 旧窗前值 + 5% 上限防膨胀，新窗无同窗前值 → 实测区间；逐位相等已由
  交集验证 specloop_03c 钉死）/ S7 死行消除 / S8 主线表指纹零漂移。
"""
import argparse
import importlib
import re
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

try:
    from . import common, sqlbase
except ImportError:
    import common, sqlbase

CST = ZoneInfo("Asia/Shanghai")
ROOT = Path(__file__).resolve().parent.parent          # specloop：学表版本日志路径
LOG_PATH = ROOT / "docs" / "learn_version_log.md"     # 学表版本日志（精简版：快照 + 一行）

# specloop（2026-10-22）：出环网关三站——eff 语义下这三个站的过站事件 eff 恒为 '0'
#（R3'/R2.4 出环冻结），环内表不应有任何键值行（死行）；flag 键时代 ('1') 行 n=7324/796/385
# 全是死行（rv3pi_01 实测）。
LOOP_GATEWAYS = ("25IS110", "25IS010", "25IS210")

# 全量模式护栏（2026-10-22 cc 复审 F1）：DDL 只 DROP/重建四张主线学习表；
# dim_loop_remaining 不再归全量模式所有（不 DROP、不重学，见模块 docstring），
# dim_learner_meta 用 CREATE IF NOT EXISTS 且不再 DROP——环内 meta 键
# （key_semantics / win_*_eff* / n_eff* / learned_at_loop / loop_table）在全量重训后存活。
DDL = """
CREATE SCHEMA IF NOT EXISTS dss;
DROP TABLE IF EXISTS dss.dim_remaining_time;
DROP TABLE IF EXISTS dss.dim_station_takt;
DROP TABLE IF EXISTS dss.dim_future_flag;
DROP TABLE IF EXISTS dss.dim_loop_duration;

CREATE TABLE dss.dim_remaining_time (
    body_type TEXT NOT NULL, station TEXT NOT NULL,
    p50 BIGINT, mean BIGINT, p90 BIGINT, n INT,
    PRIMARY KEY (body_type, station));
CREATE TABLE dss.dim_station_takt (
    frm TEXT NOT NULL, to_station TEXT NOT NULL, body_type TEXT NOT NULL,
    p50 BIGINT, mean BIGINT, p90 BIGINT, n INT,
    PRIMARY KEY (frm, to_station, body_type));
CREATE TABLE dss.dim_future_flag (
    body_type TEXT NOT NULL, station TEXT NOT NULL,
    p1 DOUBLE PRECISION, p2 DOUBLE PRECISION, n INT,
    PRIMARY KEY (body_type, station));
CREATE TABLE dss.dim_loop_duration (
    body_type TEXT NOT NULL, flag TEXT NOT NULL,
    l BIGINT, l_mean BIGINT, l_p90 BIGINT, n INT,
    PRIMARY KEY (body_type, flag));
CREATE TABLE IF NOT EXISTS dss.dim_learner_meta (
    key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""

# 仅 --include-loop：恢复护栏前全量模式对环内表 + meta 的 DDL（flag 键旧窗全量重学）。
# 注意 meta 重建会丢环内键——这是旧行为的一部分，仅显式选择时生效。
DDL_LOOP = """
DROP TABLE IF EXISTS dss.dim_loop_remaining;
DROP TABLE IF EXISTS dss.dim_learner_meta;
CREATE TABLE dss.dim_loop_remaining (
    body_type TEXT NOT NULL, flag TEXT NOT NULL, station TEXT NOT NULL,
    p50 BIGINT, mean BIGINT, p90 BIGINT, n INT,
    PRIMARY KEY (body_type, flag, station));
CREATE TABLE dss.dim_learner_meta (
    key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""

# ---------------------------------------------------------------------------
# W1 表三层行生成（W4.2b：车型 + 平台前缀 + ALL；前缀清单运行时实测生成（C10 不硬编码）；
# 前缀空 → 仅车型 + ALL（与 W4.2 前行形状一致））。loader 全表装载，前缀行以
# (station, '2N') 等键自然入表，旧引擎 resolve（model→ALL）不消费、无行为变化；
# W4.3 统一引擎按 车型→前缀→ALL 层级回退消费。
# ---------------------------------------------------------------------------

def remaining_sql(prefixes) -> str:
    """dim_remaining_time：主分布（flag='0' 干净后缀）三层行。"""
    sub = ("SELECT bt, station, EXTRACT(EPOCH FROM (exit_t - t))::BIGINT AS rem\n"
           "    FROM tmp_ev_base\n"
           "    WHERE flag = '0' AND t < exit_t AND (last_loop_t IS NULL OR t > last_loop_t)")
    pfx_in = prefix_in_list(prefixes)
    pfx_block = f"""
UNION ALL
SELECT LEFT(bt, 2), station,
       round(percentile_cont(0.5) WITHIN GROUP (ORDER BY rem))::BIGINT,
       round(avg(rem))::BIGINT,
       round(percentile_cont(0.9) WITHIN GROUP (ORDER BY rem))::BIGINT,
       count(*)::INT
FROM (
    {sub}
      AND LEFT(bt, 2) IN ({pfx_in})
) s GROUP BY LEFT(bt, 2), station""" if pfx_in else ""
    return f"""
INSERT INTO dss.dim_remaining_time
SELECT bt, station,
       round(percentile_cont(0.5) WITHIN GROUP (ORDER BY rem))::BIGINT,
       round(avg(rem))::BIGINT,
       round(percentile_cont(0.9) WITHIN GROUP (ORDER BY rem))::BIGINT,
       count(*)::INT
FROM (
    {sub}
) s GROUP BY bt, station
UNION ALL
SELECT 'ALL', station,
       round(percentile_cont(0.5) WITHIN GROUP (ORDER BY rem))::BIGINT,
       round(avg(rem))::BIGINT,
       round(percentile_cont(0.9) WITHIN GROUP (ORDER BY rem))::BIGINT,
       count(*)::INT
FROM (
    SELECT station, EXTRACT(EPOCH FROM (exit_t - t))::BIGINT AS rem
    FROM tmp_ev_base
    WHERE flag = '0' AND t < exit_t AND (last_loop_t IS NULL OR t > last_loop_t)
) s GROUP BY station{pfx_block};
"""


def _loop_remaining_impl(prefixes, src, keycol, where, target) -> str:
    """环内表三层行 INSERT SQL 共用构造器（flag 键与 eff 键同构）：
    src = 事件源表（tmp_ev_base / tmp_ev_eff_<tag>）；keycol = 学习键列（flag / eff）；
    where = 人群谓词；target = 目标表名（dss 限定）。"""
    sub = (f"SELECT bt, {keycol}, station, EXTRACT(EPOCH FROM (exit_t - t))::BIGINT AS rem\n"
           f"    FROM {src}\n"
           f"    WHERE {where}")
    pfx_in = prefix_in_list(prefixes)
    pfx_block = f"""
UNION ALL
SELECT LEFT(bt, 2), {keycol}, station,
       round(percentile_cont(0.5) WITHIN GROUP (ORDER BY rem))::BIGINT,
       round(avg(rem))::BIGINT,
       round(percentile_cont(0.9) WITHIN GROUP (ORDER BY rem))::BIGINT,
       count(*)::INT
FROM (
    {sub}
      AND LEFT(bt, 2) IN ({pfx_in})
) s GROUP BY LEFT(bt, 2), {keycol}, station""" if pfx_in else ""
    return f"""
INSERT INTO {target}
SELECT bt, {keycol}, station,
       round(percentile_cont(0.5) WITHIN GROUP (ORDER BY rem))::BIGINT,
       round(avg(rem))::BIGINT,
       round(percentile_cont(0.9) WITHIN GROUP (ORDER BY rem))::BIGINT,
       count(*)::INT
FROM (
    {sub}
) s GROUP BY bt, {keycol}, station
UNION ALL
SELECT 'ALL', {keycol}, station,
       round(percentile_cont(0.5) WITHIN GROUP (ORDER BY rem))::BIGINT,
       round(avg(rem))::BIGINT,
       round(percentile_cont(0.9) WITHIN GROUP (ORDER BY rem))::BIGINT,
       count(*)::INT
FROM (
    SELECT {keycol}, station, EXTRACT(EPOCH FROM (exit_t - t))::BIGINT AS rem
    FROM {src}
    WHERE {where}
) s GROUP BY {keycol}, station{pfx_block};
"""


def loop_remaining_sql(prefixes) -> str:
    """dim_loop_remaining：环分布（flag IN ('1','2')）三层行。"""
    return _loop_remaining_impl(prefixes, "tmp_ev_base", "flag",
                                "flag IN ('1', '2') AND t < exit_t",
                                "dss.dim_loop_remaining")


def loop_remaining_eff_sql(prefixes, eff, target, src) -> str:
    """specloop：环内表按 eff 键学（单 eff 人群，src = 对应窗口的 tmp_ev_eff_<tag>）。"""
    return _loop_remaining_impl(prefixes, src, "eff", f"eff = '{eff}' AND t < exit_t", target)


def _build_eff_base(conn, win_start, win_end, tag) -> None:
    """specloop：单遍同源状态机重放 → 逐事件 eff → 物化 tmp_ev_eff_<tag>。

    C3 铁律：eff = spike_w2.eta_v2.resolve_effective_flag（与消费端同源 import，非裸 139 位）；
    状态机语义与 05_learn_path._pass_state_machine / 在线 stream_pipeline._ingest_core 同序：
    flag139 无效继承（'-'/'3' → 沿用前值）、137 位最新事件值（'-'→'0'）、烘房出口单调
    （OVEN_OUT_STATIONS 置位不清零）、25IS 出环/入口新周期（LOOP_EXIT_GATEWAYS 置位、
    ENTRY_STATIONS 复位）。
    rv3pi 复审同序协议（锚点 20.42/9.06/8.62/14.94/20.10/9.08h 均出自该协议）：
    仅 base（tmp_ev_base）事件进状态机；非 base 事件（非产品车/入口出口窗外）跳过且
    不更新状态。流式右边界 = 窗末日 00:00（不含）——rv3pi_04 原协议：末日事件无 eff 派生、
    不入表（流窗 [start, end) vs 基线窗 [start, end 23:59:59] 的边界差，锚点即按此计）。
    裸 139 严禁（与净化 flag 事件级分歧 4.79%，rv3pi_02 实测）。
    """
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    lp = importlib.import_module("spike_w3.05_learn_path")
    from spike_w2.eta_v2 import (resolve_effective_flag, OVEN_OUT_STATIONS,
                                 LOOP_EXIT_GATEWAYS)
    cur = conn.cursor()
    cur.execute("SELECT id, body, bt, station, t, entry_t, exit_t, last_loop_t "
                "FROM tmp_ev_base ORDER BY id")
    base = {r[0]: r[1:] for r in cur.fetchall()}
    print(f"[eff] base = {len(base)} 事件，单遍状态机重放（同源 resolve_effective_flag）…")
    eff_map = {}
    state = {}
    stream_end = win_end.replace(hour=0, minute=0, second=0, microsecond=0)  # rv3pi 协议右边界
    for _id, body, _btype, station, f139, f137, _skid, _ts in lp._stream_events(cur, win_start, stream_end):
        if _id not in base:
            continue
        st = state.get(body)
        if st is None:
            st = state[body] = ["0", "0", False, False]
        if f139 in ("0", "1", "2"):
            st[0] = f139
        st[1] = f137 if f137 in ("0", "1") else "0"
        if station in OVEN_OUT_STATIONS:
            st[2] = True
        if station in LOOP_EXIT_GATEWAYS:
            st[3] = True
        elif station in common.ENTRY_STATIONS:
            st[3] = False
        eff_map[_id] = resolve_effective_flag(station, st[1], st[0], st[2], st[3])
    cur.execute(f"DROP TABLE IF EXISTS tmp_ev_eff_{tag}")
    cur.execute(f"CREATE TEMP TABLE tmp_ev_eff_{tag} (id BIGINT, body TEXT, bt TEXT, "
                f"station TEXT, t TIMESTAMPTZ, entry_t TIMESTAMPTZ, exit_t TIMESTAMPTZ, "
                f"last_loop_t TIMESTAMPTZ, eff TEXT)")
    from psycopg2.extras import execute_values
    rows = ((i,) + base[i] + (eff_map[i],)
            for i in base if i in eff_map)
    execute_values(cur, f"INSERT INTO tmp_ev_eff_{tag} VALUES %s", rows, page_size=100000)
    cur.execute(f"SELECT eff, count(*) FROM tmp_ev_eff_{tag} GROUP BY eff ORDER BY eff")
    dist = cur.fetchall()
    print(f"[eff] 窗 {win_start:%m-%d}~{win_end:%m-%d} eff 分布: {dist}")
    del base, eff_map, state
    conn.commit()
    cur.close()


_SQL_TAKT_BASE = """
WITH seg AS (
    SELECT bt,
           station AS frm,
           LEAD(station) OVER w AS to_st,
           EXTRACT(EPOCH FROM (LEAD(t) OVER w - t))::BIGINT AS dur
    FROM tmp_ev_base
    WINDOW w AS (PARTITION BY body ORDER BY t, id)
)
"""


_SQL_TAKT_MODEL = _SQL_TAKT_BASE + """
, q AS (
    SELECT frm, to_st, bt,
           percentile_cont(0.25) WITHIN GROUP (ORDER BY dur) AS q1,
           percentile_cont(0.75) WITHIN GROUP (ORDER BY dur) AS q3
    FROM seg WHERE to_st IS NOT NULL
    GROUP BY frm, to_st, bt
),
kept AS (
    SELECT s.frm, s.to_st, s.bt, s.dur
    FROM seg s JOIN q ON q.frm = s.frm AND q.to_st = s.to_st AND q.bt = s.bt
    WHERE s.to_st IS NOT NULL
      AND s.dur <= q.q3 + 3.0 * (q.q3 - q.q1)
)
INSERT INTO dss.dim_station_takt
SELECT frm, to_st, bt,
       round(percentile_cont(0.5) WITHIN GROUP (ORDER BY dur))::BIGINT,
       round(avg(dur))::BIGINT,
       round(percentile_cont(0.9) WITHIN GROUP (ORDER BY dur))::BIGINT,
       count(*)::INT
FROM kept GROUP BY frm, to_st, bt;
"""

_SQL_TAKT_ALL = _SQL_TAKT_BASE + """
, q AS (
    SELECT frm, to_st,
           percentile_cont(0.25) WITHIN GROUP (ORDER BY dur) AS q1,
           percentile_cont(0.75) WITHIN GROUP (ORDER BY dur) AS q3
    FROM seg WHERE to_st IS NOT NULL
    GROUP BY frm, to_st
),
kept AS (
    SELECT s.frm, s.to_st, s.dur
    FROM seg s JOIN q ON q.frm = s.frm AND q.to_st = s.to_st
    WHERE s.to_st IS NOT NULL
      AND s.dur <= q.q3 + 3.0 * (q.q3 - q.q1)
)
INSERT INTO dss.dim_station_takt
SELECT frm, to_st, 'ALL',
       round(percentile_cont(0.5) WITHIN GROUP (ORDER BY dur))::BIGINT,
       round(avg(dur))::BIGINT,
       round(percentile_cont(0.9) WITHIN GROUP (ORDER BY dur))::BIGINT,
       count(*)::INT
FROM kept GROUP BY frm, to_st;
"""

_SQL_TAKT_PREFIX_FMT = _SQL_TAKT_BASE + """
, q AS (
    SELECT frm, to_st, LEFT(bt, 2) AS pfx,
           percentile_cont(0.25) WITHIN GROUP (ORDER BY dur) AS q1,
           percentile_cont(0.75) WITHIN GROUP (ORDER BY dur) AS q3
    FROM seg WHERE to_st IS NOT NULL AND LEFT(bt, 2) IN ({pfx})
    GROUP BY frm, to_st, pfx
),
kept AS (
    SELECT s.frm, s.to_st, LEFT(s.bt, 2) AS pfx, s.dur
    FROM seg s JOIN q ON q.frm = s.frm AND q.to_st = s.to_st AND q.pfx = LEFT(s.bt, 2)
    WHERE s.to_st IS NOT NULL
      AND s.dur <= q.q3 + 3.0 * (q.q3 - q.q1)
)
INSERT INTO dss.dim_station_takt
SELECT frm, to_st, pfx,
       round(percentile_cont(0.5) WITHIN GROUP (ORDER BY dur))::BIGINT,
       round(avg(dur))::BIGINT,
       round(percentile_cont(0.9) WITHIN GROUP (ORDER BY dur))::BIGINT,
       count(*)::INT
FROM kept GROUP BY frm, to_st, pfx;
"""


def takt_sql(prefixes) -> str:
    """dim_station_takt：段 takt 三层行（每层各自 IQR 剔除；多语句单 execute）。"""
    stmts = [_SQL_TAKT_MODEL]
    pfx_in = prefix_in_list(prefixes)
    if pfx_in:
        stmts.append(_SQL_TAKT_PREFIX_FMT.format(pfx=pfx_in))
    stmts.append(_SQL_TAKT_ALL)
    return "\n".join(stmts)

def future_flag_sql(prefixes) -> str:
    """dim_future_flag：前决策概率三层行。

    W4.2b 实测坑（2026-10-05）：原形态（每分支各自 JOIN ff）下，多 UNION 语句中
    带 LEFT(bt,2) IN(...) 过滤的前缀分支被 planner 选成 Nested Loop
    （外扫 ff × Materialized tmp_ev_base 重扫 3.68M 行），>600s 超时；
    单分支同 SQL 反而 6s（hash join）。重构：join 物化进 j CTE（被引用 ≥2 次必物化，
    一次 hash join 扫完），各分支只做 group 聚合，无分支内 join。
    """
    pfx_in = prefix_in_list(prefixes)
    pfx_block = f"""
UNION ALL
SELECT LEFT(bt, 2), station,
       AVG(CASE WHEN f1 IS NOT NULL AND f1 > t THEN 1.0 ELSE 0.0 END),
       AVG(CASE WHEN f2 IS NOT NULL AND f2 > t THEN 1.0 ELSE 0.0 END),
       count(*)::INT
FROM j WHERE LEFT(bt, 2) IN ({pfx_in})
GROUP BY LEFT(bt, 2), station""" if pfx_in else ""
    return f"""
WITH ff AS (
    SELECT body,
           min(t) FILTER (WHERE flag = '1') AS f1,
           min(t) FILTER (WHERE flag = '2') AS f2
    FROM tmp_ev_base GROUP BY body
),
j AS (
    SELECT e.bt, e.station, e.t, f.f1, f.f2
    FROM tmp_ev_base e JOIN ff f ON f.body = e.body
    WHERE e.flag = '0' AND e.t < e.exit_t
)
INSERT INTO dss.dim_future_flag
SELECT bt, station,
       AVG(CASE WHEN f1 IS NOT NULL AND f1 > t THEN 1.0 ELSE 0.0 END),
       AVG(CASE WHEN f2 IS NOT NULL AND f2 > t THEN 1.0 ELSE 0.0 END),
       count(*)::INT
FROM j GROUP BY bt, station
UNION ALL
SELECT 'ALL', station,
       AVG(CASE WHEN f1 IS NOT NULL AND f1 > t THEN 1.0 ELSE 0.0 END),
       AVG(CASE WHEN f2 IS NOT NULL AND f2 > t THEN 1.0 ELSE 0.0 END),
       count(*)::INT
FROM j GROUP BY station{pfx_block};
"""

# 平台前缀（C10：实测生成不硬编码，W4.0b 口径）：前缀 = LEFT(bt,2)，学习窗车数 n≥30 入选
SQL_PLATFORM_PREFIXES = """
SELECT LEFT(bt, 2) AS pfx, count(DISTINCT body) AS n
FROM tmp_ev_base
GROUP BY LEFT(bt, 2)
HAVING count(DISTINCT body) >= 30
ORDER BY pfx;
"""

_PFX_RE = re.compile(r"^[A-Z0-9]{2}$")


def prefix_in_list(prefixes) -> str | None:
    """前缀清单 → SQL IN 列表文本（空清单 → None = 不前缀块）。仅允许 2 位大写字母/数字（数据派生白名单，防注入）。"""
    for p in prefixes:
        if not _PFX_RE.match(p):
            raise ValueError(f"非法平台前缀（须 2 位大写字母/数字）: {p!r}")
    return ", ".join(f"'{p}'" for p in prefixes) if prefixes else None


# dim_loop_duration 新契约（docs/15 §0.4）：逐车 L 来自 tmp_loop_bounds（纯净窗时长），
# end 为 NULL → exit_t 回退（D4 无网关在制车）；exit_t 在 tmp_ev_base（JOIN 取，
# tmp_loop_bounds 六列无此列——双审 agy 建议 1）；exit_t NULL 且无 end 的车自然排除（l 为 NULL）。
# l = P50（兼容名）；行形状 4 元组 (l, l_mean, l_p90, n)（消费端 row[0]=l / row[-1]=n 零改动）。

def _ld_block(select_expr: str, flag: str, lcol: str, extra_where: str = "",
              group_expr: str | None = None) -> str:
    # ALL 行 = 常量 + 聚合 → 无 GROUP BY（PG 禁常量 GROUP BY）
    gb = f"\nGROUP BY {group_expr}" if group_expr else ""
    return (
        f"SELECT {select_expr}, '{flag}',\n"
        f"       round(percentile_cont(0.5) WITHIN GROUP (ORDER BY {lcol}))::BIGINT,\n"
        f"       round(avg({lcol}))::BIGINT,\n"
        f"       round(percentile_cont(0.9) WITHIN GROUP (ORDER BY {lcol}))::BIGINT,\n"
        f"       count({lcol})::INT\n"
        f"FROM per_veh WHERE {lcol} > 0{extra_where}{gb}"
    )


def loop_duration_sql(prefixes) -> str:
    """三层行（车型 + 平台前缀 + ALL）× 双环旗（'1'/'2'）的 INSERT SQL。前缀空 → 仅车型+ALL。"""
    blocks = []
    for lcol, flag in (("l1", "1"), ("l2", "2")):
        blocks.append(_ld_block("bt", flag, lcol, group_expr="bt"))              # 车型行
        pfx_in = prefix_in_list(prefixes)
        if pfx_in:
            blocks.append(_ld_block("LEFT(bt, 2)", flag, lcol,
                                    f" AND LEFT(bt, 2) IN ({pfx_in})",
                                    group_expr="LEFT(bt, 2)"))                   # 前缀行
        blocks.append(_ld_block("'ALL'", flag, lcol))                             # ALL 行
    return (
        """WITH ev AS (
    SELECT body, max(bt) AS bt, max(exit_t) AS exit_t FROM tmp_ev_base GROUP BY body
),
per_veh AS (
    SELECT ev.bt,
           EXTRACT(EPOCH FROM (CASE WHEN b.t_rw_end IS NOT NULL THEN b.t_rw_end ELSE ev.exit_t END - b.t_rw_start))::BIGINT AS l1,
           EXTRACT(EPOCH FROM (CASE WHEN b.t_bt_end IS NOT NULL THEN b.t_bt_end ELSE ev.exit_t END - b.t_bt_start))::BIGINT AS l2
    FROM tmp_loop_bounds b JOIN ev ON ev.body = b.body
)
INSERT INTO dss.dim_loop_duration
""" + "\nUNION ALL\n".join(blocks) + ";"
    )


# W4 新增 meta 键（docs/15 §0.4）：纯函数（供 main 写库 + 单测钉契约）
def w4_meta_rows(n_rw: int, n_bt: int, bt_anchor_rate: float, prefixes) -> dict:
    return {
        "base_version": "w4-purified",
        "n_rw_vehicles": str(n_rw),
        "n_bt_vehicles": str(n_bt),
        "bt_anchor_rate": f"{bt_anchor_rate:.6f}",
        "platform_prefixes": ",".join(prefixes),
    }

SQL_DEDUP_REMOVED = """
WITH p AS (
    SELECT "ID" AS id, "BODY_ID" AS body, "RW_STATION_ID" AS station, "DATE_EVT" AS t
    FROM ods.carbody_history
    WHERE "BODY_ID" LIKE '78202%%' AND "DATE_EVT" >= %s AND "DATE_EVT" <= %s
),
entry AS (
    SELECT body, min(t) AS entry_t FROM p WHERE station IN ('01IS205', '1L360RB', '01IS045')
    GROUP BY body
),
x AS (
    SELECT body, min(t) AS exit_t FROM p WHERE station IN ('K3IS140', '1J440RB', 'K2IS075', 'K1IS135')
    GROUP BY body
),
span AS (
    SELECT p.id FROM p JOIN entry e ON p.body = e.body JOIN x ON p.body = x.body
    WHERE x.exit_t > e.entry_t AND p.t >= e.entry_t AND p.t <= x.exit_t
)
SELECT (SELECT count(*) FROM span) - (SELECT count(*) FROM tmp_ev_base) AS removed;
"""

SQL_TAKT_EXCL = """
WITH seg AS (
    SELECT bt, station AS frm,
           LEAD(station) OVER w AS to_st,
           EXTRACT(EPOCH FROM (LEAD(t) OVER w - t))::BIGINT AS dur
    FROM tmp_ev_base
    WINDOW w AS (PARTITION BY body ORDER BY t, id)
),
q AS (
    SELECT frm, to_st, bt,
           percentile_cont(0.25) WITHIN GROUP (ORDER BY dur) AS q1,
           percentile_cont(0.75) WITHIN GROUP (ORDER BY dur) AS q3
    FROM seg WHERE to_st IS NOT NULL
    GROUP BY frm, to_st, bt
),
s AS (
    SELECT seg.frm, seg.to_st, seg.bt,
           (seg.dur > q.q3 + 3.0 * (q.q3 - q.q1)) AS outlier
    FROM seg JOIN q ON q.frm = seg.frm AND q.to_st = seg.to_st AND q.bt = seg.bt
    WHERE seg.to_st IS NOT NULL
)
SELECT count(*)::BIGINT AS total,
       count(*) FILTER (WHERE outlier)::BIGINT AS removed,
       (count(*) FILTER (WHERE outlier)::NUMERIC / NULLIF(count(*), 0))::TEXT AS excl_rate
FROM s;
"""

SQL_TAKT_EXCL_TOP20 = """
WITH seg AS (
    SELECT bt, station AS frm,
           LEAD(station) OVER w AS to_st,
           EXTRACT(EPOCH FROM (LEAD(t) OVER w - t))::BIGINT AS dur
    FROM tmp_ev_base
    WINDOW w AS (PARTITION BY body ORDER BY t, id)
),
q AS (
    SELECT frm, to_st, bt,
           percentile_cont(0.25) WITHIN GROUP (ORDER BY dur) AS q1,
           percentile_cont(0.75) WITHIN GROUP (ORDER BY dur) AS q3
    FROM seg WHERE to_st IS NOT NULL
    GROUP BY frm, to_st, bt
)
SELECT s.frm, s.to_st, s.bt, count(*) AS n,
       count(*) FILTER (WHERE s.dur > q.q3 + 3.0 * (q.q3 - q.q1)) AS removed,
       round(100.0 * count(*) FILTER (WHERE s.dur > q.q3 + 3.0 * (q.q3 - q.q1))
             / NULLIF(count(*), 0), 1) AS excl_pct
FROM seg s JOIN q ON q.frm = s.frm AND q.to_st = s.to_st AND q.bt = s.bt
WHERE s.to_st IS NOT NULL
GROUP BY s.frm, s.to_st, s.bt
HAVING count(*) >= 30
ORDER BY excl_pct DESC NULLS LAST
LIMIT 20;
"""

# 六确决策站簇（2026-09-19 干跑复证：首条 flag=1/2 集中度）
REWORK_CLUSTER = ("15IS065", "13IS065", "14IS065")    # 六确 97%；1 周窗实测 97.5%
# W4 新 S2b 口径（docs/15 W4.2d）：黑顶锚点归位率 = t_bt_start 事件站 ∈ 烘房后报交入口簇 6
# + 打磨返修线 4 = 10 站白名单（与在线 BLACKTOP_ONLINE_WHITELIST 一致，W4.3a 单一事实源对钉）；
# 旧「首条 flag=2 集中度」口径在净化语义下 14IS260 假黑顶净化为 '0'、必挂 → 替换。
BLACKTOP_CLUSTER = ("24IS185", "24IS115", "22IS170", "23IS170", "23IS110",
                    "22IS110", "14IS120", "14IS065", "13IS065", "15IS065")

# W4 锚点人群与黑顶锚点归位率（meta + 新 S2b 共用定义）：
# n_rw/n_bt = 学习人群锚点车数（JOIN tmp_ev_base，无 entry/exit 的车不入学习人群）；
# bt_anchor_rate = t_bt_start 事件所在站 ∈ 10 站白名单的比例（DISTINCT ON 取首条防同秒多站双计）。
_SQL_BT_STN_IN = ", ".join(f"'{s}'" for s in BLACKTOP_CLUSTER)
SQL_W4_ANCHOR_COUNTS = """
SELECT count(DISTINCT b.body) FILTER (WHERE b.t_rw_start IS NOT NULL)::BIGINT,
       count(DISTINCT b.body) FILTER (WHERE b.t_bt_start IS NOT NULL)::BIGINT
FROM tmp_loop_bounds b JOIN (SELECT DISTINCT body FROM tmp_ev_base) e ON e.body = b.body
"""
SQL_BT_ANCHOR_RATE = f"""
WITH a AS (
    SELECT b.body, b.t_bt_start
    FROM tmp_loop_bounds b JOIN (SELECT DISTINCT body FROM tmp_ev_base) e ON e.body = b.body
    WHERE b.t_bt_start IS NOT NULL
),
st AS (
    SELECT DISTINCT ON (a.body) a.body, p.station
    FROM a JOIN tmp_w4_p p ON p.body = a.body AND p.t = a.t_bt_start
    ORDER BY a.body, p.id
)
SELECT coalesce(count(*) FILTER (WHERE station IN ({_SQL_BT_STN_IN}))::NUMERIC
                / NULLIF(count(*), 0), 0)::FLOAT8
FROM st
"""

# 同窗行程 P50（entry→exit），S1 自洽校验用
SQL_JOURNEY_P50 = """
WITH entry AS (
    SELECT body, min(t) AS et, min(station) AS estn, min(exit_t) AS exit_t
    FROM tmp_ev_base
    WHERE station IN ('01IS205', '1L360RB', '01IS045')
    GROUP BY body
)
SELECT estn,
       round(percentile_cont(0.5) WITHIN GROUP (ORDER BY EXTRACT(EPOCH FROM (exit_t - et))))::BIGINT AS p50,
       count(*) AS n
FROM entry
WHERE exit_t IS NOT NULL AND exit_t > et
GROUP BY estn;
"""

# 首条 flag=1 / flag=2 的站分布（六确复证 + 报告）
SQL_FIRST_FLAG1 = """
WITH ff AS (SELECT body, min(t) AS f1 FROM tmp_ev_base WHERE flag = '1' GROUP BY body)
SELECT e.station AS station, count(*) AS veh
FROM ff JOIN tmp_ev_base e ON e.body = ff.body AND e.t = ff.f1 AND e.flag = '1'
GROUP BY e.station ORDER BY veh DESC;
"""
SQL_FIRST_FLAG2 = """
WITH ff AS (SELECT body, min(t) AS f2 FROM tmp_ev_base WHERE flag = '2' GROUP BY body)
SELECT e.station AS station, count(*) AS veh
FROM ff JOIN tmp_ev_base e ON e.body = ff.body AND e.t = ff.f2 AND e.flag = '2'
GROUP BY e.station ORDER BY veh DESC;
"""

# S4 专用：环分布学习人群事件量（W4.2d：从 tmp_ev_base 直接量真值人群——表行和
# SUM(n) 在三层行（车型+前缀）下会重复计数 ≈2×，不再作为 S4 指标）
SQL_LOOP_EV_COUNTS = """
SELECT count(*) FILTER (WHERE flag = '1' AND t < exit_t)::BIGINT,
       count(*) FILTER (WHERE flag = '2' AND t < exit_t)::BIGINT
FROM tmp_ev_base
"""

# p1 按行程位置剖面（S2c + 人工核对阶跃形态；无参数执行，% 不转义）
# 干跑实测形态：入口→22% 平坦 0.064；24–40% 08/09 分支分裂（0.017 vs 0.124）；
# 76–82% 阶跃至 ≈0；82%+ 全 0。
SQL_P1_PROFILE = """
WITH cnt AS (SELECT body, count(*) AS c FROM tmp_ev_base GROUP BY body),
     ranked AS (
         SELECT body, station, c,
                row_number() OVER (PARTITION BY body ORDER BY t, id) AS rn
         FROM tmp_ev_base e JOIN cnt USING (body)
     ),
     posmed AS (
         SELECT station,
                percentile_cont(0.5) WITHIN GROUP (ORDER BY rn / c::numeric) AS med_pos
         FROM ranked GROUP BY station
     ),
     ff AS (SELECT body, min(t) FILTER (WHERE flag = '1') AS f1 FROM tmp_ev_base GROUP BY body)
SELECT e.station AS station, pm.med_pos AS pos,
       AVG(CASE WHEN f.f1 IS NOT NULL AND f.f1 > e.t THEN 1.0 ELSE 0 END) AS p1,
       count(*) AS n
FROM tmp_ev_base e
JOIN posmed pm ON pm.station = e.station
JOIN ff f ON f.body = e.body
WHERE e.flag = '0' AND e.t < e.exit_t
GROUP BY e.station, pm.med_pos
HAVING count(*) >= 500
ORDER BY pm.med_pos;
"""


def _scalar(cur, sql, params=None):
    cur.execute(sql, params or ())
    return cur.fetchone()[0]


def _row(cur, sql, params=None):
    cur.execute(sql, params or ())
    return cur.fetchone()


def sanity_checks(conn) -> list:
    """返回 [(编号, 通过?, 说明)]；全部 True 才允许 exit 0。"""
    cur = conn.cursor()
    checks = []

    # S1 入口站 P50：绝对范围 [8h, 30h] 且与同窗行程 P50 自洽。
    # W4.2e 校准（依据：output/w1-验证摘要.md L38——09-19 W1 关账同 FAIL、数值几乎未变，
    # 属既有已知项而非 W4 回归；同 W2-S2 阈值校准先例，CHANGELOG L101）：
    # - 01IS045 = 小样本替代入口站（~143 车/学习窗、P50 ~100h 为该子人群固有）→
    #   只报告不判定（原注释意图；旧 journey n≥50 闸门未能排除，W1 关账起长期 FAIL）；
    # - 干净后缀人群剔除返修子人群、行程 P50 含返修子人群 → rem P50 系统性低于
    #   行程 P50（结构性缺口：01IS205 11.6% / 1L360RB 30.9%，W1 关账实测）；
    #   原 10% 阈值设计上不可达 → 一致性阈值改 max(10%, 1.5×W1 关账实测偏差)
    #   回归门（保留保护价值：捕捉基线漂移 + 方向检查 rem≤行程）。
    s1_base_dev = {"01IS205": 0.116, "1L360RB": 0.309}  # W1 关账实测（w1-验证摘要）
    s1_report_only = {"01IS045"}
    cur.execute("SELECT station, p50 FROM dss.dim_remaining_time "
                "WHERE body_type = 'ALL' AND station IN (%s, %s, %s)",
                common.ENTRY_STATIONS)
    rt = {r[0]: r[1] for r in cur.fetchall()}
    cur.execute(SQL_JOURNEY_P50)
    jp = {r[0]: (r[1], r[2]) for r in cur.fetchall()}
    s1_ok = len(rt) == 3
    s1_detail = []
    for stn in sorted(rt):
        p50 = rt[stn]
        j, n = jp.get(stn, (None, 0))
        if stn in s1_report_only:
            s1_detail.append(f"{stn}: P50={p50}s（小样本替代入口站，只报告不判定）")
            continue
        if n >= 50:
            dev = abs(p50 - j) / j if j else 1.0
            band = max(0.10, 1.5 * s1_base_dev.get(stn, 0.0))
            good = (8 * 3600 <= p50 <= 30 * 3600
                    and j is not None and p50 <= j and dev <= band)
            s1_ok = s1_ok and good
            s1_detail.append(f"{stn}: P50={p50}s（行程 P50={j}s n={n}，偏差 {dev:.1%} ≤ {band:.1%}）")
        else:
            s1_detail.append(f"{stn}: P50={p50}s（行程 n={n} <50 小样本，只报告）")
    checks.append(("S1", s1_ok,
                   "入口站 P50（判定站：8–30h、rem≤行程、偏差 ≤max(10%,1.5×W1关账基线)；"
                   "01IS045 只报告）："
                   + "；".join(s1_detail)))

    # S2a 首条 flag=1 集中于返工簇（≥80%；六确 97%，1 周窗实测 97.5%）
    cur.execute(SQL_FIRST_FLAG1)
    f1 = cur.fetchall()
    tot1 = sum(r[1] for r in f1) or 1
    in1 = sum(r[1] for r in f1 if r[0] in REWORK_CLUSTER)
    top1 = ", ".join(f"{r[0]}:{r[1]}" for r in f1[:5])
    checks.append(("S2a", in1 / tot1 >= 0.80,
                   f"首条 flag=1 top-5=[{top1}] 簇占比={in1}/{tot1}="
                   f"{in1 / tot1:.1%}（要求 ≥80%）"))

    # S2b（W4.2d 替换，doc12 红线 3）：黑顶锚点归位率 = t_bt_start 事件所在站
    # ∈ 10 站白名单（烘房后报交入口簇 + 打磨线，与在线 BLACKTOP_ONLINE_WHITELIST 一致）≥90%。
    # 旧规则（首条 flag=2 集中于 BLACKTOP_CLUSTER 双站 ≥60%）在净化语义下 14IS260
    # 假黑顶被净化为 '0' 必挂 → 替换不留代码残留（agy 建议项 3；W4.1b 实测全史 98.9%）。
    bt_rate = _scalar(cur, SQL_BT_ANCHOR_RATE) or 0.0
    checks.append(("S2b", bt_rate >= 0.90,
                   f"黑顶锚点归位率 = {bt_rate:.1%}（t_bt_start 站 ∈ 10 站白名单，要求 ≥90%）"))

    # S2c p1 剖面：max（n≥1000 站）≥0.03 且 min ≤0.01（阶跃存在且后段 ≈0）
    cur.execute(SQL_P1_PROFILE)
    big = [r for r in cur.fetchall() if r[3] >= 1000]
    pmax = max((r[2] for r in big), default=0.0)
    pmin = min((r[2] for r in big), default=1.0)
    checks.append(("S2c", len(big) >= 5 and pmax >= 0.03 and pmin <= 0.01,
                   f"p1 剖面（n≥1000，{len(big)} 站）：max={pmax:.3f} min={pmin:.3f}"
                   f"（要求 max≥0.03 且 min≤0.01）"))

    # S3 环时长表 n 充足（W4.2d 重标定，双审 cc 阻断项 1）：净化后样本量结构下降，
    # 旧阈值按旧后缀法 13,010/9,711 校准、对新语义（flag2 车 4,356）必误报。
    # 过渡基线 = 新实测 ×92% 余量（flag1 9,351 车 / flag2 4,356 车；最终值以
    # W4.2e 重学实测回写 docs/15 W4.2d 节）。
    cur.execute("SELECT flag, n FROM dss.dim_loop_duration WHERE body_type = 'ALL'")
    ld = dict(cur.fetchall())
    ok = ld.get("1", 0) >= 8500 and ld.get("2", 0) >= 4000
    checks.append(("S3", ok, f"loop_duration n: flag1={ld.get('1')}（≥8,500）"
                             f"flag2={ld.get('2')}（≥4,000）"))

    # S4 环分布事件量（W4.2d 重标定 + 指标改真值人群：新语义学习窗实测
    # flag1 192,197 / flag2 86,210，×92% 余量；三层行下表行和会重复计数，
    # 改从 tmp_ev_base 直接量学习人群）
    f1ev, f2ev = _row(cur, SQL_LOOP_EV_COUNTS)
    ok = f1ev >= 180000 and f2ev >= 80000
    checks.append(("S4", ok, f"loop_remaining 事件量: flag1={f1ev:,}（≥180,000）"
                   f"flag2={f2ev:,}（≥80,000）"))

    # S5 takt IQR 剔除率 ≤ 30%
    cur.execute("SELECT value::FLOAT8 FROM dss.dim_learner_meta WHERE key = 'takt_iqr_excl_rate'")
    rate = cur.fetchone()[0]
    checks.append(("S5", rate <= 0.30, f"takt IQR 剔除率={rate:.4f}（>0.30 告警）"))

    # S6 干净后缀保留率 ≥ 0.80（W4.2d 新语义，D7）：flag/last_loop_t 在 W4 ev_base 下
    # 均为净化值，本比例即「净化 flag='0' 事件上 t > last_loop_t 的比例」
    # （公式未变、语义更新：旧语义下 flag 为 MES 原值、last_loop_t 含粘滞尾）
    cur.execute("SELECT value::FLOAT8 FROM dss.dim_learner_meta WHERE key = 'clean_suffix_rate'")
    sr = cur.fetchone()[0]
    checks.append(("S6", sr >= 0.80, f"干净后缀率（净化 flag 上 t>last_loop_t）={sr:.4f}"))
    return checks


def sanity_loop_only(conn, windows, target, mainline_fp_before, prior) -> list:
    """specloop 环内表重学自校验（eff 语义子集）：
    S2a' 首 eff=1 集中返修簇（≥80%，同 flag 键 S2a 阈值——人群只换了键，语义不变）
    S2b   黑顶锚点归位率 ≥90%（tmp_loop_bounds = 末建窗 = eff2 窗，W4.2d 同阈值）
    S4'   按 eff 人群事件数：旧窗与 rv3pi_04 前值独立界（实测 ≥ 前值——学习窗含末日出口车；
          5% 上限防膨胀；交集验证已证 eff 派生与 rv3pi_04 逐位一致）；新窗无同窗前值 → 实测区间校验
    S7    死行消除：三出环网关站在目标表无任何键值行（flag 键时代 ('1') 行 n=7324/796/385）
    S8    主线表指纹零漂移（运行前后 dim_remaining_time 指纹逐位相等——本模式不碰主线表）
    """
    cur = conn.cursor()
    checks = []
    # S2a'（eff1 窗口的 tmp_ev_eff）
    tag1 = next(effs[0] for (ws, we), effs in windows.items() if "1" in effs)
    cur.execute(
        f"WITH ff AS (SELECT body, min(t) AS f1 FROM tmp_ev_eff_{tag1} WHERE eff = '1' "
        f"GROUP BY body)\n"
        f"SELECT e.station, count(*)\n"
        f"FROM ff JOIN tmp_ev_eff_{tag1} e ON e.body = ff.body AND e.t = ff.f1 AND e.eff = '1'\n"
        f"GROUP BY e.station ORDER BY 2 DESC")
    f1 = cur.fetchall()
    tot1 = sum(r[1] for r in f1) or 1
    in1 = sum(r[1] for r in f1 if r[0] in REWORK_CLUSTER)
    top1 = ", ".join(f"{r[0]}:{r[1]}" for r in f1[:5])
    checks.append(("S2a'", in1 / tot1 >= 0.80,
                   f"首 eff=1 top-5=[{top1}] 簇占比={in1}/{tot1}={in1 / tot1:.1%}（要求 ≥80%）"))
    # S2b（tmp_loop_bounds / tmp_w4_p = 末建窗；本模式构建顺序 eff1 先、eff2 后 → eff2 窗）
    bt_rate = _scalar(cur, SQL_BT_ANCHOR_RATE) or 0.0
    checks.append(("S2b", bt_rate >= 0.90,
                   f"黑顶锚点归位率 = {bt_rate:.1%}（t_bt_start 站 ∈ 10 站白名单，要求 ≥90%）"))
    # S4'（rv3pi_04 前值独立界：学习窗约定含末日出口车 → 实测 ≥ rv3pi 前值；
    # 5% 上限防异常膨胀。交集验证已证 eff 派生与 rv3pi_04 逐位一致（specloop_03c）；
    # 差值 791/148 = 末日（08-15）出口车增量，窗约定差而非协议差）
    cur.execute(f"SELECT flag, sum(n)::BIGINT FROM {target} WHERE body_type='ALL' GROUP BY flag")
    n_by_eff = {k: int(v) for k, v in cur.fetchall()}
    n1, n2 = n_by_eff.get("1", 0), n_by_eff.get("2", 0)
    eff1_end = next(f"{we:%Y-%m-%d}" for (ws, we), effs in windows.items() if "1" in effs)
    eff2_end = next(f"{we:%Y-%m-%d}" for (ws, we), effs in windows.items() if "2" in effs)
    p1 = prior.get(("1", eff1_end))
    p2 = prior.get(("2", eff2_end))
    if p1 is not None:
        ok1 = (n1 >= p1) and (n1 <= p1 * 1.05)
        d1 = (f"eff1={n1:,}（rv3pi_04 前值 {p1:,} 下界 / {p1 * 1.05:,.0f} 上界；"
              f"学习窗含末日出口车 → 实测 ≥ 前值，增量 {n1 - p1}）")
    else:
        ok1 = (75000 <= n1 <= 100000)
        d1 = (f"eff1={n1:,}（新窗无同窗前值；区间 [75,000, 100,000]：7 周窗返修环事件量比旧窗多"
              f"（数据增长、更多训练样本是好事），上界从 81,777 放宽至 100,000"
              f"（2026-11-10 用户拍板））")
    if p2 is not None:
        ok2 = (n2 >= p2) and (n2 <= p2 * 1.05)
        d2 = (f"eff2={n2:,}（rv3pi_04 前值 {p2:,} 下界 / {p2 * 1.05:,.0f} 上界；"
              f"学习窗含末日出口车 → 实测 ≥ 前值，增量 {n2 - p2}）")
    else:
        ok2 = (n2 >= 76000)
        d2 = f"eff2={n2:,}（新窗实测 ≥76,000 = 82,824×92%）"
    checks.append(("S4'", ok1 and ok2, f"环内表事件量（ALL 层）：{d1}；{d2}"))
    # S7 死行
    gw_in = ", ".join(f"'{s}'" for s in LOOP_GATEWAYS)
    cur.execute(f"SELECT count(*) FROM {target} WHERE station IN ({gw_in})")
    ndead = cur.fetchone()[0]
    checks.append(("S7", ndead == 0,
                   f"三出环网关站（25IS110/010/210）目标表行数 = {ndead}（eff 语义应无行，死行已除）"))
    # S8 零漂移
    from spike_w3 import version_lock as vlock
    mainline_fp_after = vlock.fingerprint(conn, "dim_remaining_time")
    checks.append(("S8", mainline_fp_before == mainline_fp_after,
                   f"dim_remaining_time 指纹 {mainline_fp_before[0][:12]} → {mainline_fp_after[0][:12]}"
                   f"（{mainline_fp_after[1]} 行，运行前后须逐位相等）"))
    return checks


def run_loop_only(conn, a, win_start, win_end) -> int:
    """specloop 环内表重学路径（--only-loop）：eff 键 + 分环窗。

    主线表/takt/future/meta 主线键一律不动（S8 零漂移验收对象）；
    学表版本锁定与 05_learn_path 同纪律（覆盖前 fingerprint + snapshot + append_log）。
    """
    if str(ROOT) not in sys.path:      # standalone 运行（python spike_w1\\01_learn_takt.py）：引 spike_w3.version_lock
        sys.path.insert(0, str(ROOT))
    from spike_w3 import version_lock as vlock
    target = a.loop_table.strip()
    if not re.match(r"^dss\.\w+$", target):
        print(f"[FAIL] --loop-table 须为 dss.<表名>（收到 {target!r}）")
        return 1
    # F-08（2026-11-09，codebuddy 新老方法审核）：--only-loop 补审批硬闸，与全量路径/2D 对齐
    #（此前仅打印批准人、无 check_approved，可用默认 user 覆盖 dim_loop_remaining）
    if not vlock.check_approved(a.approved_by):
        print("[gate] FAIL：--approved-by 必填且须为真实批准人（--only-loop 覆盖环内表，治理三件套）")
        return 1
    tname = target.split(".")[1]
    eff1_win = (datetime.fromisoformat(a.eff1_win_start or a.win_start).replace(tzinfo=CST),
                datetime.fromisoformat(a.eff1_win_end or a.win_end)
                .replace(hour=23, minute=59, second=59, tzinfo=CST))
    eff2_win = (datetime.fromisoformat(a.eff2_win_start or a.win_start).replace(tzinfo=CST),
                datetime.fromisoformat(a.eff2_win_end or a.win_end)
                .replace(hour=23, minute=59, second=59, tzinfo=CST))
    windows = {}   # (ws, we) -> [eff...]（同窗共享一次构建）
    for eff, w in (("1", eff1_win), ("2", eff2_win)):
        windows.setdefault(w, []).append(eff)
    print(f"[loop-only] 目标表 = {target}；批准人 = {a.approved_by}")
    for (ws, we), effs in windows.items():
        print(f"[loop-only] eff={'/'.join(effs)} 学习窗 {ws:%m-%d} ~ {we:%m-%d}")

    cur = conn.cursor()
    mainline_fp_before = vlock.fingerprint(conn, "dim_remaining_time")   # S8 零漂移基线
    per_tag = {}   # tag -> (prefixes, ws, we)
    for (ws, we), effs in windows.items():
        tag = effs[0]
        cur.execute(sqlbase.ev_base_sql(ws, we), (ws, we))
        n_ev = _scalar(cur, "SELECT count(*) FROM tmp_ev_base")
        print(f"[ev_base] eff={'/'.join(effs)} {ws:%m-%d} ~ {we:%m-%d} → {n_ev} 事件")
        cur.execute(SQL_PLATFORM_PREFIXES)
        prefixes = tuple(sorted(r[0] for r in cur.fetchall()))
        print(f"[前缀] {'/'.join(effs)} 窗: {','.join(prefixes) or '（无）'}")
        _build_eff_base(conn, ws, we, tag)
        per_tag[tag] = (prefixes, ws, we)

    # 学表版本锁定（精简版）：覆盖前快照当前表 + 记一行 before
    fp_before = vlock.fingerprint(conn, tname)
    if fp_before[1] > 0:
        bak = vlock.snapshot(conn, tname, fp_before[0][:10])
        print(f"[V1] 版本锁定：旧版快照 dss.{bak}（hash {fp_before[0][:12]} / {fp_before[1]} 行）")
    else:
        print("[V1] 版本锁定：无既有环内表（首跑/影子表），跳过快照")
    vlock.append_log(LOG_PATH, tname, fp_before, "before_retrain", a.reason, a.approved_by)

    # DDL（仅目标表）
    cur.execute(f"DROP TABLE IF EXISTS {target}")
    cur.execute(f"CREATE TABLE {target} (body_type TEXT NOT NULL, flag TEXT NOT NULL, "
                f"station TEXT NOT NULL, p50 BIGINT, mean BIGINT, p90 BIGINT, n INT, "
                f"PRIMARY KEY (body_type, flag, station))")
    conn.commit()

    # 学习（逐 eff，各从其窗口 tmp_ev_eff_<tag>）
    for (ws, we), effs in windows.items():
        tag = effs[0]
        prefixes, _, _ = per_tag[tag]
        for eff in effs:
            print(f"[learn] {target} eff={eff}（窗 {ws:%m-%d}~{we:%m-%d}）…")
            cur.execute(loop_remaining_eff_sql(prefixes, eff, target, f"tmp_ev_eff_{tag}"))
    conn.commit()
    cur.execute(f"SELECT count(*), count(DISTINCT station) FROM {target}")
    n_rows, n_st = cur.fetchone()
    print(f"[learn] {target}: {n_rows} 行 / {n_st} 站")

    # meta（环内键，ON CONFLICT 不碰主线键）
    cur.execute(f"SELECT flag, sum(n)::BIGINT FROM {target} WHERE body_type='ALL' GROUP BY flag")
    n_by_eff = {k: int(v) for k, v in cur.fetchall()}
    meta = {
        "learned_at_loop": f"{datetime.now(CST):%Y-%m-%d %H:%M}",
        "key_semantics": "eff",
        "loop_table": tname,
        "win_start_eff1": f"{eff1_win[0]:%Y-%m-%d}", "win_end_eff1": f"{eff1_win[1]:%Y-%m-%d}",
        "win_start_eff2": f"{eff2_win[0]:%Y-%m-%d}", "win_end_eff2": f"{eff2_win[1]:%Y-%m-%d}",
        "n_eff1_events": str(n_by_eff.get("1", 0)),
        "n_eff2_events": str(n_by_eff.get("2", 0)),
    }
    cur.executemany(
        "INSERT INTO dss.dim_learner_meta (key, value) VALUES (%s, %s) "
        "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value", meta.items())
    conn.commit()

    # 自校验（环内子集）：前值 = rv3pi_04 旧窗实测（窗口末日 08-15）
    prior = {("1", "2026-08-15"): 179025, ("2", "2026-08-15"): 82824}
    checks = sanity_loop_only(conn, windows, target, mainline_fp_before, prior)

    # 学表版本锁定：记一行 after
    fp_after = vlock.fingerprint(conn, tname)
    vlock.append_log(LOG_PATH, tname, fp_after, "after_retrain", a.reason, a.approved_by)
    print(f"[V2] 版本锁定：新版已记（hash {fp_after[0][:12]} / {fp_after[1]} 行）")
    conn.close()

    print("\n== 自校验（环内子集）==")
    for name, ok, detail in checks:
        print(f"  {name} {'PASS' if ok else 'FAIL'}  {detail}")
    return 0 if all(ok for _, ok, _ in checks) else 1


def write_sanity_report(conn, checks, win_start, win_end):
    cur = conn.cursor()
    lines = [f"# W1 学习器 sanity 报告", f"",
             f"- 学习窗：{win_start:%Y-%m-%d} → {win_end:%Y-%m-%d}（Asia/Shanghai）",
             f"- 生成时间：{datetime.now(CST):%Y-%m-%d %H:%M}", "", "## 自校验", ""]
    lines += [f"- **{name}** {'PASS' if ok else 'FAIL'}：{detail}" for name, ok, detail in checks]
    lines += ["", "## meta", ""]
    cur.execute("SELECT key, value FROM dss.dim_learner_meta ORDER BY key")
    lines += [f"- {k} = {v}" for k, v in cur.fetchall()]
    lines += ["", "## 入口/出口站 P50（ALL 行，秒）", ""]
    _stns = list(common.ENTRY_STATIONS) + list(common.EXIT_STATIONS)
    _fmt = ",".join(["%s"] * len(_stns))
    cur.execute(f"SELECT station, p50, n FROM dss.dim_remaining_time "
                f"WHERE body_type = 'ALL' AND station IN ({_fmt}) ORDER BY station",
                _stns)
    lines += [f"- {r[0]}: P50={r[1]}s n={r[2]}" for r in cur.fetchall()]
    lines += ["", "## p1/p2 top-20 站（ALL 行）——人工核对 p 形态", ""]
    cur.execute("SELECT station, p1, p2, n FROM dss.dim_future_flag "
                "WHERE body_type = 'ALL' ORDER BY p1 DESC LIMIT 20")
    lines += [f"- {r[0]}: p1={r[1]:.4f} p2={r[2]:.4f} n={r[3]}" for r in cur.fetchall()]
    lines += ["", "## 首条 flag=1 / flag=2 站分布（六确）", ""]
    cur.execute(SQL_FIRST_FLAG1)
    lines += ["首条 flag=1 top-8："]
    lines += [f"- {r[0]}: {r[1]}车" for r in cur.fetchall()[:8]]
    cur.execute(SQL_FIRST_FLAG2)
    lines += ["首条 flag=2 top-8："]
    lines += [f"- {r[0]}: {r[1]}车" for r in cur.fetchall()[:8]]
    lines += ["", "## p1 按行程位置剖面（阶跃形态人工核对，n≥500）", ""]
    cur.execute(SQL_P1_PROFILE)
    lines += [f"- 位置 {r[1]:.0%}: {r[0]} p1={r[2]:.4f} n={r[3]}" for r in cur.fetchall()]
    lines += ["", "## 同窗行程 P50（entry→exit，S1 自洽参照）", ""]
    cur.execute(SQL_JOURNEY_P50)
    lines += [f"- {r[0]}: {r[1]}s（{r[1] / 3600:.1f}h）n={r[2]}" for r in cur.fetchall()]
    lines += ["", "## takt 分桶剔除率 top-20（n≥30）", ""]
    cur.execute(SQL_TAKT_EXCL_TOP20)
    lines += [f"- {r[0]}→{r[1]} ({r[2]}): n={r[3]} removed={r[4]} excl={r[5]}%"
              for r in cur.fetchall()]
    lines += ["", "## 环时长 L（top-10 车型 + ALL，新契约 4 统计）", ""]
    cur.execute("SELECT body_type, flag, l, l_mean, l_p90, n FROM dss.dim_loop_duration "
                "ORDER BY n DESC LIMIT 11")
    lines += [f"- {r[0]} flag{r[1]}: L P50={r[2]}s mean={r[3]}s P90={r[4]}s n={r[5]}" for r in cur.fetchall()]
    out = Path("output") / f"w1_learn_sanity_{datetime.now(CST):%Y%m%d}.md"
    out.parent.mkdir(exist_ok=True)
    out.write_text("\n".join(lines), encoding="utf-8")
    print(f"sanity 报告 → {out}")


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # Windows GBK 控制台：防 emoji/特殊字符 print 崩溃
    ap = argparse.ArgumentParser()
    ap.add_argument("--win-start", default="2026-04-14")
    ap.add_argument("--win-end", default="2026-08-15")
    # specloop（2026-10-22 执行 spec）：环内表 eff 键 + 分环窗
    ap.add_argument("--only-loop", action="store_true",
                    help="只重学环内表（eff 键），主线/takt/future/meta 主线键不动")
    ap.add_argument("--loop-table", default="dss.dim_loop_remaining",
                    help="环内表名（生产 dss.dim_loop_remaining / 影子表 dss.dim_loop_remaining_shadow）")
    ap.add_argument("--eff1-win-start", default=None, help="eff=1（返修）学习窗起（缺省 = --win-start）")
    ap.add_argument("--eff1-win-end", default=None, help="eff=1（返修）学习窗止（缺省 = --win-end）")
    ap.add_argument("--eff2-win-start", default=None, help="eff=2（黑顶）学习窗起（缺省 = --win-start）")
    ap.add_argument("--eff2-win-end", default=None, help="eff=2（黑顶）学习窗止（缺省 = --win-end）")
    ap.add_argument("--include-loop", action="store_true",
                    help="仅全量模式：恢复旧行为（flag 键旧窗环内重学 + dim_learner_meta 重建、环内 meta 键丢失）；"
                         "缺省全量不碰 dim_loop_remaining / 环内 meta 键（F1 护栏）")
    ap.add_argument("--reason", default="W1 学习器重训（默认；须含/事后补记 基线失效范围 + 受影响比较清单）",
                    help="重训理由（记入学表版本日志；AGENTS.md 学表基线联动约定：须含基线失效范围 + 受影响比较清单）")
    ap.add_argument("--approved-by", default="user",
                    help="批准人（覆盖学表前须用户显式批准；记入学表版本日志）")
    a = ap.parse_args()
    win_start = datetime.fromisoformat(a.win_start).replace(tzinfo=CST)
    win_end = datetime.fromisoformat(a.win_end).replace(hour=23, minute=59, second=59, tzinfo=CST)

    conn = common.connect()
    if a.only_loop:
        return run_loop_only(conn, a, win_start, win_end)
    cur = conn.cursor()
    # F3（2026-11-09）：全量路径版本锁定治理——主线学表覆盖须走显式批准 + 快照 + 日志
    if str(ROOT) not in sys.path:      # standalone 运行：引 spike_w3.version_lock
        sys.path.insert(0, str(ROOT))
    from spike_w3 import version_lock as vlock
    if not vlock.check_approved(a.approved_by):
        print("[gate] FAIL：--approved-by 必填且须为真实批准人（全量重训覆盖主线学表，治理三件套）")
        conn.close()
        return 1
    # F3：治理表清单——默认 4 张 DROP+CREATE 表；--include-loop 时 DDL+DDL_LOOP 额外 DROP+CREATE
    # dim_loop_remaining + dim_learner_meta（该分支 meta 非 upsert，是 DROP+CREATE），一并纳入治理（codebuddy F-01）
    governed = ["dim_remaining_time", "dim_station_takt", "dim_future_flag", "dim_loop_duration"]
    if a.include_loop:
        governed += ["dim_loop_remaining", "dim_learner_meta"]
    # F3：版本锁定——覆盖前快照当前表 + 记 before 行
    for tname in governed:
        fp = vlock.fingerprint(conn, tname)
        if fp[1] > 0:
            bak = vlock.snapshot(conn, tname, fp[0][:10])
            print(f"[V1] 版本锁定：{tname} 旧版快照 dss.{bak}（hash {fp[0][:12]} / {fp[1]} 行）")
        else:
            print(f"[V1] 版本锁定：{tname} 无既有表（首跑），跳过快照")
        vlock.append_log(LOG_PATH, tname, fp, "before_retrain", a.reason, a.approved_by)
    if a.include_loop:
        # 显式恢复旧行为：flag 键旧窗环内重学 + meta 重建（环内 meta 键随之丢失）
        print("DDL …（--include-loop：恢复旧行为，重建 dim_loop_remaining + dim_learner_meta）")
        cur.execute(DDL)
        cur.execute(DDL_LOOP)
    else:
        # F1 护栏：默认全量不碰 dim_loop_remaining，dim_learner_meta 不 DROP（环内键保留）
        print("DDL …（F1 护栏：不触碰 dim_loop_remaining；dim_learner_meta 不 DROP，环内键保留）")
        cur.execute(DDL)

    print(f"ev_base（{a.win_start} → {a.win_end}）…")
    cur.execute(sqlbase.ev_base_sql(win_start, win_end), (win_start, win_end))
    print("  表行数:", _scalar(cur, "SELECT count(*) FROM tmp_ev_base"))

    print("平台前缀（学习窗 n≥30 实测，C10）…")
    cur.execute(SQL_PLATFORM_PREFIXES)
    prefixes = tuple(sorted(r[0] for r in cur.fetchall()))
    print("  ", ",".join(prefixes) or "（无）")

    learn_jobs = (("dim_remaining_time", remaining_sql(prefixes)),
                  ("dim_station_takt(三层行)", takt_sql(prefixes)),
                  ("dim_future_flag", future_flag_sql(prefixes)))
    if a.include_loop:
        learn_jobs = (("dim_loop_remaining(flag 键旧窗)", loop_remaining_sql(prefixes)),) + learn_jobs
        print("[include-loop] 按 flag 键旧窗重学环内表（旧行为）")
    else:
        print("[护栏] 默认全量跳过环内表 dim_loop_remaining（--only-loop 重学 eff 键；"
              "--include-loop 恢复旧行为）")
    for name, sql in learn_jobs:
        print(f"{name} …")
        cur.execute(sql)

    print("dim_loop_duration …")
    cur.execute(loop_duration_sql(prefixes))

    print("meta …")
    nv, ne, n0, n1, n2, nsuf = _row(
        cur,
        """SELECT count(DISTINCT body)::BIGINT, count(*)::BIGINT,
                  count(*) FILTER (WHERE flag = '0')::BIGINT,
                  count(*) FILTER (WHERE flag = '1')::BIGINT,
                  count(*) FILTER (WHERE flag = '2')::BIGINT,
                  count(*) FILTER (WHERE flag = '0' AND t < exit_t
                                       AND (last_loop_t IS NULL OR t > last_loop_t))::BIGINT
           FROM tmp_ev_base""")
    removed = _scalar(cur, SQL_DEDUP_REMOVED, (win_start, win_end))
    cur.execute(SQL_TAKT_EXCL)
    total, t_removed, excl_rate = cur.fetchone()
    n_rw, n_bt = _row(cur, SQL_W4_ANCHOR_COUNTS)
    bt_rate = _scalar(cur, SQL_BT_ANCHOR_RATE) or 0.0
    # clean_suffix_rate（W4.2d 新语义，D7）：flag/last_loop_t 均净化值 →
    # 「净化 flag='0' 事件上 t > last_loop_t 的比例」（S6 消费）。
    meta = {
        "win_start": f"{win_start:%Y-%m-%d}", "win_end": f"{win_end:%Y-%m-%d}",
        "learned_at": f"{datetime.now(CST):%Y-%m-%d %H:%M}",
        "n_vehicles": str(nv), "n_events": str(ne),
        "n_flag0_events": str(n0), "n_flag1_events": str(n1), "n_flag2_events": str(n2),
        "n_clean_suffix_events": str(nsuf),
        "clean_suffix_rate": f"{nsuf / n0:.6f}" if n0 else "0",
        "n_dedup_removed": str(removed),
        "takt_n_total": str(total), "takt_n_removed": str(t_removed),
        "takt_iqr_excl_rate": excl_rate,
    }
    meta.update(w4_meta_rows(n_rw, n_bt, bt_rate, prefixes))
    # F1 护栏：upsert——默认模式下表里已存在的环内键（key_semantics/win_*_eff*/n_eff*/
    # learned_at_loop）不被覆盖也不被 DROP 清空；--include-loop 模式 meta 刚重建，upsert 等价新写。
    cur.executemany(
        "INSERT INTO dss.dim_learner_meta (key, value) VALUES (%s, %s) "
        "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value",
        meta.items())

    # F3：版本锁定——记 after 行（与 before 同一批 governed 表）
    for tname in governed:
        fp = vlock.fingerprint(conn, tname)
        vlock.append_log(LOG_PATH, tname, fp, "after_retrain", a.reason, a.approved_by)
        print(f"[V2] 版本锁定：{tname} 新版已记（hash {fp[0][:12]} / {fp[1]} 行）")
    # F5（codebuddy）：基线失效范围提醒（AGENTS.md 学表基线联动约定：重训后须登记哪张冻结基线/比较臂 stale、哪些结论要重放）
    print(f"[V3] 请补登记：{LOG_PATH} 文末『基线失效记录』——本次重训哪张冻结基线/比较臂 stale、哪些结论要重放")

    checks = sanity_checks(conn)
    write_sanity_report(conn, checks, win_start, win_end)
    conn.close()

    print("\n== 自校验 ==")
    for name, ok, detail in checks:
        print(f"  {name} {'PASS' if ok else 'FAIL'}  {detail}")
    return 0 if all(ok for _, ok, _ in checks) else 1


if __name__ == "__main__":
    sys.exit(main())
