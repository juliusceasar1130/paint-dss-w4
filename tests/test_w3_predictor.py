# -*- coding: utf-8 -*-
"""T3.1 滚动预测器（predictor.py）纯逻辑单测（docs/04 §0 冻结接口 + §3 步骤）。

全离线：不连库（a_of/predict 用 FakeConn/FakeCursor 固定行集）；
时区纪律同 T2：全 aware Asia/Shanghai，naive 抛 TypeError。
"""
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from spike_w2 import eta_v2
from spike_w3.common import EXIT_STATIONS, Shift
from spike_w3.stream_pipeline import VehicleState


@pytest.fixture(autouse=True)
def _pin_legacy_engine(monkeypatch):
    """W4.3d：本文件 = 旧引擎（DUAL_RING=0 + DSS_USE_NET_DELAY=0）行为回归钉死；
    统一引擎 rem_of 语义见 tests/test_w4_engine_wiring.py。"""
    monkeypatch.setenv("DSS_DUAL_RING", "0")
    monkeypatch.setenv("DSS_USE_NET_DELAY", "0")

CST = ZoneInfo("Asia/Shanghai")
ALL = eta_v2.ALL
E = int(datetime(2026, 9, 8, 20, 0, 0, tzinfo=CST).timestamp())
BASE = datetime(2026, 9, 8, 20, 0, 0, tzinfo=CST)
ANCHOR = datetime(2026, 9, 8, 21, 30, 0, tzinfo=CST)


def _v(flag="0", station="14IS260", model="2N54Y-", ts=BASE):
    return VehicleState(
        body_type=model, station=station, flag=flag, last_event_ts=ts,
        entry_ts=ts - timedelta(hours=12), exits_seen=0, loop_count=0,
    )


def _tables():
    """合成表（手算基准，行尾 n ≥ MIN_N=30 才可用）：
    - 主分布 (14IS260, 2N54Y-) P50 = 5400s
    - 补偿 fut_all p1=0.10 / p2=0.05；环时长 L1=3600s / L2=1800s
      → flag=0 ETA = E + round(5400 + 0.10·3600 + 0.05·1800) = E + 5850
    - 环分布 flag=1 P50 = 7200s（无补偿）
    """
    return {
        "rem": {("14IS260", "2N54Y-"): (5400.0, 5500.0, 7200.0, 100)},
        "loop_rem": {("14IS260", "1", "2N54Y-"): (7200.0, 7300.0, 9000.0, 100)},
        "loop_dur": {("1", "2N54Y-"): (3600.0, 50), ("2", "2N54Y-"): (1800.0, 50)},
        "takt": {},
        "fut_week": {},
        "fut_all": {("14IS260", "2N54Y-"): (0.10, 0.05, 100)},
        "cohort": {},
        "lineprob": {},
        "quality": {},
    }


def test_rem_of_flag0_flag1_and_none():
    from spike_w3.predictor import rem_of

    tables = _tables()
    # flag=0：主分布 5400 + 补偿 0.10×3600 + 0.05×1800 = 5850s（与 eta_v2 手算一致）
    assert rem_of(_v(flag="0"), ANCHOR, tables, frozenset()) == 5850.0
    # flag=1：环分布 7200s，无补偿
    assert rem_of(_v(flag="1"), ANCHOR, tables, frozenset()) == 7200.0
    # comp_excl（(model, station) 豁免）→ 补偿 = 0
    excl = frozenset({("2N54Y-", "14IS260")})
    assert rem_of(_v(flag="0"), ANCHOR, tables, excl) == 5400.0
    # 站缺行 → None（no-ETA 桶）
    assert rem_of(_v(flag="0", station="99IS999"), ANCHOR, tables, frozenset()) is None
    assert rem_of(_v(flag="1", station="99IS999"), ANCHOR, tables, frozenset()) is None
    # tz 纪律：naive t 抛 TypeError
    try:
        rem_of(_v(flag="0"), ANCHOR.replace(tzinfo=None), tables, frozenset())
        raise AssertionError("naive t 未抛 TypeError")
    except TypeError:
        pass


# ---------- 测试替身（同 T2 模式：记录 (sql, params) 供断言） ----------

