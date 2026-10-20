# -*- coding: utf-8 -*-
"""W5 第3层 Phase 4 票1 — gate 契约层（终局门判评估，纯函数、无 DB）。

docs/27 §P4 终局全厂对基线验收的可判据实现（M10/R3）：
  ① domain_regression — 逐步回归规则：某累积步 G2 中位比基线差 >0.5pp（严格 >）
     → 该步新加入的域 REGRESSED；终局配置 = 非 REGRESSED 域并集；并集不是已跑
     累积臂（A / A+B / A+B+C / ∅）时标记 needs_extra_run（如 {A,C} 需补跑）。
  ② pairwise_metrics — 配对指标：逐班 absolute error 差、改善班数、均值差、
     bootstrap 95% CI（固定种子可复现）。用户未设硬阈值 → 描述性
     （descriptive_only=True，永不参与 PASS/FAIL，R3）。
  ③ classify_peaks — 虚增峰值分类：外部异常峰（D1日 10-12_day / D6中
     10-17_mid，M5 冻结口径）恒单列不门判；开域相关峰值受门判；未开域峰值
     单列披露。「虚增」= 过预测（正误差），严格 > 0.20 才算峰值。
  ④ final_gate_eval — 终局门判合成：硬条件（全 11 班中位 < 基线 5.59%，严格 <）
     + 法定门（中位 ≤10%）+ G1 穿透零 Diff + 消融逐位一致 + 峰值门（开域相关
     峰值的候选误差必须回落至法定 10% 以内）。五条全过 = PASS。

零引擎改动：本模块只消费回放落盘的逐班误差向量，不碰 eta_v2 / predictor /
学表 / 基线表。基线 5.59% 为 agy 锁定的法定对比基线（W5 完整修复栈 α=on），
冻结常量，不提供 env 覆盖（防篡改纪律）。
"""

from __future__ import annotations

import random
from collections.abc import Iterable, Mapping
from typing import Any

# ---------------------------------------------------------------- 冻结常量

BASELINE_G2_MEDIAN = 0.0559      # agy 锁定法定基线（α=on 五件套，11 计门班中位）
STATUTORY_LIMIT = 0.10           # G2 法定门 ≤10%
REGRESSION_THRESHOLD = 0.005     # M10 回归规则阈值 0.5pp（严格 >）
PEAK_THRESHOLD = 0.20            # 虚增峰值判定：过预测相对误差严格 >20%

# M5 冻结口径的外部异常峰：D1日 +27.86%（低产 201）/ D6中 +39.62%（提前停产 260）
# Layer 3 消不掉，显式单列披露、不门判 FAIL
EXTERNAL_ANOMALY_SHIFTS = frozenset({"2026-10-12_day", "2026-10-17_mid"})

# 已跑累积臂（M10 终局 = A+B+C 同一运行）；∅ 表示无任何域通过
CUMULATIVE_ARMS = (frozenset(), frozenset({"A"}), frozenset({"A", "B"}), frozenset({"A", "B", "C"}))


