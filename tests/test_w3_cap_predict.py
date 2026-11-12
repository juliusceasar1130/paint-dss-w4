# -*- coding: utf-8 -*-
"""W5-P2 票3：predict() 的 M2 Cap 消费（本班可完工 = min(hit, Cap×(stop_cut−t))）。

全离线合成池单测（prior art = test_w3_predictor.py 的合成池 predict 模式 +
FakeConn/FakeCursor 固定行集）。覆盖 5 个场景：
1. 池膨胀（hit 计数 > Cap×工时）→ pred 被钳到 Cap×工时（不超物理上限）；
2. 正常池（hit 计数 < Cap×工时）→ Cap 不绑、pred = a + hit 不变（不误伤）；
3. 工时绑 stop_cut−t（M1 协同：stop_map 钳制 stop_cut 早于 shift.end → 工时下钳 →
   Cap×工时 更小；若工时误绑名义 shift.end−t，钳制值会不同）；
4. cap_map=None → 原逻辑逐字节不变（W4/M1 既有值 + 新字段中性值，向后兼容）；
5. cap_bound 标志正确（钳→True / 不绑→False / 该型无键→不绑且 cap_rate=None）。

Cap 契约（票2 build_cap_baseline）：{(kind, type): (cap_rate, n_hours, source)}；
predict 只解包 [0]（cap_rate），键同 stop_map 的 (shift.kind, shift.type)。
"""
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from spike_w3.common import DSSConfig, Shift
from spike_w3.stream_pipeline import Event, VehiclePool
from test_w3_predictor import (CST, FakeConn, FakeCursor, _feed_pool,
                               _mid_feed_pool, _mid_shift, _mid_stop_map,
                               MID_END, MID_LEARNED_STOP)


@pytest.fixture(autouse=True)
def _pin_legacy_engine(monkeypatch):
    """W4.3d：本文件 = 旧引擎（DUAL_RING=0 + DSS_USE_NET_DELAY=0）行为回归钉死
    （同 test_w3_predictor.py；rem 手算值依赖旧引擎口径）。"""
    monkeypatch.setenv("DSS_DUAL_RING", "0")
    monkeypatch.setenv("DSS_USE_NET_DELAY", "0")


DAY_ATTR = datetime(2026, 9, 8, 4, 45, tzinfo=CST)
DAY_END = datetime(2026, 9, 8, 16, 30, tzinfo=CST)
DAY_T = datetime(2026, 9, 8, 10, 0, 0, tzinfo=CST)     # end−t = 6.5h = 23400s


def _day_shift():
    return Shift(kind="day", day=date(2026, 9, 8), work_start=DAY_ATTR,
                 attr_start=DAY_ATTR, end=DAY_END, type="11h")


def _cap_pool(n: int, rem: float = 1800.0, t: datetime = DAY_T):
    """合成池：n 台产品车全在 14IS260、flag=0、rem=rem 秒（远小于任何 stop_cut−t，
    hit = n 全计）、last=t（新鲜、无 stale）。"""
    pool = VehiclePool()
    for i in range(1, n + 1):
        body = f"78202C{i:04d}"
        pool.ingest(Event(body, "2N54Y-", "01IS205", "0", t - timedelta(hours=12), i * 2 - 1))
        pool.ingest(Event(body, "2N54Y-", "14IS260", "0", t, i * 2))
    return pool


def _cap_tables(rem: float = 1800.0) -> dict:
    """合成表：主分布 P50 = rem（fut_all 空 → 无补偿，rem_of = rem 整值）。"""
    return {
        "rem": {("14IS260", "2N54Y-"): (rem, rem * 1.1, rem * 1.4, 100)},
        "loop_rem": {}, "loop_dur": {}, "takt": {},
        "fut_week": {}, "fut_all": {}, "cohort": {}, "lineprob": {}, "quality": {},
    }


def _cap_map(kind: str, ttype: str, cap_rate: float):
    """票2 契约三元组（cap_rate, n_hours, source）；n_hours/source 不被 predict 解包。"""
    return {(kind, ttype): (cap_rate, 50, "direct")}


