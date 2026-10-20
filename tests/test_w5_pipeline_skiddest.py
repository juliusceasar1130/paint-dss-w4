# -*- coding: utf-8 -*-
"""W5 第3层 Phase 1 skiddest 全链路贯通单测（TDD RED；规格 = docs/27 §P1 + BM 票2 验收标准）。

Event +1 字段 skiddest（4 处装载 SQL 同步，末列 DATE_EVT 之后）/
VehicleState +1 字段（skiddest 随车，逐事件刷新无锁存，纯观测零状态机扰动）/
切片铁律 SUBSTRING("MDS_DATA" FROM 209 FOR 5)（1-based 5 位，严禁 4 位截断）/
replay_car 两分支取最新事件值 / 无归一化（原始 5 字符透传，哨兵判定归 Phase 3 消费点）。
S8 矩阵：① Event 缺省+原值透传 ② VehicleState 缺省 ③ 4 SQL 子句+列序 ④ 行映射+位置参数
⑤ 三刷新路径无锁存 ⑥ replay_car 两分支 ⑦ 状态机零扰动 ⑧ 迟到重算/bootstrap 路径可达。
"""
from dataclasses import asdict
from datetime import datetime
from zoneinfo import ZoneInfo

from spike_w3 import stream_pipeline as sp
from spike_w3.stream_pipeline import Event, VehiclePool, VehicleState

TZ = ZoneInfo("Asia/Shanghai")


def T(h, m=0):
    return datetime(2026, 10, 12, h, m, tzinfo=TZ)


def E(body_id, station, flag, ts, row_id=0, body_type="78202A-", skiddest=""):
    return Event(body_id, body_type, station, flag, ts, row_id, skiddest=skiddest)


# 站常量（与 spike_w1/common + spike_w2/eta_v2 一致）
ENTRY = "01IS205"          # 入口站
EXIT = "K3IS140"           # 出站站
POST_EXIT = "09IS360"      # 出站延续站
S1, S2, S3 = "10IS255", "15IS065", "17IS305"  # 普通过站 / 17IS305 = 烘房出口
GW = "25IS110"             # 25IS 出环网关


# ---------- S8-①/② 契约字段 ----------

def test_event_skiddest_default_and_raw_passthrough():
    ev = E("B", S1, "0", T(10))
    assert ev.skiddest == ""              # 缺省 ""
    ev2 = E("B", S1, "0", T(10), skiddest="13025")
    assert ev2.skiddest == "13025"        # 原值透传
    ev3 = E("B", S1, "0", T(10), skiddest="-----")
    assert ev3.skiddest == "-----"        # 哨兵原样透传，无归一化
    ev4 = E("B", S1, "0", T(10), skiddest="00000")
    assert ev4.skiddest == "00000"


def test_vehiclestate_skiddest_default():
    st = VehicleState(body_type="78202A-", station=ENTRY, flag="0",
                      last_event_ts=T(10), entry_ts=T(10), exits_seen=0, loop_count=0)
    assert st.skiddest == ""


# ---------- S8-④ 位置参数不错位 ----------

def test_event_positional_construction_no_shift():
    ev6 = Event("B", "78202A-", S1, "0", T(10), 1)          # 6 位置参数（旧构造）
    assert ev6.flag_137 == "0" and ev6.skiddest == ""
    ev7 = Event("B", "78202A-", S1, "0", T(10), 1, "1")     # 第 7 位 = flag_137
    assert ev7.flag_137 == "1" and ev7.skiddest == ""
    ev8 = Event("B", "78202A-", S1, "0", T(10), 1, "1", "13025")  # 第 8 位 = skiddest
    assert ev8.flag_137 == "1" and ev8.skiddest == "13025"


def test_vehiclestate_positional_construction_no_shift():
    st8 = VehicleState("78202A-", S1, "0", T(10), T(9), 0, 0, False, "1", False)
    assert st8.flag_137 == "1" and st8.loop_exited is False and st8.skiddest == ""
    st9 = VehicleState("78202A-", S1, "0", T(10), T(9), 0, 0, False, "1", False, "14130")
    assert st9.skiddest == "14130"


# ---------- S8-③ 4 SQL 子句 + 列序（skiddest 末列，DATE_EVT 留 index 6） ----------

def test_4_sqls_carry_skiddest_after_date_evt():
    for sql in (sp._CONSUME_SQL, sp._CAR_LOG_SQL, sp._RECONCILE_SQL, sp._BOOTSTRAP_SQL):
        assert 'SUBSTRING("MDS_DATA" FROM 139 FOR 1)' in sql    # 既有 139 位不动
        assert 'SUBSTRING("MDS_DATA" FROM 137 FOR 1)' in sql    # 既有 137 位不动
        assert 'SUBSTRING("MDS_DATA" FROM 209 FOR 5)' in sql    # W5.3a 新增 5 位切片
        # 列序铁律：DATE_EVT 在 skiddest 之前（DATE_EVT 留 index 6，排序键零改动）
        assert sql.index('"DATE_EVT"') < sql.index("FROM 209 FOR 5")


