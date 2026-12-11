# -*- coding: utf-8 -*-
"""缓存区在制车身查询首版——CLI 单缝口径矩阵测试。

缝 = 命令行入口（用户确认）：脱敏配置 fixture + monkeypatch 假 PG 读取器
（``psis.cache_query.pg.fetch_positions``）+ 临时输出目录；断言退出码、
两张 CSV 的精确内容（UTF-8 读回）、失败原因文本。不触生产 PG、
不依赖本机 deviceConfig.json。

口径矩阵 ↔ 任务卡（BM ``psis: 实现缓存区在制车身查询首版``）Testing
Decisions；字段与计数关系以《缓存区在制车身查询·首版输出规范》V0.1 为准。
中文校验一律 UTF-8 文件读回（PITFALLS P04），不信控制台显示。
"""

from __future__ import annotations

import csv
import json
import re
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from threading import Barrier
from types import SimpleNamespace

import pytest

from psis.cache_query import cli, csv_out
from psis.cache_query.model import PositionRow

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "deviceConfig_sample.json"
AREA = "DEMO面漆储存线"        # 5 点：PLCD×3（A01~A03）+ PLCE×2（B01~B02）
AREA_SPACED = "DEMO 缓存区"    # 2 点：PLCF×2（标签含空格，测精确匹配与保留）
TS_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\+08:00$")
HYPHEN_14 = "-" * 14           # 采集侧占位（与 vehicle_id varchar(14) 同宽）

SUMMARY_HEADER = [
    "process_area", "read_at", "configured_positions", "read_positions",
    "missing_positions", "ambiguous_positions", "positions_without_body_id",
    "vehicle_count", "duplicate_vehicle_ids",
]
DETAILS_HEADER = [
    "process_area", "read_at", "plc", "tag", "rb_index", "vehicle_id",
    "body_type", "color_code", "vehicle_updated_at", "duplicate_vehicle",
]


def tag_of(plc: str, code: str) -> str:
    """fixture 的 tag 原文（与真实配置同形态：前导点、BodyID 后缀）。"""
    return f".{plc}_DEMO_{code}RB.IL.SD.M1003_BodyID"


def row(plc, code, *, rb_index="PG01RB", vehicle_id=None, body_type=None,
        color_code=None, vehicle_updated_at=None) -> PositionRow:
    """构造一条 PG 原始行（模拟镜像记录）。"""
    return PositionRow(
        plc=plc, tag=tag_of(plc, code), rb_index=rb_index,
        vehicle_id=vehicle_id, body_type=body_type, color_code=color_code,
        vehicle_updated_at=vehicle_updated_at,
    )


def run_cli(monkeypatch, tmp_path, area, rows=(), *, config=FIXTURE,
            pg_error=None, out_name="out"):
    """从 CLI 单缝驱动：注入假 PG 读取器（返回 rows 或抛 pg_error）。"""
    rows = list(rows)
    if pg_error is not None:
        def fake(points):
            raise RuntimeError(pg_error)
    else:
        def fake(points):
            return list(rows)
    monkeypatch.setattr(cli.pg, "fetch_positions", fake)
    out = tmp_path / out_name
    rc = cli.main([area, "--config", str(config), "--out", str(out)])
    return rc, out


def read_csv(path: Path) -> list[list[str]]:
    with open(path, "r", encoding="utf-8", newline="") as fh:
        return list(csv.reader(fh))


def summary_of(out: Path) -> dict:
    rows = read_csv(out / "area_summary.csv")
    assert rows[0] == SUMMARY_HEADER, "汇总列名与列序 = 规范示例"
    assert len(rows) == 2, "汇总每次查询恰一行"
    return {
        k: (v if k in ("process_area", "read_at") else int(v))
        for k, v in zip(rows[0], rows[1])
    }


def details_of(out: Path) -> list[dict]:
    rows = read_csv(out / "vehicle_details.csv")
    assert rows[0] == DETAILS_HEADER, "明细列名与列序 = 规范示例"
    return [dict(zip(rows[0], r)) for r in rows[1:]]


