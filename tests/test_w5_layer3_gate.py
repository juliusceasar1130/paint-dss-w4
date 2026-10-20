# -*- coding: utf-8 -*-
"""W5 第3层 Phase 4 票1 — gate 契约层纯函数测试矩阵（无 DB，TDD 先 RED）。

契约对象：spike_w3/06_layer3_gate.py 的四个纯函数
  ① domain_regression — M10 逐步回归规则（步中位差 >0.5pp → 该域 REGRESSED，
     终局 = 通过域并集；并集非已跑累积臂时标记 needs_extra_run）
  ② pairwise_metrics — 配对指标（逐班 error 差/改善班数/均值差/bootstrap 95% CI，
     固定种子可复现，描述性定性 descriptive_only=True，不参与 PASS/FAIL）
  ③ classify_peaks — 虚增峰值分类（外部异常峰恒单列不门判；开域相关峰值受门判；
     未开域峰值单列披露）
  ④ final_gate_eval — 终局门判合成（硬条件中位<5.59% + 法定≤10% + G1 零 Diff +
     消融一致 + 峰值门；配对指标永不翻转裁定）
外加 median 工具（11 班中位 = 第 6 排序值，R3 粒度注记）。

先例：tests/test_w5_learn_path.py / tests/test_w5_path_engine.py（纯函数、无 DB）。
"""

import importlib

import pytest

lg = importlib.import_module("spike_w3.06_layer3_gate")


# ---------------------------------------------------------------- median


class TestMedian:
    def test_eleven_values_is_sixth_sorted(self):
        # 11 班中位 = 第 6 个排序值（R3：粒度粗，只作法定门）
        # 排序后 [0.02, 0.04, 0.05, 0.06, 0.07, 0.08, 0.09, 0.11, 0.15, 0.25, 0.30]
        errs = [0.30, 0.11, 0.09, 0.05, 0.06, 0.07, 0.04, 0.02, 0.25, 0.15, 0.08]
        assert lg.median(errs) == pytest.approx(0.08)

    def test_even_count_averages_middle_two(self):
        assert lg.median([0.02, 0.04, 0.06, 0.08]) == pytest.approx(0.05)

    def test_single_value(self):
        assert lg.median([0.05]) == pytest.approx(0.05)

    def test_empty_raises(self):
        with pytest.raises(ValueError):
            lg.median([])


# ---------------------------------------------------------------- ① domain_regression


class TestDomainRegression:
    def test_all_pass_final_is_full_set_no_extra_run(self):
        out = lg.domain_regression({"A": 0.0500, "A+B": 0.0420, "A+B+C": 0.0348})
        assert out["regressed"] == {}
        assert out["final_domains"] == frozenset({"A", "B", "C"})
        assert out["needs_extra_run"] is False

    def test_boundary_strict_inequality_passes(self):
        # 恰等于基线+0.5pp → 严格 > 不成立 → 不 REGRESSED
        # （用同一 FP 表达式构造边界，不拿十进制字面量撞 FP）
        edge = lg.BASELINE_G2_MEDIAN + lg.REGRESSION_THRESHOLD
        out = lg.domain_regression({"A": edge, "A+B": 0.0420, "A+B+C": 0.0348})
        assert out["regressed"] == {}
        assert out["final_domains"] == frozenset({"A", "B", "C"})

    def test_boundary_just_over_regresses(self):
        # 边界 +1e-9 超过阈值 → A 域 REGRESSED
        edge = lg.BASELINE_G2_MEDIAN + lg.REGRESSION_THRESHOLD
        out = lg.domain_regression({"A": edge + 1e-9, "A+B": 0.0420, "A+B+C": 0.0348})
        assert "A" in out["regressed"]
        assert out["final_domains"] == frozenset({"B", "C"})
        assert out["needs_extra_run"] is True  # {B,C} 不是已跑累积臂

    def test_b_regressed_disclosed(self):
        # A 通过、A+B 差于基线>0.5pp → B REGRESSED；C 仍按其进入步 A+B+C 判
        out = lg.domain_regression({"A": 0.0520, "A+B": 0.0615, "A+B+C": 0.0348})
        assert set(out["regressed"]) == {"B"}
        assert "0.5" in out["regressed"]["B"] or "0.005" in out["regressed"]["B"]
        # A 通过、C 通过 → 终局 = {A,C}，未跑 → needs_extra_run
        assert out["final_domains"] == frozenset({"A", "C"})
        assert out["needs_extra_run"] is True

    def test_all_regressed_escalates(self):
        out = lg.domain_regression({"A": 0.0700, "A+B": 0.0800, "A+B+C": 0.0900})
        assert out["final_domains"] == frozenset()
        assert out["escalate"] is True
        assert "用户" in out["reason"]  # 净效果为负 → 升级用户决策

    def test_reason_discloses_unopened_domains(self):
        out = lg.domain_regression({"A": 0.0520, "A+B": 0.0615, "A+B+C": 0.0615})
        # B、C 均 REGRESSED → 终局 {A}，reason 必须披露未开域 B、C
        assert out["final_domains"] == frozenset({"A"})
        assert "B" in out["reason"] and "C" in out["reason"]
        assert out["needs_extra_run"] is False  # {A} 是已跑臂

    def test_missing_step_key_raises(self):
        with pytest.raises(ValueError):
            lg.domain_regression({"A": 0.05, "A+B": 0.04})  # 缺 A+B+C


