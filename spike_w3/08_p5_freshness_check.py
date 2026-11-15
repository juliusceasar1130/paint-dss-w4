# -*- coding: utf-8 -*-
"""工单B P2-A：p5 月度新鲜度监控（cc p5 新鲜度研究 2026-11-11，output/工单B-p5新鲜度与整天连续门控研究_cc_20261111.md 子研究A）。

监控对象：班型 k ∈ {day, mid} 的「近 28 个有效生产日的 A5/act 中位」与「当日因果 56d p5_k」的相对偏离。
告警条件：|M28_k − P5_k| / P5_k > 0.05 → 记「p5 新鲜度漂移告警（k 班型，方向：实际 {高/低} 于 p5）」。
动作：不重训、不改窗（p5 活算无需重训）；只报漂移 + 提示运营（逐班门控触发率可能变化）。
逐日 >5% 会天天误报（半数天偏离 p5 >10% 是噪声），须月度中位平滑。
落点：独立脚本（随主线重训一起跑，或单独月度检查）。结果登记 BM 线程笔记 + 月度重训任务检查表。

口径（与 _p5 同）：有效生产日 = act≥50 且 a5>0。A5 = 日班 [04:45,10:00)（10:00 时钟锚，非 attr_start+5h=09:45）/ 中班 [16:30,21:30)（下线计数，78202 前缀，4 出口站 DISTINCT）。
跑：conda run --no-capture-output -n paint-dss python -u spike_w3/08_p5_freshness_check.py
"""
import datetime
import os
import statistics
import sys
from pathlib import Path

sys.path.insert(0, ".")
from spike_w3 import common
from spike_w3.common import load_config, EXIT_STATIONS


class _Tee:
    """同时写 stdout + 日志文件（L3：输出 logs/p5_freshness_YYYYMM.log，巡检 SOP 读）。fail-safe：文件写失败不崩。"""
    def __init__(self, log_path: Path):
        self._out = sys.stdout
        try:
            log_path.parent.mkdir(parents=True, exist_ok=True)
            self._fh = open(log_path, "a", encoding="utf-8")
        except Exception:
            self._fh = None

    def write(self, s: str):
        # P2-1 修复：stdout 也保护（Task Scheduler 无控制台时 sys.stdout 为 None 或 GBK 编码，
        # 「✓」U+2713 不在 GBK → UnicodeEncodeError；两者都会让月跑在第一处「✓」前崩溃、日志只留半截）。
        try:
            self._out.write(s)
        except Exception:
            pass   # stdout 写失败不崩（日志文件仍有完整内容）
        if self._fh is not None:
            try:
                self._fh.write(s)
            except Exception:
                pass

    def flush(self):
        self._out.flush()
        if self._fh is not None:
            self._fh.flush()

    def close(self):
        if self._fh is not None:
            try:
                self._fh.close()
            except Exception:
                pass


def _cnt(cur, lo, hi):
    exit_in = ",".join(f"'{e}'" for e in EXIT_STATIONS)
    cur.execute(
        f"""SELECT count(DISTINCT "BODY_ID") FROM ods.carbody_history
            WHERE "BODY_ID" LIKE '78202%%' AND "RW_STATION_ID" IN ({exit_in})
              AND "DATE_EVT" >= %s AND "DATE_EVT" < %s""",
        (lo, hi),
    )
    return cur.fetchone()[0]