# ---------- S8-④ 行映射 index 7 ----------

def test_row_to_event_maps_skiddest_from_index_7():
    row = (1, "78202A0301", "78202A-", S1, "0", "0", T(10), "13025")
    ev = sp._row_to_event(row)
    assert ev.row_id == 1 and ev.body_id == "78202A0301"
    assert ev.flag == "0" and ev.flag_137 == "0"
    assert ev.ts == T(10)                 # DATE_EVT 仍 index 6
    assert ev.skiddest == "13025"         # index 7
    row2 = (2, "78202A0302", "78202A-", S1, "0", "0", T(11), "-----")
    assert sp._row_to_event(row2).skiddest == "-----"  # 哨兵原值透传


# ---------- S8-⑤ 新收养 + 三刷新路径无锁存 ----------

def test_new_adoption_writes_skiddest():
    p = VehiclePool()
    B = "78202A0301"
    p.ingest(E(B, ENTRY, "0", T(8), skiddest="13025"))
    assert p.snapshot()[B].skiddest == "13025"


def test_r4_midstream_adoption_writes_skiddest():
    p = VehiclePool()
    B = "78202A0301"
    p.ingest(E(B, S1, "0", T(8), skiddest="17001"))       # 非入口站中途收养
    assert p.snapshot()[B].skiddest == "17001"


def test_in_pool_r1_same_station_refreshes():
    p = VehiclePool()
    B = "78202A0301"
    p.ingest(E(B, ENTRY, "0", T(8), skiddest="13025"))
    p.ingest(E(B, ENTRY, "0", T(9), skiddest="14130"))    # R1 连续同站幂等
    st = p.snapshot()[B]
    assert st.skiddest == "14130"                          # 刷新，不锁存旧值
    assert st.station == ENTRY


def test_in_pool_r3_entry_new_cycle_refreshes():
    p = VehiclePool()
    B = "78202A0301"
    p.ingest(E(B, ENTRY, "0", T(8), skiddest="13025"))
    p.ingest(E(B, S1, "1", T(9), skiddest="14130"))
    p.ingest(E(B, ENTRY, "1", T(10), skiddest="15025"))   # R3 泛化：再过入口站 = 新周期
    st = p.snapshot()[B]
    assert st.skiddest == "15025"
    assert st.loop_count == 0                              # 新周期重置（零扰动旁证）


def test_in_pool_normal_transit_refreshes():
    p = VehiclePool()
    B = "78202A0301"
    p.ingest(E(B, ENTRY, "0", T(8), skiddest="13025"))
    p.ingest(E(B, S1, "0", T(9), skiddest="14130"))
    p.ingest(E(B, S2, "0", T(10), skiddest="16001"))
    assert p.snapshot()[B].skiddest == "16001"


def test_exit_removal_branch_needs_no_write():
    p = VehiclePool()
    B = "78202A0301"
    p.ingest(E(B, ENTRY, "0", T(8), skiddest="13025"))
    p.ingest(E(B, EXIT, "0", T(12), skiddest="99999"))    # 出站移除（分支不写 skiddest）
    assert B not in p.snapshot()


def test_post_exit_removal_branch_needs_no_write():
    p = VehiclePool()
    B = "78202A0301"
    p.ingest(E(B, ENTRY, "0", T(8), skiddest="13025"))
    p.ingest(E(B, S1, "0", T(9)))
    p.ingest(E(B, POST_EXIT, "0", T(12), skiddest="99999"))  # 在池过出站延续站移除
    assert B not in p.snapshot()


# ---------- S8-⑥ replay_car 两分支 ----------

def test_replay_car_new_adoption_takes_last_event_value():
    p = VehiclePool()
    B = "78202A0301"
    events = [E(B, ENTRY, "0", T(8), row_id=1, skiddest="13025"),
              E(B, S1, "0", T(9), row_id=2, skiddest="14130")]
    p.replay_car(B, events)
    st = p.snapshot()[B]
    assert st.station == S1
    assert st.skiddest == "14130"                          # 取最新事件值


