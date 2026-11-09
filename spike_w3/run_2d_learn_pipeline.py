# -*- coding: utf-8 -*-
"""工单A 二维门控 7 表学习编排器（v3.2 §2.6，Step 2 复审后修订版）。

单入口生产发布（P1-4：01_learn_2d.main 不再绕过门直接覆盖 live 表）。
流程：
  1. N9 原表指纹基线。
  2. learn_2d(stage=True) 学入 *_2d_stage。
  3. 7 表内容指纹门（P2-9：排除 set_id 列，指纹 = 学习内容）+ 非空校验。
  4. Σ(base+delay) 守恒（P2-4：覆盖 delay_2d + delay_shift_2d + cohort 抢占，
     按 _base2d_cte 同一逻辑复算 base，防 p1/cohort 单独重训失配）。
  5. N9 原表指纹强制比对（学习前后逐位相等，否则拒发布）。
  6. 治理三件套（P1-3）：swap 前对已存在 live *_2d 表 vlock.snapshot + before_retrain 日志；
     --approved-by 必填（无默认，缺则拒跑）。
  7. _write_meta(publish_active=False)（P1-1：不预发布 active）。
  8. 原子交换：autocommit=False 专用连接，一个事务内 RENAME *_2d_stage → *_2d（6 张）
     + UPDATE dim_2d_meta SET active_set_id（P1-1：active 只在 swap 事务内发布）。
  9. after_retrain 日志（P2-6：真实表名）。

红线：DDL 只碰 *_2d / *_2d_stage / dim_2d_meta / dim_2d_gate_stats；绝不 DROP 原表。
"""
import argparse
import hashlib
import importlib.util
import os
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import psycopg2

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from spike_w1 import common, sqlbase
from spike_w3 import version_lock as vlock

_spec = importlib.util.spec_from_file_location(
    "_2d_learn", Path(__file__).resolve().parent / "01_learn_2d.py")
_2d = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_2d)
_spec2 = importlib.util.spec_from_file_location(
    "_stability", Path(__file__).resolve().parent / "learn_stability.py")
_stab = importlib.util.module_from_spec(_spec2)
_spec2.loader.exec_module(_stab)

CST = ZoneInfo("Asia/Shanghai")
LOG_PATH = ROOT / "docs" / "learn_version_log.md"


def _content_fp(conn, table: str) -> tuple:
    """内容指纹（P2-9/P2-5：排除 set_id + learned_at 列）。set_id 含 ran_at、learned_at 是写入时间，
    二者每次重训必变，全列指纹会稀释「hash 变 = 内容变」语义；排除后指纹只反映学习内容。"""
    cur = conn.cursor()
    try:
        cur.execute("SELECT column_name FROM information_schema.columns "
                    "WHERE table_schema='dss' AND table_name=%s ORDER BY ordinal_position",
                    (table,))
        cols = [r[0] for r in cur.fetchall() if r[0] not in ("set_id", "learned_at")]
        if not cols:
            return "", 0
        colsql = ", ".join(f'"{c}"' for c in cols)
        order = ", ".join(f"COALESCE(\"{c}\"::text,'')" for c in cols)
        cur.execute(f'SELECT {colsql} FROM dss."{table}" ORDER BY {order}')
        h = hashlib.md5()
        n = 0
        for row in cur.fetchall():
            h.update(repr(row).encode("utf-8"))
            n += 1
        return h.hexdigest(), n
    finally:
        cur.close()


