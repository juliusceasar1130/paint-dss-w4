# -*- coding: utf-8 -*-
"""T2.0 地基：env 加载（python-dotenv + DSS_* 汇总）+ 跨包再导出（无副作用）。

跨包加载纪律（docs/03 §0 接口契约）：
- spike_w1/common.py 与 spike_w2 下文件裸 import 会撞名 → importlib 按路径加载并改名别名
  （w1_common / w2_shifts），加载后必须注册 sys.modules（spec_from_file_location 不自动
  注册，缺注册会在按类名反查/序列化时炸）。
- 单 DSN + SET TIME ZONE 'Asia/Shanghai'（L3，勿另开连接逻辑）：connect / ENTRY_STATIONS /
  EXIT_STATIONS 一律再导出，不复制值。
- 班次窗口常量只存在于 spike_w2/shifts.py（全局约束 1，B1 拍板）：shifts 全套再导出，
  W3 代码里禁止复制窗口常量。
"""
from __future__ import annotations

import importlib.util
import os
import sys
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

_ROOT = Path(__file__).resolve().parent.parent


def _load_module(alias: str, relpath: str):
    """按路径加载模块并以 alias 注册进 sys.modules（跨包撞名隔离，见模块 docstring）。"""
    spec = importlib.util.spec_from_file_location(alias, _ROOT / relpath)
    m = importlib.util.module_from_spec(spec)
    sys.modules[alias] = m
    spec.loader.exec_module(m)
    return m


_w1_common = _load_module("w1_common", "spike_w1/common.py")
_w2_shifts = _load_module("w2_shifts", "spike_w2/shifts.py")

# --- 再导出：连接与口径常量（勿复制值） ---
connect = _w1_common.connect
ENTRY_STATIONS = _w1_common.ENTRY_STATIONS
EXIT_STATIONS = _w1_common.EXIT_STATIONS

# --- W3 专有口径常量（勿从 W1 复制；W1 底表已 SQL 截断，无出站延续站概念） ---
# 出站延续站（连廊/总装交接记录站，2026-09-24 幽灵车踩坑：T2.2 干跑 09IS360 暴露 +
# 全库 16 万行按车时间流验证 + agy 交叉核实）：K3IS140→K3IS230→09IS360 / K2IS075→K2IS165→09IS360 /
# K1IS135→K1IS225→09IS350，出站后跟随率 99.5–100%；1J440RB 无延续（终点）。R4 双保险：
# 不在池仅审计不收养（静默，不计 exits——一次物理出线过多个延续站）、在池同出站站池移除。
# 启动闸门：stream_pipeline.derive_postexit_stations 数据驱动重推比对（不一致只告警不自动改）。
POST_EXIT_STATIONS = ("09IS360", "09IS350", "K3IS230", "K2IS165", "K1IS225")

# --- 票1/票2：收尾段完工概率生存表（docs/28 G4-32，38 站集 + gap 分桶）单一事实源 ---
# 06_learn_seg_survival（学习）与 predictor（消费）都从此 import，勿复制值。
# 38 站 = 原 25（bypass 黑顶 10 + 空腔注蜡 HRK 11 + 4 下线出口）+ F26 线 8 道支线 3
#   + 下线主干 4 + F27 储道入口 2 + F25 入口连廊 4。5 出站延续站严禁入段（属下线口后 POST_EXIT）。
SEG_SURVIVAL_STATIONS_38: frozenset = frozenset({
    # bypass 黑顶 L3F30/L3F31（10）
    "41IS315", "42IS015", "42IS050", "42IS110", "42IS135",
    "42IS210", "42IS230", "42IS245", "42IS255", "42IS455",
    # 空腔注蜡 HRK L3F25/L3F26/L3F28/L3ATK11（11）
    "32IS130", "32IS406", "33IS005", "33IS025", "33IS487",
    "35IS025", "35IS045", "35IS050", "35IS075", "35IS080", "L3ATK11IS02",
    # 4 法定下线出口（池内恒 0 车；学习时桶 n 自然 0）
    "K1IS135", "K2IS075", "K3IS140", "1J440RB",
    # F26 线 8 道支线 3（L3F26）
    "33IS338", "33IS440", "33IS450",
    # 注蜡下线必经主干 4
    "L3ATK11IS01", "K3IS055", "K2IS055", "K1IS055",
    # F27 储道入口 2（L3F27）
    "34IS230", "34IS340",
    # F25 入口连廊 4（L3F25）
    "32IS010", "32IS230", "32IS408", "32IS015",
})
assert len(SEG_SURVIVAL_STATIONS_38) == 38, "收尾段集应为 38 站"
assert not (SEG_SURVIVAL_STATIONS_38 & frozenset(POST_EXIT_STATIONS)), "5 出站延续站严禁入收尾段集"


