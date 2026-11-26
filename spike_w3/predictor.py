# -*- coding: utf-8 -*-
"""T3.1 滚动 ETA（docs/04 §0 冻结接口，模块级纯函数；TDD 纯度：无隐藏状态）。

- rem_of：单车模型剩余秒数 = eta_v2.estimate_event 的 ETA − last_event_ts（t 无关；
  week 标签用锚点 t 的 ISO 周，同 W2 静态）；查不到分布 → None（no-ETA 桶）。
- a_of / predict：T3.1 Step 3–7（见 docs/04 §3）。
- 时区纪律同 T2：全 aware Asia/Shanghai；naive 抛 TypeError。
"""
from __future__ import annotations

import importlib.util
import bisect
import math
import statistics
import sys
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Optional

from spike_w2 import eta_v2
from spike_w3.common import (ATTR_DAY_START, CST, DAY_TYPES, DSSConfig, EXIT_STATIONS, MID_START,
                             SEG_SURVIVAL_STATIONS_38, TANK_DAY_END, Shift, detect_day_type,
                             detect_mid_type, gap_bucket_fn, iso_week_label)
from spike_w3.stream_pipeline import VehiclePool, VehicleState

# 工单 B 第 1 步：CDF 概率命中常量（工单 B 2026-11-05）
_CDF_Z90 = 1.2815515655446004  # z_{0.9}：log-normal 下 p90 = p50·exp(sigma·z90)
_CDF_MIN_SIGMA = 0.05          # sigma 低于此值时分布过窄，退化为点值（防数值不稳）
_CDF_MAX_SIGMA = 1.2           # sigma 高于此值时分布过肥，远阀外车被灌正概率（复审 M7：生产表 σ>1.5 有 109 行、max 3.83）→ 回退点值


def _require_aware(dt: datetime, what: str = "t") -> None:
    if dt.tzinfo is None:
        raise TypeError(f"{what} 必须 aware（Asia/Shanghai），收到 naive")


def cdf_hit_prob(row, rem: Optional[float], thr_seconds: float) -> float:
    """CDF 概率命中：P(rem_true ≤ thr)，log-normal 由学表 p50/p90 定 sigma。

    工单 B 第 1 步（2026-11-05 三方合议 + A 组拍板）：点值硬阈值 `1[rem≤thr]` 把
    整个左尾当 0（预算小于 rem 中位时判掉一半以上车）→ 改为概率积分。

    row = `tables['rem'][(station, body_type)]` = (p50, mean, p90, n)（秒）；
    rem = 点值剩余秒（已含 α/路径/cohort 缩放）；thr = budget·α（秒）。

    回退点值（零漂移）：thr≤0 → 0；row 缺失/p50≤0/p90≤p50/rem≤0/
    sigma∈(≤0.05 或 ≥1.2) → 点值（M7：σ 双向护栏）。
    """
    if thr_seconds <= 0:
        return 0.0
    point = 1.0 if (rem is not None and rem <= thr_seconds) else 0.0
    if row is None or len(row) < 3 or rem is None or rem <= 0:
        return point
    p50 = float(row[0])
    p90 = float(row[2])
    if p50 <= 0 or p90 <= p50:
        return point
    sigma = (math.log(p90) - math.log(p50)) / _CDF_Z90
    if sigma <= _CDF_MIN_SIGMA or sigma >= _CDF_MAX_SIGMA:
        # 复审 M7（双审同判）：σ 过肥时远阀外车被灌正概率（阀外灌水）→ 回退点值
        return point
    z = (math.log(thr_seconds) - math.log(rem)) / sigma
    return 0.5 * (1.0 + math.erf(z / math.sqrt(2.0)))


def resolve_rem_row(tables: dict, station: str, body_type: str) -> Optional[tuple]:
    """取 rem 表行 (p50, mean, p90, n)——委托 eta_v2.resolve_rem_row（单一事实源，复审 F3）。

    仅供 CDF 概率命中用：需 p50/p90 定 sigma，与 `rem_of` 的点值同一条回退链。
    缺失 → None（cdf_hit_prob 自有回退到点值）。
    """
    return eta_v2.resolve_rem_row(tables.get("rem") or {}, station, body_type)


def _cdf_effective_flag(v: VehicleState) -> str:
    """CDF 排除口径（复审 M9）：与 rem_of 的 flag 解析一致。

    双环门开 → resolve_effective_flag（137/出炉/出环守卫净化）；关 → 原始 139 位。
    '0' = 干净车（CDF 适用）；'1'/'2' = 返修/黑顶环（CDF 排除、回退点值）。
    """
    if eta_v2.dual_ring_enabled():
        return eta_v2.resolve_effective_flag(v.station, v.flag_137, str(v.flag),
                                             v.passed_oven, v.loop_exited)
    return str(getattr(v, "flag", "0"))


def rem_of(v: VehicleState, t: datetime, tables: dict,
           comp_excl: frozenset) -> Optional[float]:
    """单车模型剩余秒数（docs/04 §0）。

    W4.3d 双环门（DSS_DUAL_RING）：
      =1 → 统一引擎 estimate_event_unified(mode='shift' 列语义：rem 消费 mean 列（与 W4.2e 重学表列语义一致；
        ⚠️ DSS_REM_P50_CALIB=1 时 rem 族改消费 p50 列——docs/28 票3 上游校准，2026-11-10）；
        delay 两档均消费 delay_p50_s（W4.4b 2026-10-06 修订：班次级加法无偏被实测证伪，mean 列仅诊断）；全状态机路径：effective_flag=None，吃原始 139 位 +
        flag_137 + passed_oven + 37 站出环网关 + loop_exited 出环守卫（W4.4c (α) Doc14 v1.4）；α 不内嵌）；
      =0 + DSS_USE_NET_DELAY=1 → doc10 retrofit（p×L → expected_delay）；=0 + ND=0 → 旧引擎。

    B10 留痕（cc 阻断项 2）：本 rem = base + delay 全口径（含净延误）；α 只在 predict()
    消费点对整 rem 缩一次（rem·α，单缩放点），不在估计器内二次缩放。"""
    _require_aware(t)
    _require_aware(v.last_event_ts, "v.last_event_ts")
    last = int(v.last_event_ts.timestamp())
    if eta_v2.dual_ring_enabled():
        eta, _used = eta_v2.estimate_event_unified(
            last, v.station, v.flag_137, v.flag, v.body_type,
            iso_week_label(t.date()), tables,
            mode='shift', passed_oven=v.passed_oven, comp_excl=comp_excl,
            loop_exited=v.loop_exited,
            # W4.4h：入口事件班次归属（VehicleState.entry_ts 入口事件时刻 → 固定带 DAY/MID，
            # 与 eta_v2.entry_shift_of 同口径；DSS_SHIFT_TIER_DELAY=0 时引擎不消费，零漂移）
            entry_shift=eta_v2.entry_shift_of(v.entry_ts),
            # W5 第三层（docs/27 §P3 Task 3.1）：skiddest 透传（P1 底座 VehicleState.skiddest，
            # MDS_DATA 切片 5 字符原始值）——仅统一引擎路径消费；net_delay/旧引擎路径不传
            # （30 秒回滚路径零漂移，M7 单消费点铁律：路径先验只返回 raw 秒，α 仍在 predict() 缩一次）
            skiddest=v.skiddest,
        )
    elif eta_v2.use_net_delay_enabled():
        eta, _used = eta_v2.estimate_event_net_delay(
            last, v.station, v.flag, v.body_type,
            iso_week_label(t.date()), tables, comp_excl,
        )
    else:
        eta, _used = eta_v2.estimate_event(
            last, v.station, v.flag, v.body_type,
            iso_week_label(t.date()), tables, comp_excl,
        )
    if eta is None:
        return None
    return float(eta - last)


_A_OF_SQL = (
    'SELECT COUNT(DISTINCT "BODY_ID") FROM ods.carbody_history '
    'WHERE "RW_STATION_ID" IN ({stations}) AND "BODY_ID" LIKE \'78202%%\' '
    'AND "DATE_EVT" >= %s AND "DATE_EVT" <= %s'
).format(stations=",".join(f"'{s}'" for s in EXIT_STATIONS))


def a_of(conn, shift: Shift, t: datetime) -> int:
    """A(t) = [shift.attr_start, t] 内下线产品车数（docs/04 §0）。

    闭区间 [attr_start, t] 两端含（与 W2 静态 02_replay_shift.py:260 同义：
    16:30:00 出口日班/中班双计，构造性一致）；4 出口站并集；COUNT(DISTINCT)
    = 窗内任一出口事件该车计一次（多次出口实测 0，无口径差）。
    有界 SQL（窗 ≤ ~12h，真库实测单次 ~12ms）；**不用池**（池 R3 出站即移除、
    无出站时刻戳；SQL = W2 静态 exit_arr 同源 → α=off 一致性由构造保证）。
    """
    _require_aware(t)
    if shift.attr_start.tzinfo is None:
        raise TypeError("shift.attr_start 必须 aware（Asia/Shanghai），收到 naive")
    cur = conn.cursor()
    cur.execute(_A_OF_SQL, (shift.attr_start, t))
    return int(cur.fetchall()[0][0])


PRODUCT_PREFIX = "78202"  # 产品车前缀（池契约无过滤；预测层过滤与 W2 静态 LIKE '78202%' 同口径）


def derive_nominal_takt(sub_profile: dict, shift: Shift) -> float:
    """提取子剖面的名义稳定节拍标尺（JPH，台/小时），排除开班爬坡与收班拖尾小时。"""
    if shift.kind == 'day':
        ramp, tail = {5}, {16}          # 5h 开班爬坡 / 16h 收班末端
    else:
        ramp, tail = {16}, {0, 1, 2, 3, 4}   # 16h 开班爬坡 / 0-4h 夜半拖尾
    stable = {h: v for h, v in (sub_profile or {}).items()
              if h not in ramp and h not in tail}
    return statistics.median(stable.values()) if stable \
        else (statistics.median(sub_profile.values()) if sub_profile else 53.0)


_derive_nominal_takt = derive_nominal_takt


# ---------- 票2：收尾段完工概率生存表（docs/28 G4-32）消费 ----------
_SEG_DEAD_H = 120.0  # gap_h ≥ 120h 死车（对齐学习侧剔除口径）


def load_seg_survival(conn) -> dict:
    """装载 dss.dim_seg_survival 为查找结构 {(station, shift_kind, gap_bucket): (n, rem_s_list)}。

    4 层收缩行（含 'ALL' 哨兵聚合维）原样存；消费侧 lookup 按层级
    (station, shift_kind, gap_bucket) → (station, gap_bucket) → (gap_bucket) → global 走 min_n 门。
    表缺失（未跑票1）→ 返回空 dict（predict 落回原分支，零漂移）。
    """
    try:
        cur = conn.cursor()
        cur.execute('SELECT station, shift_kind, gap_bucket, n, rem_s FROM dss.dim_seg_survival')
        rows = cur.fetchall()
    except Exception as e:
        # cc 票2 复审 F8：裸 except 吞错使「表不存在」与「查询失败」不可区分——打告警区分（不抛，保零漂移回退）
        import sys
        print(f"[load_seg_survival] 装载 dss.dim_seg_survival 失败（表缺失或查询错）→ 返回空 dict，" \
              f"seg 分支落回原 rem 逻辑（零漂移）。错误: {e!r}", file=sys.stderr)
        return {}
    table = {(st, kind, gb): (int(n), list(rem_s)) for st, kind, gb, n, rem_s in rows}
    # L-6 护栏（codebuddy 2026-11-10 复审）：扩站↔学表版本一致性——段集站在表内无任何专属行
    # （静默落 global 层 = 换口径）→ 启动告警（不阻断，global 兜底仍可用）。扩站 = 必须重训 + 基线重放。
    # N-1 白名单化（codebuddy 复验）：4 出口站 + K*IS055 三站设计上 n=0（车到该站已完工/无后续
    # rem），无专属行是预期，不告警；其余段集站无行才告警（信噪比修复）。
    no_row_by_design = frozenset(EXIT_STATIONS) | {"K1IS055", "K2IS055", "K3IS055"}
    covered = {st for (st, _kind, _gb) in table if st != "ALL"}
    missing = (SEG_SURVIVAL_STATIONS_38 - covered) - no_row_by_design
    if missing and table:
        import warnings
        warnings.warn(
            f"[load_seg_survival] 段集 {len(missing)} 站在表内无专属行（静默落 global 层 = 换口径）："
            f"{sorted(missing)}——扩站须重训 06_learn_seg_survival + 基线重放（docs/28 §6）")
    return table