def _fingerprint_set(conn, stage: bool, segmented: bool = False) -> dict:
    """7 表内容指纹（6 张 *_2d(_stage) + dim_model_stability(_stage)）：{key: (md5, n)}。
    segmented=True 时扩到 12 键（6 表 + vol/post/seg_map + cohort_vol/cohort_post + stability）。"""
    tn = _2d.table_names(stage)
    fps = {k: _content_fp(conn, name.split(".")[-1]) for k, name in tn.items()}
    stab_name = "dim_model_stability_stage" if stage else "dim_model_stability"
    if segmented:
        for k, name in _2d.table_names_segmented(stage).items():
            fps[k] = _content_fp(conn, name.split(".")[-1])
        for k, name in _2d.table_names_cohort_segmented(stage).items():
            fps[k] = _content_fp(conn, name.split(".")[-1])
    fps["stability"] = _content_fp(conn, stab_name)
    return fps


def _set_id_fingerprint(fps: dict) -> str:
    """7 表内容指纹聚合 → set_fp（md5 of sorted fingerprints）。"""
    h = hashlib.md5()
    for k in sorted(fps):
        h.update(f"{k}:{fps[k][0]}:{fps[k][1]}".encode("utf-8"))
    return h.hexdigest()


def _conservation_ok(conn, stage: bool) -> tuple:
    """Σ(base+delay) 守恒（P2-4：覆盖 delay_2d + delay_shift_2d + cohort 抢占）。

    对 delay 表内的每一行，按 _base2d_cte 同一逻辑（cohort 逐层解析 + rem 车型→前缀→原表）
    复算 base，校验非 NULL。delay 表只写入 base 非 NULL 的行（构造性），故此门是健全性检查：
    若某 delay 行复算 base 为 NULL，说明 cohort/rem/原表与 delay 不同批（失配），判 FAIL。
    只查 delay 表内的行（非整个 tmp_2d_base 人群，避免无 base 组合的假阳性）。
    """
    tn = _2d.table_names(stage)
    cur = conn.cursor()
    problems = []
    base_cte = f"""
    WITH base2d AS (
        SELECT s.bt, s.station, s.quadrant,
               COALESCE(
                   CASE WHEN s.c08r IS NOT NULL AND s.c09r IS NOT NULL
                        THEN s.w08 * s.c08r + (1 - s.w08) * s.c09r END,
                   rm.p50, rp.p50, om.p50, op.p50, oa.p50
               ) AS base
        FROM (
            SELECT q.bt, q.station, q.quadrant,
                (SELECT COALESCE(
                    (SELECT p50 FROM {tn['cohort_2d']} WHERE body_type=q.bt AND station=q.station
                       AND quadrant=q.quadrant AND cohort='08' AND n>=30),
                    (SELECT p50 FROM {tn['cohort_2d']} WHERE body_type='ALL' AND station=q.station
                       AND quadrant=q.quadrant AND cohort='08' AND n>=30))) AS c08r,
                (SELECT COALESCE(
                    (SELECT p50 FROM {tn['cohort_2d']} WHERE body_type=q.bt AND station=q.station
                       AND quadrant=q.quadrant AND cohort='09' AND n>=30),
                    (SELECT p50 FROM {tn['cohort_2d']} WHERE body_type='ALL' AND station=q.station
                       AND quadrant=q.quadrant AND cohort='09' AND n>=30))) AS c09r,
                (SELECT COALESCE(
                    (SELECT w08 FROM {tn['line_prob_2d']} WHERE body_type=q.bt AND week='ALL' AND quadrant=q.quadrant),
                    (SELECT w08 FROM {tn['line_prob_2d']} WHERE body_type='ALL' AND week='ALL' AND quadrant=q.quadrant), 0.5)) AS w08
            FROM (SELECT DISTINCT bt, station, quadrant FROM tmp_2d_base
                  WHERE quadrant IN ('purple','two_color','two_color_purple')) q
        ) s
        LEFT JOIN {tn['rem_2d']} rm ON rm.body_type=s.bt AND rm.station=s.station
            AND rm.quadrant=s.quadrant AND rm.n>=30
        LEFT JOIN {tn['rem_2d']} rp ON rp.body_type=LEFT(s.bt,2) AND rp.station=s.station
            AND rp.quadrant=s.quadrant AND rp.n>=30
        LEFT JOIN {_2d._ORIG_REM} om ON om.body_type=s.bt AND om.station=s.station AND om.n>=30
        LEFT JOIN {_2d._ORIG_REM} op ON op.body_type=LEFT(s.bt,2) AND op.station=s.station AND op.n>=30
        LEFT JOIN {_2d._ORIG_REM} oa ON oa.body_type='ALL' AND oa.station=s.station
    )"""
    for key, tbl, has_shift in (("delay_2d", tn['delay_2d'], False),
                                ("delay_shift_2d", tn['delay_shift_2d'], True)):
        cur.execute(f"SELECT count(*) FROM {tbl}")
        n = cur.fetchone()[0]
        if n == 0:
            problems.append(f"{key} 空表")
            continue
        # delay 表内的车型级行（length>2 且非 ALL），复算 base 非 NULL
        # （前缀行/ALL 行的 body_type 是层级键，与 base2d 的 bt=车型 不直接对应，不校验）
        cur.execute(base_cte + f"""
        SELECT count(*) FROM {tbl} d
        LEFT JOIN base2d b ON b.bt=d.body_type AND b.station=d.station AND b.quadrant=d.quadrant
        WHERE length(d.body_type) > 2 AND d.body_type <> 'ALL' AND b.base IS NULL""")
        n_unres = cur.fetchone()[0]
        if n_unres > 0:
            problems.append(f"{key} base 不可解析行 = {n_unres}")
    ok = not problems
    return ok, ("；".join(problems) if problems else "delay_2d + delay_shift_2d 每行 base 可解析（含 cohort 抢占）")


