# -*- coding: utf-8 -*-
"""主线车原表月度重训编排器（F4，2026-11-09）。

单入口：算 7 周滚动窗（最新数据 − 49 天 → 最新数据），按「先原表后 2D」顺序调
W1 学习器 → W2 学习器 → 2D 编排器（2D 由原表派生，原表重训后须重派 2D）。
每个学习步骤自带 vlock 治理（F3：审批硬闸 + 快照 + before/after 日志），本编排器只负责
算窗 + 排顺序 + 透传 --approved-by / --reason。

红线：
- 窗 = 7 周滚动（对齐 2D 协议），不是 4 月固定窗。止于最新数据、向前推 49 天。
- --approved-by 必填（无默认，缺则拒跑）。
- 顺序：先原表（W1→W2），后 2D。
- --dry-run 只算窗 + 打印命令清单，不实际执行（测试/核对用）。

用法：
  conda run --no-capture-output -n paint-dss python -u spike_w3/run_mainline_retrain.py --approved-by julius(20261201)
  conda run --no-capture-output -n paint-dss python -u spike_w3/run_mainline_retrain.py --dry-run
"""
from __future__ import annotations

import argparse
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from spike_w1 import common
from spike_w3 import version_lock as vlock

CST = ZoneInfo("Asia/Shanghai")
WINDOW_DAYS = 49  # 7 周（对齐 2D 协议 retrain_protocol.md §1）
STAB_WINDOW_DAYS = 84  # 12 周（2D 稳定性窗，retrain_protocol.md §4：宽窗保证 ≥3 个有效稳定周）


def latest_data_date(conn) -> datetime:
    """最新数据时间（ods.carbody_history.max DATE_EVT，Asia/Shanghai）。"""
    cur = conn.cursor()
    try:
        cur.execute("SET TIME ZONE 'Asia/Shanghai'")
        cur.execute('SELECT max("DATE_EVT") FROM ods.carbody_history')
        row = cur.fetchone()
        return row[0]
    finally:
        cur.close()


def compute_window(conn) -> tuple[datetime, datetime]:
    """7 周滚动窗：(最新数据 − 49 天, 最新数据)。止于最新数据、向前推 49 天。"""
    we = latest_data_date(conn)
    ws = we - timedelta(days=WINDOW_DAYS)
    return ws, we


def build_steps(ws: datetime, we: datetime, approved_by: str, reason: str) -> list[list[str]]:
    """构造「先原表后 2D」三步命令清单（subprocess 调，各带自己的 vlock 治理）。

    F4-01/F4-02（codebuddy）：子步骤都是连库脚本 → 一律用 conda run 包装（P01：裸 python.exe 直调连库脚本
    在 psycopg2.connect 处 access violation），且带 -u（P29：unbuffered，日志随写随刷、不空）。
    """
    py = ["conda", "run", "--no-capture-output", "-n", "paint-dss", "python", "-u"]
    w1 = f"{ws:%Y-%m-%d}"
    w2e = f"{we:%Y-%m-%d}"
    return [
        # 1) W1 主线原表（dim_remaining_time / dim_station_takt / dim_future_flag / dim_loop_duration）
        py + ["spike_w1/01_learn_takt.py", "--win-start", w1, "--win-end", w2e,
              "--approved-by", approved_by, "--reason", reason],
        # 2) W2 主线原表（v2_* 六表 + 净延误表；读 W1 dim_remaining_time 只读 → 须在 W1 后）
        py + ["spike_w2/01_learn_v2.py", "--learn-start", w1, "--learn-end", w2e,
              "--approved-by", approved_by, "--reason", reason],
        # 3) 2D 派生表（由原表派生 → 须在原表后；自带 N9/Σ守恒/原子交换门；稳定性窗 = 12 周滚动，
        #    不传 --stab-start 会回退硬编码 2026-07-20 旧窗，故显式传最新−84天）
        py + ["spike_w3/run_2d_learn_pipeline.py", "--win-start", w1, "--win-end", w2e,
              "--stab-start", f"{we - timedelta(days=STAB_WINDOW_DAYS):%Y-%m-%d}", "--stab-end", w2e,
              "--approved-by", approved_by, "--reason", reason],
    ]


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description="主线车原表月度重训编排器（7 周滚动窗，先原表后 2D）")
    ap.add_argument("--approved-by", default="user",
                    help="批准人（必填且须为真实批准人，默认 user 拒跑；透传给 W1/W2/2D）")
    ap.add_argument("--reason", default="主线车原表月度重训（7 周滚动窗，F4）", help="重训理由（透传）")
    ap.add_argument("--dry-run", action="store_true", help="只算窗 + 打印命令清单，不实际执行")
    a = ap.parse_args()

    # 审批门：防误覆盖。--dry-run 只算窗 + 打印命令、不实际覆盖 → 不需批准人（但命令清单里仍透传 --approved-by）
    if not a.dry_run and not vlock.check_approved(a.approved_by):
        print("[gate] FAIL：--approved-by 必填且须为真实批准人（主线原表重训，治理三件套）")
        return 1

    conn = common.connect()
    ws, we = compute_window(conn)
    conn.close()
    print(f"[window] 7 周滚动窗：{ws:%Y-%m-%d} → {we:%Y-%m-%d}（最新数据 {we:%Y-%m-%d %H:%M}）")

    steps = build_steps(ws, we, a.approved_by, a.reason)
    for i, cmd in enumerate(steps, 1):
        label = ("W1 主线原表", "W2 主线原表", "2D 派生表")[i - 1]
        if a.dry_run:
            # F4-08（codebuddy）：dry-run 打印批准人用占位符，避免误导「照打印命令直接执行」（默认 user 会被下游闸拒）。
            # R-01（codebuddy 二轮）：按 --approved-by 索引定点替换，避免全量等值替换误遮 conda wrapper 的 python token。
            disp = list(cmd)
            if "--approved-by" in disp:
                disp[disp.index("--approved-by") + 1] = "<批准人>"
            print(f"[dry-run] 步骤{i}（{label}）：{' '.join(disp)}")
            continue
        print(f"\n=== 步骤{i}（{label}）===\n{' '.join(cmd)}")
        rc = subprocess.run(cmd, cwd=str(ROOT)).returncode
        if rc != 0:
            # F4-06（codebuddy）：跨脚本非原子，失败无回滚 → 可能留「W1 新 + W2/2D 旧」混合代状态，显式告警
            print(f"[FAIL] 步骤{i}（{label}）rc={rc} → 中止（不继续后续步骤）")
            print(f"[WARN] 现网可能处于跨代不一致（已跑的步骤已覆盖、未跑的仍是旧代）。")
            print(f"       恢复：重跑本入口（从头）或人工回滚 F3 的 _bak_<tag> 快照。")
            return rc
    if a.dry_run:
        print("\n[dry-run] 完成（未实际执行）")
    else:
        print("\n[OK] 主线原表月度重训完成（W1 → W2 → 2D，7 周滚动窗）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