def seg_survival_p(station: str, shift_kind: str, gap_h: float, budget_s: float,
                   table: dict, min_n: int = 30) -> float:
    """段内车完工概率 p = searchsorted(rem_s, budget_s, 'right')/n（4 层收缩 + min_n 门）。

    表空（开关关/表缺）→ 0.0（调用方不进入本分支）；gap_h ≥ 120h 死车 → 0.0。
    右删失哨兵 10^18 恒 > 任何 budget，正确拉低 p。
    """
    if not table or budget_s <= 0 or gap_h >= _SEG_DEAD_H:
        return 0.0
    gb = gap_bucket_fn(gap_h)
    for key in ((station, shift_kind, gb), (station, "ALL", gb),
                ("ALL", "ALL", gb), ("ALL", "ALL", "ALL")):
        entry = table.get(key)
        if entry is None:
            continue
        n, rem_s = entry
        if key != ("ALL", "ALL", "ALL") and n < min_n:
            continue  # min_n 门（global 恒作最终回退）
        return bisect.bisect_right(rem_s, budget_s) / n
    return 0.0


def _seg_budget(shift: Shift, stop_cut: datetime, t: datetime, budget_seconds: float,
                alpha: float, caliber: str) -> float:
    """票2 消费预算秒（cc 复审 F2 五口径；rem_s 标签是自然秒，口径决定软计数松紧）。
    nat=自然流逝(shift.end−t)；stop=自然流逝(M1 stop_cut−t，单位与 rem_s 一致，默认)；
    eff=有效工时(budget_seconds，作息折损后)；stop_alpha=stop×α；eff_alpha=eff×α。
    """
    if caliber == "nat":
        return max(0.0, (shift.end - t).total_seconds())
    if caliber == "stop":
        return max(0.0, (stop_cut - t).total_seconds())
    if caliber == "eff":
        return budget_seconds
    if caliber == "stop_alpha":
        return max(0.0, (stop_cut - t).total_seconds()) * alpha
    if caliber == "eff_alpha":
        return budget_seconds * alpha
    raise ValueError(f"未知 seg_survival_budget 口径: {caliber!r}")


# ---------- 工单B Phase2：上游 gap 条件化经验生存表（dss.dim_upstream_survival）消费 ----------
# 与 seg_survival 同构（4 层收缩 + min_n 门 + 右删失哨兵 10^18），站集 = 上游（distinct 产品车站 − SEG38）。
# predict() 计数循环按 v.station not in SEG38 路由进上游分支（H-1/p_contrib 统一出口，与 seg 互斥不双计）。
_UPSTREAM_DEAD_H = 120.0  # gap_h ≥ 120h 死车（对齐学习侧 09 剔除口径）


def load_upstream_survival(conn) -> dict:
    """装载 dss.dim_upstream_survival 为 {(station, shift_kind, gap_bucket): (n, rem_s_list)}。

    4 层收缩行（含 'ALL' 哨兵聚合维）原样存；消费侧 upstream_survival_p 按层级
    (站,班型,gap桶)→(站,ALL,gap桶)→(ALL,ALL,gap桶)→global 走 min_n 门。
    表缺失（未跑 09）→ 返回空 dict（消费方落回原分支，零漂移）。
    """
    try:
        cur = conn.cursor()
        cur.execute('SELECT station, shift_kind, gap_bucket, n, rem_s FROM dss.dim_upstream_survival')
        rows = cur.fetchall()
    except Exception as e:
        import sys
        print(f"[load_upstream_survival] 装载 dss.dim_upstream_survival 失败（表缺失或查询错）→ 返回空 dict，"
              f"上游分支落回原 rem 逻辑（零漂移）。错误: {e!r}", file=sys.stderr)
        return {}
    return {(st, kind, gb): (int(n), list(rem_s)) for st, kind, gb, n, rem_s in rows}


def upstream_survival_p(station: str, shift_kind: str, gap_h: float, budget_s: float,
                        table: dict, min_n: int = 30) -> float:
    """上游车完工概率 p = searchsorted(rem_s, budget_s, 'right')/n（4 层收缩 + min_n 门）。

    与 seg_survival_p 同构，站集为上游（非 SEG38）。表空（开关关/表缺）→ 0.0；
    gap_h ≥ 120h 死车 → 0.0；右删失哨兵 10^18 恒 > 任何 budget，正确拉低 p。
    """
    if not table or budget_s <= 0 or gap_h >= _UPSTREAM_DEAD_H:
        return 0.0
    gb = gap_bucket_fn(gap_h)
    for key in ((station, shift_kind, gb), (station, "ALL", gb),
                ("ALL", "ALL", gb), ("ALL", "ALL", "ALL")):
        entry = table.get(key)
        if entry is None:
            continue
        n, rem_s = entry
        if key != ("ALL", "ALL", "ALL") and n < min_n:
            continue  # min_n 门（global 恒作最终回退）
        return bisect.bisect_right(rem_s, budget_s) / n
    return 0.0