class FakeCursor:
    def __init__(self, batches=()):
        self._batches = list(batches)
        self.queries = []

    def execute(self, sql, params=None):
        self.queries.append((sql, params))
        return self

    def fetchall(self):
        return self._batches.pop(0) if self._batches else []


class FakeConn:
    def __init__(self, cursor):
        self._cursor = cursor

    def cursor(self):
        return self._cursor


def _day_shift(attr, end):
    return Shift(kind="day", day=attr.date(), work_start=attr,
                 attr_start=attr, end=end, type="11h")


def _feed_pool():
    """合成池：直喂 5 车（入口 01IS205 → 末站事件）。t = 09-08 10:00，end = 16:30
    （end−t = 23400s）：
    - v1 2N54Y- @14IS260 rem 3600s（正常，计入 pred）
    - v2 IM186- @14IS260 rem 25000s（α=1 超窗；α=1.2 → 20833s 计入）
    - v3 @99IS999（站缺行 → no-ETA）
    - v4 2N54Y- @14IS260 last=t−7h（stale，仍计 pred）
    - v5 88888888888888（非产品假号 → 不入在制集）
    """
    from spike_w3.stream_pipeline import Event, VehiclePool

    t = datetime(2026, 9, 8, 10, 0, 0, tzinfo=CST)
    pool = VehiclePool()
    evs = [
        ("78202A0001", "2N54Y-", "01IS205", t - timedelta(hours=12), 1),
        ("78202A0001", "2N54Y-", "14IS260", t - timedelta(hours=1), 2),
        ("78202A0002", "IM186-", "01IS205", t - timedelta(hours=13), 3),
        ("78202A0002", "IM186-", "14IS260", t - timedelta(hours=2), 4),
        ("78202A0003", "2N54Y-", "01IS205", t - timedelta(hours=14), 5),
        ("78202A0003", "2N54Y-", "99IS999", t - timedelta(hours=3), 6),
        ("78202A0004", "2N54Y-", "01IS205", t - timedelta(hours=19), 7),
        ("78202A0004", "2N54Y-", "14IS260", t - timedelta(hours=7), 8),
        ("88888888888888", "2N54Y-", "01IS205", t - timedelta(hours=15), 9),
        ("88888888888888", "2N54Y-", "14IS260", t - timedelta(hours=4), 10),
    ]
    for body, model, station, ts, rid in evs:
        pool.ingest(Event(body, model, station, "0", ts, rid))
    tables = {
        "rem": {("14IS260", "2N54Y-"): (3600.0, 3700.0, 5000.0, 100),
                ("14IS260", "IM186-"): (25000.0, 26000.0, 30000.0, 100)},
        "loop_rem": {}, "loop_dur": {}, "takt": {},
        "fut_week": {}, "fut_all": {}, "cohort": {}, "lineprob": {}, "quality": {},
    }
    return pool, tables, t


def test_predict_alpha1_matches_manual():
    from spike_w3.common import DSSConfig
    from spike_w3.predictor import predict

    pool, tables, t = _feed_pool()
    shift = _day_shift(datetime(2026, 9, 8, 4, 45, tzinfo=CST),
                       datetime(2026, 9, 8, 16, 30, tzinfo=CST))
    conn = FakeConn(FakeCursor([[ (30,) ], [ (30,) ]]))  # A(t) = 30（两次 predict 各查一次）
    # α=1：pred = 30 + (v1 3600≤23400 ✓, v2 25000>23400 ✗, v4 stale 仍计 ✓) = 32
    r = predict(conn, pool, shift, t, tables, frozenset(), DSSConfig(), alpha=1.0)
    assert r["A"] == 30 and r["inproc"] == 4 and r["pred"] == 32
    assert r["no_eta"] == 1 and r["stale"] == 1
    assert r["shift_id"] == "2026-09-08_day" and r["t"] == t
    # by_vehicle：4 行（假号 88888 不出现）；v3 rem_sec=None 仍在明细；v4 stale 标
    rows = {x["body_id"]: x for x in r["by_vehicle"]}
    assert set(rows) == {"78202A0001", "78202A0002", "78202A0003", "78202A0004"}
    assert rows["78202A0001"]["rem_sec"] == 3600.0 and not rows["78202A0001"]["stale"]
    assert rows["78202A0002"]["rem_sec"] == 25000.0
    assert rows["78202A0003"]["rem_sec"] is None
    assert rows["78202A0004"]["stale"] is True and rows["78202A0004"]["rem_sec"] == 3600.0
    # α=1.2：v2 rem/1.2 = 20833.3 ≤ 23400 计入 → pred = 33
    r2 = predict(conn, pool, shift, t, tables, frozenset(), DSSConfig(), alpha=1.2)
    assert r2["pred"] == 33 and r2["inproc"] == 4  # α 只作用于 rem 比较式，不动 A/inproc