def _conservation_ok_segmented(conn, stage: bool, gateway: str) -> tuple:
    """T2 分段链 Σ 守恒（cc P0-2：分段 base 与 delay 基准一致）。

    用 _base2d_cte_segmented 复算分段 base，校验 delay 表内车型级行 base 非 NULL。
    分段 miss 回退旧链（构造性），故 base 总可解析（除非分段+旧链都缺）。"""
    tn = _2d.table_names(stage)
    tn_seg = _2d.table_names_segmented(stage)
    tn_cseg = _2d.table_names_cohort_segmented(stage)
    cur = conn.cursor()
    problems = []
    base_cte = _2d._base2d_cte_segmented(tn, tn_seg, gateway, tn_cseg=tn_cseg)
    # P0-2c：_base2d_cte_segmented 返回串以 `base2d AS (` 开头（无 WITH），拼 SELECT 前必须补 WITH
    for key, tbl in (("delay_2d", tn['delay_2d']), ("delay_shift_2d", tn['delay_shift_2d'])):
        cur.execute(f"SELECT count(*) FROM {tbl}")
        n = cur.fetchone()[0]
        if n == 0:
            continue
        cur.execute("WITH " + base_cte + f"""
        SELECT count(*) FROM {tbl} d
        LEFT JOIN base2d b ON b.bt=d.body_type AND b.station=d.station AND b.quadrant=d.quadrant
        WHERE length(d.body_type) > 2 AND d.body_type <> 'ALL' AND b.base IS NULL""")
        n_unres = cur.fetchone()[0]
        if n_unres > 0:
            problems.append(f"{key} 分段 base 不可解析行 = {n_unres}")
    ok = not problems
    return ok, ("；".join(problems) if problems else "分段链 delay 每行 base 可解析（vol/post + 回退旧链）")