def plan_anchor_predict(conn, shift: Shift, t: datetime, tables: dict,
                        cfg: DSSConfig, stale: bool = False) -> Optional[dict]:
    """工单B Phase2：计划量锚 + 条件门控（自上而下，替代逐车 rem 计数）。

    开关关（cfg.plan_anchor_enabled=0，默认）→ 返回 None，predict 走原逐车逻辑（逐位零 diff）。
    开关开 → 计算 H_plan + 门控，返回 {pred, a, source, gated, plan_reliable, ...}。
    可靠结果的 pred 取门控后预测和同帧累计完工量 A(t) 的较大值。

    公式（pi 候选臂，三方确认 output/工单B-pi候选臂复现-复核_codebuddy_20261106.md）：
      H_plan:  日班=total_plan×share（mid_hours=None→share=1）；中班=total_plan−day_act
      门控:    日班 dprog=A/(H_plan·p5_day)−1 <−0.15 → H_plan×max(1+dprog,0.70)（PF日不启用）
               中班 e_day=day_act/plan_day−1 且 mprog=A/(H_plan·p5_mid)−1 <−0.10（双条件）
                    → H_plan×max(1+e_day,0.50)
               工单B 8h 联合门（5h OR 8h）：5h 门没触发且 t≥8h 锚点且 p8 可用时，
               日班 dprog8=A(8h)/(H_plan·p8_day)−1 <−0.15 / 中班 mprog8=A(8h)/(H_plan·p8_mid)−1 <−0.10（单条件，工单B P1 A8_10）
                    → 门控，pred 下调用 dprog8（日班）/ mprog8（中班，工单B P1 A8_10 改 mprog8 单条件+mprog8 下调）
               工单B P1 B080：中班 H_plan 公平份额下限 h=max(total−day_act, k×total×(1−share))（k=0.8，DSS_PLAN_ANCHOR_HPLAN_FLOOR_K）
               无计划/负H_plan/day_act缺失 → 回退（source=plan_anchor_fallback，pred=A，plan_reliable=False）
      p5: 日 0.472 / 中 0.556（A(5h)/act 历史中位，tables["p5"] 提供）
      p8: 因果 56d 滚动中位（A(8h)/act，同 p5 口径；样本<5→None 跳过 8h 门，不用 p5 兑）

    tables 契约（调用方预计算，防泄漏：share/day_act 只用 ≤t 可得数据）：
      tables["plan"]    = {date_str: (day_hours, mid_hours, total_plan)}
      tables["share"]   = {date_str: share}  （因果 28d 滚动，只用预测日之前历史；缺失→share_defaulted）
      tables["day_act"] = {date_str: day_act}（日班实际，16:30 封口，仅中班用；缺失→回退，非静默 0）
      tables["p5"]      = {date_str: {"day": p5d, "mid": p5m}}（5h 累计进度，因果 56d 滚动中位）
      tables["p8"]      = {date_str: {"day": p8d, "mid": p8m}}（8h 累计进度，同上；None→跳过 8h 门）
      tables["anchor8_A"]= int（8h 锚点 A，可选探针覆盖；缺失→a_of 实时算）
    返回新增字段：dprog8/mprog8（8h 累计进度偏差，未评估=None；日班 pred 下调用 dprog8、中班用 mprog8（工单B P1 A8_10））
                 hplan_floored（bool，工单B P1 F-03：B080 托底标志）
      tables["p5"]      = {"day": float, "mid": float}
      tables["A"]       = int（当前班 A(t)，已下线台数）

    泄漏守卫：share/day_act 由调用方保证只用 ≤t 可得数据（本函数不查库，纯计算）。
    边界（codebuddy Phase2 复审）：B1 负 H_plan→回退、B2 share 缺失→share_defaulted 标记、
    B3 day_act 缺失→回退（缺失≠真零）、N4 stale→跳过门控 + plan_reliable=False（ETL 断流不信任 A）。
    """
    if not cfg.plan_anchor_enabled:
        return None
    date_key = shift.day.isoformat()
    # ③A 对称求取（codebuddy 接线复审）：tables["A"] 缺失 → a_of 实时算（A 必须实时、不可预计算）；
    # tables["A"] 仅作探针注入的可选覆盖。
    _a = tables.get("A")
    A = a_of(conn, shift, t) if _a is None else int(_a)
    plan_row = (tables.get("plan") or {}).get(date_key)
    # p5 per-date 键（接线后 tables["p5"] = {date: {day,mid}}）；缺失 → cfg 默认
    p5 = (tables.get("p5") or {}).get(date_key) or {"day": cfg.p5_day, "mid": cfg.p5_mid}
    share_tbl = tables.get("share") or {}
    day_act_tbl = tables.get("day_act") or {}
    share_missing = date_key not in share_tbl
    share = share_tbl.get(date_key, 0.65)  # B2：缺失静默 0.65，但用 share_defaulted 标记

    def _fallback(reason):
        # 工单B F1 回退臂：无计划/计划不可靠日，回退到老方法逐车二值 ETA（替代烂的 pred=A，N1 欠 40-55%）。
        # tables["fallback_binary_eta"] 由 predict() 在 plan_anchor 调用前算好（逐车 rem/α≤budget 二值和）。
        # 缺失（旧调用方未提供）→ 落回原 pred=A（向后兼容，逐位零 diff）。
        _fb = tables.get("fallback_binary_eta")
        if _fb is None:
            pred_val = float(A)
            pred_src = "plan_anchor_fallback"
        else:
            pred_val = float(_fb)
            pred_src = "fallback_rem"
        # 工单B 工作项1 L8（spec P0-5）：原每帧 print 已删——F1 报警统一由在线 hook 层 [ALARM]
        # 事件行（on-change 状态机）输出；Plan-A 覆盖在 _fallback 返回之后，原 print 说“pred=A 不可靠”
        # 与最终二值和矛盾。回放路径的 F1 回退由回放产物 plan_source=fallback_rem 记录，不依赖 print。
        return {"pred": pred_val, "a": A, "source": pred_src,
                "gated": False, "h_plan": None, "plan_reliable": False, "fallback_reason": reason}

    if plan_row is None:
        return _fallback("no_plan")
    day_h, mid_h, total_plan = plan_row
    if shift.kind == "day":
        s_eff = 1.0 if mid_h is None else share
        h_plan = total_plan * s_eff
        if h_plan <= 0:  # B1：负/零 H_plan → 回退
            return _fallback("nonpositive_h_plan")
        plan_day = h_plan
        h_plan_base = h_plan  # 工单B F1 修复（codebuddy N1 复审）：未门控基线，return 用它（非覆盖后的 h_plan=pred）
        # 工单B B3 修复（cc 在线 hook 接线复审）：5h 单点守卫——t<锚点不门控（pred=H_plan）；
        # t≥锚点用 A_g（anchor A，非当前 A(t)）评估一次并持有。在线每 5min 调用，无守卫则日班前 4-6h 虚假红。
        # 工单B 8h 联合门（codebuddy 5h后减速漏判复审）：5h 门没触发且 t≥8h 锚点时，用 A(8h)/p8 评估；
        # 触发则门控，pred 用 dprog8 下调。抓 10-11 型真减速漏判（5h 快照健康、后程崩）。门控 = 5h OR 8h。
        anchor = shift.work_start + timedelta(hours=5)
        anchor8 = shift.work_start + timedelta(hours=8)
        p8 = (tables.get("p8") or {}).get(date_key)
        dprog8 = None
        A_g8 = None  # 工单B ③M-1 修复（cc 复审）：初始化，8h 门评估时赋值（a_g8 列存 A(anchor8)，非 A(t)）
        _dprog_eff = None  # 工单B F4 修复（codebuddy 8h 联合门复审）：生效 dprog（pred 下调用），
        # 保留 "dprog" = 5h dprog 旧语义（不覆写），dprog8 单独返回。
        if t < anchor:
            dprog = None
            gated = False
        else:
            A_g = tables.get("anchor_A")
            if A_g is None:
                A_g = int(_a) if _a is not None else a_of(conn, shift, anchor)
            dprog = A_g / (plan_day * p5["day"]) - 1 if plan_day > 0 else 0.0
            gated = (mid_h is not None and (not stale) and dprog < -cfg.gate_thr_day)
            _dprog_eff = dprog if gated else None
            # 8h 联合门：5h 没触发 且 非 stale 且 t≥8h 锚点 且 p8 可用 → 用 A(8h)/p8 评估
            # 工单B F5 修复：stale 时跳过 8h 门（省一次 a_of 查询）
            if (not gated and not stale and t >= anchor8 and p8 is not None and p8.get("day") is not None):
                A_g8 = tables.get("anchor8_A")
                if A_g8 is None:
                    A_g8 = a_of(conn, shift, anchor8)
                dprog8 = A_g8 / (plan_day * p8["day"]) - 1 if plan_day > 0 else 0.0
                if mid_h is not None and dprog8 < -cfg.gate_thr_day:
                    gated = True
                    _dprog_eff = dprog8
        if gated and _dprog_eff is not None:
            h_plan = h_plan * max(1 + _dprog_eff, cfg.gate_floor_day)
        return {"pred": float(h_plan if stale else max(h_plan, A)), "a": A,
                "source": "plan_anchor_gated" if gated else "plan_anchor",
                "gated": gated, "h_plan": h_plan_base, "dprog": dprog, "dprog8": dprog8,
                "p8": p8,  # 工单B ③8h 影子指标：p8 值（日志用）
                "a_g8": A_g8,  # 工单B ③M-1 修复：8h 锚点 A（日志 a_g8 列）
                "plan_reliable": not stale, "share_defaulted": share_missing}
    else:  # mid
        if date_key not in day_act_tbl:  # B3：day_act 缺失 → 回退（缺失≠真零）
            return _fallback("day_act_missing")
        day_act = day_act_tbl[date_key]
        h_plan_raw = total_plan - day_act
        if h_plan_raw <= 0:  # B1：负/零 H_plan → 回退（不变）
            return _fallback("nonpositive_h_plan")
        # 工单B P1 B080 修复（cc 门控漏抓结构盲点研究 2026-11-11）：h_plan 公平份额下限 k。
        # 日班超产（day_act > 公平份额）→ 残差 h_plan 被结构性压低 → 中班预测偏低漏抓（09-29 型 −41.4%）。
        # 下限 h = max(total−day_act, k×total×(1−share))，只绑极端日班超产（09-29），零附带损伤，KW42 逐位不变。
        fair_mid = cfg.hplan_floor_k * total_plan * (1 - share)
        h_plan = max(h_plan_raw, fair_mid)
        # 工单B P1 F-03 补（cc 复审）：B080 绑定告警/标注——绑定时打 warning（含 day_act/total），兼作月度绑定率监控信号
        hplan_floored = h_plan > h_plan_raw + 1e-9
        if hplan_floored:
            print(f"⚠️ [plan-anchor B080] {date_key} 日班极端超产托底 day_act/total={day_act/total_plan:.3f} raw={h_plan_raw:.0f}→{h_plan:.0f}（k={cfg.hplan_floor_k}）")
        h_plan_base = h_plan  # 工单B F1 修复：未门控基线（下限后的 h_plan，非覆盖后的 h_plan=pred）
        plan_day = total_plan * share
        e_day = day_act / plan_day - 1 if plan_day > 0 else 0.0
        # 工单B B3 修复：5h 单点守卫——t<锚点不门控；t≥锚点用 A_g 评估 mprog 并持有
        # 工单B 8h 联合门：5h 没触发且 t≥8h 锚点时，用 A(8h)/p8 评估 mprog8；触发则门控。
        # 工单B P1 A8_10 修复：8h 中班改 mprog8 单条件（去 e_day 双条件）+ mprog8 下调——修中班门结构盲区
        # （日班达标/超产 e_day≥0 + 中班慢 mprog<−thr 形态下双条件门结构性不触发，11-03 mid 型漏抓）。
        anchor = shift.work_start + timedelta(hours=5)
        anchor8 = shift.work_start + timedelta(hours=8)
        p8 = (tables.get("p8") or {}).get(date_key)
        mprog8 = None
        A_g8 = None  # 工单B ③M-1 修复（cc 复审）：初始化，8h 门评估时赋值（a_g8 列存 A(anchor8)，非 A(t)）
        eff = None  # 工单B P1 A8_10 修复：生效下调值（5h 门=e_day，8h 门=mprog8）
        if t < anchor:
            mprog = None
            gated = False
        else:
            A_g = tables.get("anchor_A")
            if A_g is None:
                A_g = int(_a) if _a is not None else a_of(conn, shift, anchor)
            mprog = A_g / (h_plan * p5["mid"]) - 1 if h_plan > 0 else 0.0
            # 5h 双条件门（不动）：e_day 与 mprog 都低于阈值 → 下调用 e_day
            gated = ((not stale) and e_day < -cfg.gate_thr_mid and mprog < -cfg.gate_thr_mid)  # N4：stale→跳过门控
            if gated:
                eff = e_day
            # 8h 联合门：5h 没触发 且 非 stale 且 t≥8h 锚点 且 p8 可用 → 用 A(8h)/p8 评估 mprog8
            # 工单B F5 修复：stale 时跳过 8h 门（省一次 a_of 查询）
            # 工单B P1 A8_10 修复：mprog8 单条件（去 e_day 双条件）——修中班门结构盲区
            if (not gated and not stale and t >= anchor8 and p8 is not None and p8.get("mid") is not None):
                A_g8 = tables.get("anchor8_A")
                if A_g8 is None:
                    A_g8 = a_of(conn, shift, anchor8)
                mprog8 = A_g8 / (h_plan * p8["mid"]) - 1 if h_plan > 0 else 0.0
                if (not stale) and mprog8 < -cfg.gate_thr_mid:  # A8_10：mprog8 单条件（非 e_day 双条件）
                    gated = True
                    eff = mprog8  # A8_10：下调用 mprog8（非 e_day）
        if gated and eff is not None:
            h_plan = h_plan * max(1 + eff, cfg.gate_floor_mid)
        return {"pred": float(h_plan if stale else max(h_plan, A)), "a": A,
                "source": "plan_anchor_gated" if gated else "plan_anchor",
                "gated": gated, "h_plan": h_plan_base, "e_day": e_day, "mprog": mprog, "mprog8": mprog8,
                "hplan_floored": hplan_floored,  # 工单B P1 F-03：B080 托底标志（月度绑定率监控）
                "p8": p8,  # 工单B ③8h 影子指标：p8 值（日志用）
                "a_g8": A_g8,  # 工单B ③M-1 修复：8h 锚点 A（日志 a_g8 列）
                "plan_reliable": not stale, "share_defaulted": share_missing}


def build_plan_anchor_tables(conn, cfg: DSSConfig, dates) -> dict:
    """工单B Phase2 接线：构建 plan-anchor 所需的 per-date tables（因果滚动，防泄漏）。

    三层拆分（codebuddy 接线复审）：本函数 = ①静态 plan + ②per-date 滚动 share/p5/day_act。
    ③A 不在这里（A 必须实时，由 plan_anchor_predict 内部 a_of 对称求取，tables["A"] 仅作探针可选覆盖）。
    防引用污染：per-date 键（date→值），调用方不在 run_rolling 内就地改。

    返回：
      {"plan": {date: (day_h, mid_h, total)},   # 静态，dim_weekly_plan
       "share": {date: share},                   # 因果 28d 滚动中位（day_act/whole_act，防泄漏：只用 date 前历史）
       "p5": {date: {"day": p5d, "mid": p5m}},    # 因果 56d 滚动中位（A(5h)/act，act≥50，样本<5 回退 cfg）
       "p8": {date: {"day": p8d, "mid": p8m}},    # 因果 56d 滚动中位（A(8h)/act，工单B 8h 联合门；样本<5 → None，跳过 8h 门）
       "day_act": {date: day_act}}               # 日班 16:30 封口出口计数
    """
    cur = conn.cursor()
    cur.execute("SELECT plan_date::text, day_hours, mid_hours, total_plan FROM dss.dim_weekly_plan")
    plan = {r[0]: (r[1], r[2], r[3]) for r in cur.fetchall()}
    exit_in = ",".join(f"'{e}'" for e in EXIT_STATIONS)

    def cnt(lo, hi):
        cur.execute(f"""SELECT count(DISTINCT "BODY_ID") FROM ods.carbody_history
                        WHERE "BODY_ID" LIKE '78202%%' AND "RW_STATION_ID" IN ({exit_in})
                          AND "DATE_EVT" >= %s AND "DATE_EVT" < %s""", (lo, hi))
        return cur.fetchone()[0]

    share, p5, p8, day_act = {}, {}, {}, {}
    for d in sorted(set(dates)):
        dk = d.isoformat() if isinstance(d, date) else str(d)[:10]
        if isinstance(d, date) and not isinstance(d, datetime):
            d = datetime(d.year, d.month, d.day)
        if dk in share:
            continue
        # day_act：日班 [04:45, 16:30)
        day_act[dk] = cnt(d.replace(hour=4, minute=45), d.replace(hour=16, minute=30))
        # share：因果 28d 滚动中位（day_act/whole_act，只用 date 前历史）
        ratios = []
        for i in range(1, 29):
            dd = d - timedelta(days=i)
            da = cnt(dd.replace(hour=4, minute=45), dd.replace(hour=16, minute=30))
            wa = cnt(dd.replace(hour=4, minute=45), (dd + timedelta(days=1)).replace(hour=4, minute=45))
            if wa > 0 and da > 0:
                ratios.append(da / wa)
        share[dk] = statistics.median(ratios) if ratios else 0.65
        # p5：因果 56d 滚动中位（A(5h)/act，act≥50，样本<5 回退 cfg 默认）
        def _p5(kind):
            rs = []
            for i in range(1, cfg.p5_window_days + 1):
                dd = d - timedelta(days=i)
                if kind == "day":
                    a5 = cnt(dd.replace(hour=4, minute=45), dd.replace(hour=10))
                    ac = cnt(dd.replace(hour=4, minute=45), dd.replace(hour=16, minute=30))
                else:
                    a5 = cnt(dd.replace(hour=16, minute=30), dd.replace(hour=21, minute=30))
                    ac = cnt(dd.replace(hour=16, minute=30), (dd + timedelta(days=1)).replace(hour=4))
                if ac >= 50 and a5 > 0:
                    rs.append(a5 / ac)
            return statistics.median(rs) if len(rs) >= 5 else None
        p5d, p5m = _p5("day"), _p5("mid")
        p5[dk] = {"day": p5d if p5d is not None else cfg.p5_day,
                  "mid": p5m if p5m is not None else cfg.p5_mid}
        # p8：因果 56d 滚动中位（A(8h)/act）。工单B ②修复（cc 8h门细节研究 2026-11-11）：
        #   日班 = clock 锚（按目标班型 work_start+8h 选 13/14/16 点，历史样本仍混合、因果恒可得）；
        #   中班 = type 筛选（按 dim_weekly_plan.mid_hours 给历史样本分型，标签覆盖 09-05~11-08、~11-01 起满 56d）。
        #   修前：日班固定 13:00（10h 班分子 14:00 vs 分母 13:00 → p8 偏小 → dprog8 偏高 → 欠触发）；
        #         中班固定 04:00 + 全类型混合中位（10h 中班自身 A8/act≈0.86 vs 混合≈0.91 → p8 偏大 → mprog8 偏低 → 过度触发）。
        #   样本<5 → None（跳过 8h 门，不用 p5 兑）。
        # 班型→日班 8h 锚（work_start+8h）：11h=05:00+8h=13:00，10h=06:00+8h=14:00，8h=08:00+8h=16:00。
        _DAY_ANCHOR8 = {11: (13, 0), 10: (14, 0), 8: (16, 0)}
        day_hours = plan.get(dk, (None, None, None))[0]
        mid_hours = plan.get(dk, (None, None, None))[1]
        def _p8_day():
            if day_hours not in _DAY_ANCHOR8:
                return None  # 休/未知班型 → 无日班 8h 锚
            ah, am = _DAY_ANCHOR8[day_hours]
            rs = []
            for i in range(1, cfg.p5_window_days + 1):
                dd = d - timedelta(days=i)
                a8 = cnt(dd.replace(hour=4, minute=45), dd.replace(hour=ah, minute=am))
                ac = cnt(dd.replace(hour=4, minute=45), dd.replace(hour=16, minute=30))
                if ac >= 50 and a8 > 0:
                    rs.append(a8 / ac)
            return statistics.median(rs) if len(rs) >= 5 else None
        def _p8_mid():
            if mid_hours is None:
                return None  # 无中班 → 无中班 8h 锚
            rs = []
            for i in range(1, cfg.p5_window_days + 1):
                dd = d - timedelta(days=i)
                ddk = dd.date().isoformat()  # 工单B ③B-1 修复（cc 复审）：d 被归一化为 datetime，dd.isoformat() 产出带时间串 → plan date-only 键失配 → 全 skip → p8 mid 恒 None。改 dd.date().isoformat() 得 date-only 键。
                hist_mid = plan.get(ddk, (None, None, None))[1]
                if hist_mid != mid_hours:  # type 筛选：历史样本按同班型
                    continue
                a8 = cnt(dd.replace(hour=16, minute=30), (dd + timedelta(days=1)).replace(hour=0, minute=30))
                ac = cnt(dd.replace(hour=16, minute=30), (dd + timedelta(days=1)).replace(hour=4))
                if ac >= 50 and a8 > 0:
                    rs.append(a8 / ac)
            return statistics.median(rs) if len(rs) >= 5 else None
        p8d, p8m = _p8_day(), _p8_mid()
        p8[dk] = {"day": p8d, "mid": p8m}
    return {"plan": plan, "share": share, "p5": p5, "p8": p8, "day_act": day_act}


