# -*- coding: utf-8 -*-
"""W6-T1.3 面漆三线模式识别 — 常量与配置（扁平兄弟模块之一）。

承载：7 态枚举 + 优先级、13 单元×47 站映射（按站 ID，非 catalog stage）、站角色、
入口来源分类、f139 电报翻转铁律、单元允许态、计划日历状态常量、验证 fixtures（CC_V5_*），
以及 W6 阈值运行配置 ModeConfig（DSS_* 环境变量，python-dotenv 加载根 .env）。

口径地基（勿复制值，改这里先对 BM 线程笔记 / cc 终审 / v5.1 方案）：
- 13 单元 = 3 线×4 段（PREP/LOOP/BOOTH_OVEN/POST_BUFFER）+ U_HUB14；47 站按站 ID 映射。
  权威来源 = T1.1 交叉表 v3（output/w6-t1.1-面漆13单元全景分流交叉表_20261109.md，用户逐格确认）。
- 7 态枚举 + PROVISIONAL 只作标记（非独立态）；PLANNED_IDLE 只在线级/分段，单元层计划停 = IDLE_STOP+planned_idle 旗标。
- 电报翻转铁律：f139 只可在 065/075 用（015 未翻转）；rework_share 定站 065（B4，非 18IS225）。
- rework_share/production_share 唯一口径（B2/C5）：065 入口、prev∈{015,120}、事件级、
  AS cohort（回溯该线 015 prev=12IS575，按线非全局）分子分母同剔；share 非分区、不可相加（C6）。
"""
from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, time
from functools import partial
from math import isfinite
from enum import Enum
from pathlib import Path
from typing import Optional

from dotenv import load_dotenv
from spike_w2.shifts import MID_END_TIMES

_ROOT = Path(__file__).resolve().parent.parent

# ---------------------------------------------------------------------- #
# 4 态枚举 + 优先级（v5.2 状态模型修订，用户 2026-11-16 拍板：7 态→4 态）
# 生产=混合生产（无比例阈值）；BYPASS/DISPATCH/BUFFER 合并为 NON_PROD。
# ---------------------------------------------------------------------- #


class Mode(Enum):
    ACTIVE_PROD = "ACTIVE_PROD"      # 在产，混合生产（=0/=1/=2 混跑）
    NON_PROD = "NON_PROD"            # 非产：车没在生产（旁通/调配/存储全合并）
    IDLE_STOP = "IDLE_STOP"          # 停机：没车没流
    PROVISIONAL = "PROVISIONAL"      # 证据不足低置信回退（第 4 态）
    PLANNED_IDLE = "PLANNED_IDLE"    # 只线级/分段；单元层用 IDLE_STOP + planned_idle 旗标

# 确定性优先级（v5.2）：ACTIVE_PROD > NON_PROD > IDLE_STOP。
# PLANNED_IDLE 不参与单元优先级（线级/分段专用）。
MODE_PRIORITY: tuple = (Mode.ACTIVE_PROD, Mode.NON_PROD, Mode.IDLE_STOP)

# ---------------------------------------------------------------------- #
# 13 单元 × 47 站（按站 ID；T1.1 交叉表 v3 权威，用户逐格确认）
# ---------------------------------------------------------------------- #