def _learn_stability_stage(conn, win_start, win_end, set_id, whitelist, stab_start, stab_end) -> int:
    """学习侧缺口①：稳定性分类写 dim_model_stability_stage（带 set_id，纳入指纹门+原子交换）。
    物理分段（出炉站 16IS305/17IS305/18IS345 + 25IS 网关）+ 复用 _stab.classify/_quad。
    P1-3：白名单由调用方传入（out["whitelist"]，与 2D 表同代，不再读 dim_2d_meta 旧白名单）。
    窗口决策（cc ④）：稳定性用独立窗（stab_start/stab_end，宽起始+与 2D 同截止），非 2D 同窗。
    P1-1：stage 表 DROP+CREATE（与 7 表对齐，防失败重跑混合 set_id）。只写 dss schema。"""
    from datetime import datetime
    from collections import defaultdict
    cur = conn.cursor()
    cur.execute("SET TIME ZONE 'Asia/Shanghai'"); cur.execute("SET statement_timeout='900s'")
    cur.execute(sqlbase.ev_base_sql(stab_start, stab_end), (stab_start, stab_end))
    cur.execute("""CREATE TEMP TABLE _st_oven AS
    SELECT body, min(t) t_oven FROM tmp_ev_base WHERE station IN ('16IS305','17IS305','18IS345') GROUP BY body""")
    cur.execute("""CREATE TEMP TABLE _st_bts AS
    SELECT e.body, min(e.t) t_bt FROM tmp_ev_base e JOIN _st_oven o USING(body)
    WHERE e.flag_137='1' AND e.flag='2' AND e.t>=o.t_oven GROUP BY e.body""")
    cur.execute("""CREATE TEMP TABLE _st_bte AS
    SELECT b.body, min(e.t) t_bt_end FROM _st_bts b JOIN tmp_ev_base e ON e.body=b.body AND e.t>b.t_bt
    WHERE e.station IN ('25IS010','25IS110','25IS210') GROUP BY b.body""")
    cur.execute("""CREATE TEMP TABLE _st_seg AS
    SELECT e.body, max(e.bt) bt, max(e.flag_137) f137,
     min(EXTRACT(EPOCH FROM e.t)) FILTER (WHERE e.station IN ('01IS205','1L360RB','01IS045')) entry_t,
     max(EXTRACT(EPOCH FROM e.t)) FILTER (WHERE e.station IN ('K3IS140','1J440RB','K2IS075','K1IS135')) exit_t
    FROM tmp_ev_base e GROUP BY e.body""")
    cur.execute("""SELECT s.body, s.bt, s.f137, s.entry_t, b.t_bt, e.t_bt_end, s.exit_t
    FROM _st_seg s JOIN _st_bts b USING(body) JOIN _st_bte e USING(body)
    WHERE s.entry_t IS NOT NULL AND s.exit_t IS NOT NULL AND s.exit_t>s.entry_t""")
    rows = cur.fetchall()
    wl = set(whitelist)  # P1-3：用调用方传入的同代白名单
    by = defaultdict(list)
    for body, bt, f137, et, bs, be, xt in rows:
        if None in (et, bs, be, xt): continue
        q = _stab._quad(f137, bt, wl)
        if q == 'direct': continue
        by[(q, bt)].append(dict(entry=float(et), bt=bs.timestamp(), bte=be.timestamp(), exit=float(xt),
                                entry_dt=datetime.fromtimestamp(float(et), CST)))
    # P1-1：DROP+CREATE（与 7 表 stage 对齐，防失败重跑混合 set_id）
    cur.execute("DROP TABLE IF EXISTS dss.dim_model_stability_stage")
    cur.execute("""CREATE TABLE dss.dim_model_stability_stage (
        quadrant text NOT NULL, body_type text NOT NULL, cls text NOT NULL,
        post_min double precision, post_max double precision, post_ratio double precision,
        valid_weeks int, reasons_stable text, reasons_vol text,
        set_id text, learned_at timestamptz DEFAULT now(),
        PRIMARY KEY (quadrant, body_type, set_id))""")
    n = 0
    for (q, bt), rr in sorted(by.items()):
        cls, sp, rs, rv, nwk = _stab.classify(rr)
        cur.execute("""INSERT INTO dss.dim_model_stability_stage
            (quadrant, body_type, cls, post_min, post_max, post_ratio, valid_weeks, reasons_stable, reasons_vol, set_id, learned_at)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,now())""",
            (q, bt, cls, sp['min'] if sp else None, sp['max'] if sp else None, sp['ratio'] if sp else None,
             nwk, '; '.join(rs), '; '.join(rv), set_id))
        n += 1
    cur.execute("DROP TABLE IF EXISTS _st_oven"); cur.execute("DROP TABLE IF EXISTS _st_bts")
    cur.execute("DROP TABLE IF EXISTS _st_bte"); cur.execute("DROP TABLE IF EXISTS _st_seg")
    return n


