# -*- coding: utf-8 -*-
"""真库冒烟（走 CLI 同一条缝，非第二缝）：L2面漆储存线 → 99 滚床点验收值 + 计数不变式。

显式传 --live-pg 后运行。实际连接失败或本机设备配置缺失时跳过。

99 = 当前配置验收值（2026-12-10 用户确认 99 滚床均可存车；L3F13×90 +
L3FCC2×9，2026-12-10 对 deviceConfig.json v2.4.0 实测）。配置或镜像
再同步后如不符：先核对 deviceConfig.json 版本与 process_area 标签维护
记录，再刷新本断言值（同 test_db_smoke 快照钉值惯例）。

镜像数据会变（当前 vehicle_updated_at 最新 2026-12-03）→ 只断言验收值、
计数不变式与形状，不钉具体车数。
"""

from __future__ import annotations

import csv
import re
from collections import Counter
from pathlib import Path

import pytest

from psis.cache_query import cli

PSIS_ROOT = Path(__file__).resolve().parents[1]
CONFIG = PSIS_ROOT / "data" / "deviceConfig.json"
AREA = "L2面漆储存线"
EXPECTED_PLCS = {"L3F13", "L3FCC2"}
TS_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\+08:00$")


def test_live_l2_area_query(pytestconfig, tmp_path, capsys):
    if not pytestconfig.getoption("--live-pg"):
        pytest.skip("用 --live-pg 显式启用真实 PG 冒烟测试")
    if not CONFIG.is_file():
        pytest.skip("本机 deviceConfig.json 缺失")
    out = tmp_path / "live_out"
    rc = cli.main([AREA, "--config", str(CONFIG), "--out", str(out)])
    err = capsys.readouterr().err
    if rc != 0 and err.startswith("error: PG 连接失败"):
        pytest.skip("按 CLI 的连接配置无法建立 PG 连接")
    assert rc == 0, err

    with open(out / "area_summary.csv", "r", encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh))
    assert len(rows) == 1, "汇总恰一行"
    s = rows[0]
    assert s["process_area"] == AREA
    assert TS_RE.match(s["read_at"])

    configured = int(s["configured_positions"])
    read = int(s["read_positions"])
    assert configured == 99, "当前配置验收值（刷新规则见模块 docstring）"
    assert configured == (
        read + int(s["missing_positions"]) + int(s["ambiguous_positions"])
    ), "计数不变式 1：configured = read + missing + ambiguous"

    with open(out / "vehicle_details.csv", "r", encoding="utf-8", newline="") as fh:
        details = list(csv.DictReader(fh))
    assert read == int(s["positions_without_body_id"]) + len(details), (
        "计数不变式 2：read = positions_without_body_id + 明细行数"
    )

    for d in details:
        vid = d["vehicle_id"]
        assert vid and vid == vid.strip() and vid != "-" * 14, (
            f"明细车身号应为归一化有效值：{vid!r}"
        )
        assert d["duplicate_vehicle"] in ("true", "false")
        assert d["plc"] in EXPECTED_PLCS
        assert d["process_area"] == AREA and d["read_at"] == s["read_at"]

    # 汇总与明细自洽（从输出复算，不依赖程序自报）
    counts = Counter(d["vehicle_id"] for d in details)
    assert int(s["vehicle_count"]) == len(counts)
    assert int(s["duplicate_vehicle_ids"]) == sum(
        1 for v in counts.values() if v > 1
    )
