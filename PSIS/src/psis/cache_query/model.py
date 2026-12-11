"""数据契约层：纯数据类，无 IO、无驱动类型。

``AreaSummary`` / ``VehicleDetail`` 的字段名与顺序 = 两张 CSV 的列名与列序
（《首版输出规范》V0.1 示例），下游（定时采集、班界快照、P2 WIP、对账报告）
直接复用同一结构，不必另起字段名。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Optional

#: 北京时间（工厂时 = UTC+8）。输出时间一律用该固定偏移格式化，
#: 不依赖 PG 会话时区（查询无时间窗条件）。
CST = timezone(timedelta(hours=8))


@dataclass(frozen=True)
class AreaPoint:
    """设备配置中的一个滚床点（config 模块输出）。

    ``rb_index`` 为配置 RBindex 原文，作 PG 字段为空时的回退值。
    """

    plc: str
    tag: str
    rb_index: str


@dataclass(frozen=True)
class PositionRow:
    """PG 位置表（ods.rb_position_data）的一行原始记录。

    字段可为 None（镜像列可空）；归类与归一化由 aggregate 负责，
    本层只搬运原值。同一 (plc, tag) 可能有多行（多匹配点）。
    """

    plc: str
    tag: str
    rb_index: Optional[str]
    vehicle_id: Optional[str]
    body_type: Optional[str]
    color_code: Optional[str]
    vehicle_updated_at: Optional[datetime]


@dataclass(frozen=True)
class AreaSummary:
    """区域汇总（area_summary.csv 一行；字段名 = 列名 = 列序）。"""

    process_area: str
    read_at: str
    configured_positions: int
    read_positions: int
    missing_positions: int
    ambiguous_positions: int
    positions_without_body_id: int
    vehicle_count: int
    duplicate_vehicle_ids: int


@dataclass(frozen=True)
class VehicleDetail:
    """车身明细（vehicle_details.csv 一行；字段名 = 列名 = 列序）。

    所有值均为可直接落盘的字符串（时间已格式化为北京时间 +08:00，
    取不到的单项属性为空串）；``duplicate_vehicle`` 为小写 "true"/"false"。
    """

    process_area: str
    read_at: str
    plc: str
    tag: str
    rb_index: str
    vehicle_id: str
    body_type: str
    color_code: str
    vehicle_updated_at: str
    duplicate_vehicle: str


@dataclass(frozen=True)
class Report:
    """一次运行的完整输出：两表共用同一 process_area 与 read_at。"""

    summary: AreaSummary
    details: list[VehicleDetail]
