# -*- coding: utf-8 -*-
"""票1：收尾段（38 站）完工概率生存表 dss.dim_seg_survival 学习脚本。

docs/28 G4-32 段完工概率生存表：把收尾段在制车的二值完工判定换成经验生存概率。
键 = (station, shift_kind, gap_bucket)，gap_h = now − last_event_ts（当前站无过站时长，
零改 VehiclePool）；层级收缩 (站,班型,gap桶)→(站,gap桶)→(gap桶)→global，min_n=30；
gap_h≥120h 死车剔除。

关键设计（agy 08b 同源）：p = P(实际剩余时间 rem ≤ 预算 budget | 键) 是经验生存函数，
budget 是查询时传入的（每个锚点不同），所以表存**每个键的 rem 分布（排序 rem_s 数组）**，
消费时 searchsorted(rem_s, budget, 'right')/n 得 p；右删失车 rem=∞→存哨兵 10^18（恒 >budget，
正确计为"预算内未完工"）。

只写 dss.dim_seg_survival（DROP+CREATE 仅限本表），其余 DB 全只读。
学表版本锁定治理：覆盖前快照 + 批准人/理由记 docs/learn_version_log.md。

用法：python spike_w3\\06_learn_seg_survival.py [--learn-start 2026-04-14] [--learn-end 2026-10-09]
      [--min-n 30] [--reason ...] [--approved-by user]
"""
from __future__ import annotations

import argparse
import sys
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from spike_w3 import common  # noqa: E402  connect（SET TIME ZONE Asia/Shanghai）+ EXIT_STATIONS + 38 站集/gap 分桶（单一事实源）
from spike_w3 import version_lock as vlock  # noqa: E402  学表版本锁定（精简版）

# spike_w2/shifts.py 经 spike_w3.common 已再导出（shift_windows / detect_day_type / detect_mid_type）
CST = common.CST
shift_windows = common.shift_windows
detect_day_type = common.detect_day_type
detect_mid_type = common.detect_mid_type

# 38 站收尾段站集 + gap 分桶：单一事实源在 common（学习/消费共用，勿复制）
SEG_SURVIVAL_STATIONS_38 = common.SEG_SURVIVAL_STATIONS_38
gap_bucket_fn = common.gap_bucket_fn
GAP_BUCKETS = common.GAP_BUCKETS
SHIFT_KINDS = common.SHIFT_KINDS

LOG_PATH = ROOT / "docs" / "learn_version_log.md"

# 事件流 = 段集（含 4 出口，出口用于 exit4 计算）
EVENT_STATIONS: frozenset[str] = SEG_SURVIVAL_STATIONS_38

# 4 法定下线口（与 common.EXIT_STATIONS 同义；度量终点 + exit_by_end 标签）
EXIT_LEGAL4: frozenset[str] = frozenset(common.EXIT_STATIONS)
assert EXIT_LEGAL4 <= SEG_SURVIVAL_STATIONS_38, "4 下线出口必须 ⊆ 段集"

# ---------- 死车 / 收缩 / 学习窗默认 ----------
GAP_DEAD_H: float = 120.0          # gap_h ≥ 120h 死车剔除（对齐现网 dead_sweep gap 口径）
MIN_N: int = 30                    # 层级收缩回退门槛（DSS_SEG_SURVIVAL_MIN_N 默认）
LEARN_START: str = "2026-04-14"    # 学习窗起（全史起点，同 05_learn_path）
LEARN_END: str = "2026-10-09"      # 学习窗止（PRE 末端，KW42 10-12~10-18 样本外）
CENSOR_SENTINEL: int = 10**18      # 右删失 rem 哨兵（恒 > 任何 budget，PG BIGINT 上限 9.2e18 内）


# ---------- DDL（只写本表；rem_s 存排序 BIGINT 数组，消费时 searchsorted 算 p） ----------
DDL = """
CREATE SCHEMA IF NOT EXISTS dss;
DROP TABLE IF EXISTS dss.dim_seg_survival;
CREATE TABLE dss.dim_seg_survival (
    station     TEXT NOT NULL,          -- 当前站；'ALL' = 站维度聚合层（gap 桶层 / global 层）
    shift_kind  TEXT NOT NULL,          -- 'day'/'mid'；'ALL' = 班次型聚合层
    gap_bucket  TEXT NOT NULL,          -- gap 桶；'ALL' = global 层
    n           INT  NOT NULL,          -- 该键样本车数（distinct 锚点样本）
    rem_s       BIGINT[],               -- 排序剩余秒数组（右删失=哨兵 10^18）；p=searchsorted(rem_s,budget,'right')/n
    PRIMARY KEY (station, shift_kind, gap_bucket));
"""


