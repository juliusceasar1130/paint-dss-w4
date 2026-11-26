# -*- coding: utf-8 -*-
"""W6-T1.3 自检/验收 harness（DB 只读；实现方自检，非法定 G2 回放）。

验证项：
1. 唯一口径月度 share grounding（cohort_shares_065）vs CC_V5_EXPECTED_LABELS 全 10 fixture。
2. 月度烘房单跳 P50 grounding（3线 4/5/8∈[40,90]、11月≫90；1线 6/8月∈[40,90]）。
3. Layer2/3 验收反例（月级聚合特征）：3线4/5/8/11=NON_PROD（无生产、有车）、1线6月=ACTIVE_PROD。
4. 日级反例：3线 09-28/29/10-11=NON_PROD（纯新车日，v5.2 BYPASS 并入 NON_PROD）。
5. T_min=72h 计划生产时钟防抖（10/22~26≈87h 锁 ACTIVE；1线11月 43h<72h 诚实 PROVISIONAL）。

运行：PYTHONUTF8=1 conda run --no-capture-output -n paint-dss python -u -m spike_w6.t13_selfcheck
结果写 scratch/_qcl_t13_verify.txt（UTF-8，再读回；Windows 坑④）。DB 全程只读 SELECT。
"""
from __future__ import annotations

import calendar as _cal
from dataclasses import replace
from datetime import datetime, timedelta, timezone

from spike_w3.common import connect

from .line_mode_config import (
    CC_V5_EXPECTED_LABELS,
    LINE_UNITS,
    OVEN_FIRST,
    UNIT_LINE,
    UNIT_STATIONS,
    Mode,
    load_mode_config,
)
from .line_mode_events import derive_vehicle_states, load_mode_events
from .line_mode_features import (
    cohort_shares_065,
    dwell_percentiles,
    load_single_hop_dwells,
    unit_in_stations,
    unit_out_stations,
    wip_stats,
)
from .line_mode_unit_state import classify_unit
from .line_mode_line_state import LineRegimeDebouncer, project_line
from .line_mode_artifact import build_artifact, resolve_bypass_dwell, resolve_storage_age
from .line_mode_detector import _unit_signature_station

CST = timezone(timedelta(hours=8))
CUTOFF = datetime(2026, 11, 13, 16, 57, 20, tzinfo=CST)
OUT = "scratch/_qcl_t13_verify.txt"


def _month_bounds(y: int, m: int):
    ms = datetime(y, m, 1, tzinfo=CST)
    last = _cal.monthrange(y, m)[1]
    me = datetime(y, m, last, 23, 59, 59, tzinfo=CST)
    return ms, min(me, CUTOFF)


def _rate(events, stations, ms, me):
    if isinstance(stations, str):
        stations = (stations,)
    stset = set(stations)
    n = sum(1 for e in events if e.station in stset and ms <= e.t <= me)
    hours = (me - ms).total_seconds() / 3600.0
    return n / hours if hours > 0 else 0.0


def month_unit_feats(conn, events_all, line, unit, y, m, cfg, artifact, oven_cache):
    ms, me = _month_bounds(y, m)
    month_events = [e for e in events_all if ms <= e.t <= me]
    hist = [e for e in events_all if e.t <= me]
    vs_me = derive_vehicle_states(hist, me)
    vs_ms = derive_vehicle_states([e for e in events_all if e.t <= ms], ms)
    shares = cohort_shares_065(month_events, line) if unit.endswith(("_PREP", "_BOOTH_OVEN")) else None
    in_r = _rate(month_events, unit_in_stations(unit), ms, me)
    out_r = _rate(month_events, unit_out_stations(unit), ms, me)
    wip = wip_stats(vs_me, unit, cfg.frozen_age_min)
    sd = wip["wip"] - wip_stats(vs_ms, unit, cfg.frozen_age_min)["wip"]
    feats = {
        "unit": unit, "line": line, "t_now": me,
        "shares": shares, "source_mix": None,
        "rates": {"in_rate": in_r, "out_rate": out_r, "net_flow": in_r - out_r},
        "net_flow": in_r - out_r, "wip": wip, "stock_delta": sd,
    }
    if unit.endswith("_BOOTH_OVEN"):
        key = (line, y, m)
        if key not in oven_cache:
            oven_cache[key] = dwell_percentiles(load_single_hop_dwells(conn, OVEN_FIRST[line], me, ms))
        feats["oven_dwell"] = oven_cache[key]
    return feats


