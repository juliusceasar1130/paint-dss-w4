# -*- coding: utf-8 -*-
"""W5 Phase 4 票2：只读核验脚本（行政 Sanity Guard 三门禁 + 凹陷对齐报告）。

spec v2 §行政 Sanity Guard（agy 数据源复审裁定 c）：PG 长窗自学流速权重剖面
w(h)=P50(h)/v_nominal + 只读三门禁兜底，杜绝偶发系统性停线污染。本模块吃
HourlyProfile 数据类（票1 build_hourly_profile 产物 + 样本天数），不直接吃
conn（纯只读、零库写）。

三门禁（agy 裁定）：
- 门禁1 日班午间低谷 hour ∈ [10,12]（午间段 [9,14] 内 P50 argmin 落 [10,12]；
  禁用全局 argmin——15h 交接凹陷深度与 10h 午餐相当，全局 argmin 会错判到 15h）。
- 门禁2 午间/晚间流速降幅 (峰P50-谷P50)/峰P50 ∈ [0.25, 0.65]（日班取午餐谷、
  中班取晚间谷；太浅 <25% 非真作息、太深 >65% 偶发系统性停线污染）。
- 门禁3 非作息平稳段流速 CV<0.2（std/mean；平稳段 = 工作小时 - 开班爬坡 -
  凹陷 - 收班尾，排除偶发系统性停线污染）。

中班校验（agy 裁定：作息掩码严格按班次型隔离）：
- 18-20h 晚间凹陷（晚餐）。
- 00h 夜半交接（00h P50 < 0.75×晚间峰；晚餐后流速渐降，00h 非尖峰局部极小，
  用「显著低于晚间峰」判据）。

边界：每门禁各 PASS / FAIL（越下界 / 越上界）/ SKIPPED（样本不足）。
"""
from __future__ import annotations

import statistics
from dataclasses import dataclass, field
from typing import Dict, List, Set, Tuple

# 工作小时序（ramp 起，含收班尾）：
# 日班 [04:45, 16:30)：ramp=5h（提早开工爬坡），工作 6-15h，收班尾 16h（交班尾）。
# 中班 [16:30, 04:45)：ramp=16h，工作 17-23h，收班尾 0-4h（夜半拖尾渐降）。
_DAY_ORDER = list(range(5, 17))                              # [5..16]
_MID_ORDER = list(range(16, 24)) + list(range(0, 5))          # [16..23,0..4]

# 午间段 / 晚间段（门禁1/2 的 argmin 搜索域，禁全局 argmin）
_DAY_MIDDAY = range(9, 15)   # 9..14
_MID_EVENING = range(17, 22)  # 17..21

# 门禁阈值（agy 裁定）
_DROP_LO, _DROP_HI = 0.25, 0.65
_CV_MAX = 0.2
_MIN_STABLE_HOURS = 3
_MIDNIGHT_RATIO = 0.75  # 00h P50 < 0.75×晚间峰

# 已知作息凹陷小时（行政纪律，固定钟点）：只剔这些小时的凹陷出平稳段；
# 非作息小时的局部极小（如 8h 偶发停线）留在平稳段，由门禁3 CV 抓。
_DAY_WORKREST = {10, 15}   # 午餐、交接
_MID_WORKREST = {18, 0}    # 晚餐、夜半交接


@dataclass
class HourlyProfile:
    """票1 build_hourly_profile 产物的消费侧视图。

    data: {(kind, ttype): {hour: p50}}——p50 = 该 (班次型×工时档×日内小时)
          逐日出口计数中位数（JPH）。
    day_counts: {(kind, ttype): n}——样本天数（该班型×工时档有出口的生产天数）。
    """
    data: Dict[Tuple[str, str], Dict[int, float]] = field(default_factory=dict)
    day_counts: Dict[Tuple[str, str], int] = field(default_factory=dict)

    def profile(self, kind: str, ttype: str) -> Dict[int, float]:
        return self.data.get((kind, ttype), {})

    def count(self, kind: str, ttype: str) -> int:
        return self.day_counts.get((kind, ttype), 0)


@dataclass
class GateResult:
    gate: str
    status: str  # PASS | FAIL | SKIPPED
    measured: str = ""
    reason: str = ""


def _ramp_tail(order: List[int]) -> Tuple[Set[int], Set[int]]:
    """从工作小时序推断开班爬坡 / 收班尾。

    order[0]==16 → 中班（ramp={16}, tail={0-4h 夜半拖尾}）；否则日班
    （ramp={order[0]}=5h, tail={order[-1]}=16h 交班尾）。
    """
    if order and order[0] == 16:
        return {order[0]}, {h for h in order if h < 5}
    return {order[0]}, {order[-1]} if order else set()


