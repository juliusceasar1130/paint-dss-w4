# -*- coding: utf-8 -*-
"""工单B ②p8 班型边界修复 + ③8h 影子指标 单测（C-1 补覆盖，cc 复审指出零覆盖）。

用真实 DB 连接（DB 可用），测 build_plan_anchor_tables._p8_day/_p8_mid + log_8h_gate + ensure_8h。
不碰冻结基线 .scratch/replay_m5_w5.json（md5 0e9844477727bad79b9925f250658427）。
"""
import datetime
import sys

sys.path.insert(0, ".")
from spike_w3 import common
from spike_w3.common import load_config
from spike_w3.predictor import (
    build_plan_anchor_tables,
    ensure_8h_gate_log_table,
    log_8h_gate,
)


def _conn():
    conn = common.connect()
    conn.cursor().execute("SET TIME ZONE 'Asia/Shanghai'")
    return conn


def test_p8_day_clock_anchor_11h_zero_drift():
    """②日班 clock 锚：11h 班 8h 锚=13:00（现状），p8 应与旧固定 13:00 一致（零漂移）。"""
    conn = _conn()
    cfg = load_config()
    tables = build_plan_anchor_tables(conn, cfg, [datetime.date(2026, 11, 7)])
    p8 = tables["p8"]["2026-11-07"]
    # 11h 日班（day_hours=11）：p8 day 应非 None（13:00 锚，历史混合）
    assert p8["day"] is not None, "11h 日班 p8 day 不应 None"
    # 11h 的 13:00 锚 = 旧固定口径 → 零漂移（p8 day ≈ 0.7266，与旧口径一致）
    assert 0.7 < p8["day"] < 0.75, f"11h 日班 p8 day 应在 0.7~0.75（零漂移），实际 {p8['day']}"
    conn.close()


def test_p8_mid_type_filtering_not_none():
    """②中班 type 筛选：p8 mid 应非 None（B-1 修复前恒 None）。"""
    conn = _conn()
    cfg = load_config()
    tables = build_plan_anchor_tables(conn, cfg, [datetime.date(2026, 11, 7)])
    p8 = tables["p8"]["2026-11-07"]
    # 11-07 中班（mid_hours=11）：p8 mid 应非 None（type 筛选找到同班型样本）
    assert p8["mid"] is not None, "11h 中班 p8 mid 不应 None（B-1 修复：ddk 键格式）"
    assert 0.8 < p8["mid"] < 0.95, f"11h 中班 p8 mid 应在 0.8~0.95，实际 {p8['mid']}"
    conn.close()


def test_ensure_8h_gate_log_table():
    """③ensure_8h_gate_log_table：建表不报错，表存在。"""
    conn = _conn()
    ensure_8h_gate_log_table(conn)
    cur = conn.cursor()
    cur.execute("SELECT count(*) FROM information_schema.tables WHERE table_schema='dss' AND table_name='work_8h_gate_log'")
    assert cur.fetchone()[0] == 1, "dss.work_8h_gate_log 表应存在"
    conn.close()


def test_log_8h_gate_inserts_scalar_p8():
    """③log_8h_gate：p8（dict）按 shift.kind 取标量插入（B-2 修复：不崩）。幂等：测试后清理。"""
    conn = _conn()
    ensure_8h_gate_log_table(conn)
    cur = conn.cursor()
    # 幂等：先清理本测试要插的行
    cur.execute("DELETE FROM dss.work_8h_gate_log WHERE shift_date='2099-01-01' AND shift_kind='mid'")
    conn.commit()
    # 构造一个假 result（p8 是 dict，a_g8 是标量）
    fake_result = {
        "pred": 312.0, "a": 300, "source": "test_fake", "gated": True,
        "h_plan": 347.0, "dprog8": None, "mprog8": -0.13, "e_day": -0.10,
        "p8": {"day": 0.72, "mid": 0.89}, "a_g8": 267,
    }
    shift = type("Shift", (), {"day": datetime.date(2099, 1, 1), "kind": "mid",
                                "type": "11h", "work_start": datetime.datetime(2099, 1, 1, 16, 30)})()
    logged = set()
    log_8h_gate(conn, shift, datetime.datetime(2099, 1, 2, 0, 30), fake_result, logged)
    assert "2099-01-01_mid" in logged, "应记录到 logged 集"
    cur.execute("SELECT p8, a_g8 FROM dss.work_8h_gate_log WHERE shift_date='2099-01-01' AND shift_kind='mid'")
    row = cur.fetchone()
    assert row is not None, "应有 DB 记录"
    assert abs(row[0] - 0.89) < 0.001, f"p8 列应存 mid 标量 0.89，实际 {row[0]}"
    assert row[1] == 267, f"a_g8 列应存 267，实际 {row[1]}"
    # 幂等：清理本测试插入的行
    cur.execute("DELETE FROM dss.work_8h_gate_log WHERE shift_date='2099-01-01' AND shift_kind='mid'")
    conn.commit()
    conn.close()


def test_log_8h_gate_dedup():
    """③log_8h_gate：同班重复调用不重复记录（logged 集去重）。幂等：测试后清理。"""
    conn = _conn()
    ensure_8h_gate_log_table(conn)
    cur = conn.cursor()
    # 幂等：先清理本测试要插的行
    cur.execute("DELETE FROM dss.work_8h_gate_log WHERE shift_date='2099-01-02' AND shift_kind='day'")
    conn.commit()
    fake_result = {
        "pred": 312.0, "a": 300, "source": "test_fake", "gated": False,
        "h_plan": 347.0, "dprog8": -0.15, "mprog8": None, "e_day": None,
        "p8": {"day": 0.72, "mid": 0.89}, "a_g8": 267,
    }
    shift = type("Shift", (), {"day": datetime.date(2099, 1, 2), "kind": "day",
                                "type": "11h", "work_start": datetime.datetime(2099, 1, 2, 5, 0)})()
    logged = set()
    log_8h_gate(conn, shift, datetime.datetime(2099, 1, 2, 13, 0), fake_result, logged)
    log_8h_gate(conn, shift, datetime.datetime(2099, 1, 2, 13, 5), fake_result, logged)  # 重复
    assert len(logged) == 1, "logged 集应只有 1 个"
    cur.execute("SELECT count(*) FROM dss.work_8h_gate_log WHERE shift_date='2099-01-02' AND shift_kind='day'")
    assert cur.fetchone()[0] == 1, "应只有 1 条 DB 记录（去重）"
    # 幂等：清理本测试插入的行
    cur.execute("DELETE FROM dss.work_8h_gate_log WHERE shift_date='2099-01-02' AND shift_kind='day'")
    conn.commit()
    conn.close()
