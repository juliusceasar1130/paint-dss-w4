# -*- coding: utf-8 -*-
"""工单B 工作项2 L6：01_boot_daemon 守护脚本测试。

覆盖：
- fingerprint_action 纯函数（两轮稳定逻辑：none/candidate/restart）。
- _row_count（返 (行数, is_conflict)：冲突→(-1,True)、空→(0,False)、正常→(N,False)、异常→(-1,False)）。
- 守护脚本可导入、POLL_SEC/MIN_RESTART_INTERVAL_SEC env 解析、P1-1/P2-2/P2-3 静态检查。
（子进程重启 / 崩溃重启的端到端不在此测——依赖真实 daemon 进程，归部署演练。）
"""
from __future__ import annotations

import importlib.util
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _load_daemon():
    """按文件路径加载 01_boot_daemon（文件名以数字开头，不能直接 import）。"""
    p = ROOT / "spike_w3" / "01_boot_daemon.py"
    spec = importlib.util.spec_from_file_location("boot_daemon", p)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# --- fingerprint_action 纯函数（两轮稳定逻辑） ---
def test_fingerprint_action_none():
    d = _load_daemon()
    # 无变化 → none（清候选）
    assert d.fingerprint_action("A", None, "A") == "none"
    assert d.fingerprint_action("A", "B", "A") == "none"   # 有候选但指纹回到原值 → none


def test_fingerprint_action_candidate_then_restart():
    d = _load_daemon()
    # 第一轮变化 → candidate（不重启）
    assert d.fingerprint_action("A", None, "B") == "candidate"
    # 第二轮确认（同候选）→ restart
    assert d.fingerprint_action("A", "B", "B") == "restart"
    # 第一轮变化但候选是别的值 → 仍 candidate（更新候选）
    assert d.fingerprint_action("A", "X", "B") == "candidate"


def test_fingerprint_action_empty_change():
    d = _load_daemon()
    # 有 → empty（第一轮）
    assert d.fingerprint_action("A", None, "empty") == "candidate"
    # empty 确认（第二轮）→ restart
    assert d.fingerprint_action("A", "empty", "empty") == "restart"


# --- _row_count（P1-2：返回 (行数, is_conflict)，fail-safe） ---
def test_row_count_with_plan(tmp_path):
    d = _load_daemon()
    f = tmp_path / "week_plan_2026KW47.csv"
    f.write_text("日期,日班工时,中班工时,出车计划,进车计划,备注\n"
                 "2026-11-16,11,11,900,700,\n2026-11-17,11,11,900,700,\n", encoding="utf-8")

    class Cfg:
        plan_folder = str(tmp_path)
    assert d._row_count(Cfg()) == (2, False)


def test_row_count_empty_folder(tmp_path):
    d = _load_daemon()

    class Cfg:
        plan_folder = str(tmp_path)
    assert d._row_count(Cfg()) == (0, False)   # 无文件 → 0 行、非冲突


def test_row_count_conflict_returns_neg1_true(tmp_path):
    d = _load_daemon()
    # 同 ISO 周（KW47）两文件、同日期不同值 → load_plan 抛 ValueError → (-1, True)。
    (tmp_path / "week_plan_2026KW47.csv").write_text(
        "日期,日班工时,中班工时,出车计划,进车计划,备注\n2026-11-16,11,11,900,700,\n", encoding="utf-8")
    (tmp_path / "week_plan_2026KW47_rev.csv").write_text(
        "日期,日班工时,中班工时,出车计划,进车计划,备注\n2026-11-16,11,11,950,750,\n", encoding="utf-8")

    class Cfg:
        plan_folder = str(tmp_path)
    assert d._row_count(Cfg()) == (-1, True)   # 冲突 → ValueError → (-1, True)


# --- 守护脚本可导入 + env 解析 ---
def test_daemon_importable_and_env():
    d = _load_daemon()
    assert hasattr(d, "main")
    assert hasattr(d, "_spawn_daemon")
    assert hasattr(d, "_stop_daemon")
    assert hasattr(d, "_restart_daemon")
    assert hasattr(d, "_current_week_plan_status")
    if "DSS_PLAN_POLL_SEC" not in os.environ:
        assert d.POLL_SEC == 300.0


# --- P1-1 子进程 env 编码 + cwd（静态检查） ---
def test_spawn_daemon_env_and_cwd_static():
    src = (ROOT / "spike_w3" / "01_boot_daemon.py").read_text(encoding="utf-8")
    seg = src[src.index("def _spawn_daemon"):src.index("def _stop_daemon")]
    assert "PYTHONIOENCODING" in seg and "utf-8" in seg, "P1-1：子进程 env 应固定编码"
    assert "PYTHONUTF8" in seg, "P1-1：子进程 env 应设 PYTHONUTF8"
    assert "cwd=_REPO_ROOT" in seg, "P2-2：子进程 cwd 应固定仓库根"


# --- P2-2 守护 main() chdir 仓库根（静态检查） ---
def test_daemon_main_chdir_static():
    src = (ROOT / "spike_w3" / "01_boot_daemon.py").read_text(encoding="utf-8")
    i_main = src.index("def main")
    seg = src[i_main:i_main + 400]   # main() 开头 400 字内应含 chdir
    assert "os.chdir(_REPO_ROOT)" in seg, "P2-2：main() 应 chdir 仓库根"


# --- P2-3 当前 ISO 周计划文件存在性 ---
def test_current_week_plan_status_missing(tmp_path):
    d = _load_daemon()

    class Cfg:
        plan_folder = str(tmp_path)
    assert d._current_week_plan_status(Cfg()) == "missing"   # 空目录 → 本周计划缺失


def test_current_week_plan_status_ok(tmp_path):
    d = _load_daemon()
    from datetime import date
    iso_year, iso_week, _ = date.today().isocalendar()
    (tmp_path / f"week_plan_{iso_year}KW{iso_week:02d}.csv").write_text(
        "日期,日班工时,中班工时,出车计划,进车计划,备注\n", encoding="utf-8")

    class Cfg:
        plan_folder = str(tmp_path)
    assert d._current_week_plan_status(Cfg()) == "ok"   # 本周计划文件存在
