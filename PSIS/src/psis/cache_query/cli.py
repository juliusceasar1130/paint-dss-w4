"""命令行入口（薄接线，不含口径逻辑）。

用法::

    python -m psis.cache_query <process_area> [--config PATH] [--out DIR]
    # 或（editable 安装后）: psis-cache-query <process_area> ...

退出码：0 = 成功；1 = 失败（原因写 stderr，**不落 CSV**——不产半成品）。
标签未在配置找到、配置不可读、PG 查询失败均走失败态；零车身仍成功出两表。

默认读取 ``PSIS/data/deviceConfig.json``，每次在 ``PSIS/outputs/`` 下
发布一个新快照目录。显式传 ``--out`` 时，指定路径必须尚不存在。
PG 连接配置见 pg 模块。

测试缝：本模块经 ``pg.fetch_positions`` 模块属性调用（非常量绑定），
测试可 monkeypatch 该处注入假读取器——CLI 入口即唯一测试缝。
"""

from __future__ import annotations

import argparse
import sys
from datetime import datetime
from pathlib import Path
from uuid import uuid4

from . import pg
from .aggregate import build_report
from .config import load_area_points
from .csv_out import require_new_output_dir, write_reports
from .model import CST


def _package_root() -> Path:
    """PSIS 子项目根（本文件 parents[3] = src/psis/cache_query → PSIS）。

    按源码树 / editable 安装定位；非布局假设见模块 docstring。
    """
    return Path(__file__).resolve().parents[3]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="psis-cache-query",
        description=(
            "按缓存区 process_area 标签查询在制车身，"
            "输出区域汇总与车身明细两张 CSV（口径见《首版输出规范》V0.1）"
        ),
    )
    parser.add_argument(
        "process_area",
        help="完整 process_area 标签（原样精确匹配，保留空格）",
    )
    parser.add_argument(
        "--config",
        default=None,
        help="设备配置 JSON 路径（默认 PSIS/data/deviceConfig.json）",
    )
    parser.add_argument(
        "--out",
        default=None,
        help="本次快照的新目录（必须尚不存在，默认在 PSIS/outputs/ 下自动命名）",
    )
    args = parser.parse_args(argv)

    root = _package_root()
    config_path = (
        Path(args.config) if args.config else root / "data" / "deviceConfig.json"
    )
    try:
        points = load_area_points(config_path, args.process_area)
    except OSError as exc:
        print(f"error: 设备配置不可读或不存在：{config_path}（{exc}）", file=sys.stderr)
        return 1
    except ValueError as exc:
        print(f"error: 设备配置无效：{config_path}（{exc}）", file=sys.stderr)
        return 1
    if not points:
        print(
            f"error: process_area 标签未在设备配置中找到：{args.process_area}",
            file=sys.stderr,
        )
        return 1

    read_at = datetime.now(CST)  # 本次读库时刻，两表共用
    out_dir = (
        Path(args.out)
        if args.out is not None
        else root / "outputs" / f"{read_at:%Y%m%dT%H%M%S}-{uuid4().hex}"
    )
    try:
        require_new_output_dir(out_dir)
    except FileExistsError:
        print(f"error: 输出目录已存在：{out_dir}", file=sys.stderr)
        return 1

    try:
        rows = pg.fetch_positions(points)  # 经模块属性调用：测试可注入假读取器
    except pg.ConnectionConfigError as exc:
        print(f"error: PG 连接配置无效：{exc}", file=sys.stderr)
        return 1
    except pg.ConnectionFailed as exc:
        print(f"error: PG 连接失败：{exc}", file=sys.stderr)
        return 1
    except Exception as exc:
        # 驱动异常原文可能包含连接信息。
        print(f"error: PG 查询失败（{type(exc).__name__}）", file=sys.stderr)
        return 1

    report = build_report(args.process_area, points, rows, read_at)
    try:
        summary_path, details_path = write_reports(out_dir, report)
    except (OSError, UnicodeError) as exc:
        print(f"error: CSV 发布失败：{exc}", file=sys.stderr)
        return 1

    s = report.summary
    print(
        f"[ok] {s.process_area}: configured={s.configured_positions} "
        f"read={s.read_positions} missing={s.missing_positions} "
        f"ambiguous={s.ambiguous_positions} without_body={s.positions_without_body_id} "
        f"vehicles={s.vehicle_count} dup={s.duplicate_vehicle_ids} "
        f"-> {summary_path}, {details_path}"
    )
    return 0