def gap_bucket_fn(h: float) -> str:
    """gap 分桶（agy 08b 同源）：0-15m / 15-30m / 30m-1h / 1-2h / 2-4h / 4-8h / 8-24h / 24h+。"""
    if h < 0.25:
        return "0-15m"
    if h < 0.5:
        return "15-30m"
    if h < 1.0:
        return "30m-1h"
    if h < 2.0:
        return "1-2h"
    if h < 4.0:
        return "2-4h"
    if h < 8.0:
        return "4-8h"
    if h < 24.0:
        return "8-24h"
    return "24h+"


GAP_BUCKETS: tuple = ("0-15m", "15-30m", "30m-1h", "1-2h", "2-4h", "4-8h", "8-24h", "24h+")
SHIFT_KINDS: tuple = ("day", "mid")
FLAG_NORMAL, FLAG_REWORK, FLAG_BLACKTOP = (
    _w1_common.FLAG_NORMAL, _w1_common.FLAG_REWORK, _w1_common.FLAG_BLACKTOP,
)

# --- 再导出：shifts 全套（委托窗口映射，勿复制窗口常量） ---
CST = _w2_shifts.CST
DAY_TYPES = _w2_shifts.DAY_TYPES
MID_END_TIMES = _w2_shifts.MID_END_TIMES
ATTR_DAY_START = _w2_shifts.ATTR_DAY_START  # 日班归属窗起点 04:45（提早开工口径，W5-P4 票1 剖面归班）
TANK_DAY_END = _w2_shifts.TANK_DAY_END      # 日班归属窗末 16:30（工作收班+30min 交班尾，W5-P4 票1 剖面归班）
MID_START = _w2_shifts.MID_START          # 中班固定开班 16:30（W5-P1 票2 停工时刻流逝秒数起算点）
Shift = _w2_shifts.Shift
detect_day_type = _w2_shifts.detect_day_type
detect_mid_type = _w2_shifts.detect_mid_type
normalize_shift_type = _w2_shifts.normalize_shift_type
shift_windows = _w2_shifts.shift_windows
anchors = _w2_shifts.anchors
gate_anchor = _w2_shifts.gate_anchor
is_complete = _w2_shifts.is_complete
iso_week_label = _w2_shifts.iso_week_label
week_start = _w2_shifts.week_start


def _env_str(key: str, default: str) -> str:
    v = os.environ.get(key)
    return v if v not in (None, "") else default


def _env_int(key: str, default: int) -> int:
    v = os.environ.get(key)
    return int(v) if v not in (None, "") else default


def _env_float(key: str, default: float) -> float:
    v = os.environ.get(key)
    return float(v) if v not in (None, "") else default


def _env_float_opt(key: str):
    """未设置/空串 → None（供两值绑定判断「是否显式配置」）。"""
    v = os.environ.get(key)
    return float(v) if v not in (None, "") else None


def _env_strict01(key: str, default: int) -> int:
    """严格 1/0（W4.3d §0.5 契约：非法值报错，缺省默认值；与 _env_console 宽松规则不同）。"""
    v = os.environ.get(key)
    if v is None or v.strip() == "":
        return default
    v = v.strip()
    if v not in ("0", "1"):
        raise ValueError(f"{key} 必须为严格 1/0（D6 回滚门纪律），当前: {v!r}")
    return int(v)