def median(values: Iterable[float]) -> float:
    """偶数取中间两数平均，奇数取中间值；空序列抛 ValueError。"""
    s = sorted(values)
    if not s:
        raise ValueError("median of empty sequence")
    n = len(s)
    return s[n // 2] if n % 2 else (s[n // 2 - 1] + s[n // 2]) / 2


# ---------------------------------------------------------------- ① 回归规则

def domain_regression(
    medians: Mapping[str, float],
    baseline_median: float = BASELINE_G2_MEDIAN,
    threshold: float = REGRESSION_THRESHOLD,
) -> dict[str, Any]:
    """M10 逐步回归规则（纯函数）。

    medians 键 = 累积臂标签 {"A": ..., "A+B": ..., "A+B+C": ...}，缺键抛
    ValueError。每个域按它进入的那一累积步判：该步中位 > baseline+threshold
    （严格 >）→ 该域 REGRESSED。终局 = 非 REGRESSED 域并集；并集不在已跑
    累积臂之列时 needs_extra_run=True（报告须披露并安排补跑）。全部 REGRESSED
    → 终局 ∅ + escalate（净效果为负，升级用户决策）。
    """
    required = ("A", "A+B", "A+B+C")
    missing = [k for k in required if k not in medians]
    if missing:
        raise ValueError(f"domain_regression 缺累积臂中位: {missing}")
    steps = (("A", "A"), ("A+B", "B"), ("A+B+C", "C"))
    regressed: dict[str, str] = {}
    for label, domain in steps:
        m = medians[label]
        if m > baseline_median + threshold:
            regressed[domain] = (
                f"累积臂 {label} 中位 {m:.4f} 比基线 {baseline_median:.4f} "
                f"差 {m - baseline_median:.4f} > 阈值 {threshold:.4f}（M10 方案 A）"
            )
    final_domains = frozenset({"A", "B", "C"}) - frozenset(regressed)
    needs_extra_run = final_domains not in CUMULATIVE_ARMS
    if not final_domains:
        return {
            "regressed": regressed,
            "final_domains": final_domains,
            "needs_extra_run": False,
            "escalate": True,
            "reason": "全部三域 REGRESSED，Layer 3 净效果为负——升级用户决策（是否全开研究臂/搁置）",
        }
    unopened = sorted(frozenset({"A", "B", "C"}) - final_domains)
    reason = (
        f"终局配置 = 非 REGRESSED 域并集 {sorted(final_domains)}"
        + (f"；未开域 {unopened}（REGRESSED，原因见 regressed）" if unopened else "")
        + ("；该并集非已跑累积臂，须补跑终局配置" if needs_extra_run else "")
    )
    return {
        "regressed": regressed,
        "final_domains": final_domains,
        "needs_extra_run": needs_extra_run,
        "escalate": False,
        "reason": reason,
    }


# ---------------------------------------------------------------- ② 配对指标

def pairwise_metrics(
    baseline_errors: Mapping[str, float],
    candidate_errors: Mapping[str, float],
    n_boot: int = 2000,
    seed: int = 42,
) -> dict[str, Any]:
    """配对指标（纯函数，描述性，R3：用户未设硬阈值 → 不参与 PASS/FAIL）。

    逐班 absolute error 差 = |err_c| − |err_b|（pp）；改善班 = |err_c| < |err_b|；
    均值差 + bootstrap 95% CI（百分位法，固定种子可复现）。两映射键集不一致
    抛 ValueError（回放窗逐班必须同集合）。
    """
    if set(baseline_errors) != set(candidate_errors):
        raise ValueError("pairwise_metrics 要求两臂逐班键集一致")
    shifts = sorted(baseline_errors)
    per_shift = {s: abs(candidate_errors[s]) - abs(baseline_errors[s]) for s in shifts}
    improved = sum(1 for s in shifts if abs(candidate_errors[s]) < abs(baseline_errors[s]))
    mean_delta = sum(per_shift.values()) / len(shifts)
    rng = random.Random(seed)
    boot_means = []
    for _ in range(n_boot):
        sample = [per_shift[rng.choice(shifts)] for _ in shifts]
        boot_means.append(sum(sample) / len(sample))
    boot_means.sort()
    lo = boot_means[int(0.025 * n_boot)]
    hi = boot_means[min(n_boot - 1, int(0.975 * n_boot))]
    return {
        "per_shift": per_shift,
        "improved_shifts": improved,
        "n_shifts": len(shifts),
        "mean_delta_pp": mean_delta,
        "bootstrap_ci95": (lo, hi),
        "descriptive_only": True,
    }


# ---------------------------------------------------------------- ③ 峰值分类

def classify_peaks(
    shift_errors: Mapping[str, float],
    domain_tags: Mapping[str, str | None],
    opened_domains: frozenset[str],
) -> dict[str, Any]:
    """虚增峰值分类（纯函数，M10 虚增峰值限定）。

    每个班归四类：
      external_anomaly — shift ∈ EXTERNAL_ANOMALY_SHIFTS（D1日/D6中），恒单列
        不门判（无论误差大小、域开关如何）；
      gated_peak — 过预测峰值（正误差严格 > PEAK_THRESHOLD）且关联域在
        opened_domains 内 → 受峰值门约束（final_gate_eval 要求候选误差回落至
        法定 10% 以内）；
      disclosed_peak — 过预测峰值但关联域未开 → 单列披露，不门判
        （「注蜡域未开，则注蜡相关班虚增峰值消除不适用」）;
      normal — 其余（含欠预测、非峰值）。
    """
    categories: dict[str, str] = {}
    gated: list[str] = []
    disclosed: list[str] = []
    external: list[str] = []
    for s in sorted(shift_errors):
        if s in EXTERNAL_ANOMALY_SHIFTS:
            categories[s] = "external_anomaly"
            external.append(s)
            continue
        err = shift_errors[s]
        is_peak = err > PEAK_THRESHOLD  # 严格 >，欠预测不算虚增
        tag = domain_tags.get(s)
        if is_peak and tag in opened_domains:
            categories[s] = "gated_peak"
            gated.append(s)
        elif is_peak and tag is not None:
            categories[s] = "disclosed_peak"
            disclosed.append(s)
        else:
            categories[s] = "normal"
    return {
        "categories": categories,
        "gated_peaks": gated,
        "disclosed_peaks": disclosed,
        "external_anomalies": external,
    }


# ---------------------------------------------------------------- ④ 终局门判

def final_gate_eval(
    g1_zero_diff: bool,
    ablation_clean: bool,
    baseline_errors: Mapping[str, float],
    candidate_errors: Mapping[str, float],
    opened_domains: frozenset[str],
    domain_tags: Mapping[str, str | None],
    n_boot: int = 2000,
    seed: int = 42,
    baseline_median: float = BASELINE_G2_MEDIAN,
    statutory_limit: float = STATUTORY_LIMIT,
) -> dict[str, Any]:
    """终局门判合成（纯函数，docs/27 §P4 验收门 R3/R2-1）。

    五条条件全过 = PASS：
      hard_median   — 候选全 11 班 |err| 中位 < baseline_median（严格 <，硬条件）
      statutory     — 同上中位 ≤ statutory_limit（法定 ≤10%）
      g1_zero_diff  — 穿透组零 Diff（引擎级实证，配置无关，由驱动传入布尔）
      ablation_clean — 消融臂与冻结基线逐位一致
      peak_gate     — 按基线误差识别的开域相关峰值班，其候选 |err| ≤ statutory_limit
                      （虚增峰值消除：峰值是基线行为的属性，消除看候选；外部异常峰不进此门）
    配对指标挂 descriptive，永不翻转裁定（R3）。
    """
    g2_median = median(abs(v) for v in candidate_errors.values())
    peaks = classify_peaks(baseline_errors, domain_tags, opened_domains)
    peak_ok = all(abs(candidate_errors[s]) <= statutory_limit for s in peaks["gated_peaks"])
    conditions = {
        "hard_median": (
            g2_median < baseline_median,
            f"候选中位 {g2_median:.4f} {'<' if g2_median < baseline_median else '≥'} 基线 {baseline_median:.4f}（严格 <）",
        ),
        "statutory": (
            g2_median <= statutory_limit,
            f"候选中位 {g2_median:.4f} {'≤' if g2_median <= statutory_limit else '>'} 法定 {statutory_limit:.2f}",
        ),
        "g1_zero_diff": (g1_zero_diff, "穿透组零 Diff（引擎级实证）" if g1_zero_diff else "穿透组零 Diff 未过"),
        "ablation_clean": (ablation_clean, "消融逐位一致" if ablation_clean else "消融不一致"),
        "peak_gate": (
            peak_ok,
            f"开域相关峰值 {peaks['gated_peaks'] or '无'} 候选误差均已回落至 {statutory_limit:.0%} 内"
            if peak_ok else f"峰值未消除: {[s for s in peaks['gated_peaks'] if abs(candidate_errors[s]) > statutory_limit]}",
        ),
    }
    verdict = "PASS" if all(ok for ok, _ in conditions.values()) else "FAIL"
    return {
        "verdict": verdict,
        "conditions": conditions,
        "g2_median": g2_median,
        "peaks": peaks,
        "pairwise": pairwise_metrics(baseline_errors, candidate_errors, n_boot=n_boot, seed=seed),
    }