UNIT_STATIONS: dict = {
    "U1_PREP": frozenset({"13IS015", "13IS065", "13IS075", "13IS120"}),
    "U1_LOOP": frozenset({"13IS260", "13IS330", "13IS400"}),
    "U1_BOOTH_OVEN": frozenset({"L3ABC11IS02", "L3ACC11IS02", "16IS200", "16IS270", "16IS285", "16IS305"}),
    "U1_POST_BUFFER": frozenset({"19IS010", "19IS225"}),
    "U2_PREP": frozenset({"14IS015", "14IS065", "14IS075", "14IS120"}),
    "U2_LOOP": frozenset({"14IS260", "14IS330", "14IS400"}),
    "U2_BOOTH_OVEN": frozenset({"L3ABC21IS02", "L3ACC21IS02", "17IS200", "17IS270", "17IS285", "17IS305"}),
    "U2_POST_BUFFER": frozenset({"20IS010", "20IS225"}),
    "U3_PREP": frozenset({"15IS015", "15IS065", "15IS075", "15IS120"}),
    "U3_LOOP": frozenset({"15IS260", "15IS330", "15IS400"}),
    "U3_BOOTH_OVEN": frozenset({"L3ABC31IS02", "L3ACC31IS02", "18IS225", "18IS325", "18IS345"}),
    "U3_POST_BUFFER": frozenset({"21IS010", "21IS535", "21IS565"}),
    "U_HUB14": frozenset({"21IS580", "22IS625"}),
}

STATION_UNIT: dict = {st: u for u, sts in UNIT_STATIONS.items() for st in sts}

assert len(UNIT_STATIONS) == 13, "监测单元应为 13（12 线单元 + U_HUB14）"
assert len(STATION_UNIT) == 47, "监测站应为 47（按站 ID，无重复）"
assert sum(len(s) for s in UNIT_STATIONS.values()) == 47, "单元站集不可重叠"

# 线号 → 单元前缀（1/2/3）；U_HUB14 无线号
LINE_UNITS: dict = {
    1: ("U1_PREP", "U1_LOOP", "U1_BOOTH_OVEN", "U1_POST_BUFFER"),
    2: ("U2_PREP", "U2_LOOP", "U2_BOOTH_OVEN", "U2_POST_BUFFER"),
    3: ("U3_PREP", "U3_LOOP", "U3_BOOTH_OVEN", "U3_POST_BUFFER"),
}

# 单元 → 线号（U_HUB14 → 0，无线号）
UNIT_LINE: dict = {u: ln for ln, us in LINE_UNITS.items() for u in us}
UNIT_LINE["U_HUB14"] = 0

# ---------------------------------------------------------------------- #
# 站角色（按站 ID；v5 §2.2 / B4 定站）
# ---------------------------------------------------------------------- #

# source_mix 入口站集合（015 + 120 支线，N2/P1-1）
LINE_ENTRY_MODE: dict = {
    1: ("13IS015", "13IS120"),
    2: ("14IS015", "14IS120"),
    3: ("15IS015", "15IS120"),
}
# f139 翻转确认站（电报翻转铁律：只 065/075 可用 f139；015 未翻转）
F139_VALID_STATIONS: frozenset = frozenset({
    "13IS065", "13IS075", "14IS065", "14IS075", "15IS065", "15IS075",
})
# rework_share / rework_flag share 定站 065（B4；非 18IS225）
F139_SHARE_STATION: dict = {1: "13IS065", 2: "14IS065", 3: "15IS065"}
# 喷房进/出（色漆 L3ABC 进、清漆 L3ACC 出，成对使用）
BOOTH_IN: dict = {1: "L3ABC11IS02", 2: "L3ABC21IS02", 3: "L3ABC31IS02"}
BOOTH_OUT: dict = {1: "L3ACC11IS02", 2: "L3ACC21IS02", 3: "L3ACC31IS02"}
# 烘房单跳驻留锚站（首站；18IS225 是 3线烘房入口，非 18IS325/345）
OVEN_FIRST: dict = {1: "16IS200", 2: "17IS200", 3: "18IS225"}
# POST_BUFFER 库存签名站 / 出流站
WIP_STATION: dict = {1: "19IS010", 2: "20IS010", 3: "21IS010"}
POST_OUT: dict = {1: ("19IS225",), 2: ("20IS225",), 3: ("21IS535", "21IS565")}
# PREP out_rate 定站 065（B4）；BOOTH out_rate = L3ACC（BOOTH_OUT）
PREP_OUT_RATE: dict = {1: "13IS065", 2: "14IS065", 3: "15IS065"}
# U_HUB14 双向（22IS625 进 / 21IS580 出；禁与储存线 010/535/565 混算）
HUB_IN = "22IS625"
HUB_OUT = "21IS580"


