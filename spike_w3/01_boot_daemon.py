# -*- coding: utf-8 -*-
"""工单B 工作项2 L6：作息计划守护脚本（hash 变化 → 重启进程，闭合 N3）。

设计（v2.1 方案）+ cc 复审修复（P1-1/P1-2/P2-1/P2-2/P2-3/P3）：
- **轮询**：每 DSS_PLAN_POLL_SEC（默认 300s = 5min，对齐主循环网格）查 plan_inbox 文件指纹
  （plan_loader.plan_file_fingerprint，只算 (文件名, sha256) 有序集，不解析）。
- **原子写（防写入中读半截）**：新指纹须**连续两轮一致**才触发重启（单轮变化可能是写入中）。
- **重启**：terminate 守护的 daemon 子进程 → 重启（一次性刷新 plan/engine/cache/帧全部状态）。
  实测重启成本 ~30s，丢 1 帧；若变更落在班中，SOP 允许。
- **P1-1 编码**：子进程 env 固定 PYTHONIOENCODING=utf-8 + PYTHONUTF8=1 + cwd=repo_root
  （Task Scheduler 直启形态不崩、日志编码一致）。
- **P1-2 冲突告警**：_row_count 区分 ValueError（冲突）；reason 增「冲突→None→全班回退」分支；
  启动 rows_prev<0 也 [ALARM]。
- **P2-1 守护不崩**：主循环每轮 try/except Exception + continue；Popen 启动失败也捕获重试。
- **P2-2 cwd**：main() os.chdir(repo_root)（Task Scheduler 默认 cwd=System32 → 不崩、日志落对位置）。
- **P2-3 KW47 缺失告警**：启动 + 每轮检查当前 ISO 周计划文件存在性；缺失 → [ALARM] plan_gap。
- **崩溃重启**：daemon 子进程意外退出 → 自动拉起；重启风暴保护 MIN_RESTART_INTERVAL_SEC。
- **fail-safe**：守护自身异常不崩（每轮 try/except），重启风暴保护。
- 零新第三方依赖（标准库 subprocess/os/signal）。日志走工作项1 的 setup_online_logging 单 sink。

运行：`conda run --no-capture-output -n paint-dss python -u spike_w3/01_boot_daemon.py`
（守护 01_boot_online.py 主循环；生产由 Task Scheduler 开机任务拉起本守护，Start in=仓库根。）
"""
from __future__ import annotations

import logging
import os
import re
import subprocess
import sys
import time
from datetime import date
from pathlib import Path

# 项目根入 sys.path（同 01_boot_online 约定）
_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _REPO_ROOT)

from spike_w3.common import load_config  # noqa: E402
from spike_w3.dashboard import (  # noqa: E402
    _alarm_logger, _frame_logger, setup_online_logging,
)
from spike_w3 import plan_loader  # noqa: E402

# 重启风暴保护：两次重启最小间隔（秒），防坏计划文件导致疯狂重启
MIN_RESTART_INTERVAL_SEC = float(os.environ.get("DSS_DAEMON_MIN_RESTART", "60"))
POLL_SEC = float(os.environ.get("DSS_PLAN_POLL_SEC", "300"))


def _spawn_daemon(log_path: Path) -> subprocess.Popen:
    """启动 daemon 子进程（01_boot_online.py 主循环）。

    P1-1：env 固定 PYTHONIOENCODING=utf-8 + PYTHONUTF8=1（Task Scheduler 直启形态编码一致不崩）；
    cwd=repo_root（P2-2：不依赖调用方 cwd）。stdout/stderr 追加到守护日志。
    """
    log_path.parent.mkdir(parents=True, exist_ok=True)
    log_file = open(log_path, "a", encoding="utf-8")
    env = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"}
    cmd = [sys.executable, "-u", os.path.join(_REPO_ROOT, "spike_w3", "01_boot_online.py")]
    proc = subprocess.Popen(cmd, stdout=log_file, stderr=subprocess.STDOUT,
                            cwd=_REPO_ROOT, env=env)
    # P3-8 修复：父进程显式关闭自己的日志句柄（子进程 Popen 时已继承独立 fd，父关不影响子写）。
    try:
        log_file.close()
    except Exception:
        pass
    return proc


def _stop_daemon(proc: subprocess.Popen, timeout: float = 30.0) -> None:
    """terminate → 等待 → 超时 kill。fail-safe：异常不抛。"""
    if proc is None or proc.poll() is not None:
        return  # 未启动或已退出
    try:
        proc.terminate()
        try:
            proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=10)
    except Exception as e:
        _alarm_logger.warning(f"[ALARM] daemon 停止异常（不阻塞）：{e!r}")


