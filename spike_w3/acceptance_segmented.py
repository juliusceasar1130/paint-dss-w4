"""T4 分段验收脚本（车型×有样本周分组 + 三臂对照）。

三臂：
  - P1 护栏（现态：stable→2D 链 / nonstable·unknown→原路径）
  - P2 分段（vol 近窗 + post 长窗组合）
  - 原路径（dim_remaining_time 车型→前缀→ALL）

指标：逐车型 bias/MAD/p90/覆盖率（多少事件走分段）/回退率。
G2 只作不劣化护栏，不作 P2 唯一门（P2 是逐车 ETA 改善，不是班次总量）。

验收分组（cc P0-1/P1-4，不用单一 KW43/44 全车型门）：
  - VS21J-/VS22K-：10-19/10-26 切点（14d/28d），报 W38-W42
  - DM833-：11-02 切点 + KW43/44（P3-A 与 P1 对照），单列爬坡周
  - IM120-/XV32Q-：样本不足，不设 P2 验收（只报覆盖率与回退率）
"""
from __future__ import annotations

import sys
from dataclasses import dataclass, field

ROOT = r"F:\000_dev\Python\workplace\paint-dss-w5-3"
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)


@dataclass
class ArmResult:
    name: str
    bias_h: float = 0.0        # 平均偏差（h）
    mad_h: float = 0.0         # 中位绝对偏差（h）
    p90_h: float = 0.0         # 90 分位绝对偏差（h）
    n: int = 0                 # 有效样本数
    covered: int = 0           # 走分段/2D 链的事件数
    fell_back: int = 0         # 回退原路径的事件数

    @property
    def coverage(self) -> float:
        return self.covered / self.n if self.n else 0.0

    @property
    def fallback_rate(self) -> float:
        return self.fell_back / self.n if self.n else 0.0


def _abs_dev_h(pairs: list) -> list:
    return sorted(abs(p - a) / 3600.0 for p, a in pairs if p is not None)


def compute_arm_metrics(pairs: list, covered: int = 0, fell_back: int = 0) -> ArmResult:
    """纯函数：从 (predicted_s, actual_s) 对算 bias/MAD/p90/覆盖率/回退率。

    pairs 里 predicted 为 None 的样本跳过（不计入 bias/MAD/p90，但计入 n）。
    """
    valid = [(p, a) for p, a in pairs if p is not None]
    n = len(pairs)
    if not valid:
        return ArmResult(name="", n=n, covered=covered, fell_back=fell_back)
    bias = sum(p - a for p, a in valid) / len(valid) / 3600.0
    abs_dev = _abs_dev_h(valid)
    mad = abs_dev[len(abs_dev) // 2] if abs_dev else 0.0
    p90 = abs_dev[int(len(abs_dev) * 0.9)] if abs_dev else 0.0
    return ArmResult(name="", bias_h=bias, mad_h=mad, p90_h=p90,
                     n=n, covered=covered, fell_back=fell_back)


# 验收分组配置（cc P0-1/P1-4）
ACCEPTANCE_GROUPS = {
    # 车型: (切点日期, 周列表, 是否设 P2 验收)
    "VS21J-": ("2026-10-19", ["W38", "W39", "W40", "W41", "W42"], True),
    "VS22K-": ("2026-10-19", ["W38", "W39", "W40", "W41", "W42"], True),
    "DM833-": ("2026-11-02", ["KW43", "KW44"], True),   # 爬坡周，P3-A 与 P1 对照
    "IM120-": ("2026-10-26", [], False),                # 样本不足，不设 P2 验收
    "XV32Q-": ("2026-10-26", [], False),                # 样本不足，不设 P2 验收
}


def format_report(results: dict) -> str:
    """把 {车型: {臂名: ArmResult}} 格式化成报告文本。"""
    lines = ["车型 | 臂 | bias(h) | MAD(h) | p90(h) | n | 覆盖率 | 回退率",
             ":--|:--|--:|--:|--:|--:|--:|--:"]
    for model, arms in results.items():
        for arm_name, r in arms.items():
            lines.append(
                f"{model} | {arm_name} | {r.bias_h:+.1f} | {r.mad_h:.1f} | "
                f"{r.p90_h:.1f} | {r.n} | {r.coverage:.0%} | {r.fallback_rate:.0%}")
    return "\n".join(lines)


if __name__ == "__main__":
    # 独立运行时：连真库跑三臂验收（需分段表已学习 + 分段开关开）。
    # 此处只演示分组配置与指标计算；完整三臂回放在分段接线（T7）后跑。
    print("T4 分段验收分组配置：")
    for model, (cutoff, weeks, set_p2) in ACCEPTANCE_GROUPS.items():
        print(f"  {model}: 切点={cutoff} 周={weeks or '(无，样本不足)'} "
              f"P2验收={'是' if set_p2 else '否'}")
    # 演示指标计算
    demo = [(72000, 36000), (36000, 36000), (None, 18000), (54000, 36000)]
    r = compute_arm_metrics(demo, covered=3, fell_back=1)
    r.name = "demo"
    print(f"\n演示指标：bias={r.bias_h:+.1f}h MAD={r.mad_h:.1f}h p90={r.p90_h:.1f}h "
          f"n={r.n} 覆盖={r.coverage:.0%} 回退={r.fallback_rate:.0%}")