@dataclass(frozen=True)
class DSSConfig:
    """DSS_* 参数汇总（python-dotenv 加载根 .env，缺失用默认；启动报告打印全部生效值）。"""
    # 系统驱动模式
    clock_mode: str = "wall_clock"        # wall_clock | replay_cursor
    poll_interval_sec: int = 300
    # B3 护栏 / M4 / M7（T2 生效）
    stale_min: int = 30                   # B3 熔断
    lag_min: int = 15                     # 数据延迟观察态
    skew_window_min: int = 15             # M4 迟到事件窗
    dead_vehicle_hours: float = 120.0     # M7 死车
    bootstrap_hours: float = 120.0        # 未显式配置时 = dead_vehicle_hours（两值绑定，B4 点 7）
    rebuild_hours: float = 24.0           # 主循环周期全量重建间隔（F-1 丢行/水位中毒自愈上限，T2.6）
    # Task 1 周计划（T1 生效）
    plan_folder: str = "plan_inbox"
    # Task 3 α（T3 再启用，此处提前载入；迟滞 0.05/2 周期为代码级常量，不入 env）
    alpha_mode: str = "on"             # 生产预测默认（W5-P2 票1，2026-10-16 拍板：降钳底 0.6→0.4 后开 α，窗已过；D3 暂劣 +14%→+21% 转 Phase 4 作息掩码；原 2026-09-25 拍板 off 作废）；M9 门基线 off 不变，见 02_shadow_replay.gates
    alpha_window_hours: float = 3.0
    alpha_min_samples: int = 30
    alpha_ema_beta: float = 0.3
    alpha_clamp_min: float = 0.4       # W5-P2 票1（2026-10-16）：0.6→0.4，慢日 α 可下探 0.41（rem 拉长 2.44×，agy 复审实证不被 0.6 截断）
    alpha_clamp_max: float = 1.5
    # Task 3（T3.0 新增，docs/04 §2）
    eta_stale_hours: float = 6.0       # L4 stale：last_event 超此时长仅标记仍计 pred（静态无此概念，保构造性一致）
    learn_win_start: str = "2026-08-22"  # α 基准学习窗起（W5 Phase 1~3 重训窗；原 W1 窗 04-14→08-15 已作废）
    learn_win_end: str = "2026-09-30"    # α 基准学习窗止（W5 Phase 1~3 重训窗，同上）
    # Phase 4 作息工时掩码长窗（04-15 ~ 10-15，覆盖 120+ 生产日）
    profile_start: str = "2026-04-15"
    profile_end: str = "2026-10-15"
    nominal_takt: float | None = None  # DSS_NOMINAL_TAKT：作息掩码标尺，None = 自动按稳定中位 fallback
    # Task 4 红黄绿告警（T4 再启用）
    alert_red: float = -0.10
    alert_yellow: float = -0.05
    alert_debounce_min: int = 10
    # Task 5 停线感知（T5 再启用）
    line_stop_min: int = 30
    observe_min: int = 15
    # Task 6 控制台/快照（T6 生效，docs/07 v1.2 拍板④⑤）
    # W4.3d 双环门（§0.5 / D6）：严格 1/0，非法值启动报错
    dual_ring: int = 1                 # DSS_DUAL_RING：1 = 统一引擎（生产默认）；0 = 旧路径回滚
    use_net_delay: int = 1             # DSS_USE_NET_DELAY：仅 DUAL_RING=0 生效（doc10 retrofit）；=1 时忽略（B11）
    console: bool = True            # DSS_CONSOLE 默认 1；0 = 关控制台与快照（回归基准）
    run_tag: str = ""               # DSS_RUN_TAG 默认空（自动生成 YYYYMMDD-HHMMSS）
    snapshot_dir: str = "output/snapshots"
    # 票2：收尾段完工概率生存表（docs/28 G4-32）消费接线
    seg_survival_enabled: int = 0    # DSS_SEG_SURVIVAL_ENABLED：0=关（G1 逐位零 diff，默认），1=开（段内车走 gap 生存表软计数）
    seg_survival_min_n: int = 30     # DSS_SEG_SURVIVAL_MIN_N：层级收缩回退门槛（票4 验收窗不调参，保持先验值）
    seg_survival_budget: str = "stop"  # DSS_SEG_SURVIVAL_BUDGET：消费预算口径 nat/stop/eff/stop_alpha/eff_alpha（默认 stop=自然秒单位一致）
    # 工单B Phase2 消费接线（H-1/p_contrib，2026-11-12）：上游 gap 经验生存表（dss.dim_upstream_survival）消费
    upstream_survival_enabled: int = 0   # DSS_UPSTREAM_SURVIVAL_ENABLED：0=关（默认，逐位零 diff），1=开（上游车走 gap 生存表软计数）
    upstream_survival_min_n: int = 30    # DSS_UPSTREAM_SURVIVAL_MIN_N：层级收缩回退门槛（同 seg 先验值，验收窗不调参）
    upstream_survival_budget: str = "stop"  # DSS_UPSTREAM_SURVIVAL_BUDGET：消费预算口径 nat/stop/eff/stop_alpha/eff_alpha（默认 stop，F8 同 seg）
    # 工单 B 第 1 步（2026-11-05）：CDF 概率命中（点值硬阈值 → 概率积分）
    cdf_hit_enabled: int = 0          # DSS_CDF_HIT_ENABLED：0=关（默认，逐位零漂移），1=开（hit = Σ P(rem ≤ budget·α)）
    # 工单 B Phase2（2026-11-06）：计划量锚 + 条件门控（自上而下替代自下而上逐车 rem 计数）
    plan_anchor_enabled: int = 0      # DSS_PLAN_ANCHOR_ENABLED：0=关（默认，逐位零漂移，走原逐车 rem 计数），1=开（H_plan+门控）
    # 计划量锚核心参数（2026-11-06 记录：p5=数据统计量该重学、阈值/下限=策略参数调一次）
    p5_day: float = 0.472             # DSS_P5_DAY：日班 A(5h)/act 历史中位（数据统计量，产线节奏变则该重学）
    p5_mid: float = 0.556             # DSS_P5_MID：中班 A(5h)/act 历史中位（同上）
    gate_thr_day: float = 0.12        # DSS_GATE_THR_DAY：日班门控阈值（落后 12% 才修；0.15→0.12 为 2026-11-09 用户拍板召回优先，策略参数）
    gate_thr_mid: float = 0.10        # DSS_GATE_THR_MID：中班门控阈值（双条件各 10%，策略参数）
    gate_floor_day: float = 0.70      # DSS_GATE_FLOOR_DAY：日班门控下限（最多修到计划量 70%，策略参数）
    gate_floor_mid: float = 0.50      # DSS_GATE_FLOOR_MID：中班门控下限（最多修到 50%，策略参数）
    p5_window_days: int = 56          # DSS_P5_WINDOW_DAYS：p5 因果滚动窗长（codebuddy 复审定案 56d；p5 是门控判别参照要慢变，28d 会被慢段吸收）
    hplan_floor_k: float = 0.8        # DSS_PLAN_ANCHOR_HPLAN_FLOOR_K：中班 h_plan 公平份额下限系数 k（工单B P1 B080，cc 门控盲点研究 2026-11-11；h=max(total-day_act, k×total×(1-share))，只绑极端日班超产 09-29 型，策略参数）