def _row_count(cfg) -> tuple:
    """当前 plan 行数 + 冲突标志（P1-2：区分 ValueError 冲突）。

    返回 (行数, is_conflict)：
    - 冲突（跨文件同日期不同值 ValueError）→ (-1, True)。
    - 空目录 / 无文件 → (0, False)。
    - 正常 → (N, False)。
    - 其他异常（坏文件等）→ (-1, False)。
    fail-safe：任何异常不抛。
    """
    try:
        w = plan_loader.load_plan(cfg.plan_folder)
        return (len(w.rows) if w else 0, False)
    except ValueError:
        return (-1, True)   # 跨文件冲突
    except Exception:
        return (-1, False)  # 其他异常


def _current_week_plan_status(cfg) -> str:
    """当前 ISO 周计划文件存在性（P2-3：KW47 未投放 → 全班回退，须显式告警）。

    返回 'ok'（本周计划文件存在）/ 'missing'（缺失）。fail-safe。
    """
    try:
        today = date.today()
        iso_year, iso_week, _ = today.isocalendar()
        pattern = re.compile(
            rf"^week_plan_{iso_year}KW{iso_week:02d}.*\.(csv|xlsx|xls)$", re.IGNORECASE)
        folder = Path(cfg.plan_folder)
        if folder.is_dir():
            files = [p for p in folder.iterdir() if p.is_file() and pattern.match(p.name)]
        else:
            files = []
        return "ok" if files else "missing"
    except Exception:
        return "ok"   # 检查失败不阻断（fail-safe，不误报）


def fingerprint_action(fp_prev: str, pending_fp, fp_now: str) -> str:
    """L6 原子写两轮稳定逻辑（纯函数，可测）。

    返回：
    - "none"     指纹无变（fp_now==fp_prev）→ 不动作（清候选）。
    - "candidate" 第一轮变化（fp_now≠fp_prev 且 ≠pending_fp）→ 记候选，不重启。
    - "restart"   第二轮确认（fp_now==pending_fp）→ 重启。
    """
    if fp_now == fp_prev:
        return "none"
    if fp_now == pending_fp:
        return "restart"
    return "candidate"


def _restart_daemon(proc, log_path: Path, reason: str) -> tuple:
    """停止旧 daemon + 拉起新 daemon + 记日志。返回 (新proc, 是否成功)。fail-safe。"""
    _stop_daemon(proc)
    try:
        new_proc = _spawn_daemon(log_path)
    except Exception as e:
        _alarm_logger.warning(f"[ALARM] daemon 重启拉起失败（{reason}）：{e!r}，下轮重试")
        return None, False
    _alarm_logger.info(f"[ALARM] daemon 重启(pid={new_proc.pid}) 原因={reason}")
    return new_proc, True