def unit_signature_station(unit: str) -> Optional[str]:
    """单元阈值/驻留签名站：POST=库存签名站 / BOOTH=烘房锚站 / PREP=065 / LOOP=330 / HUB=21IS580。
    存储账龄阈值与 BYPASS 驻留 P90 代理（R3b/P2-8）取此站；单跳 flow_dwell 亦取此站。"""
    line = UNIT_LINE[unit]
    if unit.endswith("_POST_BUFFER"):
        return WIP_STATION[line]
    if unit.endswith("_BOOTH_OVEN"):
        return OVEN_FIRST[line]
    if unit.endswith("_PREP"):
        return F139_SHARE_STATION[line]
    if unit.endswith("_LOOP"):
        return f"{12 + line}IS330"
    if unit == "U_HUB14":
        return HUB_OUT
    return None

# ---------------------------------------------------------------------- #
# 入口来源分类（v5 §5.2-3；120 回流黑顶为主，不直接当返修）
# ---------------------------------------------------------------------- #

REWORK_RETURN_STATIONS: frozenset = frozenset({"22IS340", "23IS340", "24IS380"})  # 报交返修退回
RETURN_LOOP_STATIONS: frozenset = frozenset({"13IS120", "14IS120", "15IS120"})    # 回流回环（黑顶为主）
NEW_SOURCE_STATIONS: frozenset = frozenset({"12IS015", "12IS165"})                # PVC 新车
AS_SOURCE_STATIONS: frozenset = frozenset({"12IS575"})                            # AS/借道

SOURCE_REWORK_RETURN = "rework_return"
SOURCE_RETURN_LOOP = "return_loop"
SOURCE_NEW = "new"
SOURCE_AS = "as"
SOURCE_OTHER = "other"


def classify_source(prev_station: Optional[str]) -> str:
    """入口前一站 → 来源类（120 单列 return_loop，不并入 rework；返修需 065 f139='1' 确认）。"""
    if prev_station in REWORK_RETURN_STATIONS:
        return SOURCE_REWORK_RETURN
    if prev_station in RETURN_LOOP_STATIONS:
        return SOURCE_RETURN_LOOP
    if prev_station in NEW_SOURCE_STATIONS:
        return SOURCE_NEW
    if prev_station in AS_SOURCE_STATIONS:
        return SOURCE_AS
    return SOURCE_OTHER


# ---------------------------------------------------------------------- #
# f139 映射（N1 修正：'3' 窗内不存在，删除；'0' 未翻转/非返修）
# ---------------------------------------------------------------------- #

F139_NEW = "0"          # 未翻转/非返修（015 阶段退回车大多仍 '0'，到 065 才翻 '1'）
F139_REWORK = "1"       # 返修
F139_BLACKTOP = "2"     # 黑顶/二道色（不并入返修）
F139_INVALID = "-"      # 无效/未知
F139_VALID: frozenset = frozenset({F139_NEW, F139_REWORK, F139_BLACKTOP, F139_INVALID})
assert "3" not in F139_VALID, "f139='3' 窗内不存在（N1），不得入枚举"


def normalize_f139(raw: Optional[str], station: str) -> Optional[str]:
    """电报翻转铁律：只在 065/075 取 f139；其他站（含 015）→ None。非法值 → None。"""
    if station not in F139_VALID_STATIONS:
        return None
    if raw is None:
        return None
    v = str(raw).strip()
    return v if v in F139_VALID else None


# ---------------------------------------------------------------------- #
# 单元允许态（v5.2 §3；几乎全单元允许 3 态，HUB 禁 ACTIVE_PROD）
# ---------------------------------------------------------------------- #

_P = Mode.ACTIVE_PROD
_N = Mode.NON_PROD
_I = Mode.IDLE_STOP

