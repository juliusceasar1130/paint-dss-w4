# -*- coding: utf-8 -*-
"""W6-T1.3 Layer 1 — 单元局部观测特征（纯函数 + DB 只读 loader）。

每单元滑窗特征（v5.1 §2.2）：source_mix / in_rate / out_rate / net_flow / stock_delta /
wip·active_wip·frozen_wip / age_p50·p90 / rework_share·production_share·blacktop_share·as_share /
booth_dwell·oven_dwell（单跳口径）/ hub_cross_flow。

唯一口径 share（B2/C5，§5.2-1）：065 入口、prev∈{该线015,该线120}、事件级、'-' 排除、
AS cohort（回溯该线 015 prev∈12IS575，按线非全局）分子分母同剔。
rework_share=f1/(f0+f1)；production_share=f0/(f0+f1+f2)；blacktop_share=f2/(f0+f1+f2)；
as_share 单列。**share 非分区、不可相加（C6）**。rework_flag_share 是 rework_share 别名（P1-8）。

单跳驻留（§2.3）：进站→同车下一事件（next_st≠st）。DB loader 用全车序列 LEAD（离线 ≤t_now
已完成驻留，非在线未来标签；与 EVENT_SELECT_SQL 的 LAG-prev 在线规范化分开）。纯函数版用传入
事件集的下一事件（喷烘链站皆在监测集内时与全序列一致）。

零未来：所有特征只用 ≤t_now 事件；尾随窗；wip/age 用 last_event≤t_now 推"仍在站"=状态估计。
"""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Optional

from .line_mode_config import (
    AS_SOURCE_STATIONS,
    BOOTH_IN,
    BOOTH_OUT,
    F139_BLACKTOP,
    F139_NEW,
    F139_REWORK,
    F139_SHARE_STATION,
    HUB_IN,
    HUB_OUT,
    LINE_ENTRY_MODE,
    OVEN_FIRST,
    POST_OUT,
    PREP_OUT_RATE,
    SOURCE_AS,
    SOURCE_NEW,
    SOURCE_OTHER,
    SOURCE_RETURN_LOOP,
    SOURCE_REWORK_RETURN,
    STATION_UNIT,
    UNIT_LINE,
    UNIT_STATIONS,
    WIP_STATION,
    ModeConfig,
    unit_signature_station,
)

# ---------------------------------------------------------------------- #
# 通用工具
# ---------------------------------------------------------------------- #


def window_events(events: list, t_now: datetime, window_hours: float) -> list:
    """尾随窗 [t_now − window, t_now]（零未来：上界 t_now）。window_hours=None → 只裁 ≤t_now。"""
    if window_hours is None:
        return [e for e in events if e.t <= t_now]
    lo = t_now - timedelta(hours=window_hours)
    return [e for e in events if lo <= e.t <= t_now]


def _pctl(vals: list, q: float) -> Optional[float]:
    """线性插值分位（同 PG PERCENTILE_CONT）。空 → None。vals 须已排序。"""
    if not vals:
        return None
    if len(vals) == 1:
        return float(vals[0])
    pos = q * (len(vals) - 1)
    lo = int(pos)
    hi = min(lo + 1, len(vals) - 1)
    frac = pos - lo
    return float(vals[lo] * (1 - frac) + vals[hi] * frac)


def dwell_percentiles(dwells: list) -> dict:
    """驻留样本（min）→ {n, p50, p90}。"""
    s = sorted(float(d) for d in dwells if d is not None and d >= 0)
    return {"n": len(s), "p50": _pctl(s, 0.5), "p90": _pctl(s, 0.9)}


# ---------------------------------------------------------------------- #
# 唯一口径 cohort share（065 入口，事件级，AS 分子分母同剔）
# ---------------------------------------------------------------------- #


def as_cohort_bodies(events: list, line: int) -> set:
    """AS/借道 cohort（按线）：回溯该线 015 入口 prev∈12IS575 的车身集（事件级判定，非全局）。"""
    entry015 = LINE_ENTRY_MODE[line][0]
    return {
        ev.body for ev in events
        if ev.station == entry015 and ev.prev_station in AS_SOURCE_STATIONS
    }