def main():
    lines_out = []
    p = lines_out.append
    cfg = load_mode_config()
    conn = connect()
    conn.set_session(readonly=True)
    p("W6-T1.3 自检（DB 只读；cutoff=%s）" % CUTOFF.isoformat())
    p("=" * 90)

    # artifact（训练窗 ≤8/31）→ 站级 P90 代理
    artifact = build_artifact(conn, cfg, version="w6-t1.3-selfcheck")
    p("artifact: version=%s train=[%s, %s] hash=%s" % (
        artifact["version"], artifact["calibration_window_start"],
        artifact["calibration_window_end"], artifact["hash"][:12]))
    p("  18IS225 训练窗 P50/P90 = %s / %s (n=%s)" % (
        artifact["station_p50"].get("18IS225"), artifact["station_p90"].get("18IS225"),
        artifact["station_n"].get("18IS225")))

    events_all = load_mode_events(conn, CUTOFF)
    p("监测站事件总数（≤cutoff）= %d" % len(events_all))
    oven_cache = {}

    # --- 1. 月度 share grounding ---
    p("\n[1] 唯一口径月度 share vs fixtures（事件级·065·prev∈{015,120}·AS 同剔）")
    share_fail = 0
    for (ln, ym), exp in CC_V5_EXPECTED_LABELS.items():
        line = int(ln[1])
        y, m = int(ym[:4]), int(ym[5:7])
        ms, me = _month_bounds(y, m)
        mevents = [e for e in events_all if ms <= e.t <= me]
        sh = cohort_shares_065(mevents, line)
        rw, prod = sh["rework_share"], sh["production_share"]
        ok_rw = rw is not None and abs(rw - exp["rework_share"]) < 0.001
        ok_prod = (exp["production_share"] is None) or (prod is not None and abs(prod - exp["production_share"]) < 0.001)
        ok = ok_rw and ok_prod
        share_fail += 0 if ok else 1
        p("  %s %s: rework=%.4f(exp %.4f) prod=%s(exp %s) f0/f1/f2=%d/%d/%d n_nonas=%d as=%d -> %s" % (
            ln, ym, rw or -1, exp["rework_share"],
            ("%.4f" % prod) if prod is not None else "None", exp["production_share"],
            sh["f0"], sh["f1"], sh["f2"], sh["n_nonas"], sh["as_n"], "PASS" if ok else "FAIL"))

    # --- 2. 烘房单跳 P50 grounding ---
    p("\n[2] 烘房单跳 P50（月级，DB 全序列 LEAD）")
    for line, months in ((3, [4, 5, 8, 11]), (1, [6, 8])):
        for m in months:
            ms, me = _month_bounds(2026, m)
            dp = dwell_percentiles(load_single_hop_dwells(conn, OVEN_FIRST[line], me, ms))
            band = (dp["p50"] is not None and cfg.oven_normal_min <= dp["p50"] <= cfg.oven_normal_max)
            p("  %d线 %s 2026-%02d: P50=%.1f P90=%.1f n=%d ∈[40,90]=%s" % (
                line, OVEN_FIRST[line], m, dp["p50"] or -1, dp["p90"] or -1, dp["n"], band))

    # --- 3. 月级 Layer2/3 反例 ---
    p("\n[3] 月级 Layer2/3 验收反例")
    expectations = [
        (3, 2026, 4, Mode.NON_PROD), (3, 2026, 5, Mode.NON_PROD),
        (3, 2026, 8, Mode.NON_PROD), (3, 2026, 11, Mode.NON_PROD),
        (1, 2026, 6, Mode.ACTIVE_PROD),
    ]
    mode_fail = 0
    for line, y, m, exp_mode in expectations:
        us = {}
        for unit in LINE_UNITS[line]:
            feats = month_unit_feats(conn, events_all, line, unit, y, m, cfg, artifact, oven_cache)
            sig = _unit_signature_station(unit)
            sthr = resolve_storage_age(sig, cfg, artifact) if sig else None
            bthr = resolve_bypass_dwell(sig, cfg, artifact) if sig else None
            us[unit] = classify_unit(feats, cfg, storage_age_min=sthr, bypass_dwell_max=bthr)
        proj = project_line(us, line)
        got = proj["dominant_mode"]
        ok = got == exp_mode
        mode_fail += 0 if ok else 1
        umodes = {u: us[u]["primary_mode"].value for u in LINE_UNITS[line]}
        p("  %d线 2026-%02d: line=%s (exp %s) -> %s | units=%s" % (
            line, m, got.value, exp_mode.value, "PASS" if ok else "FAIL", umodes))
        if not ok:
            for u in LINE_UNITS[line]:
                ev = us[u]["evidence"]
                p("      %s: rw=%s prod=%s oven_p50=%s age_p50=%s flow=%.2f sd=%s cond=%s" % (
                    u, ev["rework_share"], ev["production_share"], ev["oven_dwell_p50"],
                    ev["age_p50"], ev["flow"], ev["stock_delta"], ev["cond"]))

    # --- 4. 日级 BYPASS 反例（3线纯新车日；用真实 detect() 在线滑窗，midday 代表时刻）---
    p("\n[4] 日级反例：3线纯新车日=NON_PROD（detect() 在线滑窗 @12:00）")
    from .line_mode_detector import detect
    day_fail = 0
    for (y, m, d) in ((2026, 9, 28), (2026, 9, 29), (2026, 10, 11)):
        t = datetime(y, m, d, 12, 0, 0, tzinfo=CST)
        res = detect(conn, t, cfg=cfg, artifact=artifact)
        proj = res["lines"][3]
        us = res["units"]
        ok = proj["dominant_mode"] == Mode.NON_PROD
        day_fail += 0 if ok else 1
        p("  3线 %04d-%02d-%02d: line=%s (exp NON_PROD) -> %s | units=%s" % (
            y, m, d, proj["dominant_mode"].value, "PASS" if ok else "FAIL",
            {u: us[u]["primary_mode"].value for u in LINE_UNITS[3]}))
        if not ok:
            for u in LINE_UNITS[3]:
                ev = us[u]["evidence"]
                p("      %s: rw=%s prod=%s in=%.2f out=%.2f nf_cnt=%s sd=%s ovenP50=%s flowP50=%s cond=%s" % (
                    u, ev["rework_share"], ev["production_share"], ev["in_rate"], ev["out_rate"],
                    ev["net_flow_count"], ev["stock_delta"], ev["oven_dwell_p50"],
                    ev["flow_dwell_p50"], ev["cond"]))

    # --- 5. T_min 防抖（合成序列）---
    p("\n[5] T_min=72h 计划生产时钟防抖（合成；双班日=22h=1320min）")
    deb = LineRegimeDebouncer(cfg)
    # 10/22~26：4 生产日（10/25 计划停产暂停），候选 ACTIVE
    seq = [(22, 1320, False), (23, 1320, False), (24, 1320, False),
           (25, 0, True), (26, 1320, False)]
    last = None
    for d, pm, pi in seq:
        last = deb.step(Mode.ACTIVE_PROD, pm, pi)
        p("  10/%02d: mode=%s provisional=%s acc=%.0fmin(%.1fh)" % (
            d, last["mode"].value, last["provisional"], last["acc_min"], last["acc_min"] / 60))
    tmin_ok = (last["mode"] == Mode.ACTIVE_PROD and not last["provisional"])
    p("  10/22~26 锁 ACTIVE: %s (acc=%.1fh ≥72h)" % ("PASS" if tmin_ok else "FAIL", last["acc_min"] / 60))
    # 1线11月纯生产段 43h<72h → 诚实 PROVISIONAL
    deb2 = LineRegimeDebouncer(cfg)
    r = deb2.step(Mode.ACTIVE_PROD, 43 * 60, False)
    tmin_ok2 = (r["mode"] == Mode.PROVISIONAL and r["provisional"])
    p("  1线11月 43h<72h: mode=%s provisional=%s -> %s" % (
        r["mode"].value, r["provisional"], "PASS" if tmin_ok2 else "FAIL"))

    p("\n" + "=" * 90)
    p("汇总: share_fail=%d mode_fail=%d day_fail=%d tmin=%s/%s" % (
        share_fail, mode_fail, day_fail, tmin_ok, tmin_ok2))
    conn.close()
    with open(OUT, "w", encoding="utf-8") as f:
        f.write("\n".join(lines_out) + "\n")
    print("WROTE", OUT)


if __name__ == "__main__":
    main()