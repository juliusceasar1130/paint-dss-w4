"""聚合统计（纯函数，无 IO、无驱动类型）——全部口径的收口处、复用核心。

输入：过程标签 + 滚床点列表 + PG 原始行 + 读库时刻（aware datetime）。
输出：``Report``（AreaSummary 9 字段 + VehicleDetail 行列表，值可直接落盘）。

口径（《首版输出规范》V0.1）：

- 车身号归一化：去首尾空白；NULL / 空串 / 14 连字符占位 = 无有效车身号；
- 每点归类：0 条 PG 记录 = missing；>1 条 = ambiguous（等待核清位置后
  再纳入车身统计，本版只计数并排除）；恰 1 条 = read（无有效车身号 →
  positions_without_body_id，否则生成一行明细）；
- 重复车身：同车身号出现在多个已读滚床 → 全部位置保留 +
  duplicate_vehicle=true；汇总 vehicle_count 按车身号去重、
  duplicate_vehicle_ids 计重复车身号数；
- rb_index：PG 字段为空（None / 空串）时取配置 RBindex；
- 计数不变式：configured = read + missing + ambiguous；
  read = positions_without_body_id + 明细行数；
- 明细按 (plc, tag) 确定性排序；时间 = 北京时间 ISO 8601 秒精度 +08:00，
  取不到的单项属性留空串。

定时采集、班界快照、P2 WIP、对账报告复用本函数即复用同一口径。
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable
from datetime import datetime
from typing import Optional

from .model import (
    CST,
    AreaPoint,
    AreaSummary,
    PositionRow,
    Report,
    VehicleDetail,
)

# 无有效车身号：NULL（None 由 normalize 单独处理）、空串、14 连字符占位
# （规范原文 ``--------------``，与 ods.rb_position_data.vehicle_id varchar(14) 同宽）
NO_BODY_ID_VALUES = frozenset({"", "-" * 14})


def normalize_vehicle_id(raw: Optional[str]) -> Optional[str]:
    """车身号归一化：去首尾空白；NULL / 空串 / 14 连字符 → None。"""
    if raw is None:
        return None
    stripped = raw.strip()
    return None if stripped in NO_BODY_ID_VALUES else stripped


def format_beijing(dt: Optional[datetime]) -> str:
    """aware datetime → 北京时间 ISO 8601 秒精度 +08:00；None → 空串。"""
    if dt is None:
        return ""
    return dt.astimezone(CST).replace(microsecond=0).isoformat()


def _text(value: Optional[str]) -> str:
    """None → 空串（规范：无法取得的单项属性留空）；其余原样。"""
    return "" if value is None else value


def build_report(
    process_area: str,
    points: Iterable[AreaPoint],
    rows: Iterable[PositionRow],
    read_at: datetime,
) -> Report:
    """汇总 + 明细（纯函数）。``read_at`` = 本次读库时刻，两表共用。

    ``points`` 应为 config 装载结果（(plc, tag) 已唯一化）；
    ``rows`` 为 PG 原始行（顺序无关，输出前统一排序）。
    """
    point_list = list(points)
    read_at_text = format_beijing(read_at)

    grouped: dict[tuple[str, str], list[PositionRow]] = {}
    for row in rows:
        grouped.setdefault((row.plc, row.tag), []).append(row)

    read_positions = 0
    missing_positions = 0
    ambiguous_positions = 0
    positions_without_body_id = 0
    # (point, record, vehicle_id) 三元组：先收集，再统一标重复、排序
    candidates: list[tuple[AreaPoint, PositionRow, str]] = []

    for point in point_list:
        records = grouped.get((point.plc, point.tag), [])
        if len(records) == 0:
            missing_positions += 1
            continue
        if len(records) > 1:
            ambiguous_positions += 1  # 多匹配点：暂不纳入车身统计
            continue
        read_positions += 1
        record = records[0]
        vehicle_id = normalize_vehicle_id(record.vehicle_id)
        if vehicle_id is None:
            positions_without_body_id += 1
            continue
        candidates.append((point, record, vehicle_id))

    id_counts = Counter(vehicle_id for _, _, vehicle_id in candidates)
    duplicate_ids = frozenset(
        vid for vid, count in id_counts.items() if count > 1
    )
    details = [
        VehicleDetail(
            process_area=process_area,
            read_at=read_at_text,
            plc=point.plc,
            tag=point.tag,
            rb_index=_text(record.rb_index) or point.rb_index,  # PG 空取配置 RBindex
            vehicle_id=vehicle_id,
            body_type=_text(record.body_type),
            color_code=_text(record.color_code),
            vehicle_updated_at=format_beijing(record.vehicle_updated_at),
            duplicate_vehicle="true" if vehicle_id in duplicate_ids else "false",
        )
        for point, record, vehicle_id in candidates
    ]
    details.sort(key=lambda d: (d.plc, d.tag))  # 确定性排序

    summary = AreaSummary(
        process_area=process_area,
        read_at=read_at_text,
        configured_positions=len(point_list),
        read_positions=read_positions,
        missing_positions=missing_positions,
        ambiguous_positions=ambiguous_positions,
        positions_without_body_id=positions_without_body_id,
        vehicle_count=len(id_counts),
        duplicate_vehicle_ids=len(duplicate_ids),
    )
    return Report(summary=summary, details=details)