def assert_invariants(s: dict, n_details: int) -> None:
    """规范两条计数不变式（从输出复算）。"""
    assert s["configured_positions"] == (
        s["read_positions"] + s["missing_positions"] + s["ambiguous_positions"]
    )
    assert s["read_positions"] == s["positions_without_body_id"] + n_details


def test_normal_shape_counts_and_invariants(monkeypatch, tmp_path):
    """正常形态：5 点 = 3 有车身（1 对重复）+ 1 无车身号 + 1 未读。"""
    utc = datetime(2026, 12, 10, 2, 58, 42, tzinfo=timezone.utc)  # → 10:58:42+08:00
    rows = [
        row("PLCD", "A01", rb_index="PG_A01", vehicle_id="DEMO0000000001",
            body_type="DE001", color_code="C001", vehicle_updated_at=utc),
        row("PLCD", "A02", rb_index="PG_A02", vehicle_id="DEMO0000000002",
            body_type="DE002", color_code="C002"),
        row("PLCE", "B01", rb_index="PG_B01", vehicle_id="DEMO0000000002"),  # 与 A02 重复
        row("PLCE", "B02", rb_index="PG_B02", vehicle_id=HYPHEN_14),         # 无有效车身号
        # PLCD A03：无 PG 记录 → missing
    ]
    rc, out = run_cli(monkeypatch, tmp_path, AREA, rows)
    assert rc == 0
    s = summary_of(out)
    assert s["process_area"] == AREA
    assert TS_RE.match(s["read_at"])
    assert (s["configured_positions"], s["read_positions"], s["missing_positions"],
            s["ambiguous_positions"], s["positions_without_body_id"],
            s["vehicle_count"], s["duplicate_vehicle_ids"]) == (5, 4, 1, 0, 1, 2, 1)
    details = details_of(out)
    assert_invariants(s, len(details))
    # 确定性排序 (plc, tag) + 重复标记 + UTC→+08:00 换算
    assert [(d["plc"], d["tag"], d["vehicle_id"], d["duplicate_vehicle"])
            for d in details] == [
        ("PLCD", tag_of("PLCD", "A01"), "DEMO0000000001", "false"),
        ("PLCD", tag_of("PLCD", "A02"), "DEMO0000000002", "true"),
        ("PLCE", tag_of("PLCE", "B01"), "DEMO0000000002", "true"),
    ]
    first = details[0]
    assert first["rb_index"] == "PG_A01"
    assert first["body_type"] == "DE001" and first["color_code"] == "C001"
    assert first["vehicle_updated_at"] == "2026-12-10T10:58:42+08:00"
    assert all(d["read_at"] == s["read_at"] for d in details)  # 两表共用同一 read_at


def test_zero_bodies_still_outputs_both_tables(monkeypatch, tmp_path):
    """零车身：全部点读到但无有效车身号 → 汇总行 + 带表头空明细。"""
    rows = [
        row("PLCD", "A01", vehicle_id=None),
        row("PLCD", "A02", vehicle_id=""),
        row("PLCD", "A03", vehicle_id=HYPHEN_14),
        row("PLCE", "B01", vehicle_id="   "),
        row("PLCE", "B02", vehicle_id="\t--------------\t"),  # trim 后连字符占位
    ]
    rc, out = run_cli(monkeypatch, tmp_path, AREA, rows)
    assert rc == 0
    s = summary_of(out)
    assert (s["configured_positions"], s["read_positions"], s["missing_positions"],
            s["ambiguous_positions"], s["positions_without_body_id"],
            s["vehicle_count"], s["duplicate_vehicle_ids"]) == (5, 5, 0, 0, 5, 0, 0)
    assert details_of(out) == []
    assert read_csv(out / "vehicle_details.csv")[0] == DETAILS_HEADER  # 空明细仍带表头
    assert_invariants(s, 0)