# 工单B ③8h 影子指标（cc 8h门细节研究 2026-11-11）：8h 门在生产生效、影响预测，但法定 G2 构造性
# 看不到（锚点只 3-6h）。设 dss.work_8h_gate_log 记录每班 8h 门评估/触发，兼喂①攒样。不新增法定门。
def ensure_8h_gate_log_table(conn):
    cur = conn.cursor()
    cur.execute("""CREATE TABLE IF NOT EXISTS dss.work_8h_gate_log (
        id bigserial PRIMARY KEY,
        logged_at timestamptz DEFAULT now(),
        shift_date date,
        shift_kind text,        -- 'day' | 'mid'
        shift_type text,        -- '11h' | '10h' | '8h'
        eval_time timestamptz,  -- 评估时刻（t >= anchor8）
        a_g8 int,               -- 8h 锚点 A
        p8 double precision,    -- p8 值
        dprog8 double precision,-- 日班 8h 进度偏差
        mprog8 double precision,-- 中班 8h 进度偏差
        e_day double precision, -- 日班执行率（中班门决策用）
        gated boolean,          -- 8h 门评估时是否触发（仅记 8h 门已评估的班；5h 已触发班 dprog8/mprog8=None 不记）
        h_plan double precision,-- H_plan 基线
        pred double precision,  -- 预测值（门控后）
        source text,
        UNIQUE (shift_date, shift_kind))""")  # 工单B ③L-2 修复（cc 复审）：唯一约束防重启重复行
    conn.commit()


_8h_table_ensured = False

def _ensure_8h_table(conn):
    global _8h_table_ensured
    if not _8h_table_ensured:
        ensure_8h_gate_log_table(conn)
        _8h_table_ensured = True


def log_8h_gate(conn, shift: Shift, t: datetime, result: dict, logged: set):
    """工单B ③8h 影子指标：记录 8h 门评估（每班只记一次，用 logged 集去重）。

    result = plan_anchor_predict 的返回值。仅当 8h 门已评估（dprog8/mprog8 非 None）且未回退时记录。
    logged: 已记录 shift_id 的集合（调用方维护，防重复记录）。
    """
    if result is None:
        return
    if result.get("source") == "plan_anchor_fallback":
        return  # 回退班不记 8h 门
    if result.get("dprog8") is None and result.get("mprog8") is None:
        return  # 8h 门未评估（t < anchor8 或 p8 不可用）
    sid = f"{shift.day.isoformat()}_{shift.kind}"
    if sid in logged:
        return  # 已记录过
    logged.add(sid)
    _ensure_8h_table(conn)
    # 工单B ③B-2 修复（cc 复审）：result["p8"] 是 dict {day,mid}，按 shift.kind 取标量（插 double 列）。
    _p8 = result.get("p8")
    p8_val = _p8.get(shift.kind) if isinstance(_p8, dict) else _p8
    cur = conn.cursor()
    cur.execute("""INSERT INTO dss.work_8h_gate_log
        (shift_date, shift_kind, shift_type, eval_time, a_g8, p8, dprog8, mprog8, e_day, gated, h_plan, pred, source)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        ON CONFLICT (shift_date, shift_kind) DO NOTHING""",  # 工单B ③R-1 修复（cc 复验）：UNIQUE 冲突时不重复插入
        (shift.day, shift.kind, shift.type, t, result.get("a_g8"), p8_val,
         result.get("dprog8"), result.get("mprog8"), result.get("e_day"),
         result.get("gated"), result.get("h_plan"), result.get("pred"), result.get("source")))
    conn.commit()


def _fallback_binary_eta(pool, shift: Shift, t: datetime, alpha: float,
                         tables: dict, comp_excl: frozenset):
    """工单B 工作项1 L0 方案A：老方法逐车二值 ETA 和（F1 回退臂，纯函数）。

    从 predict() 内 F1 二值和循环抽出（重构零漂移）。在线 hook（_pa_frame）回退帧
    按需懒算二值和、predict()（回放路径）复用同一函数。

    契约（spec Implementation Decisions / P0-2）：
    - pool is None → None（调用方不覆盖，落回 pred=A，向后兼容）。
    - tables is None 或 "rem" not in tables → None（防御，防现有 hook 回退测试 tables=None 崩 rem_of）。
    - 非产品车（body_id 不以 78202 起头）排除。
    - no-ETA（rem_of 返 None）计 0（同老方法 no-ETA 不计 pred）。
    - 预算 = max(0, shift.end − t) 秒（回退是安全网，不用 effective_work_seconds）。
    - rem/α ≤ budget（含等号）计 1。
    - 调模块级 rem_of（保 monkeypatch 生效）。
    - 不写 tables 键（纯函数无副作用，防陈旧值污染后续 predict() 消费）。
    """
    if pool is None:
        return None
    if tables is None or "rem" not in tables:
        return None
    budget = max(0.0, (shift.end - t).total_seconds())
    hit = 0
    for body_id, v in pool.snapshot().items():
        if not body_id.startswith(PRODUCT_PREFIX):
            continue
        rem = rem_of(v, t, tables, comp_excl)
        if rem is not None and (rem / alpha) <= budget:
            hit += 1
    return hit