def main() -> None:
    # P2-2：固定工作目录到仓库根（Task Scheduler 默认 cwd=System32 → 相对路径全错、日志落错位置）。
    os.chdir(_REPO_ROOT)
    cfg = load_config()
    setup_online_logging()
    log_path = Path("logs") / "dss_daemon.log"
    _frame_logger.info(f"[DAEMON] 启动 plan_folder={cfg.plan_folder} poll={POLL_SEC}s "
                       f"min_restart={MIN_RESTART_INTERVAL_SEC}s cwd={os.getcwd()}")

    fp_prev = plan_loader.plan_file_fingerprint(cfg.plan_folder)
    rows_prev, conflict_prev = _row_count(cfg)
    # P1-2：启动即冲突/不可读 → [ALARM]（不静默）。
    if conflict_prev:
        _alarm_logger.warning(f"[ALARM] plan_gap 启动冲突：跨文件同日期不同值 → None → 全班回退"
                              f"（须原地覆盖同名文件修复，不新增副本）")
    elif rows_prev < 0:
        _alarm_logger.warning(f"[ALARM] plan_gap 启动不可读：plan 解析异常 → 全班回退自学")
    # P2-3：当前 ISO 周计划文件缺失 → [ALARM]（KW47 未投放 → 每天全班回退）。
    wk_status = _current_week_plan_status(cfg)
    if wk_status == "missing":
        iso = date.today().isocalendar()
        _alarm_logger.warning(f"[ALARM] plan_gap 当前周 KW{iso[1]:02d} 计划文件缺失 → 全班回退"
                              f"（部署检查单：试运行启动前必须就位 + 覆盖到试运行结束）")
    _frame_logger.info(f"[DAEMON] 初始指纹={fp_prev[:12]} 行数={rows_prev} 冲突={conflict_prev} "
                       f"本周计划={wk_status}")

    pending_fp = None       # 候选新指纹（待第二轮确认，原子写防写入中）
    last_restart = 0.0
    wk_alarm_active = False  # P2-3 周计划缺失报警 on-change 状态
    proc = None
    try:
        proc, _ = _restart_daemon(None, log_path, "启动")
    except Exception as e:
        _alarm_logger.warning(f"[ALARM] daemon 启动失败：{e!r}，进入轮询重试")
        proc = None
    if proc is None:
        last_restart = time.time()

    try:
        while True:
            time.sleep(POLL_SEC)
            now = time.time()
            # P2-1：每轮 try/except Exception + continue（守护自身异常不崩，下轮继续）。
            try:
                # —— 崩溃重启：daemon 意外退出 → 自动拉起 ——
                if proc is None or proc.poll() is not None:
                    if proc is not None:
                        _alarm_logger.warning(
                            f"[ALARM] daemon 意外退出 exit={proc.returncode} → 自动重启")
                    else:
                        _alarm_logger.warning(f"[ALARM] daemon 未运行 → 拉起")
                    if now - last_restart >= MIN_RESTART_INTERVAL_SEC:
                        proc, ok = _restart_daemon(proc, log_path, "崩溃/未运行拉起")
                        if ok:
                            last_restart = now
                        continue
                    else:
                        continue   # 重启风暴保护：未到最小间隔，下轮再试

                # —— 哈希轮询：指纹比对（原子写两轮稳定，纯函数 fingerprint_action 判定）——
                fp_now = plan_loader.plan_file_fingerprint(cfg.plan_folder)
                action = fingerprint_action(fp_prev, pending_fp, fp_now)
                if action == "none":
                    pending_fp = None   # 无变化 → 清空候选
                elif action == "candidate":
                    pending_fp = fp_now   # 第一轮 → 记候选，下轮再比对
                else:   # action == "restart"：第二轮确认 → 重启
                    rows_now, conflict_now = _row_count(cfg)
                    if fp_now == "empty":
                        reason = "plan 从有变无（文件全删）→ 兜底自学"
                    elif conflict_now:
                        reason = "plan 跨文件冲突 → None → 全班回退（须原地覆盖同名文件修复）"
                    elif rows_prev >= 0 and rows_now >= 0 and rows_now < rows_prev:
                        reason = f"plan 行数下降 {rows_prev}→{rows_now}（可能删周/坏文件）"
                    else:
                        reason = "plan 文件变更（修订/新增周）"
                    # P3：哈希重启也走重启风暴保护（最小间隔）。
                    if now - last_restart < MIN_RESTART_INTERVAL_SEC:
                        _alarm_logger.warning(
                            f"[ALARM] plan 变更检测到（{reason}）但重启风暴保护未到间隔，延后")
                        continue
                    _alarm_logger.warning(
                        f"[ALARM] plan_gap/变更 触发重启：{reason} "
                        f"指纹 {fp_prev[:12]}→{fp_now[:12]} 行数 {rows_prev}→{rows_now} "
                        f"冲突 {conflict_prev}→{conflict_now}")
                    proc, ok = _restart_daemon(proc, log_path, reason)
                    if ok:
                        fp_prev = fp_now
                        rows_prev, conflict_prev = rows_now, conflict_now
                        pending_fp = None
                        last_restart = now

                # —— P2-3：当前 ISO 周计划文件缺失 → [ALARM] plan_gap（on-change）——
                wk_now = _current_week_plan_status(cfg) == "missing"
                if wk_now != wk_alarm_active:
                    iso = date.today().isocalendar()
                    if wk_now:
                        _alarm_logger.warning(
                            f"[ALARM] plan_gap 当前周 KW{iso[1]:02d} 计划文件缺失 → 全班回退"
                            f"（部署检查单：必须就位 + 覆盖到试运行结束）")
                    else:
                        _alarm_logger.info(f"[ALARM] plan_gap 恢复：当前周 KW{iso[1]:02d} 计划文件已就位")
                    wk_alarm_active = wk_now
            except Exception as e_round:
                # P2-1：本轮异常不崩守护，记日志 + 下轮继续。
                _alarm_logger.warning(f"[ALARM] 守护轮询异常（不崩，下轮继续）：{e_round!r}")
    except KeyboardInterrupt:
        _frame_logger.info("[DAEMON] 收到 Ctrl+C，停止 daemon")
        _stop_daemon(proc)
        raise
    finally:
        _stop_daemon(proc)


if __name__ == "__main__":
    main()