def test_a_of_sql():
    from spike_w3.predictor import a_of

    attr = datetime(2026, 9, 8, 4, 45, tzinfo=CST)
    end = datetime(2026, 9, 8, 16, 30, tzinfo=CST)
    shift = _day_shift(attr, end)
    t = datetime(2026, 9, 8, 9, 45, 0, tzinfo=CST)  # t 整点：闭区间含端原样传入
    cur = FakeCursor([[ (7,) ]])
    n = a_of(FakeConn(cur), shift, t)
    assert n == 7
    sql, params = cur.queries[0]
    # 闭区间 [attr_start, t] 两端含（与 W2 静态 02_replay_shift.py:260 同义；
    # 16:30:00 交接双计构造性一致，外部审低⑤）
    assert '"DATE_EVT" >= %s' in sql and '"DATE_EVT" <= %s' in sql
    # 窗内任一出口事件该车计一次（去重）；仅产品车（非 78202 前缀不计）
    assert 'COUNT(DISTINCT "BODY_ID")' in sql
    assert "LIKE '78202%%'" in sql
    # 4 出口站内联（代码常量非用户输入）；占位符 = 仅 2 个时间边界（= 参数数）
    # 站名是字符串值 → 单引号（Postgres 双引号 = 标识符，会报 column does not exist，
    # 2026-09-25 M9 真库首跑实测炸过）
    for st in EXIT_STATIONS:
        assert f"'{st}'" in sql
        assert f'"{st}"' not in sql
    assert sql.count("%s") == 2 and len(params) == 2
    assert params == (attr, t)  # 原样传入（无截断/无时区变换）
    # naive t 抛 TypeError
    try:
        a_of(FakeConn(FakeCursor([[(0,)]])), shift, t.replace(tzinfo=None))
        raise AssertionError("naive t 未抛 TypeError")
    except TypeError:
        pass


def test_predict_tz_and_edge():
    from spike_w3.common import DSSConfig
    from spike_w3.predictor import predict
    from spike_w3.stream_pipeline import VehiclePool

    pool, tables, t = _feed_pool()
    attr = datetime(2026, 9, 8, 4, 45, tzinfo=CST)
    end = datetime(2026, 9, 8, 16, 30, tzinfo=CST)
    shift = _day_shift(attr, end)
    cfg = DSSConfig()

    # naive t → TypeError
    try:
        predict(FakeConn(FakeCursor([[(30,)]])), pool, shift, t.replace(tzinfo=None),
                tables, frozenset(), cfg)
        raise AssertionError("naive t 未抛 TypeError")
    except TypeError:
        pass

    # 空池 → A-only（无在制、无 no-ETA/stale 明细）
    r = predict(FakeConn(FakeCursor([[(30,)]])), VehiclePool(), shift, t,
                tables, frozenset(), cfg)
    assert r["A"] == 30 and r["inproc"] == 0 and r["pred"] == 30
    assert r["no_eta"] == 0 and r["stale"] == 0 and r["by_vehicle"] == []

    # t = end（全量）：无剩余时间可命中 → pred = A(end)，不抛错
    r = predict(FakeConn(FakeCursor([[(41,)]])), pool, shift, end,
                tables, frozenset(), cfg)
    assert r["A"] == 41 and r["pred"] == 41

    # t < attr_start（无意义输入）→ ValueError
    try:
        predict(FakeConn(FakeCursor([[(30,)]])), pool, shift, attr - timedelta(hours=1),
                tables, frozenset(), cfg)
        raise AssertionError("t < attr_start 未抛 ValueError")
    except ValueError:
        pass