def predict(conn, pool: VehiclePool, shift: Shift, t: datetime,
            tables: dict, comp_excl: frozenset, cfg: DSSConfig,
            alpha: float = 1.0, stop_map: Optional[dict] = None,
            recent_flow: int = 0, stale: bool = False,
            cap_map: Optional[dict] = None,
            hourly_profile: Optional[dict] = None,
            nominal_takt: Optional[float] = None) -> dict:
    """pred(t) = A(t) + Σ [t + rem_v/alpha ≤ stop_cut]（docs/04 §0，W2-v3 口径 rem'=rem/α；
    M1 停工钳制：比较式上限 shift.end → stop_cut）。

    在制集 = pool.snapshot() ∩ 产品车（body_id 以 78202 起头；池构造已排除出站/延续站车）。
    L4：stale = (t − last_event_ts) > eta_stale_hours → 明细标 stale=True，**仍计 pred**
    （α=off 与静态一致性要求：静态无 stale 剔除）；no-ETA（查不到分布）不计 pred、明细可见。
    α 只作用于 rem 比较式，不缩放 A(t)。

    M1 停工钳制（docs/21 §1，票3）：
    - stop_map=None（调用方不传）→ 走原逻辑 stop_cut=shift.end，W4 既有行为逐字节不变、向后兼容；
    - 提供 stop_map → 内部调 effective_stop_cutoff(shift, t, recent_flow, stop_map, stale)
      得 stop_cut（学习停工默认 / 追赶夜覆盖名义 end / 日班硬守卫名义 end），
      比较式上限从 shift.end 换成 stop_cut——剔掉 ETA 落学习停工之后的 02:00–04:00 带虚假在制。
    - recent_flow = 近 30min 产品车出口计数（票4 接线，口径同 α 观察窗出口计数）；
      stale = 新鲜度 guard 冻结标志（ETL 断流时冻结覆盖判定，回退学习默认）。
    - 返回值新增 stop_cut（datetime）+ stop_source（供票4 帧显示消费；
      来源派生 = stop_source_of 单一事实源，票4 在线帧/回放报告共用）：
      "nominal_end"=未钳制（stop_map=None 或该型无条目或日班硬守卫，=shift.end）；
      "learned_default"=钳到学习停工；"realtime_override"=追赶夜实时覆盖回名义 end。
    - A 分母（a_of）与计划目标不变——没有「为过门调分母」。

    M2 Cap 消费（docs/21 §2.2 E2 重标定，票3）：
    - cap_map=None（调用方不传）或该 (kind, type) 无键 → 不钳制，pred = a + hit，
      W4/M1 行为逐字节不变、向后兼容；返回值 cap_rate=None、cap_bound=False；
    - 提供 cap_map 且该型有键 → 本班可完工 = min(hit, Cap × max(0, 工时))，
      pred = a + 本班可完工（替代原 a + hit）；工时绑 stop_cut − t（M1 协同：
      M1 钳制后 stop_cut 早于名义班末 → 工时缩短、Cap 预算更小；
      非名义 shift.end − t）；t ≥ stop_cut（无剩余工时）→ 预算 0 → pred = a；
    - cap_map = {(kind, type): (cap_rate, n_hours, source)}（票2 build_cap_baseline
      契约，与 stop_map 同 (shift.kind, shift.type) 键控）；predict 只解包 [0]；
    - 返回值新增 cap_rate（生效 Cap 值，有键时恒返回、供票4 帧显示 Cap 值/来源/是否绑）
      + cap_bound（pred 是否被 Cap 钳 = hit > Cap×工时，供票4 帧显示）。

    W5-P4 票4 作息工时掩码（spec v2 预测端有效工时积分，agy 两轮复审定案）：
    - hourly_profile=None（调用方不传）→ budget_seconds = 自然流逝 (stop_cut−t)，
      ETA 判定式与 M2 Cap 工时逐字节同 W4/M1/M2 行为、向后兼容；profile_applied=False。
    - 提供 hourly_profile（票1 build_hourly_profile 产物 (kind,ttype,hour)->(p50,n)）
      → 按本班次 (shift.kind, shift.type) 型提取子剖面 hour->P50；
      budget_seconds = effective_work_seconds(t, stop_cut, sub, nominal)（票3，O(1) 工时积分）；
      nominal_takt 缺省 → 子剖面 P50 中位数（正常作业流速，归一权重均值≈1）。
    - 单车 ETA 判定从「t + rem/α ≤ stop_cut」自然流逝加法 → 「rem/α ≤ budget_seconds」
      有效工时预算判定：所需纯作业工时超过车间剩余时间能提供的有效工时总量 → 无法
      收班前下线（原卡 15:30-16:30 的 45-60 台被精准挤出，日班早高峰高估真修）。
    - M2 Cap 预算工时从自然 (stop_cut−t) → effective_hours（作息折损后），Cap 预算同步
      收缩（74×5.61=415 从 481），死死钳住日班高估。
    - 返回值新增 effective_hours（有效工时，小时）+ profile_applied（是否启用作息掩码，
      供票5 帧显示 + 验收；严格班次型隔离：日班 profile 不污染中班）。
    """
    _require_aware(t)
    if t < shift.attr_start:
        raise ValueError(f"t={t.isoformat()} 早于 attr_start={shift.attr_start.isoformat()}，无意义输入")
    # 工单B F1 回退臂：无计划/计划不可靠日，回退到老方法逐车二值 ETA（替代烂的 pred=A，N1 欠 40-55%）。
    # 在 plan_anchor 调用前算好二值 ETA 和，存 tables["fallback_binary_eta"]，_fallback 消费。
    # 有计划日（常见）算但不消费（零漂移）；rem 缺失/no-ETA 车计 0（同老方法 no-ETA 不计 pred）。
    # 预算用简单 shift.end−t（回退是安全网，不用复杂 effective_work_seconds）；α 按 cfg.alpha_mode。
    # 工单B 工作项1 L0 方案A（spec P0-2）：抽纯函数 _fallback_binary_eta（重构零漂移）。
    # predict() 仍写 tables["fallback_binary_eta"]（回放路径 _fallback 消费）；pool is None 时纯函数返 None
    # → 写 None → _fallback 落回 pred=A（向后兼容，逐位零 diff）。alpha 用 predict() 的 float 参数（off=1.0/on=学习 α）。
    tables["fallback_binary_eta"] = _fallback_binary_eta(pool, shift, t, alpha, tables, comp_excl)
    # 工单B Phase2：计划量锚 + 条件门控（开关开且 tables 有 plan → 走自上而下，替代逐车 rem 计数）
    # 开关关（cfg.plan_anchor_enabled=0，默认）→ plan_anchor_predict 返回 None，原逐车逻辑逐位零 diff。
    _pa = plan_anchor_predict(conn, shift, t, tables, cfg, stale=stale)
    if _pa is not None:
        return {
            "shift_id": f"{shift.day.isoformat()}_{shift.kind}",
            "t": t,
            "A": _pa["a"],
            "inproc": 0,
            "pred": _pa["pred"],
            "no_eta": 0,
            "stale": 0,
            "by_vehicle": {},
            "stop_cut": shift.end,
            "stop_source": "plan_anchor",
            "cap_bound": False,
            "cap_rate": None,
            "effective_hours": None,
            "profile_applied": False,
            "plan_source": _pa["source"],
            "plan_gated": _pa.get("gated", False),
            "plan_reliable": _pa.get("plan_reliable", True),
            "plan_share_defaulted": _pa.get("share_defaulted", False),
            # 工单B F2 修复（codebuddy N1 复审）：透传 h_plan（未门控基线）——引擎 N1 用它作 shift-scope 目标，
            # 不透传则 predict() 输出当 pred_fn 时 KeyError: 'h_plan'（alert_engine.py:229）
            "h_plan": _pa.get("h_plan"),
        }
    # M1：停工截止（stop_map=None → shift.end，W4 行为不变）；来源单一事实源
    # = stop_source_of（票4 在线帧共用，不双写）
    stop_cut = effective_stop_cutoff(shift, t, recent_flow, stop_map, stale)
    stop_source = stop_source_of(shift, t, recent_flow, stop_map, stale)
    # W5-P4 票4：有效工时预算（hourly_profile=None → 自然流逝，向后兼容）
    sub_profile = {
        hour: p50
        for (k, tt, hour), (p50, _n) in (hourly_profile or {}).items()
        if k == shift.kind and tt == shift.type
    }
    if sub_profile:
        if nominal_takt is not None:
            nominal = float(nominal_takt)
        else:
            # agy 复审 Bug 1：改取「稳定工时小时」中位（剔 ramp/tail）。
            nominal = derive_nominal_takt(sub_profile, shift)
        budget_seconds = effective_work_seconds(t, stop_cut, sub_profile, nominal)
        profile_applied = True
    else:
        budget_seconds = max(0.0, (stop_cut - t).total_seconds())
        profile_applied = False
    effective_hours_val = budget_seconds / 3600.0
    a = a_of(conn, shift, t)
    by_vehicle = []
    no_eta = 0
    n_stale = 0
    hit = 0
    for body_id, v in pool.snapshot().items():
        if not body_id.startswith(PRODUCT_PREFIX):
            continue  # 非产品车（假号/项目车哨兵）不入在制集
        rem = rem_of(v, t, tables, comp_excl)
        is_stale = (t - v.last_event_ts).total_seconds() > cfg.eta_stale_hours * 3600
        gap_h = (t - v.last_event_ts).total_seconds() / 3600.0
        # H-1/p_contrib 统一出口（工单B Phase2 消费接线，2026-11-12）：每车算一个完工概率
        # p_contrib∈[0,1]，hit=Σp_contrib，塞进 by_vehicle 透传告警侧（机制无关，seg/上游/二值
        # 一次接线覆盖，F1/F10）。路由按车当前 v.station（全事件流）：SEG38→seg；非 SEG38→上游
        # （互斥不双计，Phase2 §9.1：上游事件流排除 SEG38，须用全流 v.station 路由）。
        # 二值分支 p_contrib 用 int 0/1：开关全关时 hit 保持 int → pred 逐位零 diff（含 JSON 字节）。
        # 票2：段内车（收尾段 38 站）走 gap 生存表软计数（elif rem is None 之前，G4 不依赖 rem）；
        # 开关关（cfg.seg_survival_enabled=0，默认）→ 本分支跳过，原 if/elif 逻辑逐位零 diff。
        # agy 票2 复审防御性补全：表缺失/表空时（tables.get 为空）落回原 rem 分支，零漂移。
        if (cfg.seg_survival_enabled and tables.get("seg_survival")
                and v.station in SEG_SURVIVAL_STATIONS_38):
            seg_budget = _seg_budget(shift, stop_cut, t, budget_seconds, alpha,
                                     cfg.seg_survival_budget)
            p_contrib = seg_survival_p(v.station, shift.kind, gap_h, seg_budget,
                                       tables.get("seg_survival") or {}, cfg.seg_survival_min_n)
        elif (cfg.upstream_survival_enabled and tables.get("upstream_survival")
                and v.station not in SEG_SURVIVAL_STATIONS_38):
            # 工单B Phase2 消费接线（H-1）：上游车（非 SEG38）走 gap 生存表软计数。
            # 开关关（默认 0）/表缺失/表空 → 本分支跳过，上游车落回原 rem 二值（逐位零 diff）。
            up_budget = _seg_budget(shift, stop_cut, t, budget_seconds, alpha,
                                    cfg.upstream_survival_budget)
            p_contrib = upstream_survival_p(v.station, shift.kind, gap_h, up_budget,
                                            tables.get("upstream_survival") or {},
                                            cfg.upstream_survival_min_n)
        elif rem is None:
            no_eta += 1
            p_contrib = 0
        elif cfg.cdf_hit_enabled and _cdf_effective_flag(v) == "0":
            # 工单 B 第 1 步：CDF 概率命中（hit = Σ P(rem ≤ budget·α)）。
            # effective_flag=1/2（返修/黑顶环）走点值（复审 M9：与 rem_of 同口径，避免环内 rem 被 log-normal 误建）。
            p_contrib = cdf_hit_prob(resolve_rem_row(tables, v.station, v.body_type),
                                     rem, budget_seconds * alpha)
        elif (rem / alpha) <= budget_seconds:
            p_contrib = 1
        else:
            p_contrib = 0
        hit += p_contrib
        n_stale += is_stale
        by_vehicle.append({
            "body_id": body_id,
            "station": v.station,
            "flag": v.flag,
            "body_type": v.body_type,
            "rem_sec": rem,
            "stale": bool(is_stale),
            "p_contrib": p_contrib,
            "last_event_ts": v.last_event_ts.isoformat(),
        })
    # M2 Cap（票3）：cap_map=None 或该型无键 → 不钳制（原逻辑，向后兼容）；
    # 工时绑 stop_cut − t（M1 协同），非名义 shift.end − t
    cap_entry = (cap_map or {}).get((shift.kind, shift.type))
    cap_rate: Optional[float] = None
    cap_bound = False
    if cap_entry is None:
        completable = hit
    else:
        cap_rate = float(cap_entry[0])
        # W5-P4 票4：Cap 预算工时绑有效工时（作息折损后），非自然 (stop_cut−t)
        hours = effective_hours_val
        cap_budget = cap_rate * hours
        cap_bound = hit > cap_budget
        completable = min(hit, cap_budget)
    return {
        "shift_id": f"{shift.day.isoformat()}_{shift.kind}",
        "t": t,
        "A": a,
        "inproc": len(by_vehicle),
        "pred": a + completable,
        "no_eta": no_eta,
        "stale": n_stale,
        "by_vehicle": by_vehicle,
        "stop_cut": stop_cut,
        "stop_source": stop_source,
        "cap_bound": cap_bound,
        "cap_rate": cap_rate,
        "effective_hours": effective_hours_val,
        "profile_applied": profile_applied,
    }


def stop_source_of(shift: Shift, t: datetime, recent_flow: int,
                   stop_map: Optional[dict], stale: bool) -> str:
    """M1 来源标签（与 effective_stop_cutoff 同判据的展示侧派生；票3 返回值语义的
    单一事实源——predict 与票4 在线帧/回放报告共用，不双写）。
    "nominal_end"=未钳制（stop_map=None 或该型无条目或日班硬守卫，=shift.end）；
    "learned_default"=钳到学习停工；"realtime_override"=追赶夜实时覆盖回名义 end。
    """
    _require_aware(t)
    entry = stop_map.get((shift.kind, shift.type)) if (stop_map and shift.kind == "mid") else None
    if entry is None:
        return "nominal_end"
    learned_stop = shift.attr_start + timedelta(seconds=entry[0])
    return ("realtime_override"
            if t > learned_stop and recent_flow > 0 and not stale
            else "learned_default")