UNIT_ALLOWED_STATES: dict = {
    "U1_PREP": frozenset({_P, _N, _I}),
    "U1_LOOP": frozenset({_P, _N, _I}),
    "U1_BOOTH_OVEN": frozenset({_P, _N, _I}),
    "U1_POST_BUFFER": frozenset({_P, _N, _I}),
    "U2_PREP": frozenset({_P, _N, _I}),
    "U2_LOOP": frozenset({_P, _N, _I}),
    "U2_BOOTH_OVEN": frozenset({_P, _N, _I}),
    "U2_POST_BUFFER": frozenset({_P, _N, _I}),
    "U3_PREP": frozenset({_P, _N, _I}),
    "U3_LOOP": frozenset({_P, _N, _I}),
    "U3_BOOTH_OVEN": frozenset({_P, _N, _I}),
    "U3_POST_BUFFER": frozenset({_P, _N, _I}),
    # 枢纽禁 ACTIVE_PROD（无 065 入口、不生产），只 NON_PROD/IDLE_STOP（v5.2 §3）
    "U_HUB14": frozenset({_N, _I}),
}
assert set(UNIT_ALLOWED_STATES) == set(UNIT_STATIONS)
# PLANNED_IDLE 不入任何单元允许态（单元层计划停 = IDLE_STOP + planned_idle 旗标）
assert all(Mode.PLANNED_IDLE not in s for s in UNIT_ALLOWED_STATES.values())
assert Mode.ACTIVE_PROD not in UNIT_ALLOWED_STATES["U_HUB14"]

# ---------------------------------------------------------------------- #
# 计划日历状态常量（线级/分段用；单元层计划停 = IDLE_STOP + planned_idle 旗标）
# ---------------------------------------------------------------------- #

PLANNED_IDLE = "planned_idle"
PLANNED_PRODUCTION = "production"
PLANNED_UNKNOWN = "unknown"

# ---------------------------------------------------------------------- #
# 验证 fixtures（cc 终审 §2.1 + v5.1 复验 R2 修正口径；数据冻结，非阈值 artifact）
# share 口径：065 入口、prev∈{015,120}、事件级、AS cohort（按线）分子分母同剔（B2/C5）。
# share 非分区、不可相加（C6）：rework=f1/(f0+f1)，production=f0/(f0+f1+f2)。
# 数值经 qodercli 审核方独立 DB 探针逐月 grounding（output/w6-t1.2方案v5.1-R闭合-复审_qcl_20261115.md）。
# ---------------------------------------------------------------------- #

CC_V5_EXPECTED_LABELS: dict = {
    # v5.2 4 态重映（用户 2026-11-16 拍板）：作息表真值——3线无生产→NON_PROD；1/2线6月在产→ACTIVE_PROD；1线7/8月停→NON_PROD。
    # share 口径不变（065 入口、剔AS）；unit_mode 重映到新 4 态。
    # 3线 PREP（无生产，有车=非产）：rework_share 高但非在产 → NON_PROD
    ("L3", "2026-04"): {"rework_share": 0.8046, "production_share": 0.1954, "unit_mode": Mode.NON_PROD},
    ("L3", "2026-05"): {"rework_share": 0.7482, "production_share": 0.2505, "unit_mode": Mode.NON_PROD},
    ("L3", "2026-08"): {"rework_share": 0.7730, "production_share": 0.2243, "unit_mode": Mode.NON_PROD},
    # 1线 6月在产（混合生产）→ ACTIVE_PROD
    ("L1", "2026-06"): {"rework_share": 0.1372, "production_share": 0.7764, "unit_mode": Mode.ACTIVE_PROD},
    # 2线 6月在产（混合生产）→ ACTIVE_PROD
    ("L2", "2026-06"): {"rework_share": 0.0368, "production_share": None, "unit_mode": Mode.ACTIVE_PROD},
    # 3线过渡（无生产，有车）→ NON_PROD
    ("L3", "2026-06"): {"rework_share": 0.6082, "production_share": None, "unit_mode": Mode.NON_PROD},
    ("L3", "2026-10"): {"rework_share": 0.6527, "production_share": None, "unit_mode": Mode.NON_PROD},
    ("L3", "2026-11"): {"rework_share": 0.7308, "production_share": None, "line_mode": Mode.NON_PROD},
    # 1线 7/8月（作息表停线，有车=非产）→ NON_PROD
    ("L1", "2026-07"): {"rework_share": 0.6558, "production_share": None, "unit_mode": Mode.NON_PROD},
    ("L1", "2026-08"): {"rework_share": 0.9038, "production_share": None, "unit_mode": Mode.NON_PROD},
}