# ---------------------------------------------------------------- ② pairwise_metrics


class TestPairwiseMetrics:
    def test_per_shift_delta_and_improved_count(self):
        base = {f"s{i}": abs(v) for i, v in enumerate([0.10, 0.08, 0.05, 0.04, 0.06, 0.03,
                                                       0.07, 0.09, 0.05, 0.06, 0.05])}
        cand = {f"s{i}": v for i, v in enumerate([0.04, 0.05, -0.02, 0.04, 0.02, 0.03,
                                                  0.03, 0.05, -0.01, 0.04, 0.05])}
        out = lg.pairwise_metrics(base, cand, n_boot=500, seed=7)
        assert out["n_shifts"] == 11
        assert out["per_shift"]["s0"] == pytest.approx(0.04 - 0.10)
        assert out["per_shift"]["s6"] == pytest.approx(0.03 - 0.07)
        # 改善班 = |cand| < |base|：s0,s1,s2,s4,s6,s7,s8,s9 = 8
        assert out["improved_shifts"] == 8
        assert out["descriptive_only"] is True

    def test_mean_delta_and_ci_shape(self):
        base = {f"s{i}": 0.08 for i in range(11)}
        cand = {f"s{i}": 0.05 + 0.01 * (i % 3) for i in range(11)}
        out = lg.pairwise_metrics(base, cand, n_boot=500, seed=1)
        lo, hi = out["bootstrap_ci95"]
        assert lo <= out["mean_delta_pp"] <= hi
        assert out["mean_delta_pp"] < 0  # 全改善 → 均值差为负

    def test_fixed_seed_deterministic(self):
        base = {f"s{i}": 0.05 + 0.01 * i for i in range(11)}
        cand = {f"s{i}": 0.04 + 0.01 * i for i in range(11)}
        a = lg.pairwise_metrics(base, cand, n_boot=1000, seed=42)
        b = lg.pairwise_metrics(base, cand, n_boot=1000, seed=42)
        assert a["bootstrap_ci95"] == b["bootstrap_ci95"]
        assert a["per_shift"] == b["per_shift"]

    def test_different_seed_may_differ(self):
        # 同数据不同种子：至少允许不同（不强制，防实现里硬编码同一 CI）
        base = {f"s{i}": 0.05 + 0.01 * i for i in range(11)}
        cand = {f"s{i}": 0.04 + 0.01 * i for i in range(11)}
        a = lg.pairwise_metrics(base, cand, n_boot=2000, seed=1)
        b = lg.pairwise_metrics(base, cand, n_boot=2000, seed=2)
        assert isinstance(a["bootstrap_ci95"], tuple) and len(a["bootstrap_ci95"]) == 2

    def test_key_mismatch_raises(self):
        with pytest.raises(ValueError):
            lg.pairwise_metrics({"s1": 0.05, "s2": 0.06}, {"s1": 0.04, "s3": 0.05})


# ---------------------------------------------------------------- ③ classify_peaks


class TestClassifyPeaks:
    def test_external_anomaly_always_disclosed_not_gated(self):
        # D1日/D6中（10-12_day/10-17_mid）：无论误差大小、域开关如何，恒单列不门判
        errs = {"2026-10-12_day": 0.2786, "2026-10-17_mid": 0.3962, "2026-10-13_day": 0.02}
        tags = {"2026-10-12_day": "A", "2026-10-17_mid": "A", "2026-10-13_day": "A"}
        out = lg.classify_peaks(errs, tags, frozenset({"A"}))
        assert set(out["external_anomalies"]) == {"2026-10-12_day", "2026-10-17_mid"}
        assert out["gated_peaks"] == []  # 外部峰不进峰值门
        assert out["categories"]["2026-10-13_day"] == "normal"

    def test_gated_peak_only_when_domain_opened(self):
        errs = {"2026-10-13_day": 0.25}
        out_open = lg.classify_peaks(errs, {"2026-10-13_day": "A"}, frozenset({"A"}))
        assert out_open["gated_peaks"] == ["2026-10-13_day"]
        out_closed = lg.classify_peaks(errs, {"2026-10-13_day": "A"}, frozenset())
        assert out_closed["gated_peaks"] == []
        assert out_closed["disclosed_peaks"] == ["2026-10-13_day"]
        assert out_closed["categories"]["2026-10-13_day"] == "disclosed_peak"

    def test_non_peak_and_underprediction_not_peaks(self):
        errs = {"a": 0.19, "b": -0.30, "c": 0.05}
        out = lg.classify_peaks(errs, {"a": "A", "b": "A", "c": "A"}, frozenset({"A"}))
        assert out["gated_peaks"] == []
        assert out["categories"]["b"] == "normal"  # 负误差（欠预测）不是虚增峰值

    def test_peak_threshold_strict(self):
        # 恰 0.20 不是峰值（严格 >）
        out = lg.classify_peaks({"a": 0.20}, {"a": "A"}, frozenset({"A"}))
        assert out["gated_peaks"] == []
        out2 = lg.classify_peaks({"a": 0.2001}, {"a": "A"}, frozenset({"A"}))
        assert out2["gated_peaks"] == ["a"]


