# -*- coding: utf-8 -*-
"""工单B 工作项3 L4：8h 影子门控周报 render_md 测试（纯函数，无 DB）。

覆盖：
- 样本 <14 → 只报数不定阈值。
- 样本 ≥14 → 定阈值。
- 空周 → N/A + 无已评估班占位。
- 分母 = 已评估班（非全部生产班）。
"""
from __future__ import annotations

import importlib.util
import os
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
TZ = ZoneInfo("Asia/Shanghai")


def _load_report():
    p = ROOT / "spike_w3" / "09_eight_hour_weekly_report.py"
    spec = importlib.util.spec_from_file_location("eight_hour_weekly_report", p)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _row(shift_date, kind="day", gated=False, p8=-0.1, dprog8=-0.2, mprog8=None, e_day=0.8,
         a_g8=100, h_plan=500.0, pred=480.0, source="plan_anchor_gated", shift_type="11h"):
    return {"shift_date": shift_date, "shift_kind": kind, "shift_type": shift_type,
            "eval_time": datetime(2026, 11, 16, 13, 0, tzinfo=TZ), "a_g8": a_g8, "p8": p8,
            "dprog8": dprog8, "mprog8": mprog8, "e_day": e_day, "gated": gated,
            "h_plan": h_plan, "pred": pred, "source": source}


def test_render_md_sample_below_threshold():
    r = _load_report()
    week_start = date(2026, 11, 16)
    rows = [_row(date(2026, 11, 16), gated=True), _row(date(2026, 11, 17))]
    md = r.render_md(rows, week_start)
    assert "已评估班：**2**" in md
    assert "触发班（gated=True）：**1**" in md
    assert "触发率：50.0%" in md
    assert "只报数，不定阈值" in md, f"样本<14 应只报数：\n{md}"


def test_render_md_sample_meets_threshold():
    r = _load_report()
    week_start = date(2026, 11, 16)
    rows = [_row(date(2026, 11, 16 + i % 7), gated=(i < 2)) for i in range(14)]
    # 14 行但日期可能跨周；确保都在周内
    rows = [_row(date(2026, 11, 16), gated=(i < 2), kind=("day" if i % 2 == 0 else "mid")) for i in range(14)]
    md = r.render_md(rows, week_start)
    assert "已评估班：**14**" in md
    assert "可定阈值" in md, f"样本≥14 应定阈值：\n{md}"
    assert "待班末核对" in md


def test_render_md_empty_week():
    r = _load_report()
    week_start = date(2026, 11, 16)
    md = r.render_md([], week_start)
    assert "已评估班：**0**" in md
    assert "N/A（无已评估班）" in md
    assert "本周无已评估班" in md


def test_render_md_denominator_is_evaluated_only():
    r = _load_report()
    week_start = date(2026, 11, 16)
    # 只有 3 个已评估班（分母=3，非全部生产班）
    rows = [_row(date(2026, 11, 16)), _row(date(2026, 11, 17)), _row(date(2026, 11, 18), gated=True)]
    md = r.render_md(rows, week_start)
    assert "已评估班：**3**" in md
    assert "触发率：33.3%" in md


def test_render_md_null_fields_row():
    r = _load_report()
    week_start = date(2026, 11, 16)
    # 日班行 mprog8=None（日班无中班进度）→ 仍渲染（走 null 分支）
    rows = [_row(date(2026, 11, 16), kind="day", mprog8=None)]
    md = r.render_md(rows, week_start)
    assert "2026-11-16" in md and "| day |" in md


# --- 工单B 工作项3 L3：p5 月度检查 _Tee（双写 stdout+日志 + fail-safe） ---
def _load_p5():
    p = ROOT / "spike_w3" / "08_p5_freshness_check.py"
    spec = importlib.util.spec_from_file_location("p5_freshness_check", p)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_p5_tee_writes_both(tmp_path, capsys):
    p5 = _load_p5()
    log = tmp_path / "p5_freshness_202611.log"
    tee = p5._Tee(log)
    tee.write("hello\n")
    tee.flush()
    tee.close()
    out = capsys.readouterr().out
    assert "hello" in out, f"stdout 应含 hello：{out!r}"
    assert log.exists() and "hello" in log.read_text(encoding="utf-8")


def test_p5_tee_failsafe_unwritable(tmp_path):
    p5 = _load_p5()
    # 不可写路径 → _Tee 不抛（fail-safe），write 仍走 stdout
    bad = tmp_path / "nonexistent_dir" / "x.log"
    tee = p5._Tee(bad)
    tee.write("still-ok\n")   # 不抛
    tee.close()
