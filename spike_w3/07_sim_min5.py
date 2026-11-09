# -*- coding: utf-8 -*-
"""07_sim_min5.py — 每 5 分钟滚动预测模拟（计划量锚阶梯预测 vs A(t) 实际累计）。

部署视角：计划量锚预测是阶梯函数（只在 5h/8h 锚点跳变、锚点间常数），A(t) 实际累计每 5min 涨。
本脚本模拟"在线每 5 分钟一帧"看到的：预测（钉死）+ A(t)（涨）+ 差距，看出实际产量相对预测的展开轨迹、
门控下调是否够、8h 后停产盲区。

用法：
  conda run --no-capture-output -n paint-dss python spike_w3/07_sim_min5.py --date 2026-10-22 --kind all
  conda run --no-capture-output -n paint-dss python spike_w3/07_sim_min5.py --start 2026-10-12 --end 2026-10-18 --kind day --every 24 --json
参数：
  --date YYYY-MM-DD      单日
  --start/--end          日期范围（含端点）
  --kind day|mid|all     班次（默认 all）
  --step N               步长分钟（默认 5）
  --every N              每 N 帧打印一次（默认 12=1h；1=每帧全打）
  --json                 输出 JSON 到 scratch/min5_sim_<tag>.json
DB 只读；产物写 scratch/。计划量锚开关须 ON（DSS_PLAN_ANCHOR_ENABLED=1）。
"""
from __future__ import annotations
import argparse, json, sys
from datetime import datetime, date, timedelta
from zoneinfo import ZoneInfo
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from spike_w3 import common
from spike_w3.common import DSSConfig, load_config
from spike_w3.predictor import build_plan_anchor_tables, plan_anchor_predict, a_of

TZ = ZoneInfo("Asia/Shanghai")


def _shift(kind: str, d: date):
    class _S:
        pass
    s = _S(); s.kind = kind; s.day = d; s.type = "11h"
    if kind == "day":
        s.work_start = datetime(d.year, d.month, d.day, 5, 0, tzinfo=TZ)
        s.attr_start = datetime(d.year, d.month, d.day, 4, 45, tzinfo=TZ)
        s.end = datetime(d.year, d.month, d.day, 16, 30, tzinfo=TZ)
    else:
        n = d + timedelta(days=1)
        s.work_start = datetime(d.year, d.month, d.day, 16, 30, tzinfo=TZ)
        s.attr_start = s.work_start
        s.end = datetime(n.year, n.month, n.day, 4, 0, tzinfo=TZ)
    return s


def simulate(conn, cfg, tables, s, every=12, step_min=5, quiet=False):
    """单班每 5min 模拟。返回 (rows, actual_end, pred_final, gated)。"""
    dk = s.day.isoformat()
    plan = tables["plan"].get(dk)
    total = plan[2] if plan else 0
    actual_end = a_of(conn, s, s.end)
    rows = []
    t = s.work_start
    step = timedelta(minutes=step_min)
    n = 0
    pred_final, gated = None, False
    while t <= s.end:
        r = plan_anchor_predict(conn, s, t, tables, cfg, stale=False)
        if r is not None and r.get("plan_reliable", False):
            pred = int(r["pred"]); gated = r.get("gated", False); pred_final = pred
        else:
            pred = None; gated = False
        at = a_of(conn, s, t)
        hrs = (t - s.work_start).total_seconds() / 3600
        rows.append({"t": t.isoformat(), "hrs": round(hrs, 2), "pred": pred,
                     "gated": gated, "A": at,
                     "pct": round(at / pred * 100) if (pred and pred > 0) else None,
                     "gap": at - pred if pred is not None else None})
        # 打印：每 every 帧 + 锚点(5h/8h) + 收班
        is_anchor = abs(hrs - 5) < step_min / 120 or abs(hrs - 8) < step_min / 120
        is_end = t >= s.end - step
        if not quiet and (n % every == 0 or is_anchor or is_end):
            pct = f"{at/pred*100:.0f}%" if (pred and pred > 0) else "-"
            gap = f"{at-pred:+d}" if pred is not None else "-"
            g = "门" if gated else "锚"
            print(f"{t:%H:%M:>7} {hrs:5.1f}h {str(pred):>6} {g:>3} {at:>6} {pct:>7} {gap:>7}")
        t += step; n += 1
    if not quiet:
        print(f"   → 收班实绩 {actual_end} | 最终预测 {pred_final} | 门控={'是' if gated else '否'} | "
              f"G2={abs((pred_final-actual_end)/actual_end*100):.1f}%" if (pred_final and actual_end) else "   → 无预测/无实绩")
    return rows, actual_end, pred_final, gated


def main():
    ap = argparse.ArgumentParser(description="每 5 分钟滚动预测模拟（计划量锚 vs A(t)）")
    ap.add_argument("--date", help="单日 YYYY-MM-DD")
    ap.add_argument("--start", help="范围起 YYYY-MM-DD")
    ap.add_argument("--end", help="范围止 YYYY-MM-DD")
    ap.add_argument("--kind", default="all", choices=["day", "mid", "all"])
    ap.add_argument("--step", type=int, default=5, help="步长分钟（默认 5）")
    ap.add_argument("--every", type=int, default=12, help="每 N 帧打印（默认 12=1h）")
    ap.add_argument("--json", action="store_true", help="输出 JSON")
    args = ap.parse_args()

    if args.date:
        dates = [date.fromisoformat(args.date)]
    elif args.start and args.end:
        d0, d1 = date.fromisoformat(args.start), date.fromisoformat(args.end)
        dates = [d0 + timedelta(days=i) for i in range((d1 - d0).days + 1)]
    else:
        ap.error("须给 --date 或 --start/--end")

    conn = common.connect()
    conn.cursor().execute("SET TIME ZONE 'Asia/Shanghai'")
    cfg = load_config()
    if not cfg.plan_anchor_enabled:
        print("⚠️ DSS_PLAN_ANCHOR_ENABLED=0，计划量锚关——模拟无意义。请用 DSS_PLAN_ANCHOR_ENABLED=1 启动。")
        return 1
    kinds = ["day", "mid"] if args.kind == "all" else [args.kind]
    tables = build_plan_anchor_tables(conn, cfg, dates)
    all_rows = {}
    for d in dates:
        for k in kinds:
            s = _shift(k, d)
            dk = f"{d.isoformat()}_{k}"
            print(f"\n== {dk}（计划 {tables['plan'].get(d.isoformat(), [None,None,0])[2]}）==")
            print(f"{'时刻':>7} {'距开班':>6} {'预测':>6} {'门控':>4} {'A(t)':>6} {'占预测':>7} {'差距':>7}")
            print("-" * 55)
            rows, actual_end, pred_final, gated = simulate(conn, cfg, tables, s, args.every, args.step)
            all_rows[dk] = {"rows": rows, "actual_end": actual_end, "pred_final": pred_final, "gated": gated}
    if args.json:
        tag = f"{dates[0].isoformat()}_{dates[-1].isoformat()}".replace("-", "")
        out = ROOT / "scratch" / f"min5_sim_{tag}.json"
        out.write_text(json.dumps(all_rows, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"\n产物: {out.relative_to(ROOT)}")
    conn.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