def cohort_shares_065(events: list, line: int) -> dict:
    """唯一口径 share（纯函数；events 须已尾随窗化）。
    人口 = 该线 065 入口、prev∈{该线015,该线120}、f139∈{0,1,2}（'-' 排除）的事件。
    AS cohort 分子分母同剔（C5）。返回 f0/f1/f2 计数 + 四 share（分母 0 → None）。"""
    entry015, entry120 = LINE_ENTRY_MODE[line]
    st065 = F139_SHARE_STATION[line]
    as_bodies = as_cohort_bodies(events, line)
    f0 = f1 = f2 = 0
    as_n = 0
    total = 0
    for ev in events:
        if ev.station != st065:
            continue
        if ev.prev_station not in (entry015, entry120):
            continue
        if ev.f139 not in (F139_NEW, F139_REWORK, F139_BLACKTOP):
            continue
        total += 1
        if ev.body in as_bodies:
            as_n += 1
            continue                      # AS 分子分母同剔
        if ev.f139 == F139_NEW:
            f0 += 1
        elif ev.f139 == F139_REWORK:
            f1 += 1
        else:
            f2 += 1
    den_rw = f0 + f1
    den_prod = f0 + f1 + f2
    return {
        "f0": f0, "f1": f1, "f2": f2,
        "n_nonas": den_prod, "as_n": as_n, "total": total,
        "rework_share": (f1 / den_rw) if den_rw else None,
        "production_share": (f0 / den_prod) if den_prod else None,
        "blacktop_share": (f2 / den_prod) if den_prod else None,
        "as_share": (as_n / total) if total else None,
    }


def source_mix(events: list, line: int) -> dict:
    """入口来源构成（prev_station，入口站集合含 120 支线，N2）。返回各类占比 + n。"""
    entries = LINE_ENTRY_MODE[line]
    counts = {
        SOURCE_REWORK_RETURN: 0, SOURCE_RETURN_LOOP: 0,
        SOURCE_NEW: 0, SOURCE_AS: 0, SOURCE_OTHER: 0,
    }
    n = 0
    for ev in events:
        if ev.station not in entries:
            continue
        counts[ev.source_class] = counts.get(ev.source_class, 0) + 1
        n += 1
    out = {k: (v / n if n else None) for k, v in counts.items()}
    out["n"] = n
    return out


# ---------------------------------------------------------------------- #
# 速率 / 净流 / 库存
# ---------------------------------------------------------------------- #


def event_rate(events: list, stations, t_now: datetime, window_min: float) -> float:
    """站集合事件率（车/h）= 窗内事件数 / (window_min/60)。stations 可为单站或集合。"""
    if isinstance(stations, str):
        stations = (stations,)
    stset = set(stations)
    lo = t_now - timedelta(minutes=window_min)
    n = sum(1 for e in events if e.station in stset and lo <= e.t <= t_now)
    return n / (window_min / 60.0) if window_min > 0 else 0.0


def unit_out_stations(unit: str) -> tuple:
    """单元 out_rate 定站（B4）：PREP=065 / BOOTH=L3ACC / POST=POST_OUT / HUB=21IS580 / LOOP=边界末站。"""
    line = UNIT_LINE[unit]
    if unit.endswith("_PREP"):
        return (PREP_OUT_RATE[line],)
    if unit.endswith("_BOOTH_OVEN"):
        return (BOOTH_OUT[line],)
    if unit.endswith("_POST_BUFFER"):
        return tuple(POST_OUT[line])
    if unit == "U_HUB14":
        return (HUB_OUT,)
    # LOOP：边界默认（末站 400 出流近似；精确边界 out 见 unit_boundary_flow）
    return tuple(sorted(UNIT_STATIONS[unit]))[-1:]