def test_cap_pool_inflation_clamps_to_cap_hours():
    """池膨胀：hit=5 车 > Cap×工时 = 0.5×6.5h = 3.25 → pred 被钳到 3.25
    （pred = A + min(hit, Cap×工时) = 30 + 3.25 = 33.25，不超物理上限）。"""
    from spike_w3.predictor import predict

    pool, tables = _cap_pool(5), _cap_tables()
    conn = FakeConn(FakeCursor([[(30,)]]))
    r = predict(conn, pool, _day_shift(), DAY_T, tables, frozenset(),
                DSSConfig(), cap_map=_cap_map("day", "11h", 0.5))
    assert r["A"] == 30 and r["inproc"] == 5
    # hit=5（5 车 rem 1800s 全 ≤ 16:30）；Cap×(stop_cut−t) = 0.5 × 6.5 = 3.25
    assert r["pred"] == pytest.approx(33.25)      # 30 + min(5, 3.25)，非 30 + 5 = 35
    assert r["cap_bound"] is True and r["cap_rate"] == 0.5
    # 明细不变（5 车都在）——Cap 只收窄计数，不改明细（同 M1 stop_cut 语义）
    assert len(r["by_vehicle"]) == 5


def test_cap_normal_pool_not_bound():
    """正常池：hit=5 < Cap×工时 = 1.0×6.5h = 6.5 → Cap 不绑、pred = a + hit = 35
    不变（不误伤物理可达的池）；cap_rate 仍返回生效值（票4 帧显示）。"""
    from spike_w3.predictor import predict

    pool, tables = _cap_pool(5), _cap_tables()
    conn = FakeConn(FakeCursor([[(30,)]]))
    r = predict(conn, pool, _day_shift(), DAY_T, tables, frozenset(),
                DSSConfig(), cap_map=_cap_map("day", "11h", 1.0))
    assert r["pred"] == 35                        # 30 + 5（原逻辑值，无钳制）
    assert r["cap_bound"] is False and r["cap_rate"] == 1.0


def test_cap_hours_bound_to_stop_cut_not_shift_end():
    """M1 协同：工时绑 stop_cut−t，非名义 shift.end−t。
    中班池（_mid_feed_pool）：vA rem 14000s（ETA 01:23 ≤ 学习停工 02:00 计）、
    vB rem 18000s（ETA 02:30 落 02:00–04:00 带，仅名义截止计）、vC rem 23000s（均不计）。
    Cap = 0.2：
    - 提供 stop_map（学习停工 02:00）→ stop_cut−t = 4.5h → Cap×工时 = 0.9 < hit=1
      → pred = 30 + 0.9 = 30.9（若工时误绑名义 end−t = 6.5h，预算 1.3 ≥ 1 不钳 → 31，
      本断言 30.9 钉死工时口径）；
    - 对照臂（同池同 Cap、不传 stop_map）→ stop_cut = 名义 04:00 → hit = 2（vA+vB）、
      工时 6.5h → 预算 1.3 < 2 → pred = 31.3。两臂钳制值差 = 0.4 = 0.2×(6.5−4.5)。"""
    from spike_w3.predictor import predict

    pool, tables, t = _mid_feed_pool()
    shift = _mid_shift()
    cfg = DSSConfig()
    cmap = _cap_map("mid", "11h", 0.2)

    r1 = predict(FakeConn(FakeCursor([[(30,)]])), pool, shift, t, tables,
                 frozenset(), cfg, stop_map=_mid_stop_map(), recent_flow=0,
                 stale=False, cap_map=cmap)
    assert r1["stop_cut"] == MID_LEARNED_STOP     # M1 钳到 02:00（学习默认）
    assert r1["pred"] == pytest.approx(30.9)      # 30 + min(1, 0.2×4.5=0.9)
    assert r1["cap_bound"] is True and r1["cap_rate"] == 0.2

    r2 = predict(FakeConn(FakeCursor([[(30,)]])), pool, shift, t, tables,
                 frozenset(), cfg, cap_map=cmap)
    assert r2["stop_cut"] == MID_END              # 无 stop_map → 名义班末 04:00
    assert r2["pred"] == pytest.approx(31.3)      # 30 + min(2, 0.2×6.5=1.3)
    assert r2["cap_bound"] is True


