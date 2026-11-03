# -*- coding: utf-8 -*-
"""工单A 学习侧稳定性检测器：算每 (quadrant, body_type) 稳定性分类，写 dss.dim_model_stability。
主判据：网关后稳定段(25IS网关→exit)周 p50 max/min>3 或极差>5h → nonstable；≥3 有效周(n≥20)才判 stable，否则 unknown。
物理分段：出炉站 16IS305/17IS305/18IS345，环入口 flag_137='1'∧flag='2'∧t≥出炉，网关 IN('25IS010','25IS110','25IS210')。
只写 dss schema。P1-5：本脚本仅 dry-run（只打印分类，不落表）；生产发布走 run_2d_learn_pipeline.py（原子交换+set_id）。
"""
import sys, statistics
from datetime import datetime, timedelta
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent; sys.path.insert(0, str(ROOT))
from spike_w1 import sqlbase, common
from collections import defaultdict
from zoneinfo import ZoneInfo
CST = ZoneInfo("Asia/Shanghai")

def _quad(f137, bt, wl):
    purple = any(bt.startswith(p) for p in wl)
    if f137 == '1':
        return 'two_color_purple' if purple else 'two_color'
    return 'purple' if purple else 'direct'

def classify(rr):
    """rr: list of dict(entry,bt,bte,exit,entry_dt)。返回 (cls, post_stats, reasons_stable, reasons_vol, valid_weeks)"""
    if len(rr) < 30:
        return 'unknown', None, [], [], 0
    wk_post, wk_pre, wk_tot = defaultdict(list), defaultdict(list), defaultdict(list)
    day_tot = defaultdict(list)
    for x in rr:
        d = x['entry_dt']; iso = d.isocalendar(); wk = f"{iso[0]}-W{iso[1]:02d}"
        wk_post[wk].append((x['exit']-x['bte'])/3600)
        wk_pre[wk].append((x['bt']-x['entry'])/3600)
        wk_tot[wk].append((x['exit']-x['entry'])/3600)
        day_tot[d.date()].append((x['exit']-x['entry'])/3600)
    def seg_stats(d):
        valid = {k: v for k, v in d.items() if len(v) >= 20}
        if len(valid) < 3: return None
        vals = [statistics.median(v) for v in valid.values()]
        mn, mx = min(vals), max(vals)
        return dict(min=mn, max=mx, ratio=mx/mn if mn else 99.0, span=mx-mn, nweeks=len(valid))
    sp, si, st = seg_stats(wk_post), seg_stats(wk_pre), seg_stats(wk_tot)
    rs, rv = [], []
    if sp and (sp['ratio'] > 3 or sp['span'] > 5): rs.append(f"网关后 max/min={sp['ratio']:.1f} 极差={sp['span']:.1f}h")
    if si and (si['ratio'] > 3 or si['span'] > 5): rv.append(f"网关前 max/min={si['ratio']:.1f} 极差={si['span']:.1f}h")
    if st and (st['span'] > 5 or (st['min'] and st['max']/st['min'] > 1.2)): rv.append(f"全程 max/min={st['max']/st['min']:.1f}")
    days = sorted(day_tot); daily = None
    for i, d in enumerate(days):
        if i < 7: continue
        prev7 = [v for dd in days[i-7:i] for v in day_tot[dd]]
        if not prev7: continue
        p7, pd = statistics.median(prev7), statistics.median(day_tot[d])
        if p7 and pd and pd > 2*p7: daily = (d.isoformat(), round(pd,1), round(p7,1))
    if daily: rv.append(f"日度 {daily[0]} {daily[1]}h>2×前7日{daily[2]}h")
    if sp is None: cls = 'unknown'
    elif rs: cls = 'nonstable'
    else: cls = 'stable'
    return cls, sp, rs, rv, (sp['nweeks'] if sp else 0)

