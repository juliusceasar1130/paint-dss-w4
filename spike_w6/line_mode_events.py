# -*- coding: utf-8 -*-
"""W6-T1.3 Layer 0 — 事件规范化（零未来）。

EVENT_SELECT_SQL（先对全车序列 LAG 开窗后过滤目标站，P35）+ ModeEvent + normalize_rows
+ VehicleModeState + derive_vehicle_states + attribute_shift。

零未来纪律（§6.1）：只 DATE_EVT ≤ t_now；尾随窗；不 LEAD、不 date_trunc('month') 在线标签、
不全窗归一化；"当前滞留"用 last_event ≤ t_now 推"仍在站"=状态估计（允许），不读 t_now 之后事件。
SET TIME ZONE 'Asia/Shanghai' 由调用方（common.connect 纪律）执行，本模块不另开连接逻辑。
班次窗口常量复用 common（ATTR_DAY_START/TANK_DAY_END），勿复制窗口值。
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Optional

from spike_w3.common import ATTR_DAY_START, TANK_DAY_END

from .line_mode_config import (
    F139_REWORK,
    STATION_UNIT,
    classify_source,
    normalize_f139,
)

# 静态 SQL（P35：先对全车序列 LAG 开窗，后过滤目标站；内层 DATE_EVT ≤ t_now 因果上界钉死）。
# 无 LEAD、无 date_trunc('month') 在线标签。%(t_now)s / %(stations)s 由 psycopg2 命名参数绑定。
# SET TIME ZONE 'Asia/Shanghai' 由调用方执行（common.connect 纪律）。
EVENT_SELECT_SQL = """
WITH seq AS (
    SELECT "RW_STATION_ID" AS station, "DATE_EVT" AS t, "BODY_ID" AS body,
           LAG("RW_STATION_ID") OVER w AS prev_station,
           SUBSTRING("MDS_DATA", 139, 1) AS f139_raw,
           SUBSTRING("MDS_DATA" FROM 209 FOR 5) AS skiddest
    FROM ods.carbody_history
    WHERE "BODY_ID" NOT LIKE '-%%' AND "DATE_EVT" <= %(t_now)s
    WINDOW w AS (PARTITION BY "BODY_ID" ORDER BY "DATE_EVT")
)
SELECT station, t, body, prev_station, f139_raw, skiddest
FROM seq
WHERE station = ANY(%(stations)s)
ORDER BY body, t
"""


@dataclass(frozen=True)
class ModeEvent:
    """Layer 0 规范化事件（v5 §4.1：station/t/body/prev/skiddest/f139/shift）。"""
    station: str
    t: datetime
    body: str
    prev_station: Optional[str]
    skiddest: str
    f139: Optional[str]          # 只 065/075 有值（电报翻转铁律）
    source_class: str
    shift_kind: str              # 'day' | 'mid'
    shift_date: date             # 归班日期（凌晨拖尾归前日）


def attribute_shift(t: datetime) -> tuple:
    """归班（predictor 口径，常量复用 common，勿复制窗口值）：
    [04:45,16:30)→(day, 当日)；[16:30,24:00)→(mid, 当日)；[00:00,04:45)→(mid, 前日)。
    边界：04:45:00 整归 day；16:30:00 整归 mid。"""
    tm = t.time()
    if ATTR_DAY_START <= tm < TANK_DAY_END:
        return ("day", t.date())
    if tm >= TANK_DAY_END:
        return ("mid", t.date())
    return ("mid", t.date() - timedelta(days=1))


def normalize_rows(rows, t_now: datetime) -> list:
    """纯函数（无 DB）：原始行 (station, t, body, prev, f139_raw, skiddest) → ModeEvent 列表。
    零未来：t > t_now 丢弃（防御性，SQL 已截断）；'-%' 车身丢弃；f139 只 065/075。"""
    out = []
    for station, t, body, prev, f139_raw, skiddest in rows:
        if t > t_now:
            continue
        if body is None or str(body).startswith("-"):
            continue
        if station not in STATION_UNIT:
            continue
        kind, sdate = attribute_shift(t)
        out.append(ModeEvent(
            station=station, t=t, body=str(body), prev_station=prev,
            skiddest=skiddest or "", f139=normalize_f139(f139_raw, station),
            source_class=classify_source(prev), shift_kind=kind, shift_date=sdate,
        ))
    return out


@dataclass(frozen=True)
class VehicleModeState:
    """单车状态估计（只用 ≤t_now 事件；不读下一事件，零未来）。"""
    body: str
    at_station: str              # 最新事件站 = 估计仍在站
    last_event_t: datetime
    age_min: float               # t_now − last_event（状态估计，允许）
    source_class: str            # 最新入口来源类
    f139_latest: Optional[str]   # 最新 065/075 确认值（无则 None）
    skiddest: str

    @property
    def rework_flag(self) -> Optional[bool]:
        """065 f139='1' 确认返修；'0'/'2' → False；无确认 → None（不臆断）。"""
        if self.f139_latest is None:
            return None
        return self.f139_latest == F139_REWORK


def derive_vehicle_states(events: list, t_now: datetime) -> dict:
    """ModeEvent 列表 → {body: VehicleModeState}。events 须已 ≤t_now（normalize_rows 保证）。
    at_station/age 取每车最新事件；f139_latest 取每车最新 065/075 确认事件。"""
    latest: dict = {}
    latest_f139: dict = {}
    for ev in events:
        if ev.t > t_now:
            continue
        cur = latest.get(ev.body)
        if cur is None or ev.t >= cur.t:
            latest[ev.body] = ev
        if ev.f139 is not None:
            curf = latest_f139.get(ev.body)
            if curf is None or ev.t >= curf.t:
                latest_f139[ev.body] = ev
    out = {}
    for body, ev in latest.items():
        fe = latest_f139.get(body)
        out[body] = VehicleModeState(
            body=body, at_station=ev.station, last_event_t=ev.t,
            age_min=(t_now - ev.t).total_seconds() / 60.0,
            source_class=ev.source_class,
            f139_latest=fe.f139 if fe is not None else None,
            skiddest=ev.skiddest,
        )
    return out


def load_mode_events(conn, t_now: datetime, stations=None) -> list:
    """DB 只读 loader：EVENT_SELECT_SQL（全车序列 LAG-prev 后过滤目标站，≤t_now）→ ModeEvent 列表。
    stations 缺省 = 47 监测站。SET TIME ZONE 'Asia/Shanghai' 由调用方（common.connect）保证。"""
    from .line_mode_config import STATION_UNIT
    sts = list(stations) if stations is not None else sorted(STATION_UNIT)
    cur = conn.cursor()
    cur.execute(EVENT_SELECT_SQL, {"t_now": t_now, "stations": sts})
    return normalize_rows(cur.fetchall(), t_now)


__all__ = [
    "EVENT_SELECT_SQL", "ModeEvent", "attribute_shift", "normalize_rows",
    "VehicleModeState", "derive_vehicle_states", "load_mode_events",
]