def _env_alpha_mode() -> str:
    v = _env_str("DSS_ALPHA_MODE", "on").lower()
    if v not in ("on", "off"):
        raise ValueError(f"DSS_ALPHA_MODE 必须为 on/off，当前: {v!r}")
    return v


def _env_console() -> bool:
    """DSS_CONSOLE：1/0（大小写宽松）；其他值报错（同 alpha_mode 纪律）。"""
    v = (os.environ.get("DSS_CONSOLE") or "1").strip().lower()
    if v in ("1", "true", "on"):
        return True
    if v in ("0", "false", "off"):
        return False
    raise ValueError(f"DSS_CONSOLE 必须为 1/0，当前: {v!r}")


_SEG_BUDGET_CALIBERS = ("nat", "stop", "eff", "stop_alpha", "eff_alpha")


def _env_seg_survival_budget() -> str:
    """DSS_SEG_SURVIVAL_BUDGET：消费预算口径（票2 法定 G2 回放定夺，默认 stop）。
    nat=自然流逝(end−t)；stop=自然流逝(M1 stop_cut−t，单位与 rem_s 自然秒一致，默认)；
    eff=有效工时(budget_seconds，作息折损后)；stop_alpha=stop×α；eff_alpha=eff×α。
    cc 复审 F2 五口径实测：nat 17.76/+1.84、stop 17.77/+1.61、eff 16.91/−0.71、
    stop_alpha 16.50/−1.48（最优但 α 全强度过冲）、eff_alpha 16.87/−3.50。"""
    v = _env_str("DSS_SEG_SURVIVAL_BUDGET", "stop").lower()
    if v not in _SEG_BUDGET_CALIBERS:
        raise ValueError(f"DSS_SEG_SURVIVAL_BUDGET 必须为 {_SEG_BUDGET_CALIBERS} 之一，当前: {v!r}")
    return v


def _env_upstream_survival_budget() -> str:
    """DSS_UPSTREAM_SURVIVAL_BUDGET：上游消费预算口径（H-1 接线，默认 stop，F8 同 seg）。
    五口径同 seg（nat/stop/eff/stop_alpha/eff_alpha）；rem_s 标签是自然秒，默认 stop 单位一致。"""
    v = _env_str("DSS_UPSTREAM_SURVIVAL_BUDGET", "stop").lower()
    if v not in _SEG_BUDGET_CALIBERS:
        raise ValueError(f"DSS_UPSTREAM_SURVIVAL_BUDGET 必须为 {_SEG_BUDGET_CALIBERS} 之一，当前: {v!r}")
    return v


