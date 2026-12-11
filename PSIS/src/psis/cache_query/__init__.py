"""缓存区在制车身查询（PSIS 首版）。

按 process_area 标签从设备配置选出滚床点，只读查询
analytics_db.ods.rb_position_data，输出区域汇总与车身明细两张 CSV。

口径单一事实源：仓库《缓存区在制车身查询·首版输出规范》（V0.1，PSIS/docs/）。

模块分责（依赖单向，cli 为最薄接线层）：

- ``model``     数据契约：纯数据类，字段名 = CSV 列名（P2 WIP 快照复用雏形）
- ``config``    区域配置装载：标签精确匹配（保留空格），(plc, tag) 唯一化
- ``pg``        PG 位置读取：只读单 SELECT、每 run 一次读数、DSS_DB_* 约定
- ``aggregate`` 聚合统计：纯函数无 IO——全部口径的收口处（复用核心）
- ``csv_out``   CSV 输出：零转换只写文件（非 CSV 消费方可绕过）
- ``cli``       命令行入口：薄接线，不含口径逻辑；失败非零退出不落 CSV
"""

from .aggregate import build_report
from .config import load_area_points
from .csv_out import write_reports
from .model import AreaPoint, AreaSummary, PositionRow, Report, VehicleDetail
from .pg import fetch_positions

__all__ = [
    "AreaPoint",
    "PositionRow",
    "AreaSummary",
    "VehicleDetail",
    "Report",
    "load_area_points",
    "fetch_positions",
    "build_report",
    "write_reports",
]
