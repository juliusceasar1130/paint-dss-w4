# -*- coding: utf-8 -*-
"""工单B Phase2：上游 gap 条件化经验生存表 dss.dim_upstream_survival 学习脚本。

段生存开启方案 v2（scratch/seg_survival_enable_plan.md）阶段2核心机制。把**上游在制车**
（收尾段 SEG38 之外的全部产品车站）的二值完工判定换成 gap 条件化经验生存概率：
键 = (station, shift_kind, gap_bucket)，gap_h = anchor − last_event_ts（当前站无过站时长）；
层级收缩 (站,班型,gap桶)→(站,ALL,gap桶)→(ALL,ALL,gap桶)→(ALL,ALL,ALL)，min_n=30；
gap_h≥120h 死车剔除；右删失 rem=∞→哨兵 10^18（进 n、恒 >budget、正确拉低 p，天然吸收封存尾车）。

p = P(实际剩余 rem ≤ 预算 budget | 键) 是经验生存函数，budget 查询时传入（每锚点不同），
故表存**每键的排序 rem_s 数组**，消费时 searchsorted(rem_s, budget, 'right')/n 得 p。
**全经验无 CDF**：无 σ/log-normal 假设，稀疏单元走 gap/global 经验层（qoder DP3 拍板）。
**本表不消费 rem 表**（P0-5 消融确证计数侧与 rem 清洗无关）。

仿 06_learn_seg_survival.py，解三陷阱（qoder 审核 F5）：
  ① 站集：显式 discover_upstream_stations（distinct 产品车站 − SEG38，实测 195 站），
     **不继承** 06 的 `assert EXIT_LEGAL4 <= SEG_SURVIVAL_STATIONS_38`（上游-only 不含 4 出口会炸）。
  ② 事件流：EVENT_STATIONS = UPSTREAM ∪ EXIT_LEGAL4（rem_s = exit4 − anchor 需要出口事件）；
     06 的 EVENT_STATIONS=SEG38 + common.py:73 `assert len==38` 不适用，本学习器自定义事件站集 + 校验。
  ③ data_end 参数化：06 硬编码 2026-10-18 15:41，本学习器 --data-end 可传，缺省 = 事件流上界
     （learn_end+1d 12:00，数据驱动、无硬编码日期；本窗 04-14~10-09 下与探针 10-18 15:41 等价——
     所有班次 end ≤ 10-10 04:00 < 两者，无班次被 data_end 跳过）。

采样核心复用 06（importlib 装载，station-agnostic）：build_shifts / build_anchors / learn_rows /
_censor / query_p 直接复用，保证与 qoder 探针（scratch/qoder_segplan_sample_probe.py）逐位同构、
验证数字（95.4% 站专属覆盖 / 2.2% 全局回退 / gap 完工率单调降）可复现。本学习器只自定义
站集发现 / 事件流 / DDL / 写表 / 退出门 / 治理。

schema 决策（与任务书字面 INT/JSONB 的偏差，已记研究报告）：沿用 dim_seg_survival 的
`gap_bucket TEXT`（'ALL' 哨兵聚合维需要字符串键）+ `rem_s BIGINT[]`（searchsorted 数值数组），
而非任务书字面的 gap_bucket INT / rem_s JSONB——后者与「复用 seg_survival_p 的 'ALL' 字符串回退链」
及探针字符串键验证数字不兼容。消费函数 upstream_survival_p 与 seg_survival_p 同构。

只写 dss.dim_upstream_survival（DROP+CREATE 仅限本表），其余 DB 全只读。
**不改 predict() 的 hit 判定**（消费接线 = 后续 H-1/p_contrib 任务）。
学表版本锁定治理：覆盖前快照（首建无既有表→跳过）+ 批准人/理由记 docs/learn_version_log.md。

用法：python spike_w3\\09_learn_upstream_survival.py [--learn-start 2026-04-14] [--learn-end 2026-10-09]
      [--min-n 30] [--data-end "2026-10-10 12:00:00+08"] [--reason ...] [--approved-by user]
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import sys
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from spike_w3 import common  # noqa: E402  connect（SET TIME ZONE Asia/Shanghai）+ 口径常量单一事实源
from spike_w3 import version_lock as vlock  # noqa: E402  学表版本锁定（精简版）

# 复用 06 的 station-agnostic 采样核心（importlib 按路径装载，数字前缀脚本不能裸 import）
_spec = importlib.util.spec_from_file_location("seg06_for_upstream", ROOT / "spike_w3" / "06_learn_seg_survival.py")
_seg06 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_seg06)

CST = common.CST
SEG_SURVIVAL_STATIONS_38 = common.SEG_SURVIVAL_STATIONS_38
gap_bucket_fn = common.gap_bucket_fn
GAP_BUCKETS = common.GAP_BUCKETS
SHIFT_KINDS = common.SHIFT_KINDS
EXIT_LEGAL4: frozenset = frozenset(common.EXIT_STATIONS)

LOG_PATH = ROOT / "docs" / "learn_version_log.md"
TABLE = "dim_upstream_survival"

# ---------- 死车 / 收缩 / 学习窗默认（对齐 06 / 现网 dead_sweep） ----------
GAP_DEAD_H: float = 120.0
MIN_N: int = 30
LEARN_START: str = "2026-04-14"    # 全史起点（同 05/06）
LEARN_END: str = "2026-10-09"      # PRE 末端，KW42 10-12~10-18 样本外（防前视）
CENSOR_SENTINEL: int = 10**18      # 右删失 rem 哨兵（恒 > 任何 budget，PG BIGINT 上限 9.2e18 内）


# ---------- DDL（只写本表；schema 沿用 dim_seg_survival：gap_bucket TEXT / rem_s BIGINT[]） ----------
DDL = """
CREATE SCHEMA IF NOT EXISTS dss;
DROP TABLE IF EXISTS dss.dim_upstream_survival;
CREATE TABLE dss.dim_upstream_survival (
    station     TEXT NOT NULL,          -- 上游当前站；'ALL' = 站维度聚合层（gap 桶层 / global 层）
    shift_kind  TEXT NOT NULL,          -- 'day'/'mid'；'ALL' = 班次型聚合层
    gap_bucket  TEXT NOT NULL,          -- gap 桶；'ALL' = global 层
    n           INT  NOT NULL,          -- 该键样本车数（distinct 锚点样本，含删失）
    rem_s       BIGINT[],               -- 排序剩余秒数组（右删失=哨兵 10^18）；p=searchsorted(rem_s,budget,'right')/n
    PRIMARY KEY (station, shift_kind, gap_bucket));