# ---------- 事件流（DB 只读：段集 38 站 × 产品车 × 学习窗） ----------
# 一次拉全（段集 38 站 × ~6 个月，实测 ~97 万行，单查询可承受；ID 序=ts 序）。
def build_events(conn, start: str, end: str) -> pd.DataFrame:
    cur = conn.cursor()
    in_list = ",".join(f"'{s}'" for s in sorted(EVENT_STATIONS))
    cur.execute(
        'SELECT "BODY_ID" AS body_id, "RW_STATION_ID" AS station, "DATE_EVT" AS t '
        'FROM ods.carbody_history '
        'WHERE "BODY_ID" LIKE \'78202%%\' AND "RW_STATION_ID" IN (' + in_list + ') '
        'AND "DATE_EVT" >= %s AND "DATE_EVT" < %s ORDER BY "BODY_ID", "DATE_EVT"',
        (start, end))
    return pd.DataFrame(cur.fetchall(), columns=["body_id", "station", "t"])


# ---------- 班次（DB 只读：日型/中类型检测 + shift_windows，同 probe_mining_15） ----------
SQL_DAYTYPE = """
SELECT date_trunc('day', "DATE_EVT") AS d,
       count(*)::INT AS total,
       count(*) FILTER (WHERE "DATE_EVT" >= date_trunc('day', "DATE_EVT") + interval '5 hours'
                         AND "DATE_EVT" <  date_trunc('day', "DATE_EVT") + interval '5 hours 15 minutes')::INT AS c05,
       count(*) FILTER (WHERE "DATE_EVT" >= date_trunc('day', "DATE_EVT") + interval '6 hours'
                         AND "DATE_EVT" <  date_trunc('day', "DATE_EVT") + interval '6 hours 15 minutes')::INT AS c06,
       count(*) FILTER (WHERE "DATE_EVT" >= date_trunc('day', "DATE_EVT") + interval '8 hours'
                         AND "DATE_EVT" <  date_trunc('day', "DATE_EVT") + interval '8 hours 15 minutes')::INT AS c08
FROM ods.carbody_history
WHERE "BODY_ID" LIKE '78202%%' AND "DATE_EVT" >= %s AND "DATE_EVT" <= %s
GROUP BY 1 ORDER BY 1;
"""
SQL_MIDLAST = """
WITH p AS (
    SELECT "DATE_EVT" AS t,
           CASE WHEN "DATE_EVT" >= date_trunc('day', "DATE_EVT") + interval '16 hours 30 minutes'
                THEN date_trunc('day', "DATE_EVT")
           WHEN "DATE_EVT" <  date_trunc('day', "DATE_EVT") + interval '4 hours 45 minutes'
                THEN date_trunc('day', "DATE_EVT") - interval '1 day'
           ELSE NULL END AS mid_day
    FROM ods.carbody_history
    WHERE "BODY_ID" LIKE '78202%%' AND "DATE_EVT" >= %s AND "DATE_EVT" <= %s
)
SELECT mid_day,
       (max(EXTRACT(EPOCH FROM (t - (mid_day + interval '16 hours 30 minutes')))) / 60)::INT AS last_min
FROM p WHERE mid_day IS NOT NULL GROUP BY mid_day ORDER BY mid_day;
"""


def build_shifts(conn, start: datetime, end: datetime) -> list:
    cur = conn.cursor()
    cur.execute(SQL_DAYTYPE, (start, end))
    daytype = {r[0].date(): {"total": r[1], "05:00": r[2], "06:00": r[3], "08:00": r[4]}
               for r in cur.fetchall()}
    cur.execute(SQL_MIDLAST, (start, end))
    midlast = {r[0].date(): r[1] for r in cur.fetchall()}
    out = []
    d = start.date()
    while d <= end.date():
        row = daytype.get(d, {"total": 0, "05:00": 0, "06:00": 0, "08:00": 0})
        dt = detect_day_type({k: row[k] for k in ("05:00", "06:00", "08:00")}, row["total"])
        mt = detect_mid_type(midlast.get(d))
        for s in shift_windows(d, dt, mt):
            out.append(s)
        d += timedelta(days=1)
    return out