def test_cap_none_backward_compat_full_dict():
    """cap_map=None（不传）→ 原逻辑逐字节不变：_feed_pool α=1 既有期望值全等
    （prior art = test_predict_alpha1_matches_manual），新字段取中性值
    cap_bound=False / cap_rate=None。"""
    from spike_w3.predictor import predict

    pool, tables, t = _feed_pool()
    shift = _day_shift()
    conn = FakeConn(FakeCursor([[(30,)]]))
    r = predict(conn, pool, shift, t, tables, frozenset(), DSSConfig())
    assert r == {
        "shift_id": "2026-09-08_day",
        "t": t,
        "A": 30,
        "inproc": 4,
        "pred": 32,                               # 30 + (v1 3600✓, v2 25000✗, v4 stale✓)
        "no_eta": 1,
        "stale": 1,
        "by_vehicle": [
            {"body_id": "78202A0001", "station": "14IS260", "flag": "0",
             "body_type": "2N54Y-", "rem_sec": 3600.0, "stale": False,
             "p_contrib": 1, "last_event_ts": "2026-09-08T09:00:00+08:00"},
            {"body_id": "78202A0002", "station": "14IS260", "flag": "0",
             "body_type": "IM186-", "rem_sec": 25000.0, "stale": False,
             "p_contrib": 0, "last_event_ts": "2026-09-08T08:00:00+08:00"},
            {"body_id": "78202A0003", "station": "99IS999", "flag": "0",
             "body_type": "2N54Y-", "rem_sec": None, "stale": False,
             "p_contrib": 0, "last_event_ts": "2026-09-08T07:00:00+08:00"},
            {"body_id": "78202A0004", "station": "14IS260", "flag": "0",
             "body_type": "2N54Y-", "rem_sec": 3600.0, "stale": True,
             "p_contrib": 1, "last_event_ts": "2026-09-08T03:00:00+08:00"},
        ],
        "stop_cut": DAY_END,
        "stop_source": "nominal_end",
        "cap_bound": False,                       # 不钳制（新字段中性值）
        "cap_rate": None,
        "effective_hours": 6.5,                   # W5-P4 票4：无 profile → 自然工时
        "profile_applied": False,                 # 无 profile → 不启用作息掩码
    }


def test_cap_bound_flag_branches():
    """cap_bound 标志四分支：
    - 钳（hit > Cap×工时）→ True，cap_rate = 生效值；
    - 不绑（hit < Cap×工时）→ False，cap_rate 仍返回生效值（票4 帧显示 Cap 值）；
    - 该型无键（cap_map 只有 mid 键、shift 是 day 11h）→ 不钳制、pred = a + hit、
      cap_rate=None（同 cap_map=None 语义，向后兼容）；
    - cap_map=None → False / None（已由上条全等断言钉死，此处再钉一遍标志）。"""
    from spike_w3.predictor import predict

    pool, tables = _cap_pool(5), _cap_tables()
    shift = _day_shift()
    cfg = DSSConfig()

    r1 = predict(FakeConn(FakeCursor([[(30,)]])), pool, shift, DAY_T, tables,
                 frozenset(), cfg, cap_map=_cap_map("day", "11h", 0.5))
    assert r1["cap_bound"] is True and r1["cap_rate"] == 0.5

    r2 = predict(FakeConn(FakeCursor([[(30,)]])), pool, shift, DAY_T, tables,
                 frozenset(), cfg, cap_map=_cap_map("day", "11h", 1.0))
    assert r2["cap_bound"] is False and r2["cap_rate"] == 1.0

    r3 = predict(FakeConn(FakeCursor([[(30,)]])), pool, shift, DAY_T, tables,
                 frozenset(), cfg, cap_map=_cap_map("mid", "8h", 0.5))
    assert r3["pred"] == 35 and r3["cap_bound"] is False and r3["cap_rate"] is None

    r4 = predict(FakeConn(FakeCursor([[(30,)]])), pool, shift, DAY_T, tables,
                 frozenset(), cfg)
    assert r4["cap_bound"] is False and r4["cap_rate"] is None