def _dips(hours: Dict[int, float], order: List[int]) -> Set[int]:
    """识别凹陷小时（严格局部极小 + 收班边界显著跌落）。

    一个小时 h（非开班爬坡、非收班尾）是凹陷，当且仅当：
    - h 的 P50 严格小于其前后相邻工作小时（严格局部极小，如日班 10h：
      36<62,36<55；中班 18h：23<46.5,23<47）；OR
    - h 是工作小时末端（其后仅余收班尾），且相对前一工作小时跌落显著
      （跌量 ≥ 前一小时的 20%，如日班 15h：35 较 14h 53 跌 34%——交接凹陷；
      而中班 23h：37 较 22h 38 仅跌 2.6%——渐降非凹陷，不算）。

    开班爬坡 / 收班尾小时不算凹陷。
    """
    ramp, tail = _ramp_tail(order)
    present = [h for h in order if h in hours and h not in ramp and h not in tail]
    if not present:
        return set()
    dips: Set[int] = set()
    for i, h in enumerate(present):
        if i == 0:
            continue  # 首个工作小时（开班后），非凹陷
        v = hours[h]
        prev = present[i - 1]
        if i < len(present) - 1:
            nxt = present[i + 1]
            if v < hours[prev] and v < hours[nxt]:
                dips.add(h)  # 严格局部极小
        else:
            # 末端：相对前一工作小时跌落显著（≥20%）才算凹陷（交接/收班断崖）
            if v < hours[prev] and (hours[prev] - v) >= 0.20 * hours[prev]:
                dips.add(h)
    return dips


def _stable_hours(kind: str, ttype: str, hours: Dict[int, float]) -> Set[int]:
    """非作息平稳段 = 工作小时 - 开班爬坡 - 收班尾 - 凹陷。

    日班工作小时 [6..15]（剔开班 5h / 收班尾 16h）；中班工作小时 [17..23]
    （剔开班 16h / 收班尾 0-4h）。只取 `hours` 里实际存在的小时。
    """
    order = _MID_ORDER if kind == "mid" else _DAY_ORDER
    ramp, tail = _ramp_tail(order)
    working = {h for h in order if h in hours and h not in ramp and h not in tail}
    dips = _dips(hours, order)
    workrest = _MID_WORKREST if kind == "mid" else _DAY_WORKREST
    # 只剔已知作息小时的凹陷；非作息小时的局部极小（偶发停线）留在平稳段让 CV 抓
    return working - (dips & workrest)


def _min_days_ok(count: int, min_days: int) -> bool:
    return count >= min_days


def gate1_day_lunch(p: HourlyProfile, min_days: int = 10) -> List[GateResult]:
    """门禁1：日班午间低谷位置（午间段 [9,14] argmin 落 [10,12]）。"""
    out: List[GateResult] = []
    for (kind, ttype), hours in sorted(p.data.items()):
        if kind != "day":
            continue
        if not _min_days_ok(p.count(kind, ttype), min_days):
            out.append(GateResult("gate1_day_lunch", "SKIPPED",
                                  reason=f"{ttype} 样本 {p.count(kind, ttype)} 天 < {min_days}"))
            continue
        midday = {h: v for h, v in hours.items() if h in _DAY_MIDDAY}
        if not midday:
            out.append(GateResult("gate1_day_lunch", "SKIPPED",
                                  reason=f"{ttype} 无午间段 [9,14] 数据"))
            continue
        argmin_h = min(midday, key=midday.get)
        status = "PASS" if 10 <= argmin_h <= 12 else "FAIL"
        out.append(GateResult("gate1_day_lunch", status,
                              measured=f"{ttype} 午间低谷 hour={argmin_h} "
                                       f"P50={midday[argmin_h]:g}"))
    return out


def gate2_drop(p: HourlyProfile, min_days: int = 10) -> List[GateResult]:
    """门禁2：午间/晚间流速降幅 (峰-谷)/峰 ∈ [0.25, 0.65]。"""
    out: List[GateResult] = []
    for (kind, ttype), hours in sorted(p.data.items()):
        if not _min_days_ok(p.count(kind, ttype), min_days):
            out.append(GateResult("gate2_drop", "SKIPPED",
                                  reason=f"{kind}/{ttype} 样本 {p.count(kind, ttype)} 天 < {min_days}"))
            continue
        if not hours:
            out.append(GateResult("gate2_drop", "SKIPPED", reason=f"{kind}/{ttype} 无数据"))
            continue
        peak = max(hours.values())
        if kind == "day":
            midday = {h: v for h, v in hours.items() if h in _DAY_MIDDAY}
            seg = "午间"
        else:
            midday = {h: v for h, v in hours.items() if h in _MID_EVENING}
            seg = "晚间"
        if not midday:
            out.append(GateResult("gate2_drop", "SKIPPED", reason=f"{kind}/{ttype} 无{seg}段数据"))
            continue
        trough_h = min(midday, key=midday.get)
        trough = midday[trough_h]
        drop = (peak - trough) / peak if peak > 0 else 0.0
        status = "PASS" if _DROP_LO <= drop <= _DROP_HI else "FAIL"
        out.append(GateResult("gate2_drop", status,
                              measured=f"{kind}/{ttype} {seg}降幅 {drop:.1%} "
                                       f"(峰 {peak:g} 谷 {trough:g} @{trough_h}h)"))
    return out


