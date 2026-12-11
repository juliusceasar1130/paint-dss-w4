"""成对发布 CSV 快照（固定文件名、带表头 UTF-8、``\\n`` 行尾）。

列名与列序 = ``AreaSummary`` / ``VehicleDetail`` 字段名与顺序（model 层
契约），本模块不做任何值转换——非 CSV 消费方（定时采集落库、P2 WIP、
对账报告）可直接复用聚合层输出，绕过本模块。

零车身时 vehicle_details.csv 仍写表头（空明细表）；area_summary.csv 恒一行。
"""

from __future__ import annotations

import csv
import errno
import os
from dataclasses import fields
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Union

from .model import AreaSummary, Report, VehicleDetail

PathLike = Union[str, Path]

SUMMARY_FILENAME = "area_summary.csv"
DETAILS_FILENAME = "vehicle_details.csv"


def _write_rows(path: Path, model: type, rows) -> None:
    fs = fields(model)
    with open(path, "w", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh, lineterminator="\n")
        writer.writerow([f.name for f in fs])
        for row in rows:
            writer.writerow([getattr(row, f.name) for f in fs])


def require_new_output_dir(out: Path) -> None:
    """已有路径（含悬空符号链接）一律拒绝覆盖。"""
    if os.path.lexists(out):
        raise FileExistsError(errno.EEXIST, "输出目录已存在", out)


def write_reports(out_dir: PathLike, report: Report) -> tuple[Path, Path]:
    """将两张 CSV 一次发布到新建的快照目录，返回文件路径。"""
    out = Path(out_dir)
    require_new_output_dir(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".psis-cache-query-", dir=out.parent) as temp:
        staged = Path(temp)
        _write_rows(staged / SUMMARY_FILENAME, AreaSummary, [report.summary])
        _write_rows(staged / DETAILS_FILENAME, VehicleDetail, report.details)
        require_new_output_dir(out)
        try:
            # 同一父目录内原子发布。并发发布的目录已有两张表，rename 会拒绝覆盖。
            staged.rename(out)
        except OSError:
            require_new_output_dir(out)
            raise
    return out / SUMMARY_FILENAME, out / DETAILS_FILENAME
