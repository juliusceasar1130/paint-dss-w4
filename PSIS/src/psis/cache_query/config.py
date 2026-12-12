"""区域配置装载：按完整 process_area 标签从设备配置选出滚床点。

- 完整标签精确匹配（含空格原样，如「预处理 F21储存线」），不做任何归一化；
- 程序不维护标签清单：标签有效 = 配置中存在，返回空列表即「标签不在配置」
  （由 CLI 入口报失败）；
- (plc, tag) 唯一化：保序去重、保留首条，configured_positions = 唯一滚床点数
  （验收值 99 来自所读配置，程序不硬编码）。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Union

from .model import AreaPoint

PathLike = Union[str, Path]


class PointKeyError(ValueError):
    def __init__(self, section: str, field: str):
        super().__init__(f"{section}.{field} 必须是非空字符串")
        self.field = field


def parse_point(plc_key: str, entry: dict, section: str) -> AreaPoint:
    """Parse the point fields of a row selected by a caller."""
    plc = entry.get("plc", "")
    if plc == "":
        plc = plc_key
    if not isinstance(plc, str) or not plc.strip():
        raise PointKeyError(section, "plc")
    tag = entry.get("tag")
    if not isinstance(tag, str) or not tag.strip():
        raise PointKeyError(section, "tag")
    return AreaPoint(plc=plc, tag=tag, rb_index=entry.get("RBindex") or "")


def load_area_points(config_path: PathLike, process_area: str) -> list[AreaPoint]:
    """读取设备配置 JSON，返回 ``process_area`` 精确匹配的滚床点列表。

    返回空列表表示配置中无该标签。文件不可读抛 OSError，JSON 或配置
    结构无效抛 ValueError。旧配置可用分组名补齐缺失或空字符串的 plc。
    """
    with open(config_path, "r", encoding="utf-8") as fh:
        raw = json.load(fh)
    if not isinstance(raw, dict):
        raise ValueError("顶层必须是 JSON 对象")
    sections = raw.get("config")
    if not isinstance(sections, dict):
        raise ValueError("顶层 config 必须是 JSON 对象")

    points: list[AreaPoint] = []
    seen: set[tuple[str, str]] = set()
    for plc_key, entries in sections.items():
        section = f"config[{plc_key!r}]"
        if not isinstance(entries, list):
            raise ValueError(f"{section} 必须是数组")
        for index, entry in enumerate(entries):
            if not isinstance(entry, dict):
                raise ValueError(f"{section}[{index}] 必须是 JSON 对象")
            if entry.get("process_area") != process_area:  # 精确匹配，含空格
                continue
            point = parse_point(plc_key, entry, f"{section}[{index}]")
            key = (point.plc, point.tag)
            if key in seen:
                continue  # (plc, tag) 唯一化：保留首条
            seen.add(key)
            points.append(point)
    return points
