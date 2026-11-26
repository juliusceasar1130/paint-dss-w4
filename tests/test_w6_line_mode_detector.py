# -*- coding: utf-8 -*-
"""W6-T1.3 LineModeDetector 骨架单测（cc v5 终审 §6 入口裁定范围）。

离线（无 DB / 无网络），合成数据 + 常量断言。覆盖：
  常量完整性（13 单元×47 站，按站 ID 非 stage）+ 允许态负例（HUB 禁 ACTIVE/REWORK、3线禁 ACTIVE）
  + f139 电报翻转铁律（只 065/075）+ 来源分类 + Layer 0 零未来/归班/SkidDest
  + 单车状态估计 + 6 审计框架 + 计划日历 missing=unknown + cc 修正口径 fixtures。
禁测 Layer 2 状态机 / Layer 3 线级投影 / 阈值 artifact 冻结（待 v5.1）。
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import pytest

from spike_w6 import line_mode_detector as lmd

CST = timezone(timedelta(hours=8))


def _dt(y, mo, d, h, mi=0, s=0):
    return datetime(y, mo, d, h, mi, s, tzinfo=CST)


# 一个合法 t_now 与若干合成原始行 (station, t, body, prev, f139_raw, skiddest)
T_NOW = _dt(2026, 11, 13, 12, 0, 0)


def _row(station, t, body="B001", prev="12IS015", f139="0", skiddest="12345"):
    return (station, t, body, prev, f139, skiddest)


# ---------------------------------------------------------------------- #
# 1. 常量完整性：13 单元 × 47 站（按站 ID，非 catalog stage）
# ---------------------------------------------------------------------- #


def test_unit_count_is_13():
    assert len(lmd.UNIT_STATIONS) == 13


def test_station_count_is_47_unique():
    assert len(lmd.STATION_UNIT) == 47
    assert sum(len(s) for s in lmd.UNIT_STATIONS.values()) == 47


def test_reverse_map_consistent():
    for unit, stations in lmd.UNIT_STATIONS.items():
        for st in stations:
            assert lmd.STATION_UNIT[st] == unit


def test_units_no_overlap():
    seen = set()
    for stations in lmd.UNIT_STATIONS.values():
        assert not (seen & stations), "单元站集重叠"
        seen |= stations


def test_stage_not_unit_booth_oven():
    # 16IS200/305（面漆N线）与 16IS270/285（面漆烘房N线）catalog stage 不同，但同属 U1_BOOTH_OVEN
    for st in ("16IS200", "16IS270", "16IS285", "16IS305"):
        assert lmd.STATION_UNIT[st] == "U1_BOOTH_OVEN"


def test_21is565_in_post_not_hub():
    # v3 结构变更：21IS565 从旧 U3_HUB 移入 U3_POST_BUFFER；不得与枢纽混算
    assert lmd.STATION_UNIT["21IS565"] == "U3_POST_BUFFER"
    assert lmd.STATION_UNIT["21IS010"] == "U3_POST_BUFFER"
    assert lmd.STATION_UNIT["21IS535"] == "U3_POST_BUFFER"


def test_hub14_independent():
    assert lmd.UNIT_STATIONS["U_HUB14"] == frozenset({"21IS580", "22IS625"})
    assert lmd.STATION_UNIT["21IS580"] == "U_HUB14"
    assert lmd.STATION_UNIT["22IS625"] == "U_HUB14"


def test_line1_has_no_hub():
    assert "U_HUB14" not in lmd.LINE_UNITS[1]
    assert all(not u.endswith("HUB14") for u in lmd.LINE_UNITS[1])


def test_line_units_partition_12():
    # 3 线 × 4 段 = 12 线单元；U_HUB14 独立无线号
    flat = [u for us in lmd.LINE_UNITS.values() for u in us]
    assert len(flat) == 12
    assert set(flat) == set(lmd.UNIT_STATIONS) - {"U_HUB14"}


def test_station_roles_by_id():
    assert lmd.F139_SHARE_STATION == {1: "13IS065", 2: "14IS065", 3: "15IS065"}
    assert lmd.OVEN_FIRST[3] == "18IS225"          # 3线烘房入口锚站，非 18IS325/345
    assert lmd.BOOTH_OUT[1] == "L3ACC11IS02"
    assert lmd.HUB_IN == "22IS625" and lmd.HUB_OUT == "21IS580"
    assert lmd.POST_OUT[3] == ("21IS535", "21IS565")


# ---------------------------------------------------------------------- #
# 2. 允许态负例（§4.2）
# ---------------------------------------------------------------------- #


def test_hub14_forbids_active():
    # v5.2：HUB 无 065 入口、不生产 → 禁 ACTIVE_PROD，只 NON_PROD/IDLE_STOP
    allowed = lmd.UNIT_ALLOWED_STATES["U_HUB14"]
    assert lmd.Mode.ACTIVE_PROD not in allowed
    assert allowed == frozenset({lmd.Mode.NON_PROD, lmd.Mode.IDLE_STOP})


def test_line3_allows_active_v52():
    # v5.2：3线不再禁 ACTIVE（是否在产由作息+车流决定，不由单元角色硬限）
    for u in lmd.LINE_UNITS[3]:
        assert lmd.Mode.ACTIVE_PROD in lmd.UNIT_ALLOWED_STATES[u], f"{u} v5.2 允许 ACTIVE"


def test_planned_idle_not_a_unit_state():
    for unit, allowed in lmd.UNIT_ALLOWED_STATES.items():
        assert lmd.Mode.PLANNED_IDLE not in allowed, f"{unit} PLANNED_IDLE 只线级/分段"


def test_provisional_is_a_mode():
    # v5.2：PROVISIONAL 是第 4 个 Mode（证据不足低置信回退），非字符串标记
    assert lmd.Mode.PROVISIONAL.value == "PROVISIONAL"
    assert lmd.Mode.PROVISIONAL in list(lmd.Mode)


def test_allowed_states_cover_all_units():
    assert set(lmd.UNIT_ALLOWED_STATES) == set(lmd.UNIT_STATIONS)


def test_mode_priority_v52_order():
    # v5.2：4 态优先级 ACTIVE_PROD > NON_PROD > IDLE_STOP（PROVISIONAL 是回退，不入优先级）
    assert lmd.MODE_PRIORITY == (
        lmd.Mode.ACTIVE_PROD, lmd.Mode.NON_PROD, lmd.Mode.IDLE_STOP,
    )
    assert lmd.Mode.PLANNED_IDLE not in lmd.MODE_PRIORITY
    assert lmd.Mode.PROVISIONAL not in lmd.MODE_PRIORITY


# ---------------------------------------------------------------------- #
# 3. f139 电报翻转铁律（N1：'3' 不存在；只 065/075）
# ---------------------------------------------------------------------- #


def test_f139_valid_excludes_3():
    assert lmd.F139_VALID == frozenset({"0", "1", "2", "-"})
    assert "3" not in lmd.F139_VALID


@pytest.mark.parametrize("st", ["13IS065", "13IS075", "14IS065", "14IS075", "15IS065", "15IS075"])
def test_f139_kept_at_065_075(st):
    assert lmd.normalize_f139("1", st) == "1"
    assert lmd.normalize_f139("0", st) == "0"
    assert lmd.normalize_f139("2", st) == "2"


@pytest.mark.parametrize("st", ["13IS015", "13IS120", "13IS260", "L3ABC11IS02", "16IS200", "21IS580"])
def test_f139_dropped_at_non_confirm_station(st):
    # 015 未翻转、其他站非确认点 → None（即便 raw='1'）
    assert lmd.normalize_f139("1", st) is None


def test_f139_invalid_raw_none():
    assert lmd.normalize_f139("3", "13IS065") is None    # '3' 窗内不存在
    assert lmd.normalize_f139("9", "13IS065") is None
    assert lmd.normalize_f139(None, "13IS065") is None
    assert lmd.normalize_f139("1", "13IS065") == "1"


def test_f139_dash_invalid_passthrough():
    assert lmd.normalize_f139("-", "13IS065") == "-"


# ---------------------------------------------------------------------- #
# 4. 来源分类（v5 §5.2-3）
# ---------------------------------------------------------------------- #


@pytest.mark.parametrize("prev", ["22IS340", "23IS340", "24IS380"])
def test_source_rework_return(prev):
    assert lmd.classify_source(prev) == lmd.SOURCE_REWORK_RETURN


@pytest.mark.parametrize("prev", ["13IS120", "14IS120", "15IS120"])
def test_source_return_loop_not_rework(prev):
    # 120 回流黑顶为主，单列 return_loop，不并入 rework
    assert lmd.classify_source(prev) == lmd.SOURCE_RETURN_LOOP


@pytest.mark.parametrize("prev", ["12IS015", "12IS165"])
def test_source_new(prev):
    assert lmd.classify_source(prev) == lmd.SOURCE_NEW


def test_source_as():
    assert lmd.classify_source("12IS575") == lmd.SOURCE_AS


def test_source_other_and_none():
    assert lmd.classify_source("99IS999") == lmd.SOURCE_OTHER
    assert lmd.classify_source(None) == lmd.SOURCE_OTHER


# ---------------------------------------------------------------------- #
# 5. Layer 0 规范化：零未来 / '-%' 剔除 / 非47站剔除 / 归班 / SkidDest
# ---------------------------------------------------------------------- #


def test_normalize_drops_future():
    rows = [
        _row("13IS065", _dt(2026, 11, 13, 11, 0)),    # ≤ t_now 保留
        _row("13IS065", _dt(2026, 11, 13, 12, 0)),    # == t_now 保留（闭区间）
        _row("13IS065", _dt(2026, 11, 13, 12, 1)),    # > t_now 丢弃
    ]
    evs = lmd.normalize_rows(rows, T_NOW)
    assert len(evs) == 2
    assert all(e.t <= T_NOW for e in evs)


def test_normalize_drops_dash_body():
    rows = [_row("13IS065", _dt(2026, 11, 13, 10), body="-999"),
            _row("13IS065", _dt(2026, 11, 13, 10), body="B001")]
    evs = lmd.normalize_rows(rows, T_NOW)
    assert [e.body for e in evs] == ["B001"]


def test_normalize_drops_non47_station():
    rows = [_row("99IS999", _dt(2026, 11, 13, 10)),
            _row("13IS065", _dt(2026, 11, 13, 10))]
    evs = lmd.normalize_rows(rows, T_NOW)
    assert len(evs) == 1 and evs[0].station == "13IS065"


def test_normalize_f139_only_at_confirm_station():
    rows = [_row("13IS015", _dt(2026, 11, 13, 10), f139="1"),
            _row("13IS065", _dt(2026, 11, 13, 10), f139="1")]
    evs = {e.station: e for e in lmd.normalize_rows(rows, T_NOW)}
    assert evs["13IS015"].f139 is None       # 015 未翻转
    assert evs["13IS065"].f139 == "1"


def test_normalize_skiddest_passthrough():
    rows = [_row("13IS065", _dt(2026, 11, 13, 10), skiddest="67890")]
    evs = lmd.normalize_rows(rows, T_NOW)
    assert evs[0].skiddest == "67890"        # 原值透传，无归一化


def test_normalize_source_class_attached():
    rows = [_row("13IS065", _dt(2026, 11, 13, 10), prev="24IS380")]
    evs = lmd.normalize_rows(rows, T_NOW)
    assert evs[0].source_class == lmd.SOURCE_REWORK_RETURN


@pytest.mark.parametrize("h,mi,s,kind,sdate", [
    (4, 45, 0, "day", date(2026, 11, 13)),     # 04:45 整 → day 当日
    (4, 44, 59, "mid", date(2026, 11, 12)),    # 04:44:59 → mid 前日（凌晨拖尾）
    (16, 29, 59, "day", date(2026, 11, 13)),   # 16:29:59 → day
    (16, 30, 0, "mid", date(2026, 11, 13)),    # 16:30 整 → mid 当日
    (23, 59, 59, "mid", date(2026, 11, 13)),   # 夜 → mid 当日
    (0, 0, 0, "mid", date(2026, 11, 12)),      # 00:00 → mid 前日
])
def test_attribute_shift_boundaries(h, mi, s, kind, sdate):
    t = _dt(2026, 11, 13, h, mi, s)
    assert lmd.attribute_shift(t) == (kind, sdate)


def test_normalize_shift_attached():
    rows = [_row("13IS065", _dt(2026, 11, 13, 2, 0))]   # 凌晨 → mid 前日
    evs = lmd.normalize_rows(rows, T_NOW)
    assert evs[0].shift_kind == "mid"
    assert evs[0].shift_date == date(2026, 11, 12)


# ---------------------------------------------------------------------- #
# 6. 单车状态估计（零未来；last_event ≤ t_now）
# ---------------------------------------------------------------------- #


def test_vehicle_state_latest_station():
    rows = [
        _row("13IS015", _dt(2026, 11, 13, 9, 0), body="B001"),
        _row("13IS065", _dt(2026, 11, 13, 10, 0), body="B001"),
        _row("13IS075", _dt(2026, 11, 13, 11, 0), body="B001"),
    ]
    evs = lmd.normalize_rows(rows, T_NOW)
    states = lmd.derive_vehicle_states(evs, T_NOW)
    st = states["B001"]
    assert st.at_station == "13IS075"          # 最新事件站
    assert st.last_event_t == _dt(2026, 11, 13, 11, 0)
    assert st.age_min == pytest.approx(60.0)   # t_now 12:00 − 11:00 = 60min


def test_vehicle_state_rework_flag_from_latest_confirm():
    rows = [
        _row("13IS065", _dt(2026, 11, 13, 9, 0), body="B001", f139="0"),
        _row("13IS065", _dt(2026, 11, 13, 10, 0), body="B001", f139="1"),   # 最新确认 '1'
    ]
    evs = lmd.normalize_rows(rows, T_NOW)
    st = lmd.derive_vehicle_states(evs, T_NOW)["B001"]
    assert st.f139_latest == "1"
    assert st.rework_flag is True


def test_vehicle_state_rework_flag_blacktop_false():
    rows = [_row("13IS065", _dt(2026, 11, 13, 10), body="B001", f139="2")]
    st = lmd.derive_vehicle_states(lmd.normalize_rows(rows, T_NOW), T_NOW)["B001"]
    assert st.rework_flag is False             # 黑顶不并入返修


def test_vehicle_state_no_confirm_flag_none():
    rows = [_row("13IS015", _dt(2026, 11, 13, 10), body="B001", f139="1")]   # 015 不确认
    st = lmd.derive_vehicle_states(lmd.normalize_rows(rows, T_NOW), T_NOW)["B001"]
    assert st.f139_latest is None
    assert st.rework_flag is None              # 无确认不臆断


def test_vehicle_state_ignores_future():
    rows = [
        _row("13IS065", _dt(2026, 11, 13, 11, 0), body="B001"),
        _row("13IS075", _dt(2026, 11, 13, 13, 0), body="B001"),   # > t_now，须被 normalize 丢弃
    ]
    evs = lmd.normalize_rows(rows, T_NOW)
    st = lmd.derive_vehicle_states(evs, T_NOW)["B001"]
    assert st.at_station == "13IS065"          # 不读未来事件


def test_vehicle_state_multi_body():
    rows = [
        _row("13IS065", _dt(2026, 11, 13, 10), body="B001"),
        _row("14IS065", _dt(2026, 11, 13, 10), body="B002"),
    ]
    states = lmd.derive_vehicle_states(lmd.normalize_rows(rows, T_NOW), T_NOW)
    assert set(states) == {"B001", "B002"}
    assert states["B002"].at_station == "14IS065"


# ---------------------------------------------------------------------- #
# 7. 6 审计框架（§6.3）
# ---------------------------------------------------------------------- #


def test_audit_static_sql_passes():
    ok, detail = lmd.audit_static_sql()
    assert ok, detail


def test_audit_static_sql_rejects_lead():
    bad = lmd.EVENT_SELECT_SQL.replace("LAG(", "LEAD(")
    ok, _ = lmd.audit_static_sql(bad)
    assert not ok


def test_audit_static_sql_rejects_month_trunc():
    bad = lmd.EVENT_SELECT_SQL + "\n-- date_trunc('month', t)"
    ok, _ = lmd.audit_static_sql(bad)
    assert not ok


def test_audit_static_sql_has_lag_before_filter():
    # P35：CTE seq 内先 LAG 全车序列，外层再过滤目标站
    sql = lmd.EVENT_SELECT_SQL
    assert "WITH seq AS" in sql and "LAG(" in sql
    assert sql.index("LAG(") < sql.index("WHERE station = ANY")


def test_audit_truncation_consistency():
    rows = [
        _row("13IS065", _dt(2026, 11, 13, 9, 0)),
        _row("13IS065", _dt(2026, 11, 13, 10, 0)),
        _row("13IS065", _dt(2026, 11, 13, 11, 0)),
    ]
    t1, t2 = _dt(2026, 11, 13, 10, 0), _dt(2026, 11, 13, 11, 30)
    ok, detail = lmd.audit_truncation_consistency(rows, t1, t2)
    assert ok, detail


def test_audit_truncation_consistency_requires_order():
    ok, _ = lmd.audit_truncation_consistency([], T_NOW, T_NOW)
    assert not ok                              # t1 >= t2 拒绝


def test_audit_future_perturbation():
    base = [_row("13IS065", _dt(2026, 11, 13, 10, 0))]
    future = [_row("13IS075", _dt(2026, 11, 13, 13, 0))]   # > t_now
    ok, detail = lmd.audit_future_perturbation(base, T_NOW, future)
    assert ok, detail


def test_audit_online_watermark_pass():
    evs = lmd.normalize_rows([_row("13IS065", _dt(2026, 11, 13, 11, 0))], T_NOW)
    ok, _ = lmd.audit_online_watermark(evs, T_NOW, lag_min=30)   # max 11:00 ≤ 11:30
    assert ok


def test_audit_online_watermark_fail():
    evs = lmd.normalize_rows([_row("13IS065", _dt(2026, 11, 13, 11, 50))], T_NOW)
    ok, _ = lmd.audit_online_watermark(evs, T_NOW, lag_min=30)   # max 11:50 > 11:30
    assert not ok


def test_audit_online_watermark_empty():
    ok, _ = lmd.audit_online_watermark([], T_NOW, lag_min=30)
    assert ok


def test_audit_artifact_lineage_missing_fields():
    ok, detail = lmd.audit_artifact_lineage({"version": "v1"})
    assert not ok and "缺字段" in detail


def test_audit_artifact_lineage_in_sample_rejected():
    art = {
        "calibration_window_start": "2026-04-01",
        "calibration_window_end": "2026-08-31",
        "version": "v5", "hash": "abc",
        "replay_t": "2026-08-01",              # end >= replay_t → IN_SAMPLE
    }
    ok, detail = lmd.audit_artifact_lineage(art)
    assert not ok and "IN_SAMPLE" in detail


def test_audit_artifact_lineage_valid():
    art = {
        "calibration_window_start": "2026-04-01",
        "calibration_window_end": "2026-08-31",
        "version": "v5", "hash": "abc",
        "replay_t": "2026-09-01",              # end < replay_t → OOS 合法
    }
    ok, _ = lmd.audit_artifact_lineage(art)
    assert ok


def test_dss_snapshot_hash_stable():
    snap = {"DSS_MODE_SHARE_WINDOW_H": 168, "DSS_FROZEN_AGE_MIN": 10080}
    h1 = lmd.dss_snapshot_hash(snap)
    h2 = lmd.dss_snapshot_hash(dict(reversed(list(snap.items()))))   # 键序无关
    assert h1 == h2


def test_audit_dss_frozen_pass_and_drift():
    snap = {"DSS_MODE_SHARE_WINDOW_H": 168}
    base = lmd.dss_snapshot_hash(snap)
    ok, _ = lmd.audit_dss_frozen(snap, base)
    assert ok
    drifted = {"DSS_MODE_SHARE_WINDOW_H": 240}
    ok2, _ = lmd.audit_dss_frozen(drifted, base)
    assert not ok2                             # 漂移即告警


# ---------------------------------------------------------------------- #
# 8. 计划日历接口（missing=unknown，N5/cc P2-12）
# ---------------------------------------------------------------------- #


def test_calendar_from_rows():
    rows = [(date(2026, 11, 13), 8, 10, 900, 850, "backfill")]
    cal = lmd.calendar_from_rows(rows)
    d = cal[date(2026, 11, 13)]
    assert d.day_hours == 8 and d.mid_hours == 10 and d.source == "backfill"


def test_planned_idle_missing_is_unknown():
    cal = lmd.calendar_from_rows([(date(2026, 11, 13), 8, 10, 900, 850, "file")])
    assert lmd.planned_idle_status(date(2026, 12, 25), cal) == lmd.PLANNED_UNKNOWN


def test_planned_idle_full_rest():
    cal = lmd.calendar_from_rows([(date(2026, 10, 1), None, None, 0, 0, "backfill")])
    assert lmd.planned_idle_status(date(2026, 10, 1), cal) == lmd.PLANNED_IDLE


def test_planned_idle_production():
    cal = lmd.calendar_from_rows([(date(2026, 11, 13), 8, 10, 900, 850, "file")])
    assert lmd.planned_idle_status(date(2026, 11, 13), cal) == lmd.PLANNED_PRODUCTION


def test_planned_idle_one_side_null_is_production():
    # 单侧 NULL（只日班或只中班）≠ 全休 → production
    cal = lmd.calendar_from_rows([(date(2026, 11, 13), 8, None, 400, 380, "file")])
    assert lmd.planned_idle_status(date(2026, 11, 13), cal) == lmd.PLANNED_PRODUCTION


# ---------------------------------------------------------------------- #
# 9. cc 修正口径 fixtures（B2/P1-1；数据冻结，非阈值 artifact）
# ---------------------------------------------------------------------- #


def test_fixture_3line_rework_shares_as_excluded():
    # cc §2.1 修正：3线 4/5/8月 rework_share（事件级剔 AS）
    assert lmd.CC_V5_EXPECTED_LABELS[("L3", "2026-04")]["rework_share"] == 0.8046
    assert lmd.CC_V5_EXPECTED_LABELS[("L3", "2026-05")]["rework_share"] == 0.7482
    assert lmd.CC_V5_EXPECTED_LABELS[("L3", "2026-08")]["rework_share"] == 0.7730


def test_fixture_1line_june_production_rework():
    f = lmd.CC_V5_EXPECTED_LABELS[("L1", "2026-06")]
    assert f["production_share"] == 0.7764
    assert f["rework_share"] == 0.1372


def test_fixture_2line_june_rework_as_excluded():
    assert lmd.CC_V5_EXPECTED_LABELS[("L2", "2026-06")]["rework_share"] == 0.0368


def test_fixture_3line_nov_nonprod():
    # v5.2：3线无生产、有车=非产 → NON_PROD（原 BUFFER_STORAGE 并入 NON_PROD）
    f = lmd.CC_V5_EXPECTED_LABELS[("L3", "2026-11")]
    assert f["rework_share"] == 0.7308
    assert f["line_mode"] == lmd.Mode.NON_PROD


def test_fixture_unit_modes_in_allowed_states():
    # 每个 fixture 的 unit_mode 必须落在该线 PREP 单元允许态内（3线禁 ACTIVE）
    line_unit = {"L1": "U1_PREP", "L2": "U2_PREP", "L3": "U3_PREP"}
    for (line, _month), f in lmd.CC_V5_EXPECTED_LABELS.items():
        if "unit_mode" in f:
            allowed = lmd.UNIT_ALLOWED_STATES[line_unit[line]]
            assert f["unit_mode"] in allowed, f"{line} {f['unit_mode']} 不在允许态"


def test_fixture_no_3line_active():
    for (line, _m), f in lmd.CC_V5_EXPECTED_LABELS.items():
        if line == "L3":
            assert f.get("unit_mode") != lmd.Mode.ACTIVE_PROD
            assert f.get("line_mode") != lmd.Mode.ACTIVE_PROD


def test_fixture_bypass_days():
    assert lmd.CC_V5_BYPASS_DAYS == (date(2026, 9, 28), date(2026, 9, 29), date(2026, 10, 11))


def test_fixture_l1_active_oos_days():
    # B1：10/22~10/26 连续生产日（10/25 无进车）
    assert date(2026, 10, 25) not in lmd.CC_V5_L1_ACTIVE_OOS_DAYS
    assert date(2026, 10, 22) in lmd.CC_V5_L1_ACTIVE_OOS_DAYS
    assert len(lmd.CC_V5_L1_ACTIVE_OOS_DAYS) == 9