def stop_line(cut_hm: str, source: str, recent_p99_hm: Optional[str] = None,
              drift: bool = False, flow_at_hm: Optional[str] = None) -> str:
    """M1 停工截止 + 来源显示行（票4 定案措辞；在线帧与回放报告共用同一行，
    操作员可复核「为什么这次用 02:00/04:00」）：
    - learned_default 正常夜：「停工截止=02:00（学习默认，近4周P99=01:56，无实时覆盖）」
    - learned_default 漂移：「停工截止=02:00（学习默认）⚠ 近4周P99=02:40，差>30min，建议人工复核」
    - realtime_override 追赶夜：「停工截止=04:00（实时覆盖：02:30 仍有下线流水，线未停）」
      （flow_at_hm = 帧时刻/锚点时刻——近 30min 流水截至该时刻）
    - nominal_end（stop_map=None / 无条目 / 日班硬守卫）：「停工截止=16:30（名义班末，未钳制）」
    近 4 周无样本哨兵（recent_p99_hm=None）→ 显示 —。纯函数、无库依赖。
    """
    if source == "realtime_override":
        return f"停工截止={cut_hm}（实时覆盖：{flow_at_hm or '—'} 仍有下线流水，线未停）"
    if source == "learned_default":
        p99 = recent_p99_hm or "—"
        if drift:
            return f"停工截止={cut_hm}（学习默认）⚠ 近4周P99={p99}，差>30min，建议人工复核"
        return f"停工截止={cut_hm}（学习默认，近4周P99={p99}，无实时覆盖）"
    return f"停工截止={cut_hm}（名义班末，未钳制）"  # nominal_end（含未知来源兜底）


def cap_line(cap_rate, source: Optional[str], cap_bound: bool) -> str:
    """M2 Cap + 来源 + 是否绑显示行（票4 定案措辞；在线帧与回放报告 (vii) 共用同一行，
    操作员可复核「Cap 多少 / 哪个基线 / 这次是否被钳」；单一事实源，不双写）：
    - 无基线（cap_map=None / 该型无键 → cap_rate=None）：「Cap=—（无该型基线，未钳制）」
    - 已绑（cap_bound=True，池膨胀超 Cap×工时）：
      「Cap=85台/h（direct，已绑：池超 Cap×工时，pred 钳至 Cap×工时）」
    - 未绑（有键但 pred ≤ Cap×工时）：「Cap=53.75台/h（fallback_10h，未绑）」
    source = 票2 build_cap_baseline 三元组 [2]（direct / fallback_8h/10h/11h；
    predict 只解包 [0]，source 在票4 侧消费——票3 契约）。cap_rate 用 :g 格式
    （整值不贴 .0，P95 小数原样）。纯函数、无库依赖。
    """
    if cap_rate is None:
        return "Cap=—（无该型基线，未钳制）"
    if cap_bound:
        return (f"Cap={cap_rate:g}台/h（{source}，"
                f"已绑：池超 Cap×工时，pred 钳至 Cap×工时）")
    return f"Cap={cap_rate:g}台/h（{source}，未绑）"


def effective_stop_cutoff(shift: Shift, t: datetime, recent_flow: int,
                          stop_map: Optional[dict], stale: bool) -> datetime:
    """M1 停工钳制决策（纯函数，docs/21 §1；Phase 1 spec 2026-10-16 agy 复审定案，票1）。

    返回本次预测该用的停工截止时刻。无隐藏状态、无 DB 依赖、可全合成驱动单测。
    - 首行硬守卫：日班直接返回 shift.end（M1 逻辑 100% 局限中班、日班零侵入，agy 隐患④）；
    - stop_map = {(kind, type): (stop_sec, n, source, recent_p99_sec, is_drift)} 五元组
      （票2 build_stop_baseline 产出，共享契约）；内部解包 [0] 流逝秒数生成 aware
      停工截止 = attr_start + timedelta(seconds=stop_sec)，严禁 datetime 与 tuple 直比（agy 隐患③）；
    - 四态（E1 修：默认截止 = 学习停工，非旧逻辑「当前≤停工→名义 end」）：
      正常夜（t≤学习停工、无流水）→ 学习停工；
      追赶夜（t>学习停工 且 recent_flow>0 且非 STALE，线未停）→ 名义 shift.end；
      PF 停产夜（无流水）→ 学习停工（不覆盖）；
      STALE（stale=True，新鲜度 guard 冻结流水）→ 冻结覆盖、回退学习默认；
    - stop_map=None 或该 (kind,type) 无条目 → 名义 shift.end（不钳制，W4 既有行为）。
    """
    _require_aware(t)
    if shift.attr_start.tzinfo is None or shift.end.tzinfo is None:
        raise TypeError("shift.attr_start/end 必须 aware（Asia/Shanghai），收到 naive")
    if shift.kind != "mid":
        return shift.end
    entry = (stop_map or {}).get((shift.kind, shift.type))
    if entry is None:
        return shift.end
    stop_sec, _n, _source, _recent_p99_sec, _is_drift = entry
    learned_stop = shift.attr_start + timedelta(seconds=stop_sec)
    if t > learned_stop and recent_flow > 0 and not stale:
        return shift.end  # 追赶夜：学习停工后仍有真实下线流水，线未停 → 截止延长至名义班末
    return learned_stop   # 正常夜 / PF 夜 / STALE 冻结 → 学习停工（E1 默认截止）


# ---------- T3.2 α 自适应（docs/04 §0） ----------

_W2_REPLAY_ALIAS = "w2_replay_shift"


def _w2_replay_shift():
    """importlib 只读引 spike_w2/02_replay_shift.py（数字开头模块不可正常 import）；
    仅用其模块级常量 SQL_DAYTYPE / SQL_MIDLAST（main 有 __main__ 守卫，不执行；W2 文件零改动）。"""
    m = sys.modules.get(_W2_REPLAY_ALIAS)
    if m is None:
        spec = importlib.util.spec_from_file_location(
            _W2_REPLAY_ALIAS,
            Path(__file__).resolve().parent.parent / "spike_w2" / "02_replay_shift.py")
        m = importlib.util.module_from_spec(spec)
        sys.modules[_W2_REPLAY_ALIAS] = m
        spec.loader.exec_module(m)
    return m


_EXIT_HOURS_SQL = (
    'SELECT date_trunc(\'hour\', "DATE_EVT") AS h, count(*)::INT '
    'FROM ods.carbody_history '
    'WHERE "RW_STATION_ID" IN ({stations}) AND "BODY_ID" LIKE \'78202%%\' '
    'AND "DATE_EVT" >= %s AND "DATE_EVT" < %s GROUP BY 1 ORDER BY 1'
).format(stations=",".join(f"'{s}'" for s in EXIT_STATIONS))

_TYPE_HOURS = {"8h": 8, "10h": 10, "11h": 11}


def _as_date(x) -> date:
    return x.date() if isinstance(x, datetime) else x


def build_takt_baseline(conn, win_start: str, win_end: str,
                        min_samples: int) -> dict:
    """α 分母：历史 P50 逐小时出站速率 × 班次型（docs/04 §0，启动时 SQL 聚合、不新增表）。

    ① 学习窗逐日类型 = shifts.detect_day_type/detect_mid_type（复用 W2
    SQL_DAYTYPE/SQL_MIDLAST；对纯历史窗使用，无未来泄漏——T1.3 禁用针对在线因果兑底，
    不覆盖本场景，R4）；② 窗内产品车出口事件（4 站）按出口时刻归班：
    [05:00,16:00) 小时桶 → 当日日班型；其余小时桶（≥16 点 → 当日、≤4 点 → 前日）→ 中班型
    （边界小时 16/04 按闭区间约定归中班；类型 None 的天剔除）；③ 按 (kind,type)
    小时桶计数（每桶 = 1h，计数即速率）→ P50（statistics.median）；④ n_hours <
    min_samples → 回退最近班次型（同 kind、按工时距离排序，只用目标型直接数据；
    再不足 → 该型无键，tracker 侧 α 恒 1.0 + no_baseline 标注）。
    返回 {(kind, type): (p50_rate: float, n_hours: int, source: str)}。
    """
    m = _w2_replay_shift()
    win_lo = datetime.fromisoformat(win_start).replace(tzinfo=CST)
    win_hi = datetime.fromisoformat(win_end).replace(tzinfo=CST) + timedelta(days=1)

    cur = conn.cursor()
    cur.execute(m.SQL_DAYTYPE, (win_lo, win_hi))
    day_types = {
        _as_date(r[0]): detect_day_type(
            {"05:00": r[2], "06:00": r[3], "08:00": r[4]}, r[1])
        for r in cur.fetchall()
    }
    cur.execute(m.SQL_MIDLAST, (win_lo, win_hi))
    mid_types = {_as_date(r[0]): detect_mid_type(r[1]) for r in cur.fetchall()}

    cur.execute(_EXIT_HOURS_SQL, (win_lo, win_hi))
    buckets: dict[tuple, dict] = {}
    for h, n in cur.fetchall():
        if 5 <= h.hour <= 15:
            kind, day, ttype = "day", h.date(), day_types.get(h.date())
        else:  # hh ≥ 16 → 当日中班；hh ≤ 4 → 前日中班（凌晨拖尾属上一班中班）
            day = h.date() if h.hour >= 16 else h.date() - timedelta(days=1)
            kind, ttype = "mid", mid_types.get(day)
        if ttype is None:
            continue  # 类型 None 的天剔除（停产/无班）
        key = (kind, ttype)
        buckets.setdefault(key, {})
        buckets[key][h] = buckets[key].get(h, 0) + n

    direct: dict[tuple, tuple] = {}
    for key, hb in buckets.items():
        rates = [v for v in hb.values() if v > 0]
        if rates:
            direct[key] = (float(statistics.median(rates)), len(rates))

    result: dict[tuple, tuple] = {}
    for kind in ("day", "mid"):
        for ttype in ("8h", "10h", "11h"):
            key = (kind, ttype)
            if key in direct and direct[key][1] >= min_samples:
                result[key] = (direct[key][0], direct[key][1], "direct")
                continue
            for other in sorted((t for t in ("8h", "10h", "11h") if t != ttype),
                                key=lambda o: abs(_TYPE_HOURS[o] - _TYPE_HOURS[ttype])):
                okey = (kind, other)
                if okey in direct and direct[okey][1] >= min_samples:
                    result[key] = (direct[okey][0], direct[okey][1], f"fallback_{other}")
                    break
    return result


# ---------- W5-P2 票2 M2 容量 Cap 启动聚合（docs/21 §2.2 E2 重标定，prior art = build_takt_baseline） ----------