# 3线纯新车日（验证窗）= NON_PROD（v5.2：BYPASS 并入 NON_PROD；U3 无 ACTIVE）
CC_V5_BYPASS_DAYS: tuple = (date(2026, 9, 28), date(2026, 9, 29), date(2026, 10, 11))

# 1线 ACTIVE 日/班级 OOS（B1；10/22~10/26 连续 4 生产日可过 72h 防抖，10/25 无进车）
CC_V5_L1_ACTIVE_OOS_DAYS: tuple = (
    date(2026, 9, 15), date(2026, 9, 23), date(2026, 9, 26),
    date(2026, 10, 9), date(2026, 10, 10),
    date(2026, 10, 22), date(2026, 10, 23), date(2026, 10, 24), date(2026, 10, 26),
)

# ---------------------------------------------------------------------- #
# W6 阈值运行配置（DSS_* 环境变量；.env.example §13 默认；探索性全窗，T1.3 artifact 训练窗重标）
# ---------------------------------------------------------------------- #

# 固定默认存储账龄阈值的站（其余站缺省 → artifact 训练窗 P90 代理，R3b/C1）
_STORAGE_AGE_DEFAULTS: dict = {
    "19IS010": 120.0, "20IS010": 120.0, "21IS010": 120.0,
    "15IS330": 180.0, "15IS400": 120.0, "14IS400": 120.0,
    # P2-2: 5 个 LOOP 站（缺站级，None → artifact 训练窗 P90 代理，设置时生效）
    "13IS260": None, "13IS330": None, "13IS400": None, "14IS260": None, "14IS330": None,
}


def _clean(v: Optional[str]) -> str:
    """去 inline 注释（dotenv 对空值+注释不剥离，如 `KEY=  # ...`）；数值参数不含 '#'，按 '#' 截断安全。"""
    if v is None:
        return ""
    return v.split("#", 1)[0].strip()


def _f(key: str, default: float, *, settings: Mapping[str, str] | None = None) -> float:
    v = _clean((os.environ if settings is None else settings).get(key))
    return float(v) if v != "" else default


def _i(key: str, default: int, *, settings: Mapping[str, str] | None = None) -> int:
    v = _clean((os.environ if settings is None else settings).get(key))
    return int(v) if v != "" else default


def _fo(key: str) -> Optional[float]:
    v = _clean(os.environ.get(key))
    return float(v) if v != "" else None


@dataclass(frozen=True)
class ModeConfig:
    """W6 模式识别阈值运行配置（DSS_*；缺失用 .env.example §13 默认）。

    存储账龄 storage_age_min：站→阈值（min）；缺站（None）由 artifact 训练窗 P90 代理（R3b）。
    bypass_dwell_max：None = artifact 固化每站 P90（P2-8，不运行时算）。
    """
    heartbeat_l1_prod: float = 22.0
    heartbeat_l2: float = 13.0
    storage_age_min: dict = field(default_factory=dict)   # station -> Optional[float]
    frozen_age_min: float = 10080.0
    oven_normal_min: float = 40.0
    oven_normal_max: float = 90.0
    rework_share_hi: float = 0.7
    rework_dwell_max: float = 90.0
    rework_out_rate_min: float = 0.5
    netflow_window_min: float = 30.0
    bypass_netflow_max: float = 2.0
    bypass_stock_delta_max: float = 3.0
    bypass_dwell_max: Optional[float] = None
    mode_window_h: float = 168.0
    mode_share_window_h: float = 168.0
    mode_enter_n: int = 2
    mode_exit_n: int = 2
    mode_hyst_low: float = 0.65
    mode_min_dwell_min: float = 4320.0
    mixed_share_lo: float = 0.2
    mixed_share_hi: float = 0.8
    plan_folder: str = "plan_inbox"
    idle_rate_max: float = 0.5          # IDLE_STOP：in+out < 0.5 车/h（C2）

    def storage_age_for(self, station: str) -> Optional[float]:
        """站级存储账龄阈值；未配置 → None（交 artifact P90 代理，R3b）。"""
        return self.storage_age_min.get(station)


