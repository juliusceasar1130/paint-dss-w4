# -*- coding: utf-8 -*-
"""M5 在线验收窗 W5 离线影子回放对比脚本。
回放窗口：2026-10-10 00:00 至 2026-10-18 04:00（覆盖 D0 预跑 + KW42 D1~D6 全量 11 计门班次）
双臂：
  - Arm A (Phase 3 基线): 08-22~09-30 同窗重训 + M1 停工钳制 + M2 Cap + hourly_profile=None
  - Arm B (W5 完整修复栈): 同上 + hourly_profile (04-15~10-15 作息工时掩码剖面积分)
对比原跑基线：M5 现场在线原跑 (log_20261010.log: α off, 旧训练窗, 无M1, 无M2, 无作息掩码)
运行：conda run --no-capture-output -n paint-dss python spike_w3/replay_m5_w5.py
"""
import sys, os, json, importlib.util, dataclasses, statistics
from pathlib import Path
from datetime import datetime, date, timedelta
from zoneinfo import ZoneInfo

sys.path.insert(0, ".")
from spike_w3 import common
from spike_w3.common import load_config
from spike_w3.predictor import build_hourly_profile, build_plan_anchor_tables

CST = ZoneInfo("Asia/Shanghai")
ROOT = Path(__file__).resolve().parent.parent

def _load(rel, alias):
    spec = importlib.util.spec_from_file_location(alias, ROOT / rel)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m

sr = _load("spike_w3/02_shadow_replay.py", "w3_sr_m5")
w2m = _load("spike_w2/02_replay_shift.py", "w2_replay_m5")

# M5 现场在线原跑（旧模型）5h 锚点值（出处：scratch/log_20261010.log）
M5_LIVE_PRED = {
    "2026-10-10_mid": 457,
    "2026-10-11_day": 468,
    "2026-10-11_mid": 482,
    "2026-10-12_day": 499,
    "2026-10-13_day": 567,
    "2026-10-13_mid": 474,
    "2026-10-14_day": 636,
    "2026-10-14_mid": 508,
    "2026-10-15_day": 486,
    "2026-10-15_mid": 480,
    "2026-10-16_day": 553,
    "2026-10-16_mid": 506,
    "2026-10-17_day": 524,
    "2026-10-17_mid": 511,
}

# ODS 数据库原始出车数（4 下线点 DISTINCT BODY_ID）
ODS_ACTUAL = {
    "2026-10-10_mid": 348,
    "2026-10-11_day": 403,
    "2026-10-11_mid": 241,
    "2026-10-12_day": 201,
    "2026-10-13_day": 637,
    "2026-10-13_mid": 361,
    "2026-10-14_day": 559,
    "2026-10-14_mid": 398,
    "2026-10-15_day": 460,
    "2026-10-15_mid": 357,
    "2026-10-16_day": 492,
    "2026-10-16_mid": 358,
    "2026-10-17_day": 495,
    "2026-10-17_mid": 260,
}

# KW42 11 个正式计门班次集合
KW42_GATE_SHIFTS = [
    "2026-10-12_day",
    "2026-10-13_day", "2026-10-13_mid",
    "2026-10-14_day", "2026-10-14_mid",
    "2026-10-15_day", "2026-10-15_mid",
    "2026-10-16_day", "2026-10-16_mid",
    "2026-10-17_day", "2026-10-17_mid",
]

def run_arm(conn, cfg, rs, re_, schedule, tables, comp_excl, profile):
    rolling = sr.run_rolling(conn, cfg, rs, re_, schedule, tables, comp_excl,
                             stop_map=None, cap_map=None,
                             hourly_profile=profile, nominal_takt_map=None)
    return rolling