def run_pipeline(win_start, win_end, reason, approved_by, stab_start=None, stab_end=None,
                 segmented=False) -> int:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    # 窗口决策（cc ④）：稳定性独立窗，默认宽起始 07-20 + 截止=win_end（与 2D 同截止，严格因果）
    if stab_start is None:
        stab_start = datetime(2026, 7, 20, tzinfo=CST)
    if stab_end is None:
        stab_end = win_end
    if not vlock.check_approved(approved_by):   # F4-04（codebuddy）：统一用 check_approved（拒大小写/空白/非 str），替代内联 =="user"
        print("[gate] FAIL：--approved-by 必填且须为真实批准人（治理三件套，P1-3）")
        return 1
    conn = common.connect()
    tn_stage = _2d.table_names(stage=True)
    tn_live = _2d.table_names(stage=False)

    # 1. N9 原表指纹基线
    fp_orig_before = _2d.original_fingerprints(conn)
    print("[N9] 原表指纹基线: " +
          "；".join(f"{k}={v[0][:12]}/{v[1]}行" for k, v in fp_orig_before.items()))

    # 2. 学入 *_2d_stage
    print("[pipeline] learn_2d → *_2d_stage …")
    out = _2d.learn_2d(conn, stage=True, win_start=win_start, win_end=win_end)
    set_id = out["set_id"]
    print(f"[pipeline] 象限分布: {out['quad_dist']}")
    for k, name in out["tn"].items():
        print(f"  {name}: {out['row_counts'][k]:,} 行")
    print(f"[pipeline] 白名单 {len(out['whitelist'])} 型")

    # 2c. P0-2 分段学习（开关开时）：vol/post/seg_map + cohort 分段 + 分段 delay（覆盖旧整段 delay）
    seg_out = None
    if segmented:
        print("[pipeline] learn_2d_segmented → 分段表（P0-2 接线 + P1-4 双窗）…")
        seg_out = _2d.learn_2d_segmented(conn, stage=True, set_id=set_id, win_end=win_end)
        for k, n in seg_out["row_counts"].items():
            print(f"  分段 {k}: {n:,} 行")
        if seg_out["vol_win_start"]:
            print(f"  双窗：vol {seg_out['vol_win_start']:%Y-%m-%d}~{win_end:%Y-%m-%d}（14d）"
                  f" / post {seg_out['post_win_start']:%Y-%m-%d}~{win_end:%Y-%m-%d}（28d）")

    # 2b. 学习侧缺口①：稳定性分类写 dim_model_stability_stage（纳入指纹门+原子交换，防跨代不一致）
    #     P1-3：传同代白名单 out["whitelist"]；窗口决策（cc ④）：独立稳定性窗 stab_start/stab_end
    n_stab = _learn_stability_stage(conn, win_start, win_end, set_id,
                                    out["whitelist"], stab_start, stab_end)
    print(f"[pipeline] 稳定性分类 → dim_model_stability_stage: {n_stab} 行（窗 {stab_start:%Y-%m-%d}~{stab_end:%Y-%m-%d}，白名单同代 {len(out['whitelist'])} 型）")

    # 3. 内容指纹门（排除 set_id + learned_at）；分段开关开时扩到 12 键（含稳定性表）
    fps = _fingerprint_set(conn, stage=True, segmented=segmented)
    set_fp = _set_id_fingerprint(fps)
    print(f"[gate] {len(fps)} 表内容指纹聚合 set_fp = {set_fp[:16]}")
    empty = [k for k, v in fps.items() if v[1] == 0]
    if empty:
        print(f"[gate] FAIL：空表 {empty}；不发布")
        return 1

    # 4. Σ 守恒（覆盖 delay_2d + delay_shift_2d + cohort）
    cons_ok, cons_detail = _conservation_ok(conn, stage=True)
    if not cons_ok:
        print(f"[gate] FAIL：Σ 守恒 — {cons_detail}；不发布")
        return 1
    print(f"[gate] PASS：{cons_detail}")
    # 4b. P0-2 分段链守恒（分段 base 与分段 delay 基准一致；开关开时）
    if segmented:
        seg_cons_ok, seg_cons_detail = _conservation_ok_segmented(conn, stage=True, gateway='25IS110')
        if not seg_cons_ok:
            print(f"[gate] FAIL：分段 Σ 守恒 — {seg_cons_detail}；不发布")
            return 1
        print(f"[gate] PASS（分段）：{seg_cons_detail}")

    # 5. N9 原表指纹强制比对
    fp_orig_after = _2d.original_fingerprints(conn)
    n9_ok = all(fp_orig_before[k] == fp_orig_after[k] for k in fp_orig_before)
    if not n9_ok:
        print("[N9] FAIL：原表指纹变化 → 判 stale、拒发布")
        return 1
    print("[N9] PASS：原表指纹不变（零改动）")

    # 6. 治理三件套：swap 前快照已存在 live 表 + before_retrain 日志
    cur = conn.cursor()
    old_active = _2d._scalar(cur, "SELECT value FROM dss.dim_2d_meta "
                                  "WHERE key='active_set_id'") or "none"
    tag = (old_active[:19].replace("-", "") if old_active != "none" else "initial")
    snapshotted = []
    for k, name in tn_live.items():
        tname = name.split(".")[-1]
        cur.execute("SELECT to_regclass(%s)", (name,))
        if cur.fetchone()[0] is not None:
            bak = vlock.snapshot(conn, tname, tag)
            vlock.append_log(LOG_PATH, tname, _content_fp(conn, tname),
                             "before_retrain", reason, approved_by)
            snapshotted.append(bak)
    # P1-4：治理三件套扩到 7 表——stability 也快照 + before_retrain 日志
    cur.execute("SELECT to_regclass('dss.dim_model_stability')")
    if cur.fetchone()[0] is not None:
        bak = vlock.snapshot(conn, "dim_model_stability", tag)
        vlock.append_log(LOG_PATH, "dim_model_stability", _content_fp(conn, "dim_model_stability"),
                         "before_retrain", reason, approved_by)
        snapshotted.append(bak)
    if snapshotted:
        print(f"[gov] swap 前快照 {len(snapshotted)} 张 live 表 → " + ", ".join(snapshotted))
    else:
        print("[gov] 无已存在 live 表（首次发布），跳过快照")

    # cc 复审附带发现 6.1（2026-11-04）：分段表也纳入治理三件套（版本日志/快照）。
    # 编排器原只对 7 整链表 + stability 做快照/日志，5 张分段表（vol/post/seg_map/cohort_vol/post）
    # 未登记 → 学表版本锁定/重训治理缺口。segmented 时补全。
    if segmented:
        _seg_tables = list(_2d.table_names_segmented(False).values()) + \
                      list(_2d.table_names_cohort_segmented(False).values())
        for name in _seg_tables:
            tname = name.split(".")[-1]
            cur.execute("SELECT to_regclass(%s)", (name,))
            if cur.fetchone()[0] is not None:
                bak = vlock.snapshot(conn, tname, tag)
                vlock.append_log(LOG_PATH, tname, _content_fp(conn, tname),
                                 "before_retrain", reason, approved_by)
                snapshotted.append(bak)
        print(f"[gov] 分段表快照 {len(_seg_tables)} 张（纳入版本日志/快照，cc 6.1）")

    # P1-1：swap 前断言 stability stage 单 set_id（防 CREATE IF NOT EXISTS 残留混合 set_id）
    cur.execute("SELECT count(DISTINCT set_id) FROM dss.dim_model_stability_stage")
    _n_sids = cur.fetchone()[0]
    if _n_sids != 1:
        print(f"[gate] FAIL：dim_model_stability_stage 含 {_n_sids} 个 set_id（应 1）；拒发布")
        return 1

    # N2：swap 前 sanity（读 stage 表）——FAIL 则不发布（避免「已发布再 FAIL」）。
    # 旧链 6 表 sanity + 分段表 sanity（S6 站集不相交/双侧 n>=30 + S7 组合只加一次）。
    pre_checks = _2d.sanity_checks(conn, tn_stage)
    if segmented:
        pre_checks.extend(_2d.sanity_segmented(conn, _2d.table_names_segmented(True)))
    if not all(ok for _, ok, _ in pre_checks):
        print("\n== swap 前自校验（读 stage 表）==")
        for name, ok, detail in pre_checks:
            print(f"  {name} {'PASS' if ok else 'FAIL'}  {detail}")
        print("[gate] FAIL：swap 前 sanity 未过，拒发布（表/active 均未动）")
        return 1

    # 7+8. 原子交换：一个事务内 写整组 meta（非 active + set_fp + active）+ RENAME 7 表
    #      （P1-1 active 只在 swap 事务内发布；P2-1 整组 meta 与表/active 同事务原子提交，
    #       杜绝「新 meta + 旧 live」跨代混搭；UPSERT 修复首次发布 active 键缺失）
    swap_conn = psycopg2.connect(**common._dsn())
    swap_conn.autocommit = False
    try:
        sw = swap_conn.cursor()
        sw.execute("BEGIN")
        _2d._meta_rows(sw, win_start, win_end, set_id, out["whitelist"], fp_orig_before,
                       set_fp=set_fp, publish_active=True, stab_start=stab_start, stab_end=stab_end,
                       vol_win_start=(seg_out or {}).get("vol_win_start"),
                       post_win_start=(seg_out or {}).get("post_win_start"))
        for k in sorted(tn_stage):
            sw.execute(f"DROP TABLE IF EXISTS {tn_live[k]}")
            sw.execute(f"ALTER TABLE {tn_stage[k]} RENAME TO {tn_live[k].split('.')[-1]}")
        # 缺口①：稳定性表原子交换（7 表同事务，防「新 2D + 旧 stability」跨代不一致）
        sw.execute("DROP TABLE IF EXISTS dss.dim_model_stability")
        sw.execute("ALTER TABLE dss.dim_model_stability_stage RENAME TO dim_model_stability")
        # P0-2 分段表原子交换（开关开时：vol/post/seg_map/cohort_vol/post stage → live）
        if segmented:
            for k in sorted(_2d.table_names_segmented(True)):
                sw.execute(f"DROP TABLE IF EXISTS {_2d.table_names_segmented(False)[k]}")
                sw.execute(f"ALTER TABLE {_2d.table_names_segmented(True)[k]} RENAME TO {_2d.table_names_segmented(False)[k].split('.')[-1]}")
            for k in sorted(_2d.table_names_cohort_segmented(True)):
                sw.execute(f"DROP TABLE IF EXISTS {_2d.table_names_cohort_segmented(False)[k]}")
                sw.execute(f"ALTER TABLE {_2d.table_names_cohort_segmented(True)[k]} RENAME TO {_2d.table_names_cohort_segmented(False)[k].split('.')[-1]}")
        # T5：set registry 原子发布（P3 as-of 选代；旧 active 标 superseded）
        sw.execute(_2d.ddl_set_registry())
        _2d.upsert_set_registry(sw, set_id, win_start, win_end, stab_start, stab_end, set_fp)
        swap_conn.commit()
        print(f"[swap] 原子交换完成：6 张 *_2d_stage → *_2d + dim_model_stability + 整组 meta（含 active_set_id）= {set_id}")
    except Exception as e:
        swap_conn.rollback()
        print(f"[swap] FAIL：{e}；回滚，meta+表+active 均未发布（P1-1/P2-1 安全）")
        return 1
    finally:
        swap_conn.close()

    # 9. after_retrain 日志（真实表名，P2-6）；P1-4：stability 也纳入
    for k in sorted(tn_live):
        tname = tn_live[k].split(".")[-1]
        vlock.append_log(LOG_PATH, tname, _content_fp(conn, tname),
                         "after_retrain", reason, approved_by)
    vlock.append_log(LOG_PATH, "dim_model_stability", _content_fp(conn, "dim_model_stability"),
                     "after_retrain", reason, approved_by)
    # cc 6.1：分段表也纳入 after_retrain 日志
    if segmented:
        for name in (list(_2d.table_names_segmented(False).values()) +
                     list(_2d.table_names_cohort_segmented(False).values())):
            tname = name.split(".")[-1]
            vlock.append_log(LOG_PATH, tname, _content_fp(conn, tname),
                             "after_retrain", reason, approved_by)

    # 10. 交换后 sanity（对 live 表）
    checks = _2d.sanity_checks(conn, tn_live)
    # 10b. P0-2 分段表 sanity（S6 不相交 + S7 网关只在 post；开关开时）
    if segmented:
        checks.extend(_2d.sanity_segmented(conn, _2d.table_names_segmented(False)))
    conn.close()
    print("\n== 交换后自校验 ==")
    for name, ok, detail in checks:
        print(f"  {name} {'PASS' if ok else 'FAIL'}  {detail}")
    return 0 if all(ok for _, ok, _ in checks) else 1


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--win-start", default="2026-08-22")
    ap.add_argument("--win-end", default="2026-09-30")
    ap.add_argument("--stab-start", default=None,
                    help="稳定性学习窗起始（默认 2026-07-20，宽起始补样本）；缺省 = 2026-07-20")
    ap.add_argument("--stab-end", default=None,
                    help="稳定性学习窗截止（默认 = win_end，与 2D 同截止严格因果）")
    ap.add_argument("--reason", default="工单A 二维门控 7 表学习（v3.2，编排器原子交换 + 稳定性护栏）")
    ap.add_argument("--approved-by", default=None,
                    help="必填：真实批准人（治理三件套，P1-3；缺省 'user' 视为未批准拒跑）")
    ap.add_argument("--segmented", action="store_true", default=None,
                    help="分段学习开关（P0-2 接线）：学 vol/post/seg_map/cohort 分段 + 分段 delay。"
                         "缺省读环境变量 DSS_2D_LEARN_SEGMENTED（=1 开）。")
    a = ap.parse_args()
    if a.segmented is None:
        a.segmented = os.environ.get("DSS_2D_LEARN_SEGMENTED", "0") == "1"
    win_start = datetime.fromisoformat(a.win_start).replace(tzinfo=CST)
    win_end = datetime.fromisoformat(a.win_end).replace(hour=23, minute=59, second=59, tzinfo=CST)
    stab_start = datetime.fromisoformat(a.stab_start).replace(tzinfo=CST) if a.stab_start else None
    stab_end = datetime.fromisoformat(a.stab_end).replace(hour=23, minute=59, second=59, tzinfo=CST) if a.stab_end else None
    return run_pipeline(win_start, win_end, a.reason, a.approved_by, stab_start, stab_end,
                        segmented=a.segmented)


if __name__ == "__main__":
    sys.exit(main())