def unit_in_stations(unit: str) -> tuple:
    """单元 in_rate 定站：BOOTH=喷房进 L3ABC / HUB=22IS625 / 其余=边界首站（入口）。"""
    line = UNIT_LINE[unit]
    if unit.endswith("_BOOTH_OVEN"):
        return (BOOTH_IN[line],)
    if unit == "U_HUB14":
        return (HUB_IN,)
    if unit.endswith("_PREP"):
        return tuple(LINE_ENTRY_MODE[line])
    return tuple(sorted(UNIT_STATIONS[unit]))[:1]


def unit_rates(events: list, unit: str, t_now: datetime, window_min: float) -> dict:
    """单元 in_rate/out_rate（车/h，window_min 窗）+ net_flow（同窗）。
    LOOP 用边界穿越流（R6/C1：in=prev∉单元∧station∈单元；out=prev∈单元∧station∉单元；
    330→400 单元内移动不计 out）；其余单元用站级覆盖（PREP=065/BOOTH=L3ACC/POST=POST_OUT/HUB）。"""
    if unit.endswith("_LOOP"):
        return _loop_boundary_rates(events, unit, t_now, window_min)
    in_rate = event_rate(events, unit_in_stations(unit), t_now, window_min)
    out_rate = event_rate(events, unit_out_stations(unit), t_now, window_min)
    return {"in_rate": in_rate, "out_rate": out_rate, "net_flow": in_rate - out_rate}


def _loop_boundary_rates(events: list, unit: str, t_now: datetime, window_min: float) -> dict:
    """LOOP 边界穿越流（R6，只用 LAG-prev，零未来）：in=进入单元（station∈单元∧prev∉单元）；
    out=离开单元（station∉单元∧prev∈单元，计至监测站出口的穿越）。单元内移动（330→400）不计。"""
    sts = UNIT_STATIONS[unit]
    lo = t_now - timedelta(minutes=window_min)
    in_n = out_n = 0
    for e in events:
        if not (lo <= e.t <= t_now):
            continue
        if e.station in sts:
            if e.prev_station not in sts:
                in_n += 1
        elif e.prev_station in sts:
            out_n += 1
    h = window_min / 60.0
    in_r = in_n / h if h > 0 else 0.0
    out_r = out_n / h if h > 0 else 0.0
    return {"in_rate": in_r, "out_rate": out_r, "net_flow": in_r - out_r}


def wip_stats(vehicle_states: dict, unit: str, frozen_age_min: float) -> dict:
    """单元在站车（last_event≤t_now 推仍在站）：wip/active_wip/frozen_wip + age_p50/p90。
    frozen_wip = age > DSS_FROZEN_AGE_MIN（C1）；按单元站集合内在站车求和（每车计一次）。"""
    sts = UNIT_STATIONS[unit]
    ages = [vs.age_min for vs in vehicle_states.values() if vs.at_station in sts]
    wip = len(ages)
    frozen = sum(1 for a in ages if a > frozen_age_min)
    s = sorted(ages)
    return {
        "wip": wip,
        "active_wip": wip - frozen,
        "frozen_wip": frozen,
        "age_p50": _pctl(s, 0.5),
        "age_p90": _pctl(s, 0.9),
    }


def stock_delta(vehicle_states_now: dict, vehicle_states_prev: dict, unit: str) -> int:
    """库存净变化 = WIP(t) − WIP(t−窗)（60min 滑窗，§3.4）。两快照由 derive_vehicle_states 不同 t 生成。"""
    sts = UNIT_STATIONS[unit]
    now = sum(1 for vs in vehicle_states_now.values() if vs.at_station in sts)
    prev = sum(1 for vs in vehicle_states_prev.values() if vs.at_station in sts)
    return now - prev


# ---------------------------------------------------------------------- #
# 单跳驻留（进站→同车下一事件）
# ---------------------------------------------------------------------- #


def single_hop_dwell(events: list, station: str) -> list:
    """纯函数：事件集内 station 的单跳驻留（min）= 同车下一事件（站≠station）− 本站。
    传入全序列事件时与 DB LEAD 一致；传监测站集时喷烘链（链站皆监测）近似一致。"""
    by_body: dict = {}
    for ev in events:
        by_body.setdefault(ev.body, []).append(ev)
    dwells = []
    for body, evs in by_body.items():
        evs.sort(key=lambda e: e.t)
        for i, ev in enumerate(evs):
            if ev.station != station:
                continue
            for nxt in evs[i + 1:]:
                if nxt.station != station:
                    dwells.append((nxt.t - ev.t).total_seconds() / 60.0)
                    break
    return dwells