def load_mode_config() -> ModeConfig:
    """加载根 .env（不存在不报错）→ ModeConfig。DSS_* 优先，缺失用默认。"""
    load_dotenv(_ROOT / ".env")
    storage = {st: _fo(f"DSS_STORAGE_AGE_MIN_{st}") for st in _STORAGE_AGE_DEFAULTS}
    for st, dv in _STORAGE_AGE_DEFAULTS.items():
        if storage[st] is None:
            storage[st] = dv
    return ModeConfig(
        heartbeat_l1_prod=_f("DSS_MODE_HEARTBEAT_MIN_L1_PROD", 22.0),
        heartbeat_l2=_f("DSS_MODE_HEARTBEAT_MIN_L2", 13.0),
        storage_age_min=storage,
        frozen_age_min=_f("DSS_FROZEN_AGE_MIN", 10080.0),
        oven_normal_min=_f("DSS_OVEN_NORMAL_MIN_L12", 40.0),
        oven_normal_max=_f("DSS_OVEN_NORMAL_MAX_L12", 90.0),
        rework_share_hi=_f("DSS_REWORK_SHARE_HI", 0.7),
        rework_dwell_max=_f("DSS_REWORK_DWELL_MAX", 90.0),
        rework_out_rate_min=_f("DSS_REWORK_OUT_RATE_MIN", 0.5),
        netflow_window_min=_f("DSS_MODE_NETFLOW_WINDOW_MIN", 30.0),
        bypass_netflow_max=_f("DSS_BYPASS_NETFLOW_MAX", 2.0),
        bypass_stock_delta_max=_f("DSS_BYPASS_STOCK_DELTA_MAX", 3.0),
        bypass_dwell_max=_fo("DSS_BYPASS_DWELL_MAX"),
        mode_window_h=_f("DSS_MODE_WINDOW_H", 168.0),
        mode_share_window_h=_f("DSS_MODE_SHARE_WINDOW_H", 168.0),
        mode_enter_n=_i("DSS_MODE_ENTER_N", 2),
        mode_exit_n=_i("DSS_MODE_EXIT_N", 2),
        mode_hyst_low=_f("DSS_MODE_HYST_LOW", 0.65),
        mode_min_dwell_min=_f("DSS_MODE_MIN_DWELL_MIN", 4320.0),
        mixed_share_lo=_f("DSS_MIXED_SHARE_LO", 0.2),
        mixed_share_hi=_f("DSS_MIXED_SHARE_HI", 0.8),
        plan_folder=_clean(os.environ.get("DSS_PLAN_FOLDER")) or "plan_inbox",
        idle_rate_max=_f("DSS_MODE_IDLE_RATE_MAX", 0.5),
    )