def build_cap_baseline(conn, win_start: str, win_end: str,
                       min_samples: int) -> dict:
    """M2 容量 Cap：生产活跃小时下线速率 P95（物理吞吐上限，docs/21 §2.2 E2 重标定）。

    启动轻聚合（不新增表；每次进程启动刷新，与 takt/停工同窗、四参数同窗原则）。
    prior art = build_takt_baseline 同构：同类型自学（复用 W2
    SQL_DAYTYPE/SQL_MIDLAST，纯历史窗无未来泄漏）、同归班口径（hh 5..15 → 当日日班；
    hh ≥ 16 → 当日中班；hh ≤ 4 → 前日中班，边界小时 16/04 按闭区间约定归中班）、
    类型 None 的天剔除、样本不足（n<min_samples）→ 回退最近班次型（同 kind、按工时
    距离排序，只用目标型直接数据；再不足 → 该型无键，票3 predict 侧 Cap 不钳制，
    同 takt 无基准语义）。
    与 takt 的唯一算法差 = 分位数：takt 取 P50（statistics.median，节奏均值），
    Cap 取 P95（_percentile_cont 线性插值，稳健峰值，不用绝对 max 防单点异常）。

    E2 重标定核心——剔零出车日历天：下线事件（产品车、4 站，复用 _EXIT_HOURS_SQL
    口径）按 (天×小时) 分桶，每桶计数 = 那生产小时下线速率（台/h）；只留 v>0 的桶，
    剔停产/节假日/断流零出车天（原 Cap 40/21 是日历日均含零出车天、非物理吞吐上限，
    用错偏低 Cap + M1 会致致命双重过修——中班 21:30 锚点错 Cap=21×4.5h=94.5，
    实际 361 台 → 从 +31.3% 暴跌 −28%）。按 (kind, type) 分算（日/中不同下线画像）。
    Little's Law：WIP=TH×CT，Cap 钳制编码「吞吐上限」约束（票3：
    本班可完工 = min(逐车 ETA 计数, Cap × 剩余工时)，池膨胀超 Cap×工时 才绑）。
    返回 {(kind, type): (cap_rate: float, n_hours: int, source: str)}。
    """
    m = _w2_replay_shift()
    win_lo = datetime.fromisoformat(win_start).replace(tzinfo=CST)
    win_hi = datetime.fromisoformat(win_end).replace(tzinfo=CST) + timedelta(days=1)

    cur = conn.cursor()
    cur.execute(m.SQL_DAYTYPE, (win_lo, win_hi))
    day_types = {
        _as_date(r[0]): detect_day_type(
            {"05:00": r[2], "06:00": r[3], "08:00": r[4]}, r[1])
        for r in cur.fetchall()
    }
    cur.execute(m.SQL_MIDLAST, (win_lo, win_hi))
    mid_types = {_as_date(r[0]): detect_mid_type(r[1]) for r in cur.fetchall()}

    cur.execute(_EXIT_HOURS_SQL, (win_lo, win_hi))
    buckets: dict[tuple, dict] = {}
    for h, n in cur.fetchall():
        if 5 <= h.hour <= 15:
            kind, day, ttype = "day", h.date(), day_types.get(h.date())
        else:  # hh ≥ 16 → 当日中班；hh ≤ 4 → 前日中班（凌晨拖尾属上一班中班）
            day = h.date() if h.hour >= 16 else h.date() - timedelta(days=1)
            kind, ttype = "mid", mid_types.get(day)
        if ttype is None:
            continue  # 类型 None 的天剔除（停产/无班）
        key = (kind, ttype)
        buckets.setdefault(key, {})
        buckets[key][h] = buckets[key].get(h, 0) + n

    direct: dict[tuple, tuple] = {}
    for key, hb in buckets.items():
        rates = [v for v in hb.values() if v > 0]  # 剔零出车小时桶（E2 重标定核心）
        if rates:
            direct[key] = (_percentile_cont(rates, 0.95), len(rates))

    result: dict[tuple, tuple] = {}
    for kind in ("day", "mid"):
        for ttype in ("8h", "10h", "11h"):
            key = (kind, ttype)
            if key in direct and direct[key][1] >= min_samples:
                result[key] = (direct[key][0], direct[key][1], "direct")
                continue
            for other in sorted((t for t in ("8h", "10h", "11h") if t != ttype),
                                key=lambda o: abs(_TYPE_HOURS[o] - _TYPE_HOURS[ttype])):
                okey = (kind, other)
                if okey in direct and direct[okey][1] >= min_samples:
                    result[key] = (direct[okey][0], direct[okey][1], f"fallback_{other}")
                    break
    return result


# ---------- W5-P1 票2 M1 停工钳制启动聚合（docs/21 §1.2.1，prior art = build_takt_baseline） ----------

# elapsed-sec P99 唯一口径（agy 隐患①② 2026-10-16 实证坐实，父 spec 定案）：
# SQL 只做过滤 + 归班分类、零排序——禁两种错法：① timestamptz 直排 →
# UndefinedFunction percentile_cont(numeric, timestamptz)；② ::time 排序 →
# 跨午夜逆转、P99 错移至 23:55（提前 2h）。P99 在 Python 对「相对开班流逝秒数」
# 取（_percentile_cont = Postgres percentile_cont 线性插值同口径）。归班口径同
# takt 小时桶：hh 5..15 → 当日日班；hh ≥ 16 → 当日中班；hh ≤ 4 → 前日中班。
_STOP_ELAPSED_SQL = (
    'SELECT CASE WHEN extract(hour FROM "DATE_EVT") >= 16 '
    '            OR extract(hour FROM "DATE_EVT") < 5  THEN \'mid\' ELSE \'day\' END, '
    'CASE WHEN extract(hour FROM "DATE_EVT") >= 16 THEN "DATE_EVT"::date '
    'WHEN extract(hour FROM "DATE_EVT") < 5  THEN "DATE_EVT"::date - 1 '
    'ELSE "DATE_EVT"::date END, "DATE_EVT" '
    'FROM ods.carbody_history '
    'WHERE "RW_STATION_ID" IN ({stations}) AND "BODY_ID" LIKE \'78202%%\' '
    'AND "DATE_EVT" >= %s AND "DATE_EVT" < %s'
).format(stations=",".join(f"'{s}'" for s in EXIT_STATIONS))

_RECENT_WINDOW_DAYS = 28        # 漂移校验窗 = 学习窗内近 4 周（28 天，docs/21 §1.2.1）
_DRIFT_THRESHOLD_SEC = 30 * 60  # 停工时刻漂移阈值：|学习窗P99 − 近4周P99| > 30min → 告警、不自动改


def _percentile_cont(vals, q: float):
    """Postgres percentile_cont 同口径（R-7 线性插值，rank = q*(n-1)，取 floor/ceil
    顺序统计量间线性插值）。空 → None（调用方回退）。"""
    if not vals:
        return None
    s = sorted(vals)
    if len(s) == 1:
        return float(s[0])
    rank = q * (len(s) - 1)
    lo = math.floor(rank)
    return float(s[lo] + (rank - lo) * (s[lo + 1] - s[lo]))


def _shift_start(day, kind: str, ttype: str) -> datetime:
    """开班时刻（流逝秒数起算点）：日班 = DAY_TYPES[type]（11h→05:00/10h→06:00/8h→08:00）；
    中班 = MID_START（16:30，2026-09-19 二确）。常量取自 shifts（common 再导出，不复制值）。"""
    t = MID_START if kind == "mid" else DAY_TYPES[ttype]
    return datetime.combine(day, t, tzinfo=CST)


def build_stop_baseline(conn, win_start: str, win_end: str,
                        min_samples: int) -> dict:
    """M1 停工钳制：学习默认停工截止 = 学习窗逐车「相对开班流逝秒数」P99（docs/21 §1.2.1）。

    启动轻聚合（不新增表；每次进程启动刷新，工厂改停工时刻下次启动自动跟着变）。
    prior art = build_takt_baseline 同层结构：同类型自学（复用 W2
    SQL_DAYTYPE/SQL_MIDLAST，纯历史窗无未来泄漏）、同归班口径（hh 5..15 → 当日日班；
    hh ≥ 16 → 当日中班；hh ≤ 4 → 前日中班，边界小时 16/04 按闭区间约定归中班）、
    类型 None 的天剔除、样本不足（n<min_samples）→ 回退最近班次型（同 kind、按工时
    距离排序，只用目标型直接数据；再不足 → 该型无键，票1 effective_stop_cutoff 侧
    no_baseline 兜底，同 takt 无基准语义）。
    elapsed-sec 口径（agy 隐患①② 坐实）：SQL 零排序（无 timestamptz 直排
    UndefinedFunction、无 ::time 跨午夜 23:55 错移），P99 在 Python 对流逝秒数取
    （_percentile_cont = percentile_cont 线性插值同口径）。漂移校验：另用学习窗内
    近 4 周（28 天）算一遍 P99，差 >30min → is_drift=True（只打标志、不自动改，供
    dashboard 打印漂移告警）；近 4 周无样本 → recent_p99_sec=0.0（无漂移证据哨兵）、
    is_drift=False。返回 {(kind, type): (stop_sec: float, n: int, source: str,
    recent_p99_sec: float, is_drift: bool)}（五元组契约，票1 解包 [0] 生成 aware
    datetime = attr_start + timedelta(seconds=stop_sec)）。
    """
    m = _w2_replay_shift()
    win_lo = datetime.fromisoformat(win_start).replace(tzinfo=CST)
    win_hi = datetime.fromisoformat(win_end).replace(tzinfo=CST) + timedelta(days=1)
    recent_lo = max(win_lo, win_hi - timedelta(days=_RECENT_WINDOW_DAYS))

    cur = conn.cursor()
    cur.execute(m.SQL_DAYTYPE, (win_lo, win_hi))
    day_types = {
        _as_date(r[0]): detect_day_type(
            {"05:00": r[2], "06:00": r[3], "08:00": r[4]}, r[1])
        for r in cur.fetchall()
    }
    cur.execute(m.SQL_MIDLAST, (win_lo, win_hi))
    mid_types = {_as_date(r[0]): detect_mid_type(r[1]) for r in cur.fetchall()}

    cur.execute(_STOP_ELAPSED_SQL, (win_lo, win_hi))
    pools: dict[tuple, list] = {}
    recent_pools: dict[tuple, list] = {}
    for kind, day, ts in cur.fetchall():
        ttype = day_types.get(day) if kind == "day" else mid_types.get(day)
        if ttype is None:
            continue  # 类型 None 的天剔除（停产/无班），同 takt 口径
        elapsed = (ts - _shift_start(day, kind, ttype)).total_seconds()
        key = (kind, ttype)
        pools.setdefault(key, []).append(elapsed)
        if ts >= recent_lo:
            recent_pools.setdefault(key, []).append(elapsed)

    direct: dict[tuple, tuple] = {}
    for key, vals in pools.items():
        rvals = recent_pools.get(key, [])
        direct[key] = (_percentile_cont(vals, 0.99), len(vals),
                       _percentile_cont(rvals, 0.99) if rvals else 0.0, len(rvals))

    result: dict[tuple, tuple] = {}
    for kind in ("day", "mid"):
        for ttype in ("8h", "10h", "11h"):
            key = (kind, ttype)
            if key in direct and direct[key][1] >= min_samples:
                stop_sec, n, rsec, rn = direct[key]
                result[key] = (stop_sec, n, "direct", rsec,
                               rn > 0 and abs(stop_sec - rsec) > _DRIFT_THRESHOLD_SEC)
                continue
            for other in sorted((t for t in ("8h", "10h", "11h") if t != ttype),
                                key=lambda o: abs(_TYPE_HOURS[o] - _TYPE_HOURS[ttype])):
                okey = (kind, other)
                if okey in direct and direct[okey][1] >= min_samples:
                    stop_sec, n, rsec, rn = direct[okey]
                    result[key] = (stop_sec, n, f"fallback_{other}", rsec,
                                   rn > 0 and abs(stop_sec - rsec) > _DRIFT_THRESHOLD_SEC)
                    break
    return result


# ---------- W5-P4 票3 作息掩码预测端消费：有效工时积分（spec v2 2026-10-17 agy 复审定案，
# O(1) 零逐车仿真；接线在票4，本票只落纯函数） ----------


def effective_work_seconds(t: datetime, stop_cut: datetime, profile: dict,
                           nominal_takt: float) -> float:
    """W5-P4 票3 有效工时预算（spec v2 预测端消费；纯函数、无 DB 依赖、可全合成驱动单测）。

    返回 budget_seconds = ∫_t^stop_cut w(s) ds × 3600，其中 w(h) = P50(h)/nominal_takt
    （h = 时段钟点小时；权重在整小时内分段常值，不足整小时的头/尾段乘小数小时数——
    逐车时域离散零仿真，积分只跑 [t, stop_cut) 覆盖的 ≤24 个整小时段）。
    profile = 票1 build_hourly_profile 产物 (kind, ttype, hour) -> P50 剖面按单一
    (kind, ttype) 提取的子映射（hour -> P50 JPH；票4 predict() 侧做型提取接线，
    本函数只按钟点小时查表）。10-14 10:00 锚点：自然 6.5h → 有效 5.61h
    （10h=0.69 午餐 / 15h=0.55 交接 / 16h=0.63 收班折损，见
    tests/test_w3_effective_work_seconds.py）。

    边界：
    - t ≥ stop_cut → 0.0（无剩余工时；含 t = stop_cut 边界）；
    - 剖面缺某 hour → P50 = nominal_takt 回退（即 w=1.0，无作息折损，同无基准语义；
      显式 P50=0.0 ≠ 缺 key，是全休 0 权重、不回退）；
    - nominal_takt ≤ 0 → ValueError（除零守卫）。
    """
    _require_aware(t)
    _require_aware(stop_cut, "stop_cut")
    if nominal_takt <= 0:
        raise ValueError(f"nominal_takt 必须 >0，收到 {nominal_takt}")
    if t >= stop_cut:
        return 0.0
    total_hours = 0.0
    seg = t
    while seg < stop_cut:
        seg_end = min(seg.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1),
                      stop_cut)
        frac_hours = (seg_end - seg).total_seconds() / 3600.0
        p50 = profile.get(seg.hour)
        w = (nominal_takt if p50 is None else float(p50)) / nominal_takt
        total_hours += frac_hours * w
        seg = seg_end
    return total_hours * 3600.0