# 全车序列 LEAD 单跳驻留（离线 ≤t_now 已完成驻留；与在线 LAG-prev 规范化 SQL 分开，P35 同源）。
SINGLE_HOP_DWELL_SQL = """
WITH ev AS (
    SELECT "BODY_ID" AS body, "RW_STATION_ID" AS st, "DATE_EVT" AS t,
           LEAD("RW_STATION_ID") OVER w AS next_st,
           LEAD("DATE_EVT") OVER w AS next_t
    FROM ods.carbody_history
    WHERE "BODY_ID" NOT LIKE '-%%' AND "DATE_EVT" <= %(t_now)s
    WINDOW w AS (PARTITION BY "BODY_ID" ORDER BY "DATE_EVT")
)
SELECT EXTRACT(EPOCH FROM (next_t - t)) / 60.0 AS dwell
FROM ev
WHERE st = %(station)s AND next_t IS NOT NULL AND next_st IS DISTINCT FROM st
  AND t >= %(window_start)s
"""


def load_single_hop_dwells(conn, station: str, t_now: datetime, window_start: datetime) -> list:
    """DB 只读 loader：station 单跳驻留样本（min，全车序列 LEAD，窗 [window_start, t_now]）。
    SET TIME ZONE 由调用方保证。"""
    cur = conn.cursor()
    cur.execute(SINGLE_HOP_DWELL_SQL, {
        "t_now": t_now, "station": station, "window_start": window_start,
    })
    return [r[0] for r in cur.fetchall()]


# 批量版：一次全车序列 LEAD 开窗，过滤多站（artifact 标定用，避免 N 次重复开窗）。
SINGLE_HOP_DWELL_BULK_SQL = """
WITH ev AS (
    SELECT "BODY_ID" AS body, "RW_STATION_ID" AS st, "DATE_EVT" AS t,
           LEAD("RW_STATION_ID") OVER w AS next_st,
           LEAD("DATE_EVT") OVER w AS next_t
    FROM ods.carbody_history
    WHERE "BODY_ID" NOT LIKE '-%%' AND "DATE_EVT" <= %(t_now)s
    WINDOW w AS (PARTITION BY "BODY_ID" ORDER BY "DATE_EVT")
)
SELECT st, EXTRACT(EPOCH FROM (next_t - t)) / 60.0 AS dwell
FROM ev
WHERE st = ANY(%(stations)s) AND next_t IS NOT NULL AND next_st IS DISTINCT FROM st
  AND t >= %(window_start)s
"""


def load_single_hop_dwells_bulk(conn, stations, t_now: datetime, window_start: datetime) -> dict:
    """DB 只读 loader：多站单跳驻留 {station: [dwell_min, ...]}（一次开窗）。"""
    cur = conn.cursor()
    cur.execute(SINGLE_HOP_DWELL_BULK_SQL, {
        "t_now": t_now, "stations": list(stations), "window_start": window_start,
    })
    out: dict = {st: [] for st in stations}
    for st, dwell in cur.fetchall():
        out.setdefault(st, []).append(dwell)
    return out


# ---------------------------------------------------------------------- #
# 单元特征装配
# ---------------------------------------------------------------------- #