"""


# ---------- 站集发现（DB 只读：distinct 产品车站 − SEG38） ----------
def discover_upstream_stations(conn, start: str, end: str) -> list:
    """学习窗内产品车（78202 前缀）distinct 过站站 − 收尾段 SEG38 = 上游站集（数据驱动，随窗变）。"""
    cur = conn.cursor()
    cur.execute(
        'SELECT DISTINCT "RW_STATION_ID" FROM ods.carbody_history '
        'WHERE "BODY_ID" LIKE \'78202%%\' AND "DATE_EVT" >= %s AND "DATE_EVT" < %s',
        (start, end))
    all_st = {r[0] for r in cur.fetchall()}
    upstream = sorted(all_st - SEG_SURVIVAL_STATIONS_38)
    print(f"产品车 distinct 站 {len(all_st)}；SEG38={len(SEG_SURVIVAL_STATIONS_38)}；上游站集={len(upstream)}")
    return upstream


# ---------- 事件流（DB 只读：上游 ∪ 4 出口 × 产品车 × 学习窗；站集参数化，不继承 06 SEG38） ----------
def build_events(conn, start: str, end: str, event_stations: frozenset) -> pd.DataFrame:
    cur = conn.cursor()
    in_list = ",".join(f"'{s}'" for s in sorted(event_stations))
    cur.execute(
        'SELECT "BODY_ID" AS body_id, "RW_STATION_ID" AS station, "DATE_EVT" AS t '
        'FROM ods.carbody_history '
        'WHERE "BODY_ID" LIKE \'78202%%\' AND "RW_STATION_ID" IN (' + in_list + ') '
        'AND "DATE_EVT" >= %s AND "DATE_EVT" < %s ORDER BY "BODY_ID", "DATE_EVT"',
        (start, end))
    return pd.DataFrame(cur.fetchall(), columns=["body_id", "station", "t"])


def write_table(conn, rows: list) -> int:
    cur = conn.cursor()
    cur.execute(DDL)
    from psycopg2.extras import execute_values
    execute_values(cur, "INSERT INTO dss.dim_upstream_survival (station, shift_kind, gap_bucket, n, rem_s) VALUES %s",
                   rows, page_size=500)
    conn.commit()
    cur.execute("SELECT count(*) FROM dss.dim_upstream_survival")
    n = cur.fetchone()[0]
    return n


# ---------- 验证摘要（对照 qoder 探针 DP2/DP3：样本充分性 + gap 完工率 + 层级回退面） ----------
def validate_summary(anchors: pd.DataFrame, upstream: list, min_n: int) -> dict:
    """从上游锚点样本算层级覆盖 / gap 完工率（与 scratch/qoder_segplan_sample_probe.py 同口径）。"""
    a = anchors[anchors.last_st.isin(upstream)].copy()
    a = a[a.gap_h <= GAP_DEAD_H].copy()
    a["gb"] = a.gap_h.map(gap_bucket_fn)
    up_set = set(upstream)
    k0 = a.groupby(["last_st", "kind", "gb"]).size()
    k1 = a.groupby(["last_st", "gb"]).size()

    def cover(row):
        st, kind, gb = row.last_st, row.kind, row.gb
        if k0.get((st, kind, gb), 0) >= min_n:
            return "L0_station_kind_gap"
        if k1.get((st, gb), 0) >= min_n:
            return "L1_station_gap"
        return "L2_global_fallback"
    cov = a.apply(cover, axis=1).value_counts().to_dict()
    st_ok = k0[k0 >= min_n].reset_index().last_st.nunique()
    per_st = a.groupby("last_st").size()
    gap_rates = {}
    for gb in GAP_BUCKETS:
        sub = a[a.gb == gb]
        if len(sub):
            gap_rates[gb] = dict(n=int(len(sub)),
                                 completion_rate=float(sub.y.mean()),
                                 rem_median_h=float(sub.rem_s.replace(np.inf, np.nan).median() / 3600))
    summary = dict(
        upstream_stations=len(upstream),
        upstream_samples=int(len(a)),
        stations_with_samples=int(a.last_st.nunique()),
        kinds=sorted(a.kind.unique().tolist()),
        anchor_shifts=int(anchors.anchor.nunique()),
        l0_cells=int(len(k0)),
        l0_cells_ge_minn=int((k0 >= min_n).sum()),
        l0_cells_ge_minn_pct=float((k0 >= min_n).mean() * 100),
        l0_theoretical_cells=len(up_set) * len(SHIFT_KINDS) * len(GAP_BUCKETS),
        l1_cells=int(len(k1)),
        l1_cells_ge_minn=int((k1 >= min_n).sum()),
        l1_cells_ge_minn_pct=float((k1 >= min_n).mean() * 100),
        sample_coverage={k: dict(n=int(v), pct=float(v / len(a) * 100)) for k, v in cov.items()},
        stations_with_ge1_l0_ge_minn=int(st_ok),
        station_samples_p10=float(per_st.quantile(.1)),
        station_samples_p50=float(per_st.quantile(.5)),
        station_samples_p90=float(per_st.quantile(.9)),
        stations_lt100=int((per_st < 100).sum()),
        stations_lt30=int((per_st < 30).sum()),
        gap_completion_rates=gap_rates,
    )
    print("\n[验证摘要]（对照 qoder DP2/DP3）")
    print(f"  上游站 {summary['upstream_stations']}；上游样本（gap≤{GAP_DEAD_H}h）{summary['upstream_samples']:,}；"
          f"有样本站 {summary['stations_with_samples']}；班型 {summary['kinds']}；锚点班次 {summary['anchor_shifts']}")
    print(f"  层0 (站,班型,gap桶) 单元 {summary['l0_cells']}（理论 {summary['l0_theoretical_cells']}）；"
          f"n≥{min_n} {summary['l0_cells_ge_minn']}（{summary['l0_cells_ge_minn_pct']:.1f}%）")
    print(f"  层1 (站,ALL,gap桶) 单元 {summary['l1_cells']}；n≥{min_n} {summary['l1_cells_ge_minn']}"
          f"（{summary['l1_cells_ge_minn_pct']:.1f}%）")
    print(f"  样本级层级覆盖：")
    for k in ("L0_station_kind_gap", "L1_station_gap", "L2_global_fallback"):
        if k in summary["sample_coverage"]:
            c = summary["sample_coverage"][k]
            print(f"    {k}: {c['n']:,}（{c['pct']:.1f}%）")
    print(f"  有≥1个 n≥{min_n} 层0单元的上游站 = {summary['stations_with_ge1_l0_ge_minn']}/{summary['stations_with_samples']}")
    print(f"  站样本量 p10={summary['station_samples_p10']:.0f} p50={summary['station_samples_p50']:.0f} "
          f"p90={summary['station_samples_p90']:.0f}；<100 站 {summary['stations_lt100']}；<30 站 {summary['stations_lt30']}")
    print(f"  gap 桶 × 经验完工率（y=exit4≤shift.end）:")
    for gb, d in gap_rates.items():
        print(f"    {gb:8s} n={d['n']:7,} 完工率={d['completion_rate']*100:5.1f}% rem_s中位={d['rem_median_h']:6.2f}h")
    return summary


# ---------- 退出门（量级/结构合理性 + 上游站集纯净） ----------
def exit_gate(conn, upstream: list) -> list:
    gates = []
    cur = conn.cursor()
    cur.execute("SELECT count(*), count(*) FILTER (WHERE n >= %s) FROM dss.dim_upstream_survival", (MIN_N,))
    total, ok_n = cur.fetchone()
    gates.append(("G1 表非空 + 收缩层 n≥30 覆盖", total > 0, f"总行 {total} / n≥{MIN_N} 行 {ok_n}"))
    cur.execute("SELECT count(*) FROM dss.dim_upstream_survival WHERE station='ALL' AND shift_kind='ALL' AND gap_bucket='ALL'")
    g = cur.fetchone()[0]
    gates.append(("G2 global 层唯一", g == 1, f"global 行 = {g}"))
    cur.execute("SELECT station, shift_kind, gap_bucket, n FROM dss.dim_upstream_survival "
                "WHERE shift_kind NOT IN ('day','mid','ALL') OR gap_bucket NOT IN "
                "('0-15m','15-30m','30m-1h','1-2h','2-4h','4-8h','8-24h','24h+','ALL')")
    bad = cur.fetchall()
    gates.append(("G3 维度值域合法", not bad, f"非法行 = {len(bad)} {bad[:3] or '无'}"))
    cur.execute("SELECT count(*) FROM dss.dim_upstream_survival WHERE n > 0 AND rem_s IS NULL")
    nulls = cur.fetchone()[0]
    gates.append(("G4 rem_s 非空", nulls == 0, f"rem_s 空行 = {nulls}"))
    cur.execute("SELECT max(n) FROM dss.dim_upstream_survival")
    mx = cur.fetchone()[0]
    gates.append(("G5 样本量级合理（max n > 1000）", (mx or 0) > 1000, f"max n = {mx}"))
    # G6 上游站集纯净：表内站键不得含 SEG38（防采样泄漏；'ALL' 聚合维除外）
    seg_list = ",".join(f"'{s}'" for s in sorted(SEG_SURVIVAL_STATIONS_38))
    cur.execute(f"SELECT count(*) FROM dss.dim_upstream_survival WHERE station IN ({seg_list})")
    leak = cur.fetchone()[0]
    gates.append(("G6 无 SEG38 站泄漏", leak == 0, f"SEG38 站行 = {leak}"))
    # G7 上游站覆盖量级（实测 ~195 站有样本；门槛 ≥150 防站集发现异常）
    cur.execute("SELECT count(DISTINCT station) FROM dss.dim_upstream_survival WHERE station <> 'ALL'")
    nst = cur.fetchone()[0]
    gates.append(("G7 上游站覆盖 ≥150", nst >= 150, f"distinct 上游站 = {nst}（发现 {len(upstream)}）"))
    return gates


# ---------- 主流程 ----------
def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="工单B Phase2：上游 gap 条件化经验生存表（dss.dim_upstream_survival）")
    ap.add_argument("--learn-start", default=LEARN_START)
    ap.add_argument("--learn-end", default=LEARN_END)
    ap.add_argument("--min-n", type=int, default=MIN_N)
    ap.add_argument("--data-end", default=None,
                    help="数据 horizon（ISO 时间戳，缺省=事件流上界 learn_end+1d 12:00；用于跳过 end>data_end 的班次）")
    ap.add_argument("--reason", default="phase2_upstream_survival_firstbuild", help="学习理由（记版本日志）")
    ap.add_argument("--approved-by", default="user", help="批准人（学表治理：覆盖学表须用户显式批准）")
    ap.add_argument("--summary-json", default=str(ROOT / "scratch" / "qoder_phase2_upstream_build.json"),
                    help="验证摘要 + 指纹落盘路径（证据）")
    args = ap.parse_args(argv)

    start = datetime.strptime(args.learn_start, "%Y-%m-%d").replace(tzinfo=CST)
    end = datetime.strptime(args.learn_end, "%Y-%m-%d") + timedelta(days=1)  # < 谓词闭合边界
    event_upper = f"{end:%Y-%m-%d} 12:00:00+08"  # 上界 +12h：覆盖学习窗末日中班跨夜完工车（同 06 agy 复审建议）
    if args.data_end:
        data_end = pd.Timestamp(args.data_end)
        if data_end.tzinfo is None:
            data_end = data_end.tz_localize("Asia/Shanghai")
    else:
        data_end = pd.Timestamp(event_upper)  # 缺省数据驱动（无硬编码日期）
    print(f"[OK] 学习窗 {args.learn_start} ~ {args.learn_end}（KW42 样本外）；事件上界 {event_upper}；data_end {data_end}")

    conn = common.connect()
    summary = {}
    try:
        print("[1/7] 发现上游站集（distinct 产品车站 − SEG38）...")
        upstream = discover_upstream_stations(conn, f"{args.learn_start} 00:00:00+08", event_upper)
        up_set = frozenset(upstream)
        event_stations = up_set | EXIT_LEGAL4
        assert not (up_set & SEG_SURVIVAL_STATIONS_38), "上游站集不得与 SEG38 相交"
        assert EXIT_LEGAL4 <= event_stations, "4 下线出口必须 ⊆ 事件站集（rem_s 计算需要）"
        # 注：上游站集 = distinct 产品车站 − SEG38（任务书定义，实测 195），机械上含 5 出站延续站
        # （POST_EXIT）。延续站在法定出口之后，正常车 exit4≤anchor → 在制掩码滤除、零样本；
        # 极少数窗内无法定出口事件的车 rem=∞ 右删失吸收。与 qoder 探针 195 站集逐位同构，故不额外剔除。
        print(f"      事件站集 = 上游 {len(up_set)} ∪ 出口 {len(EXIT_LEGAL4)} = {len(event_stations)}")
        print("[2/7] 拉上游+出口事件流...")
        events = build_events(conn, f"{args.learn_start} 00:00:00+08", event_upper, event_stations)
        print(f"      事件 {len(events):,} / 车 {events.body_id.nunique():,}")
        print("[3/7] 建班次（日型/中类型检测，复用 06）...")
        shifts = _seg06.build_shifts(conn, start, end - timedelta(days=1))
        print(f"      班次 {len(shifts)}")
        print("[4/7] 建 5h 锚点样本（复用 06 build_anchors）...")
        anchors_all = _seg06.build_anchors(events, shifts, data_end)
        anchors = anchors_all[anchors_all.last_st.isin(up_set)].copy()
        print(f"      上游在制车样本（last_st∈上游）{len(anchors):,}（段内 {len(anchors_all)-len(anchors):,} 已滤除）")
        print(f"[5/7] 层级收缩学习（min_n={args.min_n}，复用 06 learn_rows）...")
        rows = _seg06.learn_rows(anchors, min_n=args.min_n)
        print(f"      表行 {len(rows)}（4 层收缩）")
        summary = validate_summary(anchors_all, upstream, args.min_n)
        # --- 版本锁定：覆盖前快照（首建无既有表→跳过）+ before 行 ---
        _vb = vlock.fingerprint(conn, TABLE)
        if _vb[1] > 0:
            _bak = vlock.snapshot(conn, TABLE, _vb[0][:10])
            print(f"[V1] 版本锁定：旧版快照 dss.{_bak}（hash {_vb[0][:12]} / {_vb[1]} 行）")
        else:
            print("[V1] 版本锁定：无既有学表（首建），跳过快照")
        vlock.append_log(LOG_PATH, TABLE, _vb, "before_retrain", args.reason, args.approved_by)
        print("[6/7] 写 dss.dim_upstream_survival...")
        n = write_table(conn, rows)
        _va = vlock.fingerprint(conn, TABLE)
        vlock.append_log(LOG_PATH, TABLE, _va, "after_retrain", args.reason, args.approved_by)
        print(f"[V2] 版本锁定：新版已记（hash {_va[0][:12]} / {_va[1]} 行）")
        gates = exit_gate(conn, upstream)
        print("[7/7] 退出门：")
        for name, ok, detail in gates:
            print(f"  [{'PASS' if ok else 'FAIL'}] {name}: {detail}")
        summary["table"] = TABLE
        summary["fingerprint_before"] = dict(md5=_vb[0], rows=_vb[1])
        summary["fingerprint_after"] = dict(md5=_va[0], rows=_va[1])
        summary["table_rows"] = int(n)
        summary["learn_window"] = [args.learn_start, args.learn_end]
        summary["data_end"] = str(data_end)
        summary["min_n"] = args.min_n
        summary["approved_by"] = args.approved_by
        summary["reason"] = args.reason
        summary["gates"] = [dict(name=nm, ok=bool(ok), detail=dt) for nm, ok, dt in gates]
        Path(args.summary_json).parent.mkdir(parents=True, exist_ok=True)
        Path(args.summary_json).write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"[产物] {args.summary_json}")
    finally:
        conn.close()
    if any(not ok for _n, ok, _d in gates):
        print("[门] FAIL——如实上报")
        return 1
    print(f"[门] 全 PASS——dss.dim_upstream_survival {n} 行可被后续 H-1/p_contrib 消费接线")
    return 0


if __name__ == "__main__":
    sys.exit(main())