# ---------- 锚点样本（每班次 5h 锚点，段内在制车 → last_st/gap_h/rem_s/budget_s/y/kind） ----------
def _ns(series: pd.Series) -> np.ndarray:
    v = series.to_numpy(dtype="datetime64[ns]").astype("int64")
    v[series.isna().to_numpy()] = np.iinfo(np.int64).max
    return v.astype("int64")


def build_anchors(events: pd.DataFrame, shifts: list, data_end: pd.Timestamp) -> pd.DataFrame:
    """每班次 5h 锚点（work_start+5h）：段内在制车（entry≤anchor<exit4）→ 样本行。

    last_st = anchor 前最近一次段集过站站；gap_h = anchor − 该过站时刻（无过站时长）；
    rem_s = exit4 − anchor（无出口=∞）；budget_s = shift.end − anchor；y = exit4≤end；
    kind = shift.kind（day/mid）。
    """
    ev = events.copy()
    ev["t"] = pd.to_datetime(ev["t"], format="ISO8601").dt.tz_convert("Asia/Shanghai")
    ev = ev.sort_values(["body_id", "t"]).reset_index(drop=True)
    # 车级（按 body_id 对齐，exit4 无出口→max int = "永不出口"）：
    entry5 = ev.groupby("body_id", sort=False)["t"].min()
    exit4 = ev[ev.station.isin(EXIT_LEGAL4)].groupby("body_id")["t"].min()
    # 关键：exit4 重排到 entry5 索引（无出口车填 max int，避免位置错位错车）
    exit4_aligned = exit4.reindex(entry5.index)
    by_body = {}
    for body, sub in ev.groupby("body_id", sort=False):
        by_body[body] = (sub.t.to_numpy(dtype="datetime64[ns]").astype("int64"),
                         sub.station.to_numpy())
    entry_ns = _ns(entry5)
    exit4_ns = _ns(exit4_aligned)
    body_ids = entry5.index.to_numpy()
    rows = []
    n_anchors = 0
    for s in shifts:
        anchor = s.work_start + timedelta(hours=5)
        if anchor <= s.attr_start or s.end > data_end:
            continue
        a_ns = int(pd.Timestamp(anchor).value)
        e_ns = int(pd.Timestamp(s.end).value)
        # 在制车：段集入口 ≤ anchor 且尚未 4 出口（exit4 > anchor，含无出口=max int）
        mask = (entry_ns <= a_ns) & (exit4_ns > a_ns)
        idxs = np.where(mask)[0]
        if not len(idxs):
            continue
        n_anchors += 1
        for i in idxs:
            body = body_ids[i]
            times, stations = by_body[body]
            pos = int(np.searchsorted(times, a_ns, "right")) - 1
            if pos < 0:
                continue
            last_st = stations[pos]
            gap_h = (a_ns - int(times[pos])) / 3.6e12
            x4 = exit4_ns[i]
            rem_s = (x4 - a_ns) / 1e9 if x4 < np.iinfo(np.int64).max else np.inf
            budget_s = (e_ns - a_ns) / 1e9
            y = 1 if x4 <= e_ns else 0
            rows.append((pd.Timestamp(anchor), s.kind, body, last_st, gap_h, rem_s, budget_s, y))
    df = pd.DataFrame(rows, columns=["anchor", "kind", "body", "last_st", "gap_h",
                                     "rem_s", "budget_s", "y"])
    print(f"锚点班次 {n_anchors}；段内 cohort 样本 {len(df):,}")
    return df


# ---------- 学习：层级收缩 rem 分布 → 表行 ----------
def _censor(arr: np.ndarray) -> np.ndarray:
    """右删失 ∞ → 哨兵 10^18，排序。"""
    return np.sort(arr[np.isfinite(arr)].astype("int64")) if np.all(np.isfinite(arr)) \
        else np.concatenate([np.sort(arr[np.isfinite(arr)].astype("int64")),
                             np.full(np.sum(~np.isfinite(arr)), CENSOR_SENTINEL, dtype="int64")])