def test_vehicle_id_normalization(monkeypatch, tmp_path):
    """归一化：去首尾空白；NULL / 空串 / 14 连字符 = 无有效车身号。"""
    rows = [
        row("PLCD", "A01", vehicle_id="  DEMO0000000009  "),  # trim 后有效
        row("PLCD", "A02", vehicle_id=" ---- "),  # 非 14 个连字符仍是有效值
        row("PLCD", "A03", vehicle_id=""),
        row("PLCE", "B01", vehicle_id=HYPHEN_14),
        row("PLCE", "B02", vehicle_id=" -------------- "),   # 带空白连字符占位 → 无
    ]
    rc, out = run_cli(monkeypatch, tmp_path, AREA, rows)
    assert rc == 0
    s = summary_of(out)
    assert (s["read_positions"], s["positions_without_body_id"],
            s["vehicle_count"], s["duplicate_vehicle_ids"]) == (5, 3, 2, 0)
    details = details_of(out)
    assert [detail["vehicle_id"] for detail in details] == ["DEMO0000000009", "----"]
    assert (details[0]["plc"], details[0]["tag"]) == ("PLCD", tag_of("PLCD", "A01"))


def test_ambiguous_points_excluded_from_vehicle_stats(monkeypatch, tmp_path):
    """多匹配：同 (plc,tag) 两条 PG 记录 → 计入 ambiguous、暂不纳入车身统计。"""
    rows = [
        row("PLCD", "A01", vehicle_id="DEMO0000000011", body_type="DUP1"),
        row("PLCD", "A01", vehicle_id="DEMO0000000012", body_type="DUP2"),  # 同键第二条
        row("PLCD", "A02", vehicle_id="DEMO0000000013"),
    ]
    rc, out = run_cli(monkeypatch, tmp_path, AREA, rows)
    assert rc == 0
    s = summary_of(out)
    assert (s["configured_positions"], s["read_positions"], s["missing_positions"],
            s["ambiguous_positions"]) == (5, 1, 3, 1)
    assert s["positions_without_body_id"] == 0
    assert s["vehicle_count"] == 1 and s["duplicate_vehicle_ids"] == 0
    details = details_of(out)
    assert len(details) == 1
    assert details[0]["vehicle_id"] == "DEMO0000000013"
    assert all("DEMO0000000011" != d["vehicle_id"]
               and "DEMO0000000012" != d["vehicle_id"] for d in details)
    assert_invariants(s, 1)


def test_rb_index_fallback_to_config(monkeypatch, tmp_path):
    """rb_index：PG 为 None / 空串取配置 RBindex；PG 有值用 PG 原值。"""
    rows = [
        row("PLCD", "A01", rb_index=None, vehicle_id="DEMO0000000021"),
        row("PLCD", "A02", rb_index="", vehicle_id="DEMO0000000022"),
        row("PLCD", "A03", rb_index="PG_GIVEN", vehicle_id="DEMO0000000023"),
    ]
    rc, out = run_cli(monkeypatch, tmp_path, AREA, rows)
    assert rc == 0
    assert [d["rb_index"] for d in details_of(out)] == [
        "DEMO01RB", "DEMO02RB", "PG_GIVEN",
    ]


def test_empty_attributes_left_blank(monkeypatch, tmp_path):
    """单项属性取不到留空：body_type / color_code / vehicle_updated_at → 空单元格。"""
    rows = [row("PLCD", "A01", rb_index=None, vehicle_id="DEMO0000000031")]
    rc, out = run_cli(monkeypatch, tmp_path, AREA, rows)
    assert rc == 0
    d = details_of(out)[0]
    assert d["body_type"] == "" and d["color_code"] == ""
    assert d["vehicle_updated_at"] == ""
    assert d["rb_index"] == "DEMO01RB"  # 回退仍生效
    assert d["duplicate_vehicle"] == "false"