@dataclass(frozen=True)
class RobotModeConfig:
    """Independent W6 robot-spray thresholds and reporting boundaries."""

    enabled: bool = False
    body_prefix: str = "78202"
    standard_dose_floor: float = 2.0
    roof_dose_floor: float = 0.0
    standard_min_seconds: int = 45
    roof_min_seconds: int = 30
    max_duration_seconds: int = 120
    duration_tolerance_seconds: float = 1.0
    inconsistent_close_min_seconds: int = 86400
    batch_gap_minutes: int = 30
    live_stop_minutes: int = 30
    batch_window_minutes: int = 30
    batch_min_bodies: int = 3
    isolated_min_zero_bodies: int = 5
    freshness_seconds: int = 360
    history_hours: int = 48
    early_day_start: time = time(5)
    day_start: time = time(6)
    middle_start: time = time(17)
    middle_end: time = MID_END_TIMES["11h"]
    early_lookback_minutes: int = 90
    early_min_after_minutes: int = 60
    early_after_check_minutes: int = 90
    early_min_bodies: int = 3
    tail_max_minutes: int = 30
    tail_max_bodies: int = 20

    def __post_init__(self) -> None:
        if not (0 < len(self.body_prefix) <= 14 and self.body_prefix.isascii() and self.body_prefix.isdigit()):
            raise ValueError("DSS_W6_ROBOT_BODY_PREFIX must be a numeric vehicle prefix")
        limits = (self.standard_dose_floor, self.roof_dose_floor, self.duration_tolerance_seconds)
        if any(not isfinite(x) or x < 0 for x in limits):
            raise ValueError("Robot dose and duration tolerance must be finite and nonnegative")
        if not (0 < self.standard_min_seconds <= self.max_duration_seconds
                and 0 < self.roof_min_seconds <= self.max_duration_seconds):
            raise ValueError("Robot duration thresholds must be positive and ordered")
        positive = (self.inconsistent_close_min_seconds, self.batch_gap_minutes, self.live_stop_minutes, self.batch_window_minutes,
                    self.batch_min_bodies, self.isolated_min_zero_bodies, self.freshness_seconds,
                    self.history_hours, self.early_lookback_minutes, self.early_min_after_minutes,
                    self.early_after_check_minutes, self.early_min_bodies, self.tail_max_minutes,
                    self.tail_max_bodies)
        if min(positive) <= 0 or self.history_hours * 60 < self.batch_window_minutes + max(self.batch_gap_minutes, self.live_stop_minutes):
            raise ValueError("Robot windows must be positive and history must cover batch confirmation and expiration")
        shift_times = (self.middle_end, self.early_day_start, self.day_start, self.middle_start)
        if any(t.tzinfo is not None for t in shift_times):
            raise ValueError("Robot shift boundaries must be Shanghai wall-clock times without offsets")
        if self.middle_end > MID_END_TIMES["11h"]:
            raise ValueError("W6 robot middle shift cannot end after 04:00")
        if not self.middle_end <= self.early_day_start <= self.day_start < self.middle_start:
            raise ValueError("Robot shift boundaries must be ordered")