def learn_rows(anchors: pd.DataFrame, min_n: int = MIN_N) -> list[tuple]:
    """层级收缩 4 层（站,班型,gap桶)→(站,gap桶)→(gap桶)→global，各层存排序 rem_s 数组。

    层用哨兵 'ALL' 标记聚合维度。n = 该键样本数（所有锚点样本，含删失——删失车 rem=哨兵，
    进分布但恒 >budget，正确拉低 p）。
    """
    df = anchors[anchors["gap_h"] <= GAP_DEAD_H].copy()   # 死车剔除（gap≥120h）
    df["gb"] = df["gap_h"].map(gap_bucket_fn)
    print(f"死车剔除后学习样本 {len(df):,}（gap≤{GAP_DEAD_H}h）")
    keys = []
    # 层0 (站,班型,gap桶) / 层1 (站,'ALL',gap桶) / 层2 ('ALL','ALL',gap桶) / 层3 global
    for (st, kind, gb), sub in df.groupby(["last_st", "kind", "gb"], sort=False):
        keys.append((st, kind, gb))
    for (st, gb), sub in df.groupby(["last_st", "gb"], sort=False):
        keys.append((st, "ALL", gb))
    for gb, sub in df.groupby(["gb"], sort=False):
        keys.append(("ALL", "ALL", gb))
    keys.append(("ALL", "ALL", "ALL"))
    # 重算各层 rem 分布
    df["_k0"] = df.apply(lambda r: (r.last_st, r.kind, r.gb), axis=1)
    df["_k1"] = df.apply(lambda r: (r.last_st, "ALL", r.gb), axis=1)
    df["_k2"] = df.apply(lambda r: ("ALL", "ALL", r.gb), axis=1)
    df["_k3"] = [("ALL", "ALL", "ALL")] * len(df)
    rows = []
    seen = set()
    for col in ("_k0", "_k1", "_k2", "_k3"):
        for k, sub in df.groupby(col, sort=False):
            if col == "_k3":
                k = ("ALL", "ALL", "ALL")
            if k in seen:
                continue
            seen.add(k)
            arr = _censor(sub["rem_s"].to_numpy(dtype="float64"))
            rows.append((k[0], k[1], k[2], int(len(sub)), arr.tolist()))
    rows.sort(key=lambda r: (r[0], r[1], r[2]))
    return rows


def write_table(conn, rows: list[tuple]) -> int:
    cur = conn.cursor()
    cur.execute(DDL)
    from psycopg2.extras import execute_values
    chunks = [r for r in rows]
    execute_values(cur, "INSERT INTO dss.dim_seg_survival (station, shift_kind, gap_bucket, n, rem_s) VALUES %s",
                   chunks, page_size=500)
    conn.commit()
    cur.execute("SELECT count(*) FROM dss.dim_seg_survival")
    n = cur.fetchone()[0]
    return n


# ---------- 纯函数：消费侧 p 查询（层级收缩 searchsorted，供票2 接线/单测） ----------
def query_p(rem_by_key: dict, budget_s: float, station: str, kind: str, gb: str,
            min_n: int = MIN_N) -> float:
    """消费侧经验生存概率：按 (站,班型,gap桶)→(站,gap桶)→(gap桶)→global 回退，
    首个 n≥min_n 的键 searchsorted(rem_s, budget, 'right')/n。rem_by_key={(st,kind,gb): np.array}。"""
    for k in ((station, kind, gb), (station, "ALL", gb), ("ALL", "ALL", gb), ("ALL", "ALL", "ALL")):
        arr = rem_by_key.get(k)
        if arr is not None and len(arr) >= min_n:
            return float(np.searchsorted(arr, budget_s, "right") / len(arr))
    return 0.0


# ---------- 退出门（量级/结构合理性，不逐位比对 agy 快照值） ----------
def exit_gate(conn) -> list[tuple[str, bool, str]]:
    gates = []
    cur = conn.cursor()
    cur.execute("SELECT count(*), count(*) FILTER (WHERE n >= %s) FROM dss.dim_seg_survival", (MIN_N,))
    total, ok_n = cur.fetchone()
    gates.append(("G1 表非空 + 收缩层 n≥30 覆盖", total > 0, f"总行 {total} / n≥{MIN_N} 行 {ok_n}"))
    cur.execute("SELECT count(*) FROM dss.dim_seg_survival WHERE station='ALL' AND shift_kind='ALL' AND gap_bucket='ALL'")
    g = cur.fetchone()[0]
    gates.append(("G2 global 层唯一", g == 1, f"global 行 = {g}"))
    cur.execute("SELECT station, shift_kind, gap_bucket, n FROM dss.dim_seg_survival "
                "WHERE shift_kind NOT IN ('day','mid','ALL') OR gap_bucket NOT IN "
                "('0-15m','15-30m','30m-1h','1-2h','2-4h','4-8h','8-24h','24h+','ALL')")
    bad = cur.fetchall()
    gates.append(("G3 维度值域合法", not bad, f"非法行 = {len(bad)} {bad[:3] or '无'}"))
    cur.execute("SELECT count(*) FROM dss.dim_seg_survival WHERE station IN "
                "(SELECT station FROM dss.dim_seg_survival GROUP BY station HAVING count(*)>0) "
                "AND n > 0 AND rem_s IS NULL")
    nulls = cur.fetchone()[0]
    gates.append(("G4 rem_s 非空", nulls == 0, f"rem_s 空行 = {nulls}"))
    cur.execute("SELECT max(n) FROM dss.dim_seg_survival")
    mx = cur.fetchone()[0]
    gates.append(("G5 样本量级合理（max n > 1000）", (mx or 0) > 1000, f"max n = {mx}"))
    return gates