def test_details_sorted_and_rerun_stable_except_read_at(monkeypatch, tmp_path):
    """排序确定性：乱序输入 → 明细按 (plc, tag) 有序；两次运行除 read_at 外一致。"""
    vids = [f"DEMO000000000{i}" for i in range(5)]
    rows = [  # 故意乱序
        row("PLCE", "B02", vehicle_id=vids[4]),
        row("PLCD", "A03", vehicle_id=vids[3]),
        row("PLCE", "B01", vehicle_id=vids[2]),
        row("PLCD", "A01", vehicle_id=vids[0]),
        row("PLCD", "A02", vehicle_id=vids[1]),
    ]
    rc1, out1 = run_cli(monkeypatch, tmp_path, AREA, rows, out_name="r1")
    rc2, out2 = run_cli(monkeypatch, tmp_path, AREA, rows, out_name="r2")
    assert rc1 == 0 and rc2 == 0
    d1 = details_of(out1)
    assert [d["vehicle_id"] for d in d1] == [vids[0], vids[1], vids[3], vids[2], vids[4]]
    assert [(d["plc"], d["tag"]) for d in d1] == sorted(
        (d["plc"], d["tag"]) for d in d1)

    def strip_read_at(path: Path) -> list[list[str]]:
        rows_csv = read_csv(path)
        idx = rows_csv[0].index("read_at")
        return [[v for i, v in enumerate(r) if i != idx] for r in rows_csv]

    for name in ("area_summary.csv", "vehicle_details.csv"):
        assert strip_read_at(out1 / name) == strip_read_at(out2 / name)


def test_label_space_preserved_and_exact_match(monkeypatch, tmp_path):
    """标签空格保留：「DEMO 缓存区」精确命中并原样回显；无空格标签不命中。"""
    rows = [row("PLCF", "C01", vehicle_id="DEMO0000000041")]
    rc, out = run_cli(monkeypatch, tmp_path, AREA_SPACED, rows)
    assert rc == 0
    s = summary_of(out)
    assert s["process_area"] == AREA_SPACED  # 原样回显（含空格）
    assert details_of(out)[0]["process_area"] == AREA_SPACED
    # 去掉空格的近似标签 → 未找到（精确匹配，不做归一化）
    rc2, out2 = run_cli(monkeypatch, tmp_path, "DEMO缓存区", rows, out_name="out2")
    assert rc2 == 1
    assert not (out2 / "area_summary.csv").exists()


def test_label_not_found_reports_reason_and_writes_no_csv(
        monkeypatch, tmp_path, capsys):
    rc, out = run_cli(monkeypatch, tmp_path, "DEMO面漆储存")  # 缺尾字
    assert rc == 1
    err = capsys.readouterr().err
    assert "未在设备配置中找到" in err
    assert "DEMO面漆储存" in err
    assert not (out / "area_summary.csv").exists()  # 失败不落半成品


def test_pg_failure_reports_reason_and_writes_no_csv(
        monkeypatch, tmp_path, capsys):
    driver_message = "测试用驱动异常原文"
    rc, out = run_cli(monkeypatch, tmp_path, AREA, pg_error=driver_message)
    assert rc == 1
    err = capsys.readouterr().err
    assert "PG 查询失败" in err and "RuntimeError" in err
    assert driver_message not in err
    assert not (out / "area_summary.csv").exists()


@pytest.mark.parametrize(("document", "reason"), [
    ([], "顶层必须是 JSON 对象"),
    ({}, "config 必须是 JSON 对象"),
    ({"config": []}, "config 必须是 JSON 对象"),
    ({"config": {"PLCD": {}}}, "config['PLCD'] 必须是数组"),
    ({"config": {"PLCD": [False]}}, "config['PLCD'][0] 必须是 JSON 对象"),
    (
        {"config": {"PLCD": [{"process_area": AREA, "tag": "valid"}, {"process_area": AREA}]}},
        "config['PLCD'][1].tag",
    ),
    (
        {"config": {"PLCD": [{"process_area": AREA, "tag": []}]}},
        "config['PLCD'][0].tag",
    ),
    (
        {"config": {"PLCD": [{"process_area": AREA, "tag": "valid", "plc": False}]}},
        "config['PLCD'][0].plc",
    ),
])
def test_invalid_config_is_reported_before_pg(monkeypatch, tmp_path, capsys, document, reason):
    config = tmp_path / "invalid.json"
    config.write_text(json.dumps(document), encoding="utf-8")

    def unexpected_fetch(_points):
        pytest.fail("无效配置不可查询 PG")

    monkeypatch.setattr(cli.pg, "fetch_positions", unexpected_fetch)
    out = tmp_path / "snapshot"
    assert cli.main([AREA, "--config", str(config), "--out", str(out)]) == 1
    err = capsys.readouterr().err
    assert "设备配置无效" in err and reason in err
    assert not out.exists()