def test_replay_car_in_pool_update_takes_last_event_value():
    p = VehiclePool()
    B = "78202A0301"
    p.ingest(E(B, ENTRY, "0", T(7)))
    events = [E(B, ENTRY, "0", T(8), row_id=1, skiddest="13025"),
              E(B, S1, "0", T(9), row_id=2, skiddest="14130"),
              E(B, S2, "0", T(10), row_id=3, skiddest="15025")]
    p.replay_car(B, events)
    st = p.snapshot()[B]
    assert st.station == S2
    assert st.skiddest == "15025"                          # 在池更新 = 重算切片最新事件值


def test_replay_car_exit_removal():
    p = VehiclePool()
    B = "78202A0301"
    p.ingest(E(B, ENTRY, "0", T(7)))
    events = [E(B, ENTRY, "0", T(8), row_id=1),
              E(B, EXIT, "0", T(12), row_id=2, skiddest="99999")]
    p.replay_car(B, events)
    assert B not in p.snapshot()


def test_replay_car_defensive_removal():
    """已出站车（exits>0）+ 切片内非入口站被动态锁拒绝 → 在池车防御性移除，不写 skiddest。"""
    p = VehiclePool()
    B = "78202A0301"
    p.ingest(E(B, ENTRY, "0", T(7)))
    p.ingest(E(B, EXIT, "0", T(8)))                        # 出站（exits=1）
    p.ingest(E(B, ENTRY, "0", T(9), skiddest="13025"))     # 返线再收养（exits_seen=1）
    events = [E(B, S1, "0", T(10), row_id=1, skiddest="14130")]  # 非入口站被锁拒绝
    p.replay_car(B, events)
    assert B not in p.snapshot()


# ---------- S8-⑦ 状态机零扰动（纯观测断言） ----------

def _drive(pool, B, skiddests):
    """同一轨迹走一遍：入口→普通过站→烘房出口→出环网关→同站重复→入口新周期→普通过站→无效flag。"""
    ts_h = [8, 9, 10, 11, 11, 12, 13, 14]
    traj = [(ENTRY, "0"), (S1, "0"), (S3, "1"), (GW, "1"), (GW, "1"),
            (ENTRY, "1"), (S2, "0"), (S1, "-")]
    for (station, flag), h, sd in zip(traj, ts_h, skiddests):
        pool.ingest(E(B, station, flag, T(h), row_id=h, skiddest=sd))
    return pool


def test_zero_state_machine_perturbation():
    B = "78202A0301"
    p_with = VehiclePool()
    p_without = VehiclePool()
    sds = ["13025", "14130", "15025", "16001", "17001", "18001", "22410", "-----"]
    _drive(p_with, B, sds)
    _drive(p_without, B, [""] * len(sds))
    st_w = p_with.snapshot()[B]
    st_o = p_without.snapshot()[B]
    # 除 skiddest 外所有状态机字段逐位一致
    dw = {k: v for k, v in asdict(st_w).items() if k != "skiddest"}
    do = {k: v for k, v in asdict(st_o).items() if k != "skiddest"}
    assert dw == do
    # 审计计数同样零扰动
    assert p_with.audit["exits"] == p_without.audit["exits"]
    assert p_with.audit["same_station_dups"] == p_without.audit["same_station_dups"]
    assert p_with.audit["invalid_flags"] == p_without.audit["invalid_flags"]
    # 轨迹确实覆盖过 passed_oven / loop_exited / R1 / R3 路径（防假绿）
    assert st_w.passed_oven is True
    assert st_w.loop_exited is False   # R3 新周期重置（入口站再过）——状态机语义，零扰动比对已覆盖
    assert p_with.audit["same_station_dups"][B] == 1
    assert p_with.audit["invalid_flags"][B] == 1
    assert st_w.station == S1


# ---------- S8-⑧ 迟到重算 / bootstrap 路径字段可达 ----------

def test_late_recompute_path_field_reachable():
    """按车日志重算路径（_replay_late 的 replay_car 消费）：skiddest 经 _row_to_event 可达。"""
    p = VehiclePool()
    B = "78202A0301"
    rows = [(1, B, "78202A-", ENTRY, "0", "0", T(8), "13025"),
            (2, B, "78202A-", S1, "0", "0", T(9), "14130")]
    events = [sp._row_to_event(r) for r in rows]
    p.replay_car(B, events)
    assert p.snapshot()[B].skiddest == "14130"


def test_bootstrap_sql_variant_covers_field():
    """bootstrap 装载 SQL 变体（与 consume/按车日志/reconcile 同一 _row_to_event 消费）已含子句。"""
    assert 'SUBSTRING("MDS_DATA" FROM 209 FOR 5)' in sp._BOOTSTRAP_SQL
    ev = sp._row_to_event((99, "78202A0399", "78202A-", ENTRY, "0", "0", T(6), "24390"))
    assert ev.skiddest == "24390"
