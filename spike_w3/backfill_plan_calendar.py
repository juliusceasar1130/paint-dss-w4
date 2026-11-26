# -*- coding: utf-8 -*-
"""计划日历回填：plan_extract 定版 317 天宽表 → dss.dim_weekly_plan（W6-T1.3/N5，用户 2026-11-15 拍板）。

只补缺失日（ON CONFLICT DO NOTHING），绝不覆盖 plan_inbox 权威行；重叠日对账只报不改。
dry-run 默认；--apply 才写库（单事务，失败回滚）。只写 dss schema。
运行：conda run --no-capture-output -n paint-dss python -u -m spike_w3.backfill_plan_calendar [--apply]
"""
from __future__ import annotations

import argparse
import hashlib
import os
import sys
from collections import Counter
from datetime import date, datetime, timedelta
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))

import psycopg2
from dotenv import load_dotenv
from openpyxl import load_workbook

from spike_w2 import shifts
from spike_w3.plan_loader import ensure_weekly_plan_tables

XLSX = _ROOT / "output" / "2026每日作息与产量计划表.xlsx"
SHEET = "每日计划宽表"
SOURCE = "backfill"
STANDARD_HOURS = {8, 10, 11}


def _to_date(v) -> date:
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    return date.fromisoformat(str(v).strip())


def _hours(v):
    if v is None:
        return None
    f = float(v)
    if f == 0:
        return None
    if not f.is_integer():
        raise ValueError(f"非整数工时: {v!r}")
    return int(f)


def _int(v):
    if v is None or str(v).strip() == "":
        return None
    f = float(v)
    if not f.is_integer():
        raise ValueError(f"非整数计划: {v!r}")
    return int(f)


