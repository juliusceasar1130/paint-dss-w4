# -*- coding: utf-8 -*-
"""W6-T1.3 Layer 3 — 线级投影（单元状态一致性 + R3a 双门 + T_min=72h 计划生产时钟防抖）。

线级投影（v5.1 P1-2，单元状态一致性，非伪加权）：
- 线 share 只作描述：line rework_share/production_share = 该线 PREP 065 share（12 线单元只 3 个 PREP 有 065）。
- line REWORK_PROD ⟺ U*_PREP=REWORK 且 U*_BOOTH_OVEN=REWORK（下游驻留一致性，防 PREP 高但喷烘长停）。
- line ACTIVE_PROD ⟺ U*_PREP=ACTIVE 且 U*_BOOTH_OVEN=ACTIVE（3线无 ACTIVE 允许态 → 永不为 ACTIVE）。
- **R3a**：双门未过时，PREP/BOOTH 的 REWORK 不参与其余汇总；其余只看 LOOP/POST（及 BOOTH 的
  BUFFER/BYPASS/IDLE/MIXED），按优先级 + 多数主导汇总；冲突无主导 → MIXED+低 confidence。
  （否则 REWORK>BUFFER 会反推回 REWORK，与 3线11月=BUFFER 验收反例相悖。）

T_min 防抖（P1-3/C4/N2）：只适用线级 regime，按**计划生产时钟**累计（排班小时和，双班日=22h，
72h≈3.3 双班日）；PLANNED_IDLE 暂停计时、不重置；候选态<T_min → MIXED+provisional=true（不得保持
上一稳定态冒充）；启动初始态 MIXED+provisional。单元级不套 72h（15~60min EWMA+2 tick，Layer 2 管）。
日/班分段标签不受 T_min。LineRegimeDebouncer 供 T1.4 回放逐 tick 驱动。
"""
from __future__ import annotations

from collections import Counter
from typing import Optional

from .line_mode_config import (
    LINE_UNITS,
    MODE_PRIORITY,
    PLANNED_IDLE,
    PLANNED_UNKNOWN,
    Mode,
    ModeConfig,
)


def _unit_mode(unit_states: dict, unit: str) -> Optional[Mode]:
    st = unit_states.get(unit)
    return st["primary_mode"] if st else None


def project_line(unit_states: dict, line: int, *, planned_idle_status: str = "production") -> dict:
    """单元状态 → 线级 {dominant_mode, production_share, rework_share, unit_states[], planned_idle, confidence}。
    纯函数（瞬时投影，不含 T_min 时序防抖；防抖见 LineRegimeDebouncer）。"""
    prep_u, loop_u, booth_u, post_u = LINE_UNITS[line]
    prep = unit_states.get(prep_u) or {}
    booth = unit_states.get(booth_u) or {}
    prep_mode = _unit_mode(unit_states, prep_u)
    booth_mode = _unit_mode(unit_states, booth_u)

    # 描述层 share = PREP 065 口径
    rework_share = prep.get("rework_share")
    production_share = prep.get("production_share")

    # v5.2 线级投影：在产单元多数（推翻 R3a 双门/主导态优先级/池汇总）。
    modes = [m for m in (_unit_mode(unit_states, u) for u in LINE_UNITS[line]) if m is not None]
    active_count = sum(1 for m in modes if m == Mode.ACTIVE_PROD)
    nonprod_count = sum(1 for m in modes if m == Mode.NON_PROD)
    idle_count = sum(1 for m in modes if m == Mode.IDLE_STOP)

    if planned_idle_status == PLANNED_IDLE:
        dominant = Mode.PLANNED_IDLE
        confidence = 0.9
    elif active_count >= 3:
        dominant = Mode.ACTIVE_PROD          # ≥3 单元在产 → 线级在产
        confidence = 0.8
    elif active_count > 0:
        dominant = Mode.NON_PROD            # 1~2 单元在产（非多数）→ 部分生产 NON_PROD 低置信
        confidence = 0.5
    elif nonprod_count > 0:
        dominant = Mode.NON_PROD            # 无在产但有车（旁通/调配/存储）→ NON_PROD
        confidence = 0.7
    else:
        dominant = Mode.IDLE_STOP if idle_count > 0 else Mode.PROVISIONAL
        confidence = 0.7 if idle_count > 0 else 0.3

    if planned_idle_status == PLANNED_IDLE:
        planned_idle = True
    elif planned_idle_status == PLANNED_UNKNOWN:
        planned_idle = "unknown"
    else:
        planned_idle = False

    return {
        "line": line,
        "dominant_mode": dominant,
        "production_share": production_share,
        "rework_share": rework_share,
        "confidence": confidence,
        "planned_idle": planned_idle,
        "unit_states": [unit_states.get(u) for u in LINE_UNITS[line]],
    }


def _summarize_pool(pool: list) -> tuple:
    """[已废弃 v5.2] 保留签名防外部调用崩溃；线级改用 project_line 在产单元多数。"""
    if not pool:
        return (Mode.PROVISIONAL, 0.3)
    counts = Counter(pool)
    top = max(counts.values())
    ordered = [m for m in MODE_PRIORITY if counts.get(m, 0) == top]
    dominant = ordered[0] if ordered else Mode.PROVISIONAL
    if top >= 2:
        return (dominant, 0.7)
    if len(pool) == 1:
        return (dominant, 0.6)
    return (Mode.PROVISIONAL, 0.3)


class LineRegimeDebouncer:
    """线级 regime T_min=72h 计划生产时钟防抖（P1-3）。逐 tick 驱动（T1.4 回放）。

    step(candidate, planned_minutes, planned_idle)：
    - planned_idle → 输出 PLANNED_IDLE，时钟暂停（不累计、不重置）。
    - candidate 变化 → 重置时钟（acc=0），重新累计。
    - acc ≥ T_min（4320min）→ 锁定 candidate（provisional=False）。
    - acc < T_min → 输出 MIXED+provisional=True（候选态不足，不得冒充上一稳定态）。
    启动初始（candidate=None）→ 首 tick 即 MIXED+provisional。
    planned_minutes = 该 tick 计划生产分钟（排班小时和×60；双班日=22h=1320min）。
    """

    def __init__(self, cfg: ModeConfig):
        self.cfg = cfg
        self.candidate: Optional[Mode] = None
        self.acc_min: float = 0.0
        self.locked: Optional[Mode] = None

    def step(self, candidate: Mode, planned_minutes: float, planned_idle: bool = False) -> dict:
        if planned_idle:
            return {"mode": Mode.PLANNED_IDLE, "provisional": False,
                    "acc_min": self.acc_min, "candidate": self.candidate}
        if candidate != self.candidate:
            self.candidate = candidate
            self.acc_min = 0.0
            self.locked = None
        self.acc_min += max(0.0, planned_minutes)
        if self.acc_min >= self.cfg.mode_min_dwell_min:
            self.locked = candidate
            return {"mode": candidate, "provisional": False,
                    "acc_min": self.acc_min, "candidate": candidate}
        return {"mode": Mode.PROVISIONAL, "provisional": True,
                "acc_min": self.acc_min, "candidate": candidate}


__all__ = ["project_line", "LineRegimeDebouncer"]