def main():
    write = False  # P1-5：仅 dry-run（生产走 run_2d_learn_pipeline.py 原子交换+set_id）
    conn = common.connect(); cur = conn.cursor()
    cur.execute("SET TIME ZONE 'Asia/Shanghai'"); cur.execute("SET statement_timeout='900s'")
    ws, we = datetime(2026, 7, 20, tzinfo=CST), datetime(2026, 11, 2, 23, 59, 59, tzinfo=CST)
    cur.execute(sqlbase.ev_base_sql(ws, we), (ws, we))
    cur.execute("""CREATE TEMP TABLE oven AS
    SELECT body, min(t) t_oven FROM tmp_ev_base WHERE station IN ('16IS305','17IS305','18IS345') GROUP BY body""")
    cur.execute("""CREATE TEMP TABLE bts AS
    SELECT e.body, min(e.t) t_bt FROM tmp_ev_base e JOIN oven o USING(body)
    WHERE e.flag_137='1' AND e.flag='2' AND e.t>=o.t_oven GROUP BY e.body""")
    cur.execute("""CREATE TEMP TABLE bte AS
    SELECT b.body, min(e.t) t_bt_end FROM bts b JOIN tmp_ev_base e ON e.body=b.body AND e.t>b.t_bt
    WHERE e.station IN ('25IS010','25IS110','25IS210') GROUP BY b.body""")
    cur.execute("""CREATE TEMP TABLE seg AS
    SELECT e.body, max(e.bt) bt, max(e.flag_137) f137,
     min(EXTRACT(EPOCH FROM e.t)) FILTER (WHERE e.station IN ('01IS205','1L360RB','01IS045')) entry_t,
     max(EXTRACT(EPOCH FROM e.t)) FILTER (WHERE e.station IN ('K3IS140','1J440RB','K2IS075','K1IS135')) exit_t
    FROM tmp_ev_base e GROUP BY e.body""")
    cur.execute("""SELECT s.body, s.bt, s.f137, s.entry_t, b.t_bt, e.t_bt_end, s.exit_t
    FROM seg s JOIN bts b USING(body) JOIN bte e USING(body)
    WHERE s.entry_t IS NOT NULL AND s.exit_t IS NOT NULL AND s.exit_t>s.entry_t""")
    rows = cur.fetchall()
    cur.execute("SELECT value FROM dss.dim_2d_meta WHERE key='purple_whitelist'")
    r = cur.fetchone(); wl = set(x.strip() for x in r[0].split(',')) if r and r[0] else set()
    by = defaultdict(list)
    for body, bt, f137, et, bs, be, xt in rows:
        if None in (et, bs, be, xt): continue
        q = _quad(f137, bt, wl)
        if q == 'direct': continue
        by[(q, bt)].append(dict(entry=float(et), bt=bs.timestamp(), bte=be.timestamp(), exit=float(xt),
                                entry_dt=datetime.fromtimestamp(float(et), CST)))
    results = []
    print(f"{'象限':<16} {'车型':<8} {'n':>5} {'分类':<10} {'网关后':>13}  主判据")
    for (q, bt) in sorted(by):
        rr = by[(q, bt)]
        cls, sp, rs, rv, nwk = classify(rr)
        fmt = f"{sp['min']:.1f}~{sp['max']:.1f}({nwk}周)" if sp else "n/a"
        print(f'{q:<16} {bt:<8} {len(rr):>5} {cls:<10} {fmt:>13}  {"; ".join(rs) or "—"}')
        results.append((q, bt, cls, sp['min'] if sp else None, sp['max'] if sp else None,
                        sp['ratio'] if sp else None, nwk, '; '.join(rs), '; '.join(rv)))
    if write:
        cur.execute("""CREATE TABLE IF NOT EXISTS dss.dim_model_stability (
            quadrant text NOT NULL, body_type text NOT NULL, cls text NOT NULL,
            post_min double precision, post_max double precision, post_ratio double precision,
            valid_weeks int, reasons_stable text, reasons_vol text,
            learned_at timestamptz DEFAULT now(), PRIMARY KEY (quadrant, body_type))""")
        for q, bt, cls, pmin, pmax, pratio, nwk, rs, rv in results:
            cur.execute("""INSERT INTO dss.dim_model_stability
                (quadrant, body_type, cls, post_min, post_max, post_ratio, valid_weeks, reasons_stable, reasons_vol, learned_at)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,now())
                ON CONFLICT (quadrant, body_type) DO UPDATE SET
                cls=EXCLUDED.cls, post_min=EXCLUDED.post_min, post_max=EXCLUDED.post_max,
                post_ratio=EXCLUDED.post_ratio, valid_weeks=EXCLUDED.valid_weeks,
                reasons_stable=EXCLUDED.reasons_stable, reasons_vol=EXCLUDED.reasons_vol, learned_at=now()""",
                (q, bt, cls, pmin, pmax, pratio, nwk, rs, rv))
        conn.commit()
        cur.execute("SELECT cls, count(*) FROM dss.dim_model_stability GROUP BY cls")
        print("\n== 已写入 dss.dim_model_stability ==")
        for c, n in cur.fetchall(): print(f"  {c}: {n}")
    else:
        print("\n(dry-run，未写表；P1-5 起本脚本不落表，生产发布走 run_2d_learn_pipeline.py)")
    conn.close()

if __name__ == '__main__':
    main()