def read_xlsx(path: Path) -> dict:
    wb = load_workbook(path, read_only=True, data_only=True)
    try:
        rows = list(wb[SHEET].iter_rows(values_only=True))
    finally:
        wb.close()
    hdr = [str(h).strip() if h is not None else "" for h in rows[0]]
    idx = {h: i for i, h in enumerate(hdr)}
    out = {}
    for raw in rows[1:]:
        if raw[idx["日期"]] is None:
            continue
        d = _to_date(raw[idx["日期"]])
        day_h = _hours(raw[idx["综合作息_日班h"]])
        mid_h = _hours(raw[idx["综合作息_中班h"]])
        total = _int(raw[idx["Total_出车"]])
        entry = _int(raw[idx["Total_进车"]])
        note = str(raw[idx["生产与开班模式备注 (Remark)"]] or "").strip()
        recon = str(raw[idx["出车对账"]] or "").strip()
        if recon and recon != "OK":
            note += f"\n[出车对账: {recon}]"
        if (day_h is not None and day_h not in STANDARD_HOURS) or (
            mid_h is not None and mid_h not in STANDARD_HOURS
        ):
            note += "\n[非标工时: 日/中 = " + str(raw[idx["综合作息_原始值(日/中)"]]) + "]"
        out[d] = (day_h, mid_h, total, entry, note)
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true", help="写库（默认 dry-run）")
    args = ap.parse_args()

    load_dotenv(_ROOT / ".env")
    conn = psycopg2.connect(
        host=os.getenv("PGHOST", "127.0.0.1"),
        port=int(os.getenv("PGPORT", "5432")),
        dbname=os.getenv("PGDATABASE", "analytics_db"),
        user=os.getenv("PGUSER", "root"),
        password=os.getenv("PGPASSWORD", "root"),
    )
    if not args.apply:
        conn.set_session(readonly=True)
    cur = conn.cursor()
    cur.execute("SET TIME ZONE 'Asia/Shanghai'")

    xl = read_xlsx(XLSX)
    sha = hashlib.sha256(XLSX.read_bytes()).hexdigest()
    cur.execute(
        "SELECT plan_date, day_hours, mid_hours, total_plan, entry_plan, source "
        "FROM dss.dim_weekly_plan ORDER BY plan_date"
    )
    db = {r[0]: r[1:] for r in cur.fetchall()}

    missing = sorted(d for d in xl if d not in db)
    overlap = sorted(d for d in xl if d in db)
    mismatch = []
    for d in overlap:
        dh, mh, tot, ent, _ = xl[d]
        if (dh, mh, tot, ent) != tuple(db[d][:4]):
            mismatch.append((d, db[d][:4], (dh, mh, tot, ent), db[d][4]))

    print(f"# 计划日历回填 {'APPLY' if args.apply else 'DRY-RUN'}")
    print(f"generated_at = {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    print(f"source_xlsx  = {XLSX.name} sha256={sha[:16]}")
    print(f"xlsx_rows    = {len(xl)}  range {min(xl)} ~ {max(xl)}")
    print(f"db_rows_before = {len(db)}  range {min(db) if db else '-'} ~ {max(db) if db else '-'}")
    print(f"to_insert    = {len(missing)}  range {missing[0] if missing else '-'} ~ {missing[-1] if missing else '-'}")
    print(f"overlap      = {len(overlap)}（不覆盖，仅对账）")
    print(f"mismatch     = {len(mismatch)}")
    for d, old, new, src in mismatch:
        print(f"  {d} db{old} (source={src}) vs xlsx{new}")

    nonstd = [d for d, (dh, mh, _, _, _) in xl.items()
              if (dh is not None and dh not in STANDARD_HOURS)
              or (mh is not None and mh not in STANDARD_HOURS)]
    recon_flag = [d for d, (_, _, _, _, note) in xl.items() if "[出车对账:" in note]
    rest = [d for d, (dh, mh, _, _, _) in xl.items() if dh is None and mh is None]
    print(f"nonstd_hours_days = {len(nonstd)}（值原样入库，SMALLINT 容纳；predictor ttype=f'{{h}}h' 自成桶）")
    print(f"recon_flag_days   = {len(recon_flag)}（源表出车矛盾 P5，Total_出车 原样入库 + note 标记）")
    print(f"full_rest_days    = {len(rest)}（日/中皆 0 → NULL/NULL = PLANNED_IDLE 候选）")

    span_lo, span_hi = min(xl), max(xl)
    gaps, d = [], span_lo
    while d <= span_hi:
        if d not in xl:
            gaps.append(d)
        d += timedelta(days=1)
    print(f"xlsx_gaps    = {len(gaps)} 天（源簿缺周：圣诞 2025-12-22~28 / 春节 2026-02-16~22）")
    if gaps:
        print(f"  {gaps[0]} ~ {gaps[-1]}（这些日保持缺失 → planned_idle=unknown）")

    by_month = Counter(d.strftime("%Y-%m") for d in missing)
    print("insert_by_month =", dict(sorted(by_month.items())))

    if args.apply:
        ensure_weekly_plan_tables(conn)
        try:
            for d in missing:
                dh, mh, tot, ent, note = xl[d]
                cur.execute(
                    "INSERT INTO dss.dim_weekly_plan "
                    "(plan_date, day_hours, mid_hours, total_plan, entry_plan, note, "
                    " week_label, source, source_file, loaded_at) "
                    "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,now()) "
                    "ON CONFLICT (plan_date) DO NOTHING",
                    (d, dh, mh, tot, ent, note, shifts.iso_week_label(d),
                     SOURCE, XLSX.name),
                )
            cur.execute(
                "INSERT INTO dss.work_plan_file_meta (file_name, sha256, loaded_at) "
                "VALUES (%s,%s,now()) "
                "ON CONFLICT (file_name) DO UPDATE SET sha256=EXCLUDED.sha256, loaded_at=now()",
                (XLSX.name, sha),
            )
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        cur.execute("SELECT count(*), min(plan_date), max(plan_date) FROM dss.dim_weekly_plan")
        n, lo, hi = cur.fetchone()
        cur.execute("SELECT count(*) FROM dss.dim_weekly_plan WHERE source=%s", (SOURCE,))
        nb = cur.fetchone()[0]
        print(f"db_rows_after = {n}  range {lo} ~ {hi}  source=backfill 行 = {nb}")
    else:
        print("DRY-RUN：未写库。加 --apply 执行。")
    conn.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())