def main():
    conn = common.connect()
    cur = conn.cursor()
    cur.execute("SET TIME ZONE 'Asia/Shanghai'")
    cfg = load_config()
    today = datetime.date.today()
    # 工单B 工作项3 L3：日志落盘 logs/p5_freshness_YYYYMM.log（Task Scheduler 月跑，巡检 SOP 读）。
    _log_path = Path("logs") / f"p5_freshness_{today.strftime('%Y%m')}.log"
    _tee = _Tee(_log_path)
    def print(*a, **k):   # noqa: A001 - 重定义 print 走 tee（stdout + 日志文件）
        _tee.write(" ".join(str(x) for x in a) + ("\n" if k.get("end", "\n") == "\n" else k.get("end", "")))
    print("=" * 70)
    print(f"【p5 月度新鲜度监控】{today.isoformat()} → {_log_path}")
    print("=" * 70)
    # 近 28 个有效生产日（往前扫，收满 28 个 act≥50 且 a5>0 的日）
    # 口径与 predictor._p5 同：日班 A5=[04:45,10:00)（10:00 时钟锚，非 attr_start+5h=09:45）、
    # 中班 A5=[16:30,21:30)（attr_start+5h）；act 日班=[04:45,16:30)、中班=[16:30,次日04:00)。
    for kind in ("day", "mid"):
        ratios = []
        d = today
        scanned = 0  # R-01 修复：回扫日历上界（数据不足 28 有效日时防近死循环）
        while len(ratios) < 28 and scanned < 120:
            d -= datetime.timedelta(days=1)
            scanned += 1
            ds = d.isoformat()
            # 当日 act（整班下线）
            if kind == "day":
                act_lo = datetime.datetime(d.year, d.month, d.day, 4, 45)
                act_hi = datetime.datetime(d.year, d.month, d.day, 16, 30)
                a5_lo = datetime.datetime(d.year, d.month, d.day, 4, 45)
                a5_hi = datetime.datetime(d.year, d.month, d.day, 10, 0)  # F-01 修复：10:00 时钟锚（_p5 同口径），非 04:45+5h=09:45
            else:
                # 中班跨日：16:30 → 次日 04:00
                act_lo = datetime.datetime(d.year, d.month, d.day, 16, 30)
                next_d = d + datetime.timedelta(days=1)
                act_hi = datetime.datetime(next_d.year, next_d.month, next_d.day, 4, 0)
                a5_lo = datetime.datetime(d.year, d.month, d.day, 16, 30)
                a5_hi = datetime.datetime(d.year, d.month, d.day, 21, 30)  # attr_start+5h
            act = _cnt(cur, act_lo, act_hi)
            if act < 50:
                continue
            a5 = _cnt(cur, a5_lo, a5_hi)
            if a5 <= 0:
                continue
            ratios.append(a5 / act)
        if len(ratios) < 5:
            print(f"{kind} 班：有效生产日不足（{len(ratios)}<5，回扫 {scanned} 天），跳过")
            if scanned >= 120:
                print(f"  → ⚠️ 回扫达 120 天上界仍未收满 28 有效日，数据可能不足，请人工核对。")
            continue
        m28 = statistics.median(ratios)
        # 当日因果 56d p5（直接调 build_plan_anchor_tables 的 _p5 逻辑，或现算）
        # 简化：用 build_plan_anchor_tables 取当日 p5
        from spike_w3.predictor import build_plan_anchor_tables
        tables = build_plan_anchor_tables(conn, cfg, [today])
        p5 = (tables.get("p5") or {}).get(today.isoformat()) or {}
        p5_k = p5.get(kind)
        if p5_k is None:
            print(f"{kind} 班：当日因果 56d p5 不可用（样本<5），跳过")
            continue
        dev = (m28 - p5_k) / p5_k
        direction = "实际高于 p5（p5 低估）" if dev > 0 else "实际低于 p5（p5 高估）"
        # 工单B 工作项3 L3：漂移行统一 [ALARM] p5_drift（巡检 SOP / 报警联动认此标记）。
        alert = "[ALARM] p5_drift" if abs(dev) > 0.05 else "✓ 正常"
        print(f"{kind} 班：M28={m28:.4f}（{len(ratios)} 有效日）p5={p5_k:.4f} 偏离={dev*100:+.1f}% {alert}（{direction}）")
        if abs(dev) > 0.05:
            print(f"  → 提示：产线班内节奏已偏移，门控判别参照滞后，逐班门控触发率可能变化。请知悉，不重训、不改窗。")
    print("=" * 70)
    print("监控完成。结果请登记 BM 线程笔记 + 月度重训任务检查表。")
    _tee.close()
    conn.close()


if __name__ == "__main__":
    main()