def build_unit_features(
    events: list,
    vehicle_states: dict,
    unit: str,
    t_now: datetime,
    cfg: ModeConfig,
    vehicle_states_prev: Optional[dict] = None,
    oven_dwells: Optional[list] = None,
    booth_dwells: Optional[list] = None,
    flow_dwells: Optional[list] = None,
) -> dict:
    """装配单元 Layer 1 特征 dict（Layer 2 消费）。

    events 须已 ≤t_now；share/source_mix/age 用 SHARE 窗（cfg.mode_share_window_h），
    in_rate/out_rate 用 rate 回看窗（cfg.mode_window_h=168h，§7.3 N8），net_flow 用
    cfg.netflow_window_min（30min），stock_delta 用 60min（§3.4 四窗分开）。
    oven_dwells/booth_dwells：单跳驻留样本（DB loader 精确值优先；None → 纯函数从 events 算）。
    flow_dwells：签名站单跳驻留样本（过路车驻留，BYPASS 驻留门用；与 WIP 账龄区分——账龄含停车，
    单跳只含已完成过路车）。None → 纯函数从 events 算。
    """
    line = UNIT_LINE[unit]
    share_win = window_events(events, t_now, cfg.mode_share_window_h)
    rate_win_min = cfg.mode_window_h * 60.0
    feats: dict = {"unit": unit, "line": line, "t_now": t_now}

    # share / source_mix（PREP/BOOTH/POST = 线级 065 口径；LOOP/HUB 无 065 → None，P1-1/P3-7）
    if line and unit.endswith(("_PREP", "_BOOTH_OVEN", "_POST_BUFFER")):
        feats["shares"] = cohort_shares_065(share_win, line)
        feats["source_mix"] = source_mix(share_win, line)
    else:
        # LOOP/HUB：无 065 入口 → 单元局部证据，不装配线级 share（v5.1 :112/:184/:208，P1-1）
        feats["shares"] = None
        feats["source_mix"] = None

    # 速率 / 净流
    feats["rates"] = unit_rates(events, unit, t_now, rate_win_min)
    feats["net_flow"] = unit_rates(events, unit, t_now, cfg.netflow_window_min)["net_flow"]

    # 60min 0 事件短窗（P1-2：IDLE 与 168h rate 窗解耦）——单元站集合内近 60min 事件数
    sts = UNIT_STATIONS[unit]
    lo60 = t_now - timedelta(minutes=60.0)
    feats["recent_events_60m"] = sum(1 for e in events if e.station in sts and lo60 <= e.t <= t_now)

    # WIP / 账龄 / 库存净变化
    feats["wip"] = wip_stats(vehicle_states, unit, cfg.frozen_age_min)
    if vehicle_states_prev is not None:
        feats["stock_delta"] = stock_delta(vehicle_states, vehicle_states_prev, unit)
    else:
        feats["stock_delta"] = None

    # 单跳驻留（BOOTH_OVEN：烘房锚站 OVEN_FIRST + 喷房进/出）
    if unit.endswith("_BOOTH_OVEN"):
        od = oven_dwells if oven_dwells is not None else single_hop_dwell(events, OVEN_FIRST[line])
        bd = booth_dwells if booth_dwells is not None else single_hop_dwell(events, BOOTH_IN[line])
        feats["oven_dwell"] = dwell_percentiles(od)
        feats["booth_dwell"] = dwell_percentiles(bd)
    elif unit.endswith("_POST_BUFFER"):
        sd = single_hop_dwell(events, WIP_STATION[line])
        feats["storage_dwell"] = dwell_percentiles(sd)

    # 签名站单跳 flow_dwell（过路车驻留；BYPASS 驻留门 / BUFFER 长停判据，区别于含停车的 WIP 账龄）
    sig = unit_signature_station(unit)
    if sig is not None:
        fd = flow_dwells if flow_dwells is not None else single_hop_dwell(events, sig)
        feats["flow_dwell"] = dwell_percentiles(fd)

    # U_HUB14 双向横流
    if unit == "U_HUB14":
        feats["hub_cross_flow"] = {
            "in_rate": event_rate(events, HUB_IN, t_now, rate_win_min),
            "out_rate": event_rate(events, HUB_OUT, t_now, rate_win_min),
        }
    return feats


__all__ = [
    "window_events", "dwell_percentiles", "as_cohort_bodies", "cohort_shares_065",
    "source_mix", "event_rate", "unit_out_stations", "unit_in_stations",
    "unit_rates", "wip_stats", "stock_delta", "single_hop_dwell",
    "SINGLE_HOP_DWELL_SQL", "load_single_hop_dwells",
    "SINGLE_HOP_DWELL_BULK_SQL", "load_single_hop_dwells_bulk", "build_unit_features",
]