def test_legacy_plc_fallback_and_first_unique_point(monkeypatch, tmp_path):
    config = tmp_path / "legacy.json"
    entries = [
        {"process_area": AREA, "tag": tag_of("PLCD", "A01"), "RBindex": "first"},
        {"process_area": AREA, "plc": "", "tag": tag_of("PLCD", "A01"), "RBindex": "later"},
        {"process_area": AREA, "plc": "", "tag": tag_of("PLCD", "A02")},
        {"process_area": "other"},
    ]
    config.write_text(json.dumps({"config": {"PLCD": entries}}), encoding="utf-8")
    rows = [row("PLCD", "A01", rb_index=None, vehicle_id="FIRST")]
    rc, out = run_cli(monkeypatch, tmp_path, AREA, rows, config=config)
    assert rc == 0
    assert summary_of(out)["configured_positions"] == 2
    assert details_of(out)[0]["rb_index"] == "first"


def test_default_output_is_new_snapshot_each_time(monkeypatch, tmp_path):
    monkeypatch.setattr(cli, "_package_root", lambda: tmp_path)
    monkeypatch.setattr(cli.pg, "fetch_positions", lambda _: [])
    for _ in range(2):
        assert cli.main([AREA, "--config", str(FIXTURE)]) == 0
    snapshots = list((tmp_path / "outputs").iterdir())
    assert len(snapshots) == 2
    for out in snapshots:
        assert summary_of(out)["process_area"] == AREA
        assert details_of(out) == []


def test_existing_empty_output_is_rejected_before_pg(monkeypatch, tmp_path, capsys):
    def unexpected_fetch(_points):
        pytest.fail("已有输出目录时无需查询 PG")

    out = tmp_path / "out"
    out.mkdir()
    monkeypatch.setattr(cli.pg, "fetch_positions", unexpected_fetch)
    assert cli.main([AREA, "--config", str(FIXTURE), "--out", str(out)]) == 1
    assert "输出目录已存在" in capsys.readouterr().err
    assert list(out.iterdir()) == []


def test_second_csv_failure_leaves_no_snapshot(monkeypatch, tmp_path, capsys):
    out = tmp_path / "out"
    original_write = csv_out._write_rows

    def fail_details(path, model, rows):
        if path.name == csv_out.DETAILS_FILENAME:
            assert (path.parent / csv_out.SUMMARY_FILENAME).is_file()
            assert not out.exists()
            raise OSError("模拟明细写入失败")
        original_write(path, model, rows)

    monkeypatch.setattr(csv_out, "_write_rows", fail_details)
    rc, _ = run_cli(monkeypatch, tmp_path, AREA)
    assert rc == 1
    assert "模拟明细写入失败" in capsys.readouterr().err
    assert list(tmp_path.iterdir()) == []


def test_concurrent_cli_runs_publish_only_one_complete_snapshot(monkeypatch, tmp_path, capsys):
    out = tmp_path / "out"
    barrier = Barrier(2, timeout=10)
    original_write = csv_out._write_rows

    def synchronize_writes(path, model, rows):
        original_write(path, model, rows)
        if path.name == csv_out.DETAILS_FILENAME:
            barrier.wait()

    rows = [
        row("PLCD", "A01", vehicle_id="FIRST"),
        row("PLCF", "C01", vehicle_id="SECOND"),
    ]
    monkeypatch.setattr(csv_out, "_write_rows", synchronize_writes)
    monkeypatch.setattr(cli.pg, "fetch_positions", lambda _: rows)
    with ThreadPoolExecutor(max_workers=2) as pool:
        runs = {
            area: pool.submit(cli.main, [area, "--config", str(FIXTURE), "--out", str(out)])
            for area in (AREA, AREA_SPACED)
        }
        results = {area: run.result() for area, run in runs.items()}

    assert sorted(results.values()) == [0, 1]
    assert "输出目录已存在" in capsys.readouterr().err
    summary = summary_of(out)
    details = details_of(out)
    assert len(details) == 1
    detail = details[0]
    assert results[summary["process_area"]] == 0
    assert detail["process_area"] == summary["process_area"]
    assert detail["read_at"] == summary["read_at"]
    assert detail["vehicle_id"] == ("FIRST" if summary["process_area"] == AREA else "SECOND")
    assert list(tmp_path.iterdir()) == [out]