# ---------------------------------------------------------------- ④ final_gate_eval


def _errs(values):
    return {f"s{i}": v for i, v in enumerate(values)}


class TestFinalGateEval:
    def test_pass_all_conditions(self):
        base = _errs([0.06, 0.05, 0.04, 0.03, 0.05, 0.02, 0.04, 0.06, 0.03, 0.05, 0.05])
        cand = _errs([0.03, 0.02, 0.01, 0.02, 0.02, 0.01, 0.02, 0.03, 0.01, 0.02, 0.03])
        out = lg.final_gate_eval(True, True, base, cand, frozenset({"A"}),
                                 {"2026-10-13_day": None}, n_boot=200, seed=1)
        assert out["verdict"] == "PASS"
        assert out["g2_median"] == pytest.approx(0.02)
        assert all(ok for ok, _ in out["conditions"].values())

    def test_hard_median_strict_not_equal(self):
        # 中位恰等于基线 5.59% → 硬条件严格 < 不成立 → FAIL
        base = _errs([0.0559] * 11)
        cand = _errs([0.0559] * 11)
        out = lg.final_gate_eval(True, True, base, cand, frozenset(), {}, n_boot=100, seed=1)
        assert out["verdict"] == "FAIL"
        assert out["conditions"]["hard_median"][0] is False

    def test_statutory_limit_fails_even_if_improved(self):
        # 改善但中位仍 >10% → 法定门 FAIL
        base = _errs([0.20] * 11)
        cand = _errs([0.11] * 11)
        out = lg.final_gate_eval(True, True, base, cand, frozenset(), {}, n_boot=100, seed=1)
        assert out["verdict"] == "FAIL"
        assert out["conditions"]["statutory"][0] is False

    def test_g1_zero_diff_required(self):
        base = _errs([0.05] * 11)
        cand = _errs([0.03] * 11)
        out = lg.final_gate_eval(False, True, base, cand, frozenset(), {}, n_boot=100, seed=1)
        assert out["verdict"] == "FAIL"
        assert out["conditions"]["g1_zero_diff"][0] is False

    def test_ablation_clean_required(self):
        base = _errs([0.05] * 11)
        cand = _errs([0.03] * 11)
        out = lg.final_gate_eval(True, False, base, cand, frozenset(), {}, n_boot=100, seed=1)
        assert out["verdict"] == "FAIL"
        assert out["conditions"]["ablation_clean"][0] is False

    def test_gated_peak_remaining_over_statutory_fails(self):
        # 开域相关峰值未消除（候选仍 >10%）→ 峰值门 FAIL
        base = {"peak": 0.30}
        cand = {"peak": 0.12}
        out = lg.final_gate_eval(True, True, base, cand, frozenset({"A"}),
                                 {"peak": "A"}, n_boot=100, seed=1)
        assert out["verdict"] == "FAIL"
        assert out["conditions"]["peak_gate"][0] is False

    def test_external_anomaly_not_in_peak_gate(self):
        # 外部异常峰 39.62% 不受峰值门约束（单列披露）
        base = {"x": 0.05, "2026-10-17_mid": 0.3962}
        cand = {"x": 0.03, "2026-10-17_mid": 0.39}
        out = lg.final_gate_eval(True, True, base, cand, frozenset({"A"}),
                                 {"2026-10-17_mid": "A"}, n_boot=100, seed=1)
        assert out["conditions"]["peak_gate"][0] is True

    def test_pairwise_never_flips_verdict(self):
        # 构造：配对指标全改善（描述性好看）但硬中位条件失败 → 仍 FAIL
        base = _errs([0.06] * 11)          # 基线中位 0.06
        cand = _errs([0.056] * 11)          # 逐班都改善，但 0.056 > 基线 0.0559
        out = lg.final_gate_eval(True, True, base, cand, frozenset(), {}, n_boot=100, seed=1)
        assert out["pairwise"]["improved_shifts"] == 11
        assert out["pairwise"]["mean_delta_pp"] < 0
        assert out["verdict"] == "FAIL"     # 配对指标不参与裁定

    def test_pairwise_attached_descriptive(self):
        base = _errs([0.05] * 11)
        cand = _errs([0.04] * 11)
        out = lg.final_gate_eval(True, True, base, cand, frozenset(), {}, n_boot=100, seed=1)
        assert out["pairwise"]["descriptive_only"] is True