def load_robot_mode_config(*, force_enabled: bool = False,
                           settings: Mapping[str, str] | None = None) -> RobotModeConfig:
    """Load robot rules for the shadow detector or a separately started robot consumer."""
    if settings is None:
        load_dotenv(_ROOT / ".env")
        settings = os.environ
    integer = partial(_i, settings=settings)
    number = partial(_f, settings=settings)
    enabled = integer("DSS_W6_ROBOT_SHADOW_ENABLED", 0)
    if enabled not in (0, 1):
        raise ValueError("DSS_W6_ROBOT_SHADOW_ENABLED must be 0 or 1")
    if not enabled and not force_enabled:
        return RobotModeConfig()
    day_start = time.fromisoformat(_clean(settings.get("DSS_W6_ROBOT_DAY_START")) or "06:00")
    return RobotModeConfig(
        enabled=True,
        body_prefix=_clean(settings.get("DSS_W6_ROBOT_BODY_PREFIX")) or "78202",
        standard_dose_floor=number("DSS_W6_ROBOT_STANDARD_DOSE_FLOOR", 2.0),
        roof_dose_floor=number("DSS_W6_ROBOT_ROOF_DOSE_FLOOR", 0.0),
        standard_min_seconds=integer("DSS_W6_ROBOT_STANDARD_MIN_SECONDS", 45),
        roof_min_seconds=integer("DSS_W6_ROBOT_ROOF_MIN_SECONDS", 30),
        max_duration_seconds=integer("DSS_W6_ROBOT_MAX_DURATION_SECONDS", 120),
        duration_tolerance_seconds=number("DSS_W6_ROBOT_DURATION_TOLERANCE_SECONDS", 1.0),
        inconsistent_close_min_seconds=integer("DSS_W6_ROBOT_INCONSISTENT_CLOSE_MIN_SECONDS", 86400),
        batch_gap_minutes=integer("DSS_W6_ROBOT_BATCH_GAP_MINUTES", 30),
        live_stop_minutes=integer("DSS_W6_ROBOT_LIVE_STOP_MINUTES", 30),
        batch_window_minutes=integer("DSS_W6_ROBOT_BATCH_WINDOW_MINUTES", 30),
        batch_min_bodies=integer("DSS_W6_ROBOT_BATCH_MIN_BODIES", 3),
        isolated_min_zero_bodies=integer("DSS_W6_ROBOT_ISOLATED_MIN_ZERO_BODIES", 5),
        freshness_seconds=integer("DSS_W6_ROBOT_FRESHNESS_SECONDS", 360),
        history_hours=integer("DSS_W6_ROBOT_HISTORY_HOURS", 48),
        early_day_start=time.fromisoformat(_clean(settings.get("DSS_W6_ROBOT_EARLY_DAY_START"))
                                           or min(time(5), day_start).isoformat()),
        day_start=day_start,
        middle_start=time.fromisoformat(_clean(settings.get("DSS_W6_ROBOT_MIDDLE_START")) or "17:00"),
        middle_end=time.fromisoformat(_clean(settings.get("DSS_W6_ROBOT_MIDDLE_END")) or MID_END_TIMES["11h"].isoformat()),
        early_lookback_minutes=integer("DSS_W6_ROBOT_EARLY_LOOKBACK_MINUTES", 90),
        early_min_after_minutes=integer("DSS_W6_ROBOT_EARLY_MIN_AFTER_MINUTES", 60),
        early_after_check_minutes=integer("DSS_W6_ROBOT_EARLY_AFTER_CHECK_MINUTES", 90),
        early_min_bodies=integer("DSS_W6_ROBOT_EARLY_MIN_BODIES", 3),
        tail_max_minutes=integer("DSS_W6_ROBOT_TAIL_MAX_MINUTES", 30),
        tail_max_bodies=integer("DSS_W6_ROBOT_TAIL_MAX_BODIES", 20),
    )


__all__ = [
    "Mode", "MODE_PRIORITY",
    "UNIT_STATIONS", "STATION_UNIT", "LINE_UNITS", "UNIT_LINE",
    "LINE_ENTRY_MODE", "F139_VALID_STATIONS", "F139_SHARE_STATION",
    "BOOTH_IN", "BOOTH_OUT", "OVEN_FIRST", "WIP_STATION", "POST_OUT",
    "PREP_OUT_RATE", "HUB_IN", "HUB_OUT", "unit_signature_station",
    "REWORK_RETURN_STATIONS", "RETURN_LOOP_STATIONS", "NEW_SOURCE_STATIONS",
    "AS_SOURCE_STATIONS", "SOURCE_REWORK_RETURN", "SOURCE_RETURN_LOOP",
    "SOURCE_NEW", "SOURCE_AS", "SOURCE_OTHER", "classify_source",
    "F139_NEW", "F139_REWORK", "F139_BLACKTOP", "F139_INVALID", "F139_VALID",
    "normalize_f139", "UNIT_ALLOWED_STATES",
    "PLANNED_IDLE", "PLANNED_PRODUCTION", "PLANNED_UNKNOWN",
    "CC_V5_EXPECTED_LABELS", "CC_V5_BYPASS_DAYS", "CC_V5_L1_ACTIVE_OOS_DAYS",
    "ModeConfig", "load_mode_config", "RobotModeConfig", "load_robot_mode_config",
]
