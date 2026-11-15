# -*- coding: utf-8 -*-
"""工单B 工作项3 L4：8h 影子门控周报（work_8h_gate_log → Markdown）。

口径（v2.1 方案 §3 L4，闭合 N6）：
- **分母 = 已评估班**（work_8h_gate_log 有行的班，即 8h 门已评估；非全部生产班）。
- **样本 <14 只报数不定阈值**，≥14 再定阈值（对齐 ① 振幅指标攒样，不拍脑袋）。
- **横幅语义**：8h 误触发需班末 actual，在线只能显示"已触发（待班末核对）"，误触发率进周报。
- 不新增法定门（8h 门结构性不在法定 G2，仅影子观测）。
- 零新第三方依赖（psycopg2 + 标准库）。只读 SELECT dss.work_8h_gate_log。

运行：
    conda run --no-capture-output -n paint-dss python -u spike_w3/09_eight_hour_weekly_report.py \
        [--week 2026-W47] [--out-md output/8h影子门控周报-研究报告_20261121.md]
（缺省 --week = 最近 7 天；生产由 Task Scheduler 周度调度。）
"""
from __future__ import annotations

import argparse
import os
import sys
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from spike_w3 import common  # noqa: E402

TZ = ZoneInfo("Asia/Shanghai")
SAMPLE_THRESHOLD = 14   # 样本 <14 只报数不定阈值（v2.1 L4）


def _fetch_rows(conn) -> list:
    cur = conn.cursor()
    cur.execute("""SET TIME ZONE 'Asia/Shanghai'""")
    cur.execute("""
        SELECT shift_date, shift_kind, shift_type, eval_time, a_g8, p8,
               dprog8, mprog8, e_day, gated, h_plan, pred, source
        FROM dss.work_8h_gate_log
        ORDER BY shift_date, shift_kind""")
    cols = [d[0] for d in cur.description]
    rows = [dict(zip(cols, r)) for r in cur.fetchall()]
    conn.commit()
    return rows


def _in_week(d: date, week_start: date) -> bool:
    return week_start <= d < week_start + timedelta(days=7)


def render_md(rows: list, week_start: date) -> str:
    week_end = week_start + timedelta(days=7)
    week_rows = [r for r in rows if _in_week(r["shift_date"], week_start)]
    evaluated = len(week_rows)               # 分母 = 已评估班
    gated = sum(1 for r in week_rows if r["gated"])   # 触发数
    trigger_rate = (gated / evaluated) if evaluated else None
    lines = [
        f"# 8h 影子门控周报（{week_start.isoformat()} ~ {(week_end - timedelta(days=1)).isoformat()}）",
        "",
        f"> 生成：{datetime.now(TZ).strftime('%Y-%m-%d %H:%M')} ｜ 数据源：dss.work_8h_gate_log（只读）",
        f"> 口径：分母=已评估班（8h 门已评估，非全部生产班）；样本<{SAMPLE_THRESHOLD} 只报数不定阈值。",
        "",
        "## 汇总",
        "",
        f"- 已评估班：**{evaluated}**",
        f"- 触发班（gated=True）：**{gated}**",
        f"- 触发率：{f'{trigger_rate*100:.1f}%' if trigger_rate is not None else 'N/A（无已评估班）'}",
        "",
        "## 阈值判定",
        "",
    ]
    if evaluated < SAMPLE_THRESHOLD:
        lines.append(f"- 样本 {evaluated} < {SAMPLE_THRESHOLD}：**只报数，不定阈值**（继续攒样，对齐 ① 振幅指标）。")
    else:
        lines.append(f"- 样本 {evaluated} ≥ {SAMPLE_THRESHOLD}：可定阈值。触发率 {trigger_rate*100:.1f}%，"
                     f"误触发需班末 actual 核对（在线只记'已触发（待班末核对）'）。")
    lines += ["", "## 逐班明细", "",
              "| 日期 | 班 | 型 | A(8h) | p8 | dprog8 | mprog8 | e_day | gated | H_plan | pred | source |",
              "|:--|:--|:--|:--|:--|:--|:--|:--|:--|:--|:--|:--|"]
    # P3-1 修复：null 统一「—」（mprog8=None 等不显示 "None"）。
    def _f(v, nd=3):
        if v is None:
            return "—"
        if isinstance(v, float):
            return f"{v:.{nd}f}"
        return str(v)
    for r in week_rows:
        lines.append(
            f"| {r['shift_date'].isoformat()} | {r['shift_kind']} | {r['shift_type']} "
            f"| {_f(r['a_g8'], 0)} | {_f(r['p8'])} | {_f(r['dprog8'])} | {_f(r['mprog8'])} "
            f"| {_f(r['e_day'])} | {r['gated']} | {_f(r['h_plan'], 0)} | {_f(r['pred'], 0)} | {r['source']} |")
    if not week_rows:
        lines.append("| （本周无已评估班） | | | | | | | | | | | |")
    lines.append("")
    return "\n".join(lines)


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description="8h 影子门控周报")
    ap.add_argument("--week", default=None,
                    help="ISO 周起点 YYYY-MM-DD（缺省=上一完整 ISO 周，即上周一）")
    ap.add_argument("--out-md", default=None,
                    help="Markdown 输出路径（缺省 output/8h影子门控周报-研究报告_<日期>.md）")
    args = ap.parse_args(argv)

    if args.week:
        week_start = date.fromisoformat(args.week)
    else:
        today = datetime.now(TZ).date()
        # P2-2 修复：缺省 = 上一完整 ISO 周（上周一），非本周一（周一早跑会报空周）。
        # 调度钉「每周一 08:00 报上一周」（SOP §5）。
        this_monday = today - timedelta(days=today.weekday())
        week_start = this_monday - timedelta(days=7)

    conn = common.connect()
    try:
        rows = _fetch_rows(conn)
    finally:
        conn.close()

    md = render_md(rows, week_start)
    # P3-2 修复：输出文件名用 TZ 日期（与窗口一致，跨时区机器不差一天）。
    today_tz = datetime.now(TZ).date()
    if args.out_md:
        out = Path(args.out_md)
    else:
        out = Path("output") / f"8h影子门控周报-研究报告_{today_tz.strftime('%Y%m%d')}.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(md, encoding="utf-8")
    # P2 修复：末尾 print 保护（S4U 无控制台形态 sys.stdout=None / GBK 编码 → 抛异常 → exit≠0 → RestartCount 重跑；
    # MD 已写盘，print 失败不重跑、不影响产物）。
    try:
        print(f"[8h周报] 已评估班={len([r for r in rows if _in_week(r['shift_date'], week_start)])} "
              f"→ {out}")
    except Exception:
        pass


if __name__ == "__main__":
    main()