# ---------- M1 停工钳制：predict() 收 stop_map/recent_flow，rem/α 比较式换 stop_cut ----------

MID_ANCHOR = datetime(2026, 9, 8, 21, 30, 0, tzinfo=CST)   # 中班 G2 锚点
MID_LEARNED_STOP = datetime(2026, 9, 9, 2, 0, 0, tzinfo=CST)  # 学习停工 02:00（次日）
MID_END = datetime(2026, 9, 9, 4, 0, 0, tzinfo=CST)        # 名义班末 04:00


def _mid_shift():
    return Shift(kind="mid", day=date(2026, 9, 8), work_start=MID_ANCHOR,
                 attr_start=MID_ANCHOR, end=MID_END, type="11h")


def _mid_stop_map():
    """学习停工时刻表（票1/票2 共享契约五元组）：
    (stop_sec, n, source, recent_p99_sec, is_drift)。
    stop_sec = 02:00 − 21:30 = 4h30 = 16200s → learned_stop = 02:00 次日。"""
    return {("mid", "11h"): (16200.0, 50, "direct", 16200.0, False)}


def _mid_feed_pool():
    """合成中班池（锚点 21:30，3 产品车全在 14IS260、flag=0、last=t 全新鲜）：
    - vA 2N54Y- rem 14000s → ETA 01:23（≤ 学习停工 02:00，两种截止都计）
    - vB IM186-  rem 18000s → ETA 02:30（落 02:00–04:00 带，仅名义截止计）
    - vC 2N54Z-  rem 23000s → ETA 03:53（落 02:00–04:00 带，仅名义截止计）
    无 no-ETA、无 stale（last=t）。"""
    from spike_w3.stream_pipeline import Event, VehiclePool

    t = MID_ANCHOR
    pool = VehiclePool()
    evs = [
        ("78202B0001", "2N54Y-", "01IS205", t - timedelta(hours=12), 1),
        ("78202B0001", "2N54Y-", "14IS260", t, 2),
        ("78202B0002", "IM186-", "01IS205", t - timedelta(hours=13), 3),
        ("78202B0002", "IM186-", "14IS260", t, 4),
        ("78202B0003", "2N54Z-", "01IS205", t - timedelta(hours=14), 5),
        ("78202B0003", "2N54Z-", "14IS260", t, 6),
    ]
    for body, model, station, ts, rid in evs:
        pool.ingest(Event(body, model, station, "0", ts, rid))
    tables = {
        "rem": {("14IS260", "2N54Y-"): (14000.0, 15000.0, 20000.0, 100),
                ("14IS260", "IM186-"): (18000.0, 19000.0, 24000.0, 100),
                ("14IS260", "2N54Z-"): (23000.0, 24000.0, 29000.0, 100)},
        "loop_rem": {}, "loop_dur": {}, "takt": {},
        "fut_week": {}, "fut_all": {}, "cohort": {}, "lineprob": {}, "quality": {},
    }
    return pool, tables, t


def test_predict_stop_cut_backward_compat():
    """stop_map=None（不传）→ 原逻辑 shift.end，W4 行为不变：
    3 车全计（vB/vC 的 02:00–04:00 带 ETA 也计）；返回值带 stop_cut=shift.end +
    stop_source="nominal_end"（未钳制）。"""
    from spike_w3.common import DSSConfig
    from spike_w3.predictor import predict

    pool, tables, t = _mid_feed_pool()
    shift = _mid_shift()
    r = predict(FakeConn(FakeCursor([[(30,)]])), pool, shift, t,
                tables, frozenset(), DSSConfig())
    assert r["pred"] == 33 and r["inproc"] == 3  # 30 + 3（含 vB/vC 02:00–04:00 带）
    assert r["stop_cut"] == MID_END              # 未钳制 = 名义班末
    assert r["stop_source"] == "nominal_end"


