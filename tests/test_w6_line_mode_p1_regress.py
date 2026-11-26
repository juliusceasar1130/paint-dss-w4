# -*- coding: utf-8 -*-
"""W6-T1.3 P1 修复回归单测（新文件，不改冻结测试；cc 代码审核 P1-1/P1-2/P2-6）。

覆盖：
- P1-1：LOOP/HUB 单元不装配线级 065 share（shares/source_mix=None）；PREP/BOOTH/POST 保留线级 065 share。
- P1-2：IDLE_STOP 的 60min 0 事件短窗分支（与 168h rate 窗解耦）——停产日（近 60min 0 事件 + 长账龄 + 无累积）
  判 IDLE，而非被 168h 高 flow 拖成 ACTIVE/MIXED。
- P2-6：Layer 2 判态离线回归保护（纯函数，无 DB）。
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from spike_w6 import line_mode_detector as lmd  # 门面 import 可用（API 冻结）
from spike_w6.line_mode_config import Mode, ModeConfig
from spike_w6.line_mode_events import ModeEvent
from spike_w6.line_mode_features import build_unit_features
from spike_w6.line_mode_unit_state import classify_unit

CST = timezone(timedelta(hours=8))
T_NOW = datetime(2026, 10, 2, 12, 0, 0, tzinfo=CST)
CFG = ModeConfig()


def _ev(station: str, prev: str, f139: str | None = None, offset_min: float = 0.0,
        body: str = "B001") -> ModeEvent:
    return ModeEvent(
        station=station, t=T_NOW - timedelta(minutes=offset_min), body=body,
        prev_station=prev, skiddest="", f139=f139, source_class="NEW",
        shift_kind="day", shift_date=T_NOW.date(),
    )


# ---- P1-1：LOOP/HUB 不装配线级 065 share；PREP 保留 ----
def test_p1_1_loop_shares_none():
    events = [_ev("13IS065", "13IS015", "0", 30), _ev("13IS065", "13IS120", "1", 20)]
    loop_feats = build_unit_features(events, {}, "U1_LOOP", T_NOW, CFG)
    assert loop_feats["shares"] is None, "P1-1: LOOP 不应装配线级 065 share"
    assert loop_feats["source_mix"] is None


def test_p1_1_prep_shares_kept():
    events = [_ev("13IS065", "13IS015", "0", 30), _ev("13IS065", "13IS120", "1", 20)]
    prep_feats = build_unit_features(events, {}, "U1_PREP", T_NOW, CFG)
    assert prep_feats["shares"] is not None, "PREP 应保留线级 065 share"
    assert prep_feats["shares"]["rework_share"] == 0.5      # f1/(f0+f1)=1/2
    assert prep_feats["shares"]["production_share"] == 0.5  # f0/(f0+f1+f2)=1/2


def test_p1_1_hub_shares_none():
    events = [_ev("13IS065", "13IS015", "0", 30)]
    hub_feats = build_unit_features(events, {}, "U_HUB14", T_NOW, CFG)
    assert hub_feats["shares"] is None
    assert hub_feats["source_mix"] is None


# ---- P1-2：IDLE 60min 0 事件短窗分支 ----
def _shutdown_feats(recent60: int) -> dict:
    """模拟停产日：168h flow 高（前几日生产残留）、近 60min 事件数=recent60、长账龄、无累积。"""
    return {
        "unit": "U1_LOOP", "line": 1, "t_now": T_NOW,
        "shares": None,  # P1-1: LOOP 无 share
        "rates": {"in_rate": 5.0, "out_rate": 5.0, "net_flow": 0.0},
        "net_flow": 0.0,
        "stock_delta": 0,
        "wip": {"wip": 3, "active_wip": 0, "frozen_wip": 3, "age_p50": 500.0, "age_p90": 900.0},
        "recent_events_60m": recent60,
        "flow_dwell": {"p50": 500.0, "p90": 900.0, "n": 10},
    }


def test_p1_2_idle_short_window_fires():
    # v5.2 4 态：近 60min 0 事件 + 无车(wip=0) + 库存不增 → IDLE_STOP（短窗分支），不被 168h 高 flow 拖成 NON_PROD
    feats = _shutdown_feats(0)
    feats["wip"] = {"wip": 0, "active_wip": 0, "frozen_wip": 0, "age_p50": None, "age_p90": None}
    res = classify_unit(feats, CFG, storage_age_min=120.0, bypass_dwell_max=45.0)
    assert res["primary_mode"] == Mode.IDLE_STOP, \
        f"P1-2: 停产日无车应判 IDLE，实得 {res['primary_mode']}（cond={res['evidence']['cond']}）"


def test_p1_2_parked_vehicles_nonprod():
    # v5.2：停放车（wip>0、长账龄）+ 近 60min 0 事件 → NON_PROD（存储/停放），不是 IDLE_STOP
    res = classify_unit(_shutdown_feats(0), CFG, storage_age_min=120.0, bypass_dwell_max=45.0)
    assert res["primary_mode"] == Mode.NON_PROD, \
        f"v5.2: 停放车应判 NON_PROD（存储），实得 {res['primary_mode']}"


def test_p1_2_idle_not_fire_when_recent_activity():
    # 近 60min 有活动(recent60=50) + 168h 高 flow + 长账龄 → 非 IDLE（回退 MIXED）
    res = classify_unit(_shutdown_feats(50), CFG, storage_age_min=120.0, bypass_dwell_max=45.0)
    assert res["primary_mode"] != Mode.IDLE_STOP, "P1-2: 近 60min 有活动不应判 IDLE"


# ---- P1-2 补测（cc 复验要求）：正常驻留 + 60min 0 事件 + 168h 高流 → IDLE ----
def test_p1_2_idle_with_normal_dwell():
    """cc 复验点名的缺陷场景：真实停产日驻留 P50=6.4~6.8（远小于非长停 P90 阈值），
    168h flow 高（前几日生产残留），近 60min 0 事件 → 流门短窗化后 BYPASS 不成立，IDLE 可达。"""
    feats = _shutdown_feats(0)  # recent60=0
    feats["flow_dwell"] = {"p50": 6.8, "p90": 10.0, "n": 100}  # 正常驻留（< 阈值）
    feats["wip"] = {"wip": 0, "active_wip": 0, "frozen_wip": 0, "age_p50": None, "age_p90": None}
    feats["stock_delta"] = 0
    res = classify_unit(feats, CFG, storage_age_min=120.0, bypass_dwell_max=16.2)
    assert res["primary_mode"] == Mode.IDLE_STOP, \
        f"P1-2: 正常驻留+60min 0事件+168h高流 应判 IDLE，实得 {res['primary_mode']}（cond={res['evidence']['cond']}）"
    # recent_events_60m 写入 evidence（排障可见）
    assert res["evidence"].get("recent_events_60m") == 0, "P1-2: recent_events_60m 应写入 evidence"


def test_p1_1_post_shares_kept():
    """cc 复验点名的覆盖缺口：P1-1 规则含 POST（保留线级 065 share）。"""
    events = [_ev("13IS065", "13IS015", "0", 30), _ev("13IS065", "13IS120", "1", 20)]
    post_feats = build_unit_features(events, {}, "U1_POST_BUFFER", T_NOW, CFG)
    assert post_feats["shares"] is not None, "P1-1: POST 应保留线级 065 share"
    assert post_feats["source_mix"] is not None, "P1-1: POST 应保留 source_mix"