def effective_hours(t: datetime, stop_cut: datetime, profile: dict,
                    nominal_takt: float) -> float:
    """effective_work_seconds 姊妹纯函数：返回有效工时小时数（= budget_seconds/3600）。
    M2 Cap 联动收缩 cap_budget = cap_rate × effective_hours 消费本函数
    （spec v2 预测端消费：10-14 10:00 锚点 74 × 5.61 = 415 台，从 481 收缩 66 台）。
    语义与边界同 effective_work_seconds（缺 hour 回退 w=1.0、t ≥ stop_cut → 0）。"""
    return effective_work_seconds(t, stop_cut, profile, nominal_takt) / 3600.0


def obs_window(t: datetime, shift: Shift, window_hours: float):
    """观察窗 [max(t−window, attr_start), min(t, end−30min)]（docs/04 §0，B5 定稿）。

    t ≥ shift.end 或班次外（t < attr_start）→ None；窗长 <1h → None。
    尾 30min 剔除 = B5 定稿「收班前 30min 尾部」（窗末钉 end−30min）；生产 Phase 1
    停线剔除集 = 空集（T5 接入后再扩展）。
    返回 (start, end, hours)。
    """
    _require_aware(t)
    if shift.attr_start.tzinfo is None or shift.end.tzinfo is None:
        raise TypeError("shift.attr_start/end 必须 aware（Asia/Shanghai），收到 naive")
    if t < shift.attr_start or t >= shift.end:
        return None
    end = min(t, shift.end - timedelta(minutes=30))
    start = max(t - timedelta(hours=window_hours), shift.attr_start)
    hours = (end - start).total_seconds() / 3600
    if hours < 1.0:
        return None
    return (start, end, hours)


class AlphaTracker:
    """α 状态机（docs/04 §0；B5 定稿参数；纯状态，无 DB 依赖 → 单测可全合成驱动）。

    α>1 = 比历史快 → rem/α 缩短 → pred 增大。迟滞 0.05 + 2 周期 = 代码级常量
    （2026-09-23 复审 B1 修正，不入 env）。raw 即时 clamp [0.4,1.5]（默认钳底 W5-P2 票1 0.6→0.4，2026-10-16 拍板；外部审中③-1）；
    同向迟滞：(ema−committed) 同号且 |Δ|≥0.05 连续 2 周期 → committed=ema
    （+0.06/−0.06 振荡不提交，外部审中③-2）。
    """

    HYST_THRESHOLD = 0.05
    HYST_CYCLES = 2

    def __init__(self, baseline: dict, window_hours: float = 3.0,
                 ema_beta: float = 0.3, clamp_min: float = 0.4,
                 clamp_max: float = 1.5):
        self.baseline = baseline
        self.window_hours = window_hours
        self.ema_beta = ema_beta
        self.clamp_min = clamp_min
        self.clamp_max = clamp_max
        self.committed = 1.0
        self.ema: Optional[float] = None
        self.no_baseline = False
        self._key: Optional[tuple] = None
        self._dev_count = 0
        self._last_sign = 0

    def on_shift(self, shift: Shift) -> None:
        """班次切换（新 attr_start 到达）：committed=1.0、ema=None、迟滞计数清零、
        绑定 (kind, type) 基准（缺该型 → no_baseline，α 恒 1.0）。"""
        self._key = (shift.kind, shift.type)
        self.no_baseline = self._key not in self.baseline
        self.committed = 1.0
        self.ema = None
        self._dev_count = 0
        self._last_sign = 0

    def alpha(self) -> float:
        return self.committed

    def update(self, t: datetime, shift: Shift, exits_in_window: int,
               window_hours: float) -> float:
        """观察一次 → 返回 committed（t ≥ shift.end / 班次外 / 窗长 <1h → 无观察，
        状态静止；外部审低⑥）。"""
        _require_aware(t)
        if self._key != (shift.kind, shift.type) or self.no_baseline:
            return self.committed
        w = obs_window(t, shift, self.window_hours)
        if w is None:
            return self.committed
        p50, _n, _src = self.baseline[self._key]
        raw = (exits_in_window / window_hours) / p50
        raw_c = min(max(raw, self.clamp_min), self.clamp_max)
        self.ema = (raw_c if self.ema is None
                    else self.ema_beta * raw_c + (1 - self.ema_beta) * self.ema)
        dev = self.ema - self.committed
        sign = 0 if dev == 0 else (1 if dev > 0 else -1)
        in_band = sign != 0 and abs(dev) >= self.HYST_THRESHOLD
        self._dev_count = (self._dev_count + 1) if (in_band and sign == self._last_sign) \
            else (1 if in_band else 0)
        self._last_sign = sign
        if self._dev_count >= self.HYST_CYCLES:
            self.committed = self.ema  # 已 clamp 界内
            self._dev_count = 0
            self._last_sign = 0
        return self.committed


# ---------- W5-P4 票1 聚合流速剖面学习（spec v2 2026-10-17 agy 两轮复审定案，
# prior art = build_stop_baseline / build_cap_baseline 启动轻聚合同构） ----------

# 出口事件时刻流（零排序：禁 timestamptz 直排 / 禁 ::time 跨午夜——归班与分桶全在
# Python 做，同 elapsed-sec 纪律；4 下线点产品车口径复用 _EXIT_HOURS_SQL 的站名单/前缀）
_HOURLY_PROFILE_SQL = (
    'SELECT "DATE_EVT" FROM ods.carbody_history '
    'WHERE "RW_STATION_ID" IN ({stations}) AND "BODY_ID" LIKE \'78202%%\' '
    'AND "DATE_EVT" >= %s AND "DATE_EVT" < %s'
).format(stations=",".join(f"'{s}'" for s in EXIT_STATIONS))

# 周计划 (day, mid) 工时档（plan_date 闭区间；列名小写免双引号，DDL = plan_loader.DDL_PLAN）
_WEEKLY_PLAN_TT_SQL = (
    'SELECT plan_date, day_hours, mid_hours FROM dss.dim_weekly_plan '
    'WHERE plan_date >= %s AND plan_date <= %s ORDER BY plan_date'
)


def build_hourly_profile(conn, win_start: date, win_end: date) -> dict:
    """W5-P4 票1 聚合流速剖面：长窗 PG 学全厂 (班次型 × 工时档 × 日内小时) 出口速率 P50。

    返回 {(kind, ttype, hour): (p50, n)}：
    - kind = 'day' | 'mid'；ttype = '8h'/'10h'/'11h'；hour = 0..23（日内钟点）；
    - p50 = 该 (kind, ttype, hour) 逐日出口计数列表的 statistics.median（台/h = JPH，
      一日一桶、计数即那生产小时的出车速率；P50 中位数免疫偶发故障——要拉低某钟点
      长窗 P50 必须 >50 天在该固定钟点故障，现实不可能，spec 数据源裁定 b）；
    - n = 样本天数（该小时有 ≥1 出口的天；零出车天不入 SQL 结果集、天然缺席——
      与 takt 的 (天×小时) 计数桶同语义，不人为补 0 拽低中位数）；
    - 无样本的 (kind, ttype, hour) 无键（消费侧 .get 兜底，同三基线无基准语义）。

    口径（单一事实源 = shifts 归属窗常量，经 common 再导出、不复制值）：
    - 4 下线点产品车出口事件（EXIT_STATIONS + BODY_ID LIKE '78202%%'，psycopg2
      带参执行的 % 必须 %% 转义）；全厂聚合、不逐区域学（agy 裁定 a：班次预测在
      EXIT 站计量，各区域错峰就餐在出口汇聚为连续平滑的复合流速凹陷，逐区域学
      = 259 站离散事件仿真器、工程不可行）；
    - 班次型：出口事件钟点在 [ATTR_DAY_START 04:45, TANK_DAY_END 16:30) → 日班
      （归当日；提早开工 04:45–正式开班计日班，8h 型 04:45–08:00 同计日班）；
      [16:30, 24:00) → 中班（归当日）；[00:00, 04:45) → 中班（归前日，凌晨拖尾
      属上一班中班）。边界 16:30:00 归中班（左闭右开划分，同 takt「边界小时 16
      按闭区间约定归中班」；04:45:00 整归日班）；
    - 工时档：dss.dim_weekly_plan 有该行 → 取计划 (day_hours, mid_hours)（行在而
      该侧 NULL = 当日该班休息 → 其出口事件剔出剖面）；无周计划行 → 回退
      detect_day_type/detect_mid_type 自学（复用 W2 SQL_DAYTYPE/SQL_MIDLAST，
      纯历史窗无未来泄漏、与三基线同构）；类型 None 的天剔除（停产/数据截断）；
    - SQL 零排序（归班/分桶在 Python，同 elapsed-sec 纪律）；窗口 [win_start,
      win_end] 两端含（win_hi = win_end 00:00 + 1 天，与三基线同义）；不新增表
      （启动轻聚合，每次进程启动刷新，四参数同窗原则）。
    """
    d0, d1 = _as_date(win_start), _as_date(win_end)
    win_lo = datetime.combine(d0, time(0, 0), tzinfo=CST)
    win_hi = datetime.combine(d1, time(0, 0), tzinfo=CST) + timedelta(days=1)

    cur = conn.cursor()
    cur.execute(_WEEKLY_PLAN_TT_SQL, (d0, d1))
    plan = {_as_date(r[0]): (r[1], r[2]) for r in cur.fetchall()}

    m = _w2_replay_shift()
    cur.execute(m.SQL_DAYTYPE, (win_lo, win_hi))
    day_types = {
        _as_date(r[0]): detect_day_type(
            {"05:00": r[2], "06:00": r[3], "08:00": r[4]}, r[1])
        for r in cur.fetchall()
    }
    cur.execute(m.SQL_MIDLAST, (win_lo, win_hi))
    mid_types = {_as_date(r[0]): detect_mid_type(r[1]) for r in cur.fetchall()}

    cur.execute(_HOURLY_PROFILE_SQL, (win_lo, win_hi))
    buckets: dict[tuple, dict] = {}
    for (ts,) in cur.fetchall():
        t = ts.time()
        if ATTR_DAY_START <= t < TANK_DAY_END:
            kind, day = "day", ts.date()
        else:  # ≥16:30 → 当日中班；<04:45 → 前日中班（凌晨拖尾）
            kind, day = "mid", ts.date() if t >= MID_START else ts.date() - timedelta(days=1)
        if day in plan:
            day_h, mid_h = plan[day]
            h = day_h if kind == "day" else mid_h
            ttype = f"{h}h" if h is not None else None
        else:  # 无周计划行 → 类型自学回退（与三基线同口径）
            ttype = day_types.get(day) if kind == "day" else mid_types.get(day)
        if ttype is None:
            continue  # 类型 None 的天剔除（停产/无班/数据截断），同 takt 口径
        per_day = buckets.setdefault((kind, ttype, ts.hour), {})
        per_day[day] = per_day.get(day, 0) + 1

    # agy 复审 Bug 2：日班 16h 桶只收 16:00-16:30（0.5h）、日班 4h 桶 04:45-05:00（0.25h）、
    # 中班 16h 桶 16:30-17:00（0.5h）——不足整小时的绝对计数直接当 JPH 用会双重打折
    # （桶时长 0.5h + 积分 frac_hours 0.5h 打两次折）。归一化为标准 JPH = 计数/桶时长。
    def _hour_span(kind: str, hour: int) -> float:
        if kind == 'day' and hour == 16:
            return 0.5    # 16:00-16:30
        if kind == 'day' and hour == 4:
            return 0.25   # 04:45-05:00
        if kind == 'mid' and hour == 16:
            return 0.5    # 16:30-17:00
        return 1.0

    return {key: (float(statistics.median(per_day.values())) / _hour_span(key[0], key[2]),
                  len(per_day))
            for key, per_day in buckets.items()}