def load_config() -> DSSConfig:
    """加载根 .env（不存在不报错）并生成 DSSConfig。

    两值绑定（B4 点 7）：DSS_BOOTSTRAP_HOURS 未显式配置 → 取 DSS_DEAD_VEHICLE_HOURS 值。
    """
    load_dotenv(_ROOT / ".env")
    dead = _env_float("DSS_DEAD_VEHICLE_HOURS", 120.0)
    bootstrap = _env_float_opt("DSS_BOOTSTRAP_HOURS")
    if bootstrap is None:
        bootstrap = dead
    return DSSConfig(
        clock_mode=_env_str("DSS_CLOCK_MODE", "wall_clock"),
        poll_interval_sec=_env_int("DSS_POLL_INTERVAL_SEC", 300),
        stale_min=_env_int("DSS_STALE_MIN", 30),
        lag_min=_env_int("DSS_LAG_MIN", 15),
        skew_window_min=_env_int("DSS_SKEW_WINDOW_MIN", 15),
        dead_vehicle_hours=dead,
        bootstrap_hours=bootstrap,
        rebuild_hours=_env_float("DSS_REBUILD_HOURS", 24.0),
        plan_folder=_env_str("DSS_PLAN_FOLDER", "plan_inbox"),
        alpha_mode=_env_alpha_mode(),
        alpha_window_hours=_env_float("DSS_ALPHA_WINDOW_HOURS", 3.0),
        alpha_min_samples=_env_int("DSS_ALPHA_MIN_SAMPLES", 30),
        alpha_ema_beta=_env_float("DSS_ALPHA_EMA_BETA", 0.3),
        alpha_clamp_min=_env_float("DSS_ALPHA_CLAMP_MIN", 0.4),
        alpha_clamp_max=_env_float("DSS_ALPHA_CLAMP_MAX", 1.5),
        eta_stale_hours=_env_float("DSS_ETA_STALE_HOURS", 6.0),
        learn_win_start=_env_str("DSS_LEARN_WIN_START", "2026-08-22"),
        learn_win_end=_env_str("DSS_LEARN_WIN_END", "2026-09-30"),
        profile_start=_env_str("DSS_PROFILE_START", "2026-04-15"),
        profile_end=_env_str("DSS_PROFILE_END", "2026-10-15"),
        nominal_takt=_env_float_opt("DSS_NOMINAL_TAKT"),
        alert_red=_env_float("DSS_ALERT_RED", -0.10),
        alert_yellow=_env_float("DSS_ALERT_YELLOW", -0.05),
        alert_debounce_min=_env_int("DSS_ALERT_DEBOUNCE_MIN", 10),
        line_stop_min=_env_int("DSS_LINE_STOP_MIN", 30),
        observe_min=_env_int("DSS_OBSERVE_MIN", 15),
        dual_ring=_env_strict01("DSS_DUAL_RING", 1),
        use_net_delay=_env_strict01("DSS_USE_NET_DELAY", 1),
        console=_env_console(),
        run_tag=_env_str("DSS_RUN_TAG", ""),
        snapshot_dir=_env_str("DSS_SNAPSHOT_DIR", "output/snapshots"),
        seg_survival_enabled=_env_strict01("DSS_SEG_SURVIVAL_ENABLED", 0),
        seg_survival_min_n=_env_int("DSS_SEG_SURVIVAL_MIN_N", 30),
        seg_survival_budget=_env_seg_survival_budget(),
        upstream_survival_enabled=_env_strict01("DSS_UPSTREAM_SURVIVAL_ENABLED", 0),
        upstream_survival_min_n=_env_int("DSS_UPSTREAM_SURVIVAL_MIN_N", 30),
        upstream_survival_budget=_env_upstream_survival_budget(),
        cdf_hit_enabled=_env_strict01("DSS_CDF_HIT_ENABLED", 0),
        plan_anchor_enabled=_env_strict01("DSS_PLAN_ANCHOR_ENABLED", 0),
        p5_day=_env_float("DSS_P5_DAY", 0.472),
        p5_mid=_env_float("DSS_P5_MID", 0.556),
        gate_thr_day=_env_float("DSS_GATE_THR_DAY", 0.12),
        gate_thr_mid=_env_float("DSS_GATE_THR_MID", 0.10),
        gate_floor_day=_env_float("DSS_GATE_FLOOR_DAY", 0.70),
        gate_floor_mid=_env_float("DSS_GATE_FLOOR_MID", 0.50),
        p5_window_days=_env_int("DSS_P5_WINDOW_DAYS", 56),
        hplan_floor_k=_env_float("DSS_PLAN_ANCHOR_HPLAN_FLOOR_K", 0.8),
    )
