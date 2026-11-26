# -*- coding: utf-8 -*-
"""W6-T1.3 Layer 2 — 单元 7 态状态机（唯一口径阈值判态 + 允许态门控 + 回退 + planned_idle + confidence）。

判态（v5.1 §4.1/§5.2，确定性优先级 REWORK>ACTIVE>BUFFER>BYPASS>MIXED>IDLE）：
- REWORK_PROD：rework_share≥0.7 且 out_rate>0.5；BOOTH_OVEN 另需同单元单跳烘房驻留∈[40,90]（PREP 不要求驻留）。
- ACTIVE_PROD：production_share>rework_share 且 in+out>0；只 BOOTH_OVEN 检查烘房驻留∈[40,90]，
  非 BOOTH（PREP/LOOP/POST）不检查驻留（流动单元，P1-4/C2）。
- BUFFER_STORAGE：长账龄（age_p50>站存储阈值）+ 有流；BOOTH 烘房长停（oven_p50>90）亦判 BUFFER（R3a）。
  净累积 stock_delta≥+3 作累积确认（evidence）；稳态长账龄存储（长龄+有流）亦达 BUFFER（见模块末注）。
- BYPASS_FLOW：|net_flow|≤2车/30min 且 |stock_delta|≤3车/60min 且 驻留≤生产态P90 且 in+out>0（必须有流门，C2）。
- MIXED：production_share∈(0.2,0.8) 且 REWORK/ACTIVE 均未触发 且 in+out>0（必须有流门，C2）。
- IDLE_STOP：in+out<0.5车/h 且库存不增（或 PLANNED_IDLE）。

允许态门控：候选态须 ∈ UNIT_ALLOWED_STATES[unit]（3线禁 ACTIVE；HUB 禁 ACTIVE/REWORK）。
回退（B4）：证据不足 → MIXED+低 confidence；**U_HUB14 特例（R3c）→ BYPASS_FLOW+低 confidence**（无 065 share，MIXED 不可评估）。
planned_idle（P1-8）：计划停线 → IDLE_STOP+planned_idle=True；缺日 → planned_idle="unknown"（不臆造）。

输出统一 schema：{primary_mode, confidence, evidence, wip, active_wip, frozen_wip,
rework_share, production_share, blacktop_share, as_share, planned_idle}。
**production_share 与 rework_share 分母不同（f0/(f0+f1+f2) vs f1/(f0+f1)），非分区、不可相加（C6）**。
rework_flag_share 是 rework_share 别名（P1-8，同一 065 入口指标）。

阈值解析：storage_age_min/bypass_dwell_max 由调用方（detect/artifact）按站解析传入（R3b：缺站级 →
artifact 训练窗 P90 代理）；未传时用占位默认（POST/LOOP 120、BOOTH=oven_normal_max），T1.3 artifact 重标。
"""
from __future__ import annotations

from typing import Optional

from .line_mode_config import (
    MODE_PRIORITY,
    OVEN_FIRST,
    PLANNED_IDLE,
    PLANNED_PRODUCTION,
    PLANNED_UNKNOWN,
    UNIT_ALLOWED_STATES,
    UNIT_LINE,
    WIP_STATION,
    Mode,
    ModeConfig,
)


def _default_storage_age(unit: str, cfg: ModeConfig) -> float:
    """占位存储账龄阈值（artifact 未提供时）：POST=签名站配置值；BOOTH=oven 上界；其余 120。"""
    line = UNIT_LINE[unit]
    if unit.endswith("_POST_BUFFER") and line:
        v = cfg.storage_age_for(WIP_STATION[line])
        if v is not None:
            return v
    if unit.endswith("_BOOTH_OVEN"):
        return cfg.oven_normal_max
    return 120.0


def _default_bypass_dwell(unit: str, cfg: ModeConfig) -> float:
    """占位 BYPASS 驻留上限（artifact 未提供时）：BOOTH=oven 上界；其余 120（生产态 P90 代理占位）。"""
    if unit.endswith("_BOOTH_OVEN"):
        return cfg.oven_normal_max
    return 120.0


