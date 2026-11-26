# -*- coding: utf-8 -*-
"""W6-T1.3 计划日历接口（复用 dss.dim_weekly_plan；missing=unknown，N5/cc P2-12）。

不自造日历：读 dss.dim_weekly_plan 全表（file/inferred/backfill 皆有效）。
PLANNED_* 状态常量在 line_mode_config（线级/分段用；单元层计划停 = IDLE_STOP + planned_idle 旗标）。
已知源错：国庆 10-01~03 DB plan_inbox=生产但实测停产（回填报告 §4），本接口按 DB 返回，
事件驱动 IDLE_STOP 兜底；是否修源 CSV 待用户拍板，不在此硬编码特例。
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Optional

from .line_mode_config import PLANNED_IDLE, PLANNED_PRODUCTION, PLANNED_UNKNOWN

PLAN_CALENDAR_SQL = (
    "SELECT plan_date, day_hours, mid_hours, total_plan, entry_plan, source "
    "FROM dss.dim_weekly_plan"
)


@dataclass(frozen=True)
class PlanDay:
    plan_date: date
    day_hours: Optional[int]
    mid_hours: Optional[int]
    total_plan: Optional[int]
    entry_plan: Optional[int]
    source: str


def calendar_from_rows(rows) -> dict:
    """纯函数：DB 行 (plan_date, day_hours, mid_hours, total_plan, entry_plan, source) → {date: PlanDay}。"""
    return {r[0]: PlanDay(r[0], r[1], r[2], r[3], r[4], r[5]) for r in rows}


def load_plan_calendar(conn) -> dict:
    """读 dss.dim_weekly_plan 全表（无 source 过滤：file/inferred/backfill 皆有效）。
    SET TIME ZONE 由调用方保证。只读。"""
    cur = conn.cursor()
    cur.execute(PLAN_CALENDAR_SQL)
    return calendar_from_rows(cur.fetchall())


def planned_idle_status(d: date, calendar: dict) -> str:
    """计划停产判定（线级/分段用；单元层计划停 = IDLE_STOP + planned_idle 旗标）：
    - 缺日 → unknown（不臆造；4~8月缺口已回填，圣诞/春节 14 天仍 unknown）
    - 日/中皆 NULL（全休）→ planned_idle
    - 其余 → production
    注：国庆 10-01~03 DB=production 为已知源错（回填报告 §4），事件驱动 IDLE_STOP 兜底。"""
    r = calendar.get(d)
    if r is None:
        return PLANNED_UNKNOWN
    if r.day_hours is None and r.mid_hours is None:
        return PLANNED_IDLE
    return PLANNED_PRODUCTION


__all__ = [
    "PLAN_CALENDAR_SQL", "PlanDay", "calendar_from_rows",
    "load_plan_calendar", "planned_idle_status",
]