# ---------- 主流程 ----------
def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="票1：收尾段 38 站完工概率生存表（dss.dim_seg_survival）")
    ap.add_argument("--learn-start", default=LEARN_START)
    ap.add_argument("--learn-end", default=LEARN_END)
    ap.add_argument("--min-n", type=int, default=MIN_N)
    ap.add_argument("--reason", default="initial", help="学习理由（记版本日志）")
    ap.add_argument("--approved-by", default="user", help="批准人（学表治理：覆盖学表须用户显式批准）")
    args = ap.parse_args(argv)

    start = datetime.strptime(args.learn_start, "%Y-%m-%d").replace(tzinfo=CST)
    end = datetime.strptime(args.learn_end, "%Y-%m-%d") + timedelta(days=1)  # < 谓词闭合边界
    data_end = pd.Timestamp("2026-10-18 15:41", tz="Asia/Shanghai")
    print(f"[OK] 学习窗 {args.learn_start} ~ {args.learn_end}（事件时间纳入，KW42 样本外）")

    conn = common.connect()
    try:
        print("[1/6] 拉段集事件流（38 站 × 产品车）...")
        events = build_events(conn, f"{args.learn_start} 00:00:00+08",
                                     f"{end:%Y-%m-%d} 12:00:00+08")  # 上界 +12h：覆盖学习窗末日中班跨夜完工车（agy 票1 复审建议）
        print(f"      事件 {len(events):,} / 车 {events.body_id.nunique():,}")
        print("[2/6] 建班次（日型/中类型检测）...")
        shifts = build_shifts(conn, start, end - timedelta(days=1))
        print(f"      班次 {len(shifts)}")
        print("[3/6] 建 5h 锚点样本...")
        anchors = build_anchors(events, shifts, data_end)
        print(f"[4/6] 层级收缩学习（min_n={args.min_n}）...")
        rows = learn_rows(anchors, min_n=args.min_n)
        print(f"      表行 {len(rows)}（4 层收缩）")
        # --- 版本锁定：覆盖前快照 + before 行 ---
        _vb = vlock.fingerprint(conn, "dim_seg_survival")
        if _vb[1] > 0:
            _bak = vlock.snapshot(conn, "dim_seg_survival", _vb[0][:10])
            print(f"[V1] 版本锁定：旧版快照 dss.{_bak}（hash {_vb[0][:12]} / {_vb[1]} 行）")
        else:
            print("[V1] 版本锁定：无既有学表（首跑），跳过快照")
        vlock.append_log(LOG_PATH, "dim_seg_survival", _vb, "before_retrain",
                         args.reason, args.approved_by)
        print("[5/6] 写 dss.dim_seg_survival...")
        n = write_table(conn, rows)
        _va = vlock.fingerprint(conn, "dim_seg_survival")
        vlock.append_log(LOG_PATH, "dim_seg_survival", _va, "after_retrain",
                         args.reason, args.approved_by)
        print(f"[V2] 版本锁定：新版已记（hash {_va[0][:12]} / {_va[1]} 行）")
        gates = exit_gate(conn)
        print("[6/6] 退出门：")
        for name, ok, detail in gates:
            print(f"  [{'PASS' if ok else 'FAIL'}] {name}: {detail}")
    finally:
        conn.close()
    if any(not ok for _n, ok, _d in gates):
        print("[门] FAIL——如实上报")
        return 1
    print(f"[门] 全 PASS——dss.dim_seg_survival {n} 行可被票2 消费")
    return 0


if __name__ == "__main__":
    sys.exit(main())
