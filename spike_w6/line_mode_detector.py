# -*- coding: utf-8 -*-
"""W6-T1.3 LineModeDetector — 门面（面漆三线模式识别）。

扁平兄弟模块结构（spike_w6/，不嵌套子包；BM 线程笔记 2026-11-15 结构决策）：
- line_mode_config   ：7 态枚举/优先级、13 单元×47 站映射、站角色、来源分类、f139 铁律、
                       单元允许态、PLANNED_* 常量、验证 fixtures（CC_V5_*）、ModeConfig（DSS_*）。
- line_mode_events   ：Layer 0 事件规范化（EVENT_SELECT_SQL/ModeEvent/normalize_rows/
                       VehicleModeState/derive_vehicle_states/load_mode_events），零未来。
- line_mode_calendar ：计划日历接口（PLAN_CALENDAR_SQL/PlanDay/calendar_from_rows/
                       load_plan_calendar/planned_idle_status），复用 dss.dim_weekly_plan。
- line_mode_features ：Layer 1 特征（唯一口径 cohort share/source_mix/速率/net_flow/stock_delta/
                       wip·age/单跳驻留），纯函数 + DB 只读 loader。
- line_mode_unit_state：Layer 2 单元 7 态状态机（classify_unit，阈值判态 + 允许态门控 + 回退 +
                       planned_idle + confidence）。
- line_mode_line_state：Layer 3 线级投影（project_line，单元一致性 + R3a 双门）+ LineRegimeDebouncer
                       （T_min=72h 计划生产时钟防抖）。
- line_mode_artifact ：阈值 artifact（build/save/load + calibration_window + version + hash + 指纹 +
                       R3b/P2-8 站级 P90 代理解析）。
- line_mode_audit    ：6 项零未来审计 + dss_snapshot_hash。

本门面 re-export 公共 API（保 tests 与 T1.4 调用零改动）+ detect 编排入口（Layer0→1→2→3）。
口径地基与零未来纪律见各兄弟模块 docstring；设计源 = scratch/herdr_brief_t12_plan_v51.md（v5.1，
R1~R10 已全闭合），cc 复验 = output/w6-t1.2方案v5.1-复验_cc_20261115.md。
"""
from __future__ import annotations

from datetime import datetime, timedelta

from .line_mode_config import *  # noqa: F401,F403
from .line_mode_config import __all__ as _config_all
from .line_mode_events import *  # noqa: F401,F403
from .line_mode_events import __all__ as _events_all
from .line_mode_calendar import *  # noqa: F401,F403
from .line_mode_calendar import __all__ as _calendar_all
from .line_mode_audit import *  # noqa: F401,F403
from .line_mode_audit import __all__ as _audit_all
from .line_mode_features import *  # noqa: F401,F403
from .line_mode_features import __all__ as _features_all
from .line_mode_unit_state import *  # noqa: F401,F403
from .line_mode_unit_state import __all__ as _unit_all
from .line_mode_line_state import *  # noqa: F401,F403
from .line_mode_line_state import __all__ as _line_all
from .line_mode_artifact import *  # noqa: F401,F403
from .line_mode_artifact import __all__ as _artifact_all

from .line_mode_config import (
    F139_SHARE_STATION,
    HUB_OUT,
    OVEN_FIRST,
    UNIT_LINE,
    UNIT_STATIONS,
    WIP_STATION,
    load_mode_config,
    load_robot_mode_config,
    unit_signature_station,
)
from .line_mode_events import derive_vehicle_states, load_mode_events
from .line_mode_calendar import load_plan_calendar, planned_idle_status
from .line_mode_features import build_unit_features, load_single_hop_dwells_bulk
from .line_mode_unit_state import classify_unit
from .line_mode_line_state import project_line
from .line_mode_artifact import resolve_bypass_dwell, resolve_storage_age
from .line_mode_robot_source import detect_robot_shadow


def _unit_signature_station(unit: str):
    """单元阈值签名站（委托 config.unit_signature_station；保留门面别名供自检/T1.4 引用）。"""
    return unit_signature_station(unit)


def detect(conn, t_now: datetime, *, cfg=None, artifact=None, calendar=None, stations=None, robot_cfg=None) -> dict:
    """编排 Layer0→1→2→3：全 13 单元 + 3 线级投影（瞬时；T_min 时序防抖由 T1.4 驱动 LineRegimeDebouncer）。

    conn 只读（SET TIME ZONE 'Asia/Shanghai' 由调用方保证）；t_now 因果上界（零未来）。
    cfg 缺省 load_mode_config()；artifact 缺省 None（站级阈值用占位默认，T1.3 标定后传 artifact）；
    calendar 缺省 load_plan_calendar(conn)。返回 {t_now, units:{unit:Layer2}, lines:{line:Layer3}, planned_idle}。
    启用机器人影子时在 robot_shadow 提供独立实况，现有线级结果继续按原口径产生。
    """
    if cfg is None:
        cfg = load_mode_config()
    events = load_mode_events(conn, t_now, stations)
    vs_now = derive_vehicle_states(events, t_now)
    vs_prev = derive_vehicle_states(events, t_now - timedelta(minutes=60))
    if calendar is None:
        calendar = load_plan_calendar(conn)
    pi_status = planned_idle_status(t_now.date(), calendar)

    win_start = t_now - timedelta(hours=cfg.mode_share_window_h)
    # 一次开窗取全部签名站 + 烘房锚站单跳驻留（flow_dwell 用签名站；BOOTH 另用 OVEN_FIRST）
    sig_stations = sorted({unit_signature_station(u) for u in UNIT_STATIONS} | set(OVEN_FIRST.values()))
    dwells_by_station = load_single_hop_dwells_bulk(conn, sig_stations, t_now, win_start)

    unit_states = {}
    for unit in UNIT_STATIONS:
        ln = UNIT_LINE[unit]
        sig = unit_signature_station(unit)
        od = dwells_by_station.get(OVEN_FIRST[ln]) if unit.endswith("_BOOTH_OVEN") else None
        feats = build_unit_features(
            events, vs_now, unit, t_now, cfg,
            vehicle_states_prev=vs_prev, oven_dwells=od,
            flow_dwells=dwells_by_station.get(sig),
        )
        storage_thr = resolve_storage_age(sig, cfg, artifact) if sig else None
        bypass_thr = resolve_bypass_dwell(sig, cfg, artifact) if sig else None
        unit_states[unit] = classify_unit(
            feats, cfg,
            storage_age_min=storage_thr, bypass_dwell_max=bypass_thr,
            planned_idle_status=pi_status,
        )

    lines = {
        ln: project_line(unit_states, ln, planned_idle_status=pi_status)
        for ln in (1, 2, 3)
    }
    result = {"t_now": t_now, "units": unit_states, "lines": lines, "planned_idle": pi_status}
    robot_cfg = robot_cfg if robot_cfg is not None else load_robot_mode_config()
    if robot_cfg.enabled:
        result["robot_shadow"] = detect_robot_shadow(t_now, robot_cfg)
    return result


__all__ = (
    list(_config_all)
    + list(_events_all)
    + list(_calendar_all)
    + list(_audit_all)
    + list(_features_all)
    + list(_unit_all)
    + list(_line_all)
    + list(_artifact_all)
    + ["detect"]
)