def test_pg_connect_uses_environment_over_dotenv(monkeypatch, tmp_path, capsys):
    dotenv_path = tmp_path / ".env"
    dotenv_path.write_text(
        "DSS_DB_HOST=dotenv.example\nDSS_DB_PORT=15432\nDSS_DB_NAME=fixture_db\n"
        "DSS_DB_USER=fixture_user\nDSS_DB_PASSWORD=fixture_value\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(cli.pg, "_DOTENV_PATH", dotenv_path)
    for suffix in ("HOST", "PORT", "NAME", "USER", "PASSWORD"):
        monkeypatch.delenv(f"DSS_DB_{suffix}", raising=False)
    monkeypatch.setenv("DSS_DB_HOST", "env.example")
    monkeypatch.setenv("DSS_DB_PASSWORD", "")
    attempted = []

    class OperationalError(Exception):
        pass

    def connect(**kwargs):
        attempted.append(kwargs)
        raise OperationalError("测试用连接异常原文")

    monkeypatch.setitem(
        sys.modules,
        "psycopg2",
        SimpleNamespace(connect=connect, OperationalError=OperationalError),
    )
    out = tmp_path / "out"
    assert cli.main([AREA, "--config", str(FIXTURE), "--out", str(out)]) == 1
    assert attempted == [{
        "host": "env.example", "port": 15432, "dbname": "fixture_db", "user": "fixture_user",
    }]
    err = capsys.readouterr().err
    assert err.startswith("error: PG 连接失败")
    assert "测试用连接异常原文" not in err
    assert not out.exists()


def test_read_at_shared_and_beijing_format(monkeypatch, tmp_path):
    """read_at 两表一致 + 北京时间格式；vehicle_updated_at UTC → +08:00 换算。"""
    rows = [row(
        "PLCD", "A01", vehicle_id="DEMO0000000051",
        vehicle_updated_at=datetime(2026, 12, 9, 20, 0, 0, tzinfo=timezone.utc),
    )]
    rc, out = run_cli(monkeypatch, tmp_path, AREA, rows)
    assert rc == 0
    s = summary_of(out)
    assert TS_RE.match(s["read_at"])
    d = details_of(out)[0]
    assert d["read_at"] == s["read_at"]
    assert d["vehicle_updated_at"] == "2026-12-10T04:00:00+08:00"  # UTC+8 跨日


def test_summary_recomputable_from_details(monkeypatch, tmp_path):
    """验收条款②：车数与计数关系可由输出复算（不依赖程序自报）。"""
    rows = [
        row("PLCD", "A01", vehicle_id="DEMO0000000061"),
        row("PLCD", "A02", vehicle_id="DEMO0000000062"),
        row("PLCE", "B01", vehicle_id="DEMO0000000062"),  # 重复
        row("PLCE", "B02", vehicle_id=HYPHEN_14),
        row("PLCD", "A03", vehicle_id=None),
    ]
    rc, out = run_cli(monkeypatch, tmp_path, AREA, rows)
    assert rc == 0
    s = summary_of(out)
    details = details_of(out)
    counts = Counter(d["vehicle_id"] for d in details)
    assert s["vehicle_count"] == len(counts) == 2
    assert s["duplicate_vehicle_ids"] == sum(
        1 for v in counts.values() if v > 1) == 1
    assert_invariants(s, len(details))