def calc_g2(pred_map, act_map, shift_keys):
    errs = []
    details = {}
    passes = 0
    for k in shift_keys:
        p = pred_map.get(k)
        a = act_map.get(k)
        if p is None or a is None or a == 0:
            continue
        e = abs(p - a) / a
        errs.append(e)
        details[k] = round(e * 100, 2)
        if e <= 0.10:
            passes += 1
    if not errs:
        return 0.0, 0, 0, details
    errs.sort()
    n = len(errs)
    med = errs[n // 2] if n % 2 else (errs[n // 2 - 1] + errs[n // 2]) / 2
    return med, passes, len(errs), details

def _replay_log_append(conn, summary: dict, pred_window: str, out_file: Path,
                       plan_fallback_count: int = 0) -> None:
    """预测侧自动留痕（对偶学习侧 meta+version log）：回放结束把「本次预测窗 + 学习窗 token + G2 结果 + set_id」
    append 到 dss.dim_replay_log（append-only）。预测窗手动记 registry 的缺口补上：每次回放自动留痕，
    审计能追「哪个预测窗 + 哪个学习窗 set 跑出什么 G2」。只写 dss schema，不碰原表/冻结基线。"""
    import os
    cur = conn.cursor()
    cur.execute("""CREATE TABLE IF NOT EXISTS dss.dim_replay_log (
        id bigserial PRIMARY KEY,
        ran_at timestamptz DEFAULT now(),
        gate_state text,
        active_set_id text,
        learn_start text, learn_end text,
        stab_start text, stab_end text,
        pred_window text,
        g2_w5_on double precision, g2_w5_off double precision, g2_steady double precision,
        verdict text,
        output_file text,
        plan_fallback_count int)""")
    # 工单B 日志：为已存在的旧表补列（append-only，不重建）
    cur.execute("ALTER TABLE dss.dim_replay_log ADD COLUMN IF NOT EXISTS plan_fallback_count int")
    # 学习窗 token（从 dim_2d_meta 读，若缺则 NULL）
    def _meta(key):
        cur.execute("SELECT value FROM dss.dim_2d_meta WHERE key=%s", (key,))
        r = cur.fetchone()
        return r[0] if r else None
    gate = os.environ.get("DSS_2D_GATE_ENABLED", "").strip() or "off"
    active = _meta("active_set_id")
    ls, le = _meta("learn_start"), _meta("learn_end")
    ss, se = _meta("stab_start"), _meta("stab_end")
    g2_on = summary.get("w5_on", {}).get("g2")
    g2_off = summary.get("w5_off", {}).get("g2")
    g2_st = summary.get("steady_w5_on", {}).get("g2")
    verdict = "PASS" if (g2_on is not None and g2_on <= 0.10) else "FAIL"
    cur.execute("""INSERT INTO dss.dim_replay_log
        (gate_state, active_set_id, learn_start, learn_end, stab_start, stab_end,
         pred_window, g2_w5_on, g2_w5_off, g2_steady, verdict, output_file, plan_fallback_count)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
        (gate, active, ls, le, ss, se, pred_window, g2_on, g2_off, g2_st, verdict,
         str(out_file), plan_fallback_count))
    conn.commit()
    print(f">> 预测侧留痕：dim_replay_log 记 gate={gate} set={active} 学习窗={ls}~{le} 稳定性窗={ss}~{se} "
          f"预测窗={pred_window} G2(w5_on)={g2_on and round(g2_on*100,2)}% 判={verdict} "
          f"plan-anchor回退班数={plan_fallback_count}")


def main():
    print("=" * 70)
    print("【W5 回放 M5 在线全周期验证】启动 ...")
    print("=" * 70)

    cfg = dataclasses.replace(load_config(), learn_win_start="2026-08-22", learn_win_end="2026-09-30")
    rs = datetime.fromisoformat("2026-10-10T00:00").replace(tzinfo=CST)
    re_ = datetime.fromisoformat("2026-10-18T04:00:00").replace(tzinfo=CST)

    conn = common.connect()
    plan_files = sorted(ROOT.glob("plan_inbox/week_plan_*.csv"))
    print(f">> 加载排班计划文件: {[p.name for p in plan_files]}")
    schedule = sr.load_schedule(plan_files, rs.date(), re_.date())

    print(">> 构建静态参照 static_reference (tail_days=7) ...")
    static_ext = sr.static_reference(conn, rs, re_, schedule, tail_days=sr.MARGIN_DAYS, stop_map=None)
    shifts_list = static_ext["shifts_list"]
    print(f"   完整班次列表 ({len(shifts_list)} 班): {[f'{s.day.isoformat()}_{s.kind}' for s in shifts_list]}")

    # T5：as-of 选代（DSS_2D_AS_OF=YYYY-MM-DD 切点；选切点前已发布的最新 set + 无前视断言）
    # 默认空 = 用 active_set_id（最新）；设了才按 registry 选代（P3 滚动刷新回放无前视/泄漏）。
    as_of = os.environ.get("DSS_2D_AS_OF", "").strip()
    as_of_set_id, as_of_ok, as_of_reason = None, True, "not_set"
    if as_of:
        import importlib.util as _ilu
        _sp = _ilu.spec_from_file_location("_2d_asof", ROOT / "spike_w3" / "01_learn_2d.py")
        _2da = _ilu.module_from_spec(_sp); _sp.loader.exec_module(_2da)
        as_of_set_id, as_of_ok, as_of_reason = _2da.resolve_as_of_set(conn, as_of)
        if not as_of_ok:
            print(f">> [as-of] FAIL：DSS_2D_AS_OF={as_of} 选代失败（{as_of_reason}）；拒跑（无前视纪律）")
            return 1
        print(f">> [as-of] 切点={as_of} 选中 set={as_of_set_id}（切点前已发布，无前视）")

    tables = w2m.load_tables(conn)
    # P1-1：as-of 装载接线——选中的 set 必须与实际装载表的 set_id 一致，否则"无前视"是假保证，拒跑。
    #（load_tables 装 live 表 = active set；若 as-of 选的是旧 set，live 表是 active → 不一致 → 前视/泄漏）。
    if as_of and as_of_set_id != tables.get("active_set_id"):
        print(f">> [as-of] FAIL：选中 set={as_of_set_id} 与实际装载 active_set_id={tables.get('active_set_id')} 不一致"
              "（live 表是 active set，非 as-of 选的旧 set）；无前视断言不过，拒跑。"
              "（加载历史 set 需快照恢复，未实现前不得用 as-of 回放）")
        return 1
    # 票2：收尾段完工概率生存表——装载已收敛到 load_tables 单点（N-03，2026-11-10；
    # 本处原重复装载已删，避免「两处装载、一处加守卫」的漂移面——codebuddy 复审 L-5）
    # 工单B Phase2 接线：plan-anchor tables（per-date 因果滚动，防泄漏）。
    # 仅开关开时构建（开关关时 predict() 返回 None，不用 plan-anchor，不白付 ODS 查询成本）。
    # per-date 键（tables["share"][date] 等），不在 run_rolling 内就地改（防引用污染）。
    if cfg.plan_anchor_enabled:
        _pa_dates = [(rs + timedelta(days=i)).date() for i in range((re_ - rs).days + 2)]
        tables.update(build_plan_anchor_tables(conn, cfg, _pa_dates))
        print(f">> [plan-anchor] 已构建 {len(_pa_dates)} 天 per-date tables（plan/share/p5/p8/day_act）")
    cur = conn.cursor()
    cur.execute("SELECT body_type, station FROM dss.v2_comp_excl")
    comp_excl = frozenset(cur.fetchall())
    cur.close()

    print(">> 学长窗剖面 04-15~10-15 (Phase 4 作息工时掩码) ...")
    profile = build_hourly_profile(conn, date(2026, 4, 15), date(2026, 10, 15))
    print(f"   profile 构造完成: {len(profile)} 个 (kind, type, hour) 键")

    # 1. 运行 Arm B (W5 完整修复栈: 包含 hourly_profile)
    print("\n>> [1/2] 运行 Arm B (W5 完整修复栈: M1+M2+α+Phase4作息掩码) ...")
    roll_B = run_arm(conn, cfg, rs, re_, schedule, tables, comp_excl, profile)
    print("   Arm B 运行完成！")

    # 2. 运行 Arm A (Phase 3 基线: hourly_profile=None)
    print("\n>> [2/2] 运行 Arm A (Phase 3 基线: M1+M2+α, hourly_profile=None) ...")
    roll_A = run_arm(conn, cfg, rs, re_, schedule, tables, comp_excl, None)
    print("   Arm A 运行完成！")

    conn.close()

    # 汇总数据
    rows = []
    pred_m5_live = {}
    pred_p3_off = {}
    pred_p3_on = {}
    pred_w5_off = {}
    pred_w5_on = {}
    alpha_w5 = {}
    static_acts = {}

    for s in shifts_list:
        sid = f"{s.day.isoformat()}_{s.kind}"
        st_info = static_ext["shifts"].get(sid, {})
        act_st = st_info.get("actual", 0)
        act_ods = ODS_ACTUAL.get(sid, act_st)
        static_acts[sid] = act_st

        m5_live = M5_LIVE_PRED.get(sid)
        pred_m5_live[sid] = m5_live

        rA = roll_A["shifts"].get(sid, {})
        pA_off = rA.get("pred_off", {}).get(5)
        pA_on = rA.get("pred_on", {}).get(5)
        pred_p3_off[sid] = pA_off
        pred_p3_on[sid] = pA_on

        rB = roll_B["shifts"].get(sid, {})
        pB_off = rB.get("pred_off", {}).get(5)
        pB_on = rB.get("pred_on", {}).get(5)
        aB = rB.get("alpha", {}).get(5)
        pred_w5_off[sid] = pB_off
        pred_w5_on[sid] = pB_on
        alpha_w5[sid] = aB

        rows.append({
            "shift_id": sid,
            "kind": s.kind,
            "type": s.type,
            "actual_ods": act_ods,
            "actual_static": act_st,
            "m5_live": m5_live,
            "p3_off": pA_off,
            "p3_on": pA_on,
            "w5_off": pB_off,
            "w5_on": pB_on,
            "alpha": aB,
            # 工单B 日志：每班 plan-source（plan_anchor/gated/fallback/None=开关关）
            "plan_source": rB.get("plan_source"),
            "plan_reliable": rB.get("plan_reliable"),
        })

    # 工单B P1-1（红线）：回退班不计 G2 误差统计。回退班定义 = plan_source ∈ {plan_anchor_fallback, fallback_rem}
    # （plan_anchor_fallback = tables 不可用/未覆盖时的 pred=A 回退；fallback_rem = L0 二值和回退）。
    # 注意：不用 plan_reliable is False 判回退（STALE 正常计划帧也 False，并非回退班）。
    fallback_shifts = {
        r["shift_id"] for r in rows
        if r.get("plan_source") in ("plan_anchor_fallback", "fallback_rem")
    }
    gate_shifts = [s for s in KW42_GATE_SHIFTS if s not in fallback_shifts]
    if fallback_shifts:
        print(f"\n[P1-1] 回退班剔除出 G2 计门窗: {sorted(fallback_shifts)}（剩余 {len(gate_shifts)}/{len(KW42_GATE_SHIFTS)} 计门班）")

    # 计算各模型在 KW42 (11 计门班次，剔除回退班) 上的表现 (对比 ODS actual)
    med_live, pass_live, n_live, err_live = calc_g2(pred_m5_live, ODS_ACTUAL, gate_shifts)
    med_p3_off, pass_p3_off, _, err_p3_off = calc_g2(pred_p3_off, ODS_ACTUAL, gate_shifts)
    med_p3_on, pass_p3_on, _, err_p3_on = calc_g2(pred_p3_on, ODS_ACTUAL, gate_shifts)
    med_w5_off, pass_w5_off, _, err_w5_off = calc_g2(pred_w5_off, ODS_ACTUAL, gate_shifts)
    med_w5_on, pass_w5_on, _, err_w5_on = calc_g2(pred_w5_on, ODS_ACTUAL, gate_shifts)

    # 打印逐班总对照表
    print("\n" + "=" * 115)
    print("【KW42 验收窗逐班预测值与误差对比总表 (对齐 ODS Actual)】")
    print("=" * 115)
    print(f"{'班次代码':<16} {'ODS':>5} {'M5现场':>7} {'err%':>7} | {'P3(α=off)':>9} {'err%':>7} | {'P3(α=on)':>9} {'err%':>7} | {'W5(α=off)':>9} {'err%':>7} | {'W5(α=on)':>9} {'err%':>7} {'α':>5}")
    print("-" * 115)
    for r in rows:
        sid = r["shift_id"]
        if sid not in KW42_GATE_SHIFTS:
            continue
        a = r["actual_ods"]
        ml = r["m5_live"]; el = f"{err_live.get(sid, 0.0):>6.2f}%" if ml is not None else "    N/A"
        po = r["p3_off"];  epo = f"{err_p3_off.get(sid, 0.0):>6.2f}%" if po is not None else "    N/A"
        pn = r["p3_on"];   epn = f"{err_p3_on.get(sid, 0.0):>6.2f}%" if pn is not None else "    N/A"
        wo = r["w5_off"];  ewo = f"{err_w5_off.get(sid, 0.0):>6.2f}%" if wo is not None else "    N/A"
        wn = r["w5_on"];   ewn = f"{err_w5_on.get(sid, 0.0):>6.2f}%" if wn is not None else "    N/A"
        alpha_s = f"{r['alpha']:.2f}" if r["alpha"] is not None else "  —"
        ml_s = f"{ml:>7.1f}" if ml is not None else "    N/A"
        po_s = f"{po:>9.1f}" if po is not None else "      N/A"
        pn_s = f"{pn:>9.1f}" if pn is not None else "      N/A"
        wo_s = f"{wo:>9.1f}" if wo is not None else "      N/A"
        wn_s = f"{wn:>9.1f}" if wn is not None else "      N/A"
        print(f"{sid:<16} {a:>5} {ml_s} {el} | {po_s} {epo} | {pn_s} {epn} | {wo_s} {ewo} | {wn_s} {ewn} {alpha_s:>5}")

    print("=" * 115)
    print("【KW42 全周期 11 计门班次汇总指标裁定】")
    print(f"  1. M5 现场原跑 (旧模型):   G2 中位 = {med_live*100:>6.2f}% | 达成率 = {pass_live}/{n_live} ({pass_live/n_live*100:.1f}%) | 判: FAIL")
    print(f"  2. Phase 3 (α=off):       G2 中位 = {med_p3_off*100:>6.2f}% | 达成率 = {pass_p3_off}/{n_live} ({pass_p3_off/n_live*100:.1f}%)")
    print(f"  3. Phase 3 (α=on):        G2 中位 = {med_p3_on*100:>6.2f}% | 达成率 = {pass_p3_on}/{n_live} ({pass_p3_on/n_live*100:.1f}%)")
    print(f"  4. W5 Phase 4 (α=off):    G2 中位 = {med_w5_off*100:>6.2f}% | 达成率 = {pass_w5_off}/{n_live} ({pass_w5_off/n_live*100:.1f}%)")
    print(f"  5. W5 完整修复栈 (α=on):   G2 中位 = {med_w5_on*100:>6.2f}% | 达成率 = {pass_w5_on}/{n_live} ({pass_w5_on/n_live*100:.1f}%) | 判: {'PASS' if med_w5_on<=0.10 else 'FAIL'}")
    print("=" * 115)

    # 稳态排除分析 (D1_day 极端低产 201、D6_mid 提前 23:08 停线)
    excl = {"2026-10-12_day", "2026-10-17_mid"}
    steady_shifts = [s for s in gate_shifts if s not in excl]
    med_live_s, p_live_s, n_s, _ = calc_g2(pred_m5_live, ODS_ACTUAL, steady_shifts)
    med_w5_on_s, p_w5_s, _, _ = calc_g2(pred_w5_on, ODS_ACTUAL, steady_shifts)
    print(f"\n【稳态 9 班次 (剔除 D1日 低产201 与 D6中 提前停产260)】")
    print(f"  M5 现场原跑稳态 G2:    {med_live_s*100:.2f}% (达成: {p_live_s}/{n_s})")
    print(f"  W5 完整修复栈稳态 G2:   {med_w5_on_s*100:.2f}% (达成: {p_w5_s}/{n_s})")
    print("=" * 115)

    # 保存产物
    out_data = {
        "summary": {
            "m5_live": {"g2": med_live, "pass": pass_live, "total": n_live},
            "p3_off": {"g2": med_p3_off, "pass": pass_p3_off, "total": n_live},
            "p3_on": {"g2": med_p3_on, "pass": pass_p3_on, "total": n_live},
            "w5_off": {"g2": med_w5_off, "pass": pass_w5_off, "total": n_live},
            "w5_on": {"g2": med_w5_on, "pass": pass_w5_on, "total": n_live},
            "steady_m5_live": {"g2": med_live_s, "pass": p_live_s, "total": n_s},
            "steady_w5_on": {"g2": med_w5_on_s, "pass": p_w5_s, "total": n_s},
        },
        "rows": rows,
    }
    # P0-1 冻结基线保护：默认写时间戳文件（不再覆盖冻结路径 .scratch/replay_m5_w5.json）；
    # 仅当 DSS_REPLAY_OUT 显式指定时才写该路径（需调用方明确负责基线备份/恢复）。
    out_rel = os.environ.get("DSS_REPLAY_OUT", "").strip()
    if out_rel:
        out_file = Path(out_rel) if os.path.isabs(out_rel) else (ROOT / out_rel)
    else:
        ts = datetime.now(ZoneInfo("Asia/Shanghai")).strftime("%Y%m%d_%H%M%S")
        out_file = ROOT / ".scratch" / f"replay_m5_w5_{ts}.json"
    out_file.parent.mkdir(exist_ok=True)
    out_file.write_text(json.dumps(out_data, ensure_ascii=False, indent=2))
    print(f">> 完整回放产物已持久化至: {out_file}"
          + ("" if out_rel else "（冻结路径未被覆盖；显式覆盖须设 DSS_REPLAY_OUT 并自备基线备份/恢复）"))

    # 预测侧自动留痕（对偶学习侧 meta+version log）：记本次预测窗 + 学习窗 token + G2 结果 + set_id
    try:
        log_conn = common.connect()
        # 工单B 日志：统计 plan-anchor 回退班数（认双 source：plan_anchor_fallback + fallback_rem），留痕可追溯
        _pa_fallback = sum(1 for r in rows if r.get("plan_source") in ("plan_anchor_fallback", "fallback_rem"))
        _pa_src = {}
        for r in rows:
            _ps = r.get("plan_source") or "none"
            _pa_src[_ps] = _pa_src.get(_ps, 0) + 1
        print(f">> [plan-anchor 日志] 每班 source 分布: {_pa_src}（回退 {_pa_fallback} 班）")
        _replay_log_append(log_conn, out_data["summary"],
                           "KW42 10-12~10-17 (11 计门班)", out_file, _pa_fallback)
        log_conn.close()
    except Exception as e:
        print(f">> [warn] 预测侧留痕失败（不影响回放结果）: {e}")

if __name__ == "__main__":
    main()