def classify_unit(
    feats: dict,
    cfg: ModeConfig,
    *,
    storage_age_min: Optional[float] = None,
    bypass_dwell_max: Optional[float] = None,
    planned_idle_status: str = PLANNED_PRODUCTION,
) -> dict:
    """单元特征 → Layer 2 统一 schema。纯函数（无 DB）。feats 由 build_unit_features 装配。"""
    unit = feats["unit"]
    allowed = UNIT_ALLOWED_STATES[unit]
    is_booth = unit.endswith("_BOOTH_OVEN")

    shares = feats.get("shares") or {}
    rw = shares.get("rework_share")
    prod = shares.get("production_share")
    bt = shares.get("blacktop_share")
    as_share = shares.get("as_share")

    rates = feats.get("rates") or {}
    in_r = rates.get("in_rate", 0.0)
    out_r = rates.get("out_rate", 0.0)
    flow = in_r + out_r
    # net_flow（车/h）→ 窗内净流车数（车/30min），与 DSS_BYPASS_NETFLOW_MAX 量纲一致
    net_flow_h = feats.get("net_flow")
    net_flow_cnt = (net_flow_h * (cfg.netflow_window_min / 60.0)) if net_flow_h is not None else None
    stock_delta = feats.get("stock_delta")

    wip = feats.get("wip") or {}
    age_p50 = wip.get("age_p50")
    oven_p50 = (feats.get("oven_dwell") or {}).get("p50") if is_booth else None
    flow_p50 = (feats.get("flow_dwell") or {}).get("p50")

    storage_thr = storage_age_min if storage_age_min is not None else _default_storage_age(unit, cfg)
    bypass_dwell = bypass_dwell_max if bypass_dwell_max is not None else _default_bypass_dwell(unit, cfg)

    # 驻留信号（单跳口径，§2.3/§3.4）：BOOTH 用烘房单跳 P50；非 BOOTH 用签名站单跳 flow P50。
    # 区别于 WIP 账龄（含停车）——BYPASS 驻留门只看已完成过路车，停车长龄不阻 BYPASS（纯新车日反例）。
    dwell_sig = oven_p50 if is_booth else flow_p50
    oven_in_band = (oven_p50 is not None and cfg.oven_normal_min <= oven_p50 <= cfg.oven_normal_max)
    age_long = (age_p50 is not None and age_p50 > storage_thr)
    booth_longstop = (is_booth and oven_p50 is not None and oven_p50 > cfg.oven_normal_max)
    accumulating = (stock_delta is not None and stock_delta >= cfg.bypass_stock_delta_max)
    # P1-2/C2：流门用短窗（60min 0 事件=无流），使停机日 IDLE 可达；168h rate 仍用于 share/幅度判据
    #（v5.1 :289 语义不变）；recent60 缺失时回退 168h flow（合成测试兜底）。
    recent60 = feats.get("recent_events_60m")
    has_flow = (recent60 > 0) if recent60 is not None else (flow > 0)

    # 各态判据（v5.2 4 态；优先级在 MODE_PRIORITY 迭代中体现）
    cond = {}
    # ACTIVE_PROD：在产，混合生产（计划生产 + 有流，无比例阈值；返修/黑顶占比不限）
    cond[Mode.ACTIVE_PROD] = (planned_idle_status == PLANNED_PRODUCTION) and has_flow
    # NON_PROD：有车但不在产（旁通/调配/存储全合并；在动或停着都算）。
    # has_vehicle 短窗化（P1-2）：recent60 可用时用短窗（停产日 recent60=0 → 无车 → IDLE 可达），
    # recent60 缺失（合成兜底）才回退 168h flow。
    wip_n = wip.get("wip", 0)
    has_vehicle = (wip_n > 0) or (recent60 is not None and recent60 > 0) or (recent60 is None and flow > 0)
    cond[Mode.NON_PROD] = has_vehicle and not cond[Mode.ACTIVE_PROD]
    # IDLE_STOP：没车没流（60min 0 事件 + 库存不增）
    cond[Mode.IDLE_STOP] = (not has_vehicle) and (stock_delta is None or stock_delta <= 0)

    # 计划停线 → IDLE_STOP + planned_idle=True（P1-8/P3，不触发模式切换）
    if planned_idle_status == PLANNED_IDLE:
        primary = Mode.IDLE_STOP
        confidence = 0.9
        fallback = False
    else:
        primary = None
        for m in MODE_PRIORITY:
            if m in allowed and cond.get(m, False):
                primary = m
                break
        fallback = primary is None
        if fallback:
            # v5.2：证据不足 → PROVISIONAL 低置信回退（不再 BYPASS/MIXED 兑底）
            primary = Mode.PROVISIONAL
            confidence = 0.3
        else:
            confidence = 0.8

    if planned_idle_status == PLANNED_IDLE:
        planned_idle = True
    elif planned_idle_status == PLANNED_UNKNOWN:
        planned_idle = "unknown"
    else:
        planned_idle = False

    evidence = {
        "rework_share": rw, "production_share": prod, "blacktop_share": bt, "as_share": as_share,
        "in_rate": in_r, "out_rate": out_r, "flow": flow, "recent_events_60m": recent60,
        "net_flow_count": net_flow_cnt, "stock_delta": stock_delta,
        "age_p50": age_p50, "oven_dwell_p50": oven_p50, "flow_dwell_p50": flow_p50,
        "storage_age_min": storage_thr, "bypass_dwell_max": bypass_dwell,
        "accumulating": accumulating, "booth_longstop": booth_longstop,
        "fallback": fallback, "cond": {m.value: bool(cond.get(m, False)) for m in MODE_PRIORITY},
    }
    return {
        "unit": unit,
        "primary_mode": primary,
        "confidence": confidence,
        "evidence": evidence,
        "wip": wip.get("wip", 0),
        "active_wip": wip.get("active_wip", 0),
        "frozen_wip": wip.get("frozen_wip", 0),
        "rework_share": rw,
        "production_share": prod,
        "blacktop_share": bt,
        "as_share": as_share,
        "planned_idle": planned_idle,
    }


__all__ = ["classify_unit", "_default_storage_age", "_default_bypass_dwell"]