def test_predict_stop_cut_clamps_inband():
    """提供 stop_map → 学习停工 02:00 钳制：落 02:00–04:00 带的 vB/vC 被剔除，
    pred 从 33 收窄到 31（只剩 vA ≤02:00）；stop_cut=02:00、stop_source=learned_default。
    by_vehicle 明细不变（3 车都在，计数收窄只作用于 pred）。"""
    from spike_w3.common import DSSConfig
    from spike_w3.predictor import predict

    pool, tables, t = _mid_feed_pool()
    shift = _mid_shift()
    r = predict(FakeConn(FakeCursor([[(30,)]])), pool, shift, t,
                tables, frozenset(), DSSConfig(),
                stop_map=_mid_stop_map(), recent_flow=0, stale=False)
    assert r["pred"] == 31 and r["inproc"] == 3  # 30 + 1（vB/vC 剔除）
    assert r["stop_cut"] == MID_LEARNED_STOP
    assert r["stop_source"] == "learned_default"
    # 明细 3 车都在、无 stale（last=t）；剔除仅收窄计数，不改明细
    rows = {x["body_id"]: x for x in r["by_vehicle"]}
    assert set(rows) == {"78202B0001", "78202B0002", "78202B0003"}
    assert all(not x["stale"] for x in rows.values())
    # A 分母与计划目标不变（stop_map 只换比较式上限，不动 A）
    assert r["A"] == 30


def test_predict_stop_cut_override_pf_stale():
    """四态中三态走 predict()（t=02:30 已过学习停工 02:00）：
    - 追赶夜（recent_flow>0 非 STALE）→ 覆盖延长名义 04:00，realtime_override；
    - PF 夜（无流水）→ 不覆盖，回退学习停工 02:00，learned_default；
    - STALE（guard 冻结）→ 冻结覆盖，回退学习停工 02:00，learned_default。
    t=02:30 时 3 车 ETA 全 >04:00，pred 恒 = A，只验 stop_cut/stop_source。"""
    from spike_w3.common import DSSConfig
    from spike_w3.predictor import predict

    pool, tables, _ = _mid_feed_pool()
    shift = _mid_shift()
    t = datetime(2026, 9, 9, 2, 30, 0, tzinfo=CST)  # 02:30 > 学习停工 02:00
    cfg = DSSConfig()
    smap = _mid_stop_map()

    r1 = predict(FakeConn(FakeCursor([[(30,)]])), pool, shift, t,
                 tables, frozenset(), cfg, stop_map=smap, recent_flow=5, stale=False)
    assert r1["stop_cut"] == MID_END and r1["stop_source"] == "realtime_override"

    r2 = predict(FakeConn(FakeCursor([[(30,)]])), pool, shift, t,
                 tables, frozenset(), cfg, stop_map=smap, recent_flow=0, stale=False)
    assert r2["stop_cut"] == MID_LEARNED_STOP and r2["stop_source"] == "learned_default"

    r3 = predict(FakeConn(FakeCursor([[(30,)]])), pool, shift, t,
                 tables, frozenset(), cfg, stop_map=smap, recent_flow=5, stale=True)
    assert r3["stop_cut"] == MID_LEARNED_STOP and r3["stop_source"] == "learned_default"

    for r in (r1, r2, r3):
        assert r["pred"] == 30  # 02:30 时 3 车 ETA 全 >04:00，pred = A（分母不变）


def test_predict_stop_cut_day_guard():
    """日班硬守卫走 predict()：日班即使提供中班组 stop_map 也不钳制，
    stop_cut=日班 shift.end、stop_source=nominal_end、pred 不变（W4 既有值）。"""
    from spike_w3.common import DSSConfig
    from spike_w3.predictor import predict

    pool, tables, t = _feed_pool()  # 日班池（_feed_pool）
    shift = _day_shift(datetime(2026, 9, 8, 4, 45, tzinfo=CST),
                       datetime(2026, 9, 8, 16, 30, tzinfo=CST))
    r = predict(FakeConn(FakeCursor([[(30,)]])), pool, shift, t,
                tables, frozenset(), DSSConfig(),
                stop_map=_mid_stop_map(), recent_flow=5, stale=False)
    assert r["pred"] == 32  # 日班 W4 既有值不变（α=1：v1+v4 计入）
    assert r["stop_cut"] == datetime(2026, 9, 8, 16, 30, tzinfo=CST)
    assert r["stop_source"] == "nominal_end"