def gate3_cv(p: HourlyProfile, min_days: int = 10) -> List[GateResult]:
    """门禁3：非作息平稳段流速 CV<0.2。"""
    out: List[GateResult] = []
    for (kind, ttype), hours in sorted(p.data.items()):
        if not _min_days_ok(p.count(kind, ttype), min_days):
            out.append(GateResult("gate3_cv", "SKIPPED",
                                  reason=f"{kind}/{ttype} 样本 {p.count(kind, ttype)} 天 < {min_days}"))
            continue
        stable = _stable_hours(kind, ttype, hours)
        if len(stable) < _MIN_STABLE_HOURS:
            out.append(GateResult("gate3_cv", "SKIPPED",
                                  reason=f"{kind}/{ttype} 平稳段仅 {len(stable)} 小时 < {_MIN_STABLE_HOURS}"))
            continue
        vals = [hours[h] for h in sorted(stable)]
        mean = statistics.fmean(vals)
        cv = statistics.pstdev(vals) / mean if mean > 0 else 0.0
        status = "PASS" if cv < _CV_MAX else "FAIL"
        out.append(GateResult("gate3_cv", status,
                              measured=f"{kind}/{ttype} 平稳段 CV={cv:.3f} (n={len(vals)})"))
    return out


def mid_evening_trough(p: HourlyProfile, min_days: int = 10) -> List[GateResult]:
    """中班校验：18-20h 晚间凹陷（晚间段 [17,21] argmin 落 [18,20]）。"""
    out: List[GateResult] = []
    for (kind, ttype), hours in sorted(p.data.items()):
        if kind != "mid":
            continue
        if not _min_days_ok(p.count(kind, ttype), min_days):
            out.append(GateResult("mid_evening_trough", "SKIPPED",
                                  reason=f"{ttype} 样本 {p.count(kind, ttype)} 天 < {min_days}"))
            continue
        evening = {h: v for h, v in hours.items() if h in _MID_EVENING}
        if not evening:
            out.append(GateResult("mid_evening_trough", "SKIPPED", reason=f"{ttype} 无晚间段数据"))
            continue
        argmin_h = min(evening, key=evening.get)
        status = "PASS" if 18 <= argmin_h <= 20 else "FAIL"
        out.append(GateResult("mid_evening_trough", status,
                              measured=f"{ttype} 晚间凹陷 hour={argmin_h} "
                                       f"P50={evening[argmin_h]:g}"))
    return out


def mid_midnight_handover(p: HourlyProfile, min_days: int = 10) -> List[GateResult]:
    """中班校验：00h 夜半交接（00h P50 < 0.75×晚间峰）。"""
    out: List[GateResult] = []
    for (kind, ttype), hours in sorted(p.data.items()):
        if kind != "mid":
            continue
        if not _min_days_ok(p.count(kind, ttype), min_days):
            out.append(GateResult("mid_midnight_handover", "SKIPPED",
                                  reason=f"{ttype} 样本 {p.count(kind, ttype)} 天 < {min_days}"))
            continue
        if 0 not in hours:
            out.append(GateResult("mid_midnight_handover", "SKIPPED",
                                  reason=f"{ttype} 无 00h 数据（8h 中班 00:30 收，不适用）"))
            continue
        evening = {h: v for h, v in hours.items() if h in _MID_EVENING}
        if not evening:
            out.append(GateResult("mid_midnight_handover", "SKIPPED", reason=f"{ttype} 无晚间段数据"))
            continue
        evening_peak = max(evening.values())
        h0 = hours[0]
        status = "PASS" if h0 < _MIDNIGHT_RATIO * evening_peak else "FAIL"
        out.append(GateResult("mid_midnight_handover", status,
                              measured=f"{ttype} 00h P50={h0:g} vs 0.75×晚间峰 "
                                       f"{_MIDNIGHT_RATIO * evening_peak:.2f}"))
    return out


def run_all_gates(p: HourlyProfile, min_days: int = 10) -> List[GateResult]:
    """跑全部门禁 + 中班校验，返回扁平结果列表（供对齐报告消费）。"""
    results: List[GateResult] = []
    results += gate1_day_lunch(p, min_days)
    results += gate2_drop(p, min_days)
    results += gate3_cv(p, min_days)
    results += mid_evening_trough(p, min_days)
    results += mid_midnight_handover(p, min_days)
    return results
