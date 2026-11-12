# -*- coding: utf-8 -*-
"""工单B Phase2 消费接线（H-1/p_contrib 统一出口）单测（2026-11-12）。

契约（scratch/herdr_brief_qoder_consumption_wiring.md）：
- predict() 计数循环每车算 p_contrib∈[0,1]（seg/上游/二值统一出口），塞进 by_vehicle
  （新增 p_contrib + last_event_ts）；hit=Σp_contrib。
- 路由按车当前 v.station（全事件流）：SEG38→seg；非 SEG38→上游（互斥不双计，Phase2 §9.1：
  上游事件流排除 SEG38，锚点时物理在 seg38 的车 last_st=最后上游站，须用全流 v.station 路由）。
- 门控零漂移：DSS_UPSTREAM_SURVIVAL_ENABLED 默认 0 + 表缺失/空 → 上游车落回原 rem 二值（逐位零 diff）。
- alert_engine._split_pool：use_p_contrib=True → hit=Σp_contrib（机制无关，同帧差≈0，F1/F3）；
  day_total use_p_contrib=False（保守二值，F2：15h 视野不接 5h 生存表，否则 searchsorted→p≈1 整日高估）。
- 新方法 plan_anchor 帧不消费计数（零回归，由 plan_anchor 早返回保证，本文件不重复钉）。

红线：开关默认 0；学表只读 dss.dim_upstream_survival；不碰冻结基线。
全离线合成池（prior art = test_w3_seg_survival_wiring.py 的 FakeConn/FakeCursor + 合成池模式）。
"""
from datetime import timedelta

import pytest

from spike_w3.common import DSSConfig, SEG_SURVIVAL_STATIONS_38
from spike_w3.predictor import predict, upstream_survival_p
from spike_w3.stream_pipeline import Event, VehiclePool
from test_w3_phase4_predict import CST, DAY_T, FakeConn, FakeCursor, _day_shift, _tables


def _pin_legacy(monkeypatch):
    monkeypatch.setenv("DSS_DUAL_RING", "0")
    monkeypatch.setenv("DSS_USE_NET_DELAY", "0")


UP_ST = "14IS260"     # 主线站（非 SEG38）= 上游
SEG_ST = "35IS025"    # 收尾段站（SEG38）


def _up_pool(stations_types, t=DAY_T):
    """合成池：每 (station, body_type) 一台产品车，flag=0、last=t（gap=0 → 0-15m 桶）。"""
    pool = VehiclePool()
    i = 0
    for st, bt in stations_types:
        i += 1
        body = f"78202C{i:04d}"
        pool.ingest(Event(body, "2N54Y-", "01IS205", "0", t - timedelta(hours=12), i * 2 - 1))
        pool.ingest(Event(body, "2N54Y-", st, "0", t, i * 2))
        pool._vehicles[body].body_type = bt
    return pool


def _up_table(p_le, p_gt, st=UP_ST, kind="day", gb="0-15m", n=None):
    """生存表行：p_le 个 rem≤预算(23400s)、p_gt 个右删失哨兵 10^18（恒>任何 budget）。
    n 缺省 = p_le+p_gt。"""
    rem_s = sorted([1000] * p_le + [10**18] * p_gt)
    return {(st, kind, gb): (n if n is not None else p_le + p_gt, rem_s)}


# ---------- 门控零漂移：开关关 / 表空 → 逐位零 diff ----------

def test_upstream_off_zero_diff_with_table_present(monkeypatch):
    """G1：开关关 + 表在 → 输出与无表逐位一致（上游车仍走原 rem 二值；14IS260 rem 3600≤预算 → hit=1）。"""
    _pin_legacy(monkeypatch)
    pool = _up_pool([(UP_ST, "2N54Y-")])
    tables_with = _tables({"2N54Y-": 3600})
    tables_with["upstream_survival"] = _up_table(60, 40)
    tables_without = _tables({"2N54Y-": 3600})  # 无 upstream_survival 键
    r_off = predict(FakeConn(FakeCursor([[(0,)]])), pool, _day_shift(), DAY_T,
                    tables_with, frozenset(), DSSConfig())
    r_ref = predict(FakeConn(FakeCursor([[(0,)]])), pool, _day_shift(), DAY_T,
                    tables_without, frozenset(), DSSConfig())
    assert r_off == r_ref, "开关关 + 表在必须与无表逐位零 diff（G1）"
    assert r_off["pred"] == 1.0 and r_off["by_vehicle"][0]["p_contrib"] == 1


def test_upstream_empty_table_falls_back(monkeypatch):
    """开关开 + 表空（缺表装载 → {}）→ 落回原 rem 二值零漂移（防御性补全契约）。"""
    _pin_legacy(monkeypatch)
    pool = _up_pool([(UP_ST, "2N54Y-")])
    tables = _tables({"2N54Y-": 3600})
    tables["upstream_survival"] = {}
    r = predict(FakeConn(FakeCursor([[(0,)]])), pool, _day_shift(), DAY_T,
                tables, frozenset(), DSSConfig(upstream_survival_enabled=1))
    assert r["pred"] == 1.0  # 表空守卫 False → 原 rem 二值：3600≤23400 → hit=1


# ---------- 上游软计数生效 ----------

def test_upstream_on_consumes_survival_p(monkeypatch):
    """开关开 + 表在 → 上游车走 gap 生存表软计数（60/100 ≤ 预算 → hit=0.6，非二值 1）。"""
    _pin_legacy(monkeypatch)
    pool = _up_pool([(UP_ST, "2N54Y-")])
    tables = _tables({"2N54Y-": 3600})  # rem 行会命中（若误走二值 hit 会是 1.0）
    tables["upstream_survival"] = _up_table(60, 40)
    r = predict(FakeConn(FakeCursor([[(0,)]])), pool, _day_shift(), DAY_T,
                tables, frozenset(), DSSConfig(upstream_survival_enabled=1))
    # stop 口径预算 = stop_cut(16:30) − t(10:00) = 6.5h = 23400s；p = 60/100 = 0.6
    assert r["pred"] == pytest.approx(0.6)
    assert r["no_eta"] == 0 and r["inproc"] == 1
    assert r["by_vehicle"][0]["p_contrib"] == pytest.approx(0.6)
    assert r["by_vehicle"][0]["station"] == UP_ST


def test_upstream_dead_car_not_counted(monkeypatch):
    """整池语义：gap=130h 的上游死车（池内，未 dead_sweep）→ p=0，pred=A，不进 no_eta。"""
    _pin_legacy(monkeypatch)
    pool = _up_pool([(UP_ST, "2N54Y-")])
    body = "78202C0001"
    pool._vehicles[body].last_event_ts = DAY_T - timedelta(hours=130)  # gap≥120h 死车线
    tables = _tables({"2N54Y-": 3600})
    tables["upstream_survival"] = _up_table(100, 0)
    r = predict(FakeConn(FakeCursor([[(0,)]])), pool, _day_shift(), DAY_T,
                tables, frozenset(), DSSConfig(upstream_survival_enabled=1))
    assert r["pred"] == 0.0 and r["no_eta"] == 0


# ---------- 路由边界：seg / 上游互斥不双计（Phase2 §9.1） ----------

def test_seg_station_not_routed_to_upstream(monkeypatch):
    """SEG38 站车即使上游开关开 + 上游表含该站行，也不走上游分支（v.station in SEG38 排除）。
    seg 开关关 → 落回原 rem 二值（35IS025 rem 3600≤预算 → hit=1，非上游 p=0.6）。"""
    _pin_legacy(monkeypatch)
    assert SEG_ST in SEG_SURVIVAL_STATIONS_38
    pool = _up_pool([(SEG_ST, "2N54Y-")])
    tables = _tables({"2N54Y-": 3600})
    tables["rem"][("35IS025", "2N54Y-")] = (3600.0, 4000.0, 5000.0, 100)  # seg 站给 rem 行
    tables["upstream_survival"] = _up_table(60, 40, st=SEG_ST)  # 上游表故意含 seg 站行
    r = predict(FakeConn(FakeCursor([[(0,)]])), pool, _day_shift(), DAY_T,
                tables, frozenset(), DSSConfig(upstream_survival_enabled=1))
    assert r["pred"] == 1.0, "SEG38 站车不得走上游分支（互斥路由），应落回二值"


def test_seg_and_upstream_both_on_no_double_count(monkeypatch):
    """seg + 上游同开：seg 站车走 seg p、上游站车走 upstream p，同车只计一次（pred=0.6+0.3=0.9）。"""
    _pin_legacy(monkeypatch)
    pool = _up_pool([(SEG_ST, "2N54Y-"), (UP_ST, "2N54Y-")])
    tables = _tables({"2N54Y-": 3600})
    tables["seg_survival"] = _up_table(60, 40, st=SEG_ST)        # seg p=0.6
    tables["upstream_survival"] = _up_table(30, 70, st=UP_ST)    # upstream p=0.3
    r = predict(FakeConn(FakeCursor([[(0,)]])), pool, _day_shift(), DAY_T,
                tables, frozenset(),
                DSSConfig(seg_survival_enabled=1, upstream_survival_enabled=1))
    assert r["inproc"] == 2
    assert r["pred"] == pytest.approx(0.9), "seg/上游互斥，同车只计一次（双计会≠0.9）"
    pc = {v["station"]: v["p_contrib"] for v in r["by_vehicle"]}
    assert pc[SEG_ST] == pytest.approx(0.6) and pc[UP_ST] == pytest.approx(0.3)


# ---------- p_contrib 路由：二值 / no_eta + by_vehicle 新字段 ----------

def test_binary_and_no_eta_p_contrib(monkeypatch):
    """二值命中 p_contrib=1 / 二值未命中 p_contrib=0 / no_eta p_contrib=0；
    by_vehicle 带 p_contrib + last_event_ts（ISO 字符串，JSON 安全）。"""
    _pin_legacy(monkeypatch)
    # v1 rem 3600≤预算 → 1；v2 rem 25000>预算 → 0；v3 站缺行 → no_eta=0
    pool = VehiclePool()
    evs = [
        ("78202C0001", "2N54Y-", UP_ST, DAY_T - timedelta(hours=1)),
        ("78202C0002", "IM186-", UP_ST, DAY_T - timedelta(hours=2)),
        ("78202C0003", "2N54Y-", "99IS999", DAY_T - timedelta(hours=3)),
    ]
    for i, (body, bt, st, ts) in enumerate(evs, 1):
        pool.ingest(Event(body, "2N54Y-", "01IS205", "0", DAY_T - timedelta(hours=12), i * 2 - 1))
        pool.ingest(Event(body, "2N54Y-", st, "0", ts, i * 2))
        pool._vehicles[body].body_type = bt
    tables = {"rem": {(UP_ST, "2N54Y-"): (3600.0, 3700.0, 5000.0, 100),
                      (UP_ST, "IM186-"): (25000.0, 26000.0, 30000.0, 100)},
              "loop_rem": {}, "loop_dur": {}, "takt": {},
              "fut_week": {}, "fut_all": {}, "cohort": {}, "lineprob": {}, "quality": {}}
    r = predict(FakeConn(FakeCursor([[(0,)]])), pool, _day_shift(), DAY_T,
                tables, frozenset(), DSSConfig())
    assert r["pred"] == 1 and r["no_eta"] == 1
    rows = {v["body_id"]: v for v in r["by_vehicle"]}
    assert rows["78202C0001"]["p_contrib"] == 1
    assert rows["78202C0002"]["p_contrib"] == 0
    assert rows["78202C0003"]["p_contrib"] == 0 and rows["78202C0003"]["rem_sec"] is None
    # last_event_ts = ISO 字符串（aware +08:00），可 JSON 序列化
    assert rows["78202C0001"]["last_event_ts"] == "2026-09-08T09:00:00+08:00"
    import json
    json.dumps(r["by_vehicle"])  # 不抛 = JSON 安全（无裸 datetime）


# ---------- upstream_survival_p：层级收缩 + min_n 门 + 死车 + 哨兵 ----------

def _p(station, kind, gap_h, table, min_n=30, budget_s=23400.0):
    return upstream_survival_p(station, kind, gap_h, budget_s, table, min_n)


def test_upstream_p_hierarchical_fallback_and_min_n_gate():
    """(st,kind,gb) n<30 → (st,'ALL',gb) n≥30 命中；再缺 → ('ALL','ALL',gb)（min_n 门）；
    全缺 → ('ALL','ALL','ALL') global（无 min_n 门）；表空 → 0.0。"""
    tbl = {
        (UP_ST, "day", "0-15m"): (5, [100] * 5),
        (UP_ST, "ALL", "0-15m"): (40, [1000] * 24 + [10**18] * 16),  # n≥30 → 24/40
        ("ALL", "ALL", "0-15m"): (35, [100] * 35),
        ("ALL", "ALL", "ALL"): (1, [10**18]),
    }
    assert _p(UP_ST, "day", 0.1, tbl) == pytest.approx(0.6)
    tbl2 = {k: v for k, v in tbl.items() if k != (UP_ST, "ALL", "0-15m")}
    assert _p(UP_ST, "day", 0.1, tbl2) == pytest.approx(1.0)  # 落第 3 层 35/35
    tbl3 = {(UP_ST, "day", "0-15m"): (5, [100] * 5),
            ("ALL", "ALL", "0-15m"): (5, [100] * 5),
            ("ALL", "ALL", "ALL"): (1, [10**18])}
    assert _p(UP_ST, "day", 0.1, tbl3) == 0.0  # 第 3 层 n<30 跳过 → global 哨兵 → 0
    assert _p(UP_ST, "day", 0.1, {}) == 0.0


def test_upstream_p_dead_car_gap_120h_zero():
    """gap_h≥120h 死车 → 0.0；119.9h 仍查 24h+ 桶。"""
    tbl = {(UP_ST, "day", "0-15m"): (100, [1000] * 100),
           (UP_ST, "day", "24h+"): (40, [1000] * 40)}
    assert _p(UP_ST, "day", 120.0, tbl) == 0.0
    assert _p(UP_ST, "day", 200.0, tbl) == 0.0
    assert _p(UP_ST, "day", 119.9, tbl) == pytest.approx(1.0)


def test_upstream_p_budget_zero_and_sentinel():
    """budget≤0 → 0.0；右删失哨兵 10^18 恒>任何 budget。"""
    tbl = _up_table(0, 100)
    assert _p(UP_ST, "day", 0.1, tbl, budget_s=0.0) == 0.0
    assert _p(UP_ST, "day", 0.1, tbl, budget_s=-5.0) == 0.0
    assert _p(UP_ST, "day", 0.1, tbl, budget_s=10**12) == 0.0


# ---------- 告警侧 _split_pool：求和同帧 + 向后兼容 + day_total 保守二值 ----------

def test_alert_split_pool_sum_equals_predict_hit(monkeypatch):
    """验收#3 同帧差≈0：predict() 的 by_vehicle（含软 p_contrib）喂 _split_pool(use_p_contrib=True)
    → hit = Σp_contrib = predict 的 completable（pred−A），逐位相等。"""
    _pin_legacy(monkeypatch)
    from spike_w3.alert_engine import AlertEngine
    # 3 上游车软计数 p=0.6/0.3/0.9 + 1 二值命中 + 1 no_eta
    pool = _up_pool([(UP_ST, "2N54Y-")])
    tables = _tables({"2N54Y-": 3600})
    tables["upstream_survival"] = _up_table(60, 40)
    r = predict(FakeConn(FakeCursor([[(30,)]])), pool, _day_shift(), DAY_T,
                tables, frozenset(), DSSConfig(upstream_survival_enabled=1))
    hit, bot, ne = AlertEngine._split_pool(r["by_vehicle"], DAY_T,
                                           _day_shift().end, 1.0, use_p_contrib=True)
    assert hit == pytest.approx(r["pred"] - r["A"]), "告警 hit 必须 = predict Σp_contrib（同帧差≈0）"
    assert hit == pytest.approx(0.6)


def test_alert_split_pool_mixed_soft_and_binary_sum(monkeypatch):
    """混池（seg 软 + 上游软 + 二值 + no_eta）：_split_pool hit = Σp_contrib，机制无关（F10）。"""
    _pin_legacy(monkeypatch)
    from spike_w3.alert_engine import AlertEngine
    pool = _up_pool([(SEG_ST, "2N54Y-"), (UP_ST, "2N54Y-")])
    tables = _tables({"2N54Y-": 3600})
    tables["seg_survival"] = _up_table(60, 40, st=SEG_ST)
    tables["upstream_survival"] = _up_table(30, 70, st=UP_ST)
    r = predict(FakeConn(FakeCursor([[(30,)]])), pool, _day_shift(), DAY_T,
                tables, frozenset(),
                DSSConfig(seg_survival_enabled=1, upstream_survival_enabled=1))
    hit, bot, ne = AlertEngine._split_pool(r["by_vehicle"], DAY_T,
                                           _day_shift().end, 1.0, use_p_contrib=True)
    assert hit == pytest.approx(r["pred"] - r["A"]) == pytest.approx(0.9)


def test_alert_split_pool_backward_compat_no_p_contrib():
    """向后兼容：by_vehicle 缺 p_contrib（旧帧/假帧）→ use_p_contrib=True 落回原二值，
    与 use_p_contrib=False 逐位一致（现有 alert 测试的假 by_vehicle 不受影响）。"""
    from spike_w3.alert_engine import AlertEngine
    bv = [{"body_id": "78202C0001", "station": "A1", "flag": "0",
           "body_type": "YM33J", "rem_sec": 1800.0, "stale": False},
          {"body_id": "78202C0002", "station": "A1", "flag": "0",
           "body_type": "YM33J", "rem_sec": 99999.0, "stale": False},
          {"body_id": "78202C0003", "station": "A1", "flag": "0",
           "body_type": "YM33J", "rem_sec": None, "stale": False}]
    r_true = AlertEngine._split_pool(bv, DAY_T, _day_shift().end, 1.0, use_p_contrib=True)
    r_false = AlertEngine._split_pool(bv, DAY_T, _day_shift().end, 1.0, use_p_contrib=False)
    assert r_true == r_false
    assert r_true[0] == 1 and len(r_true[1]) == 1 and r_true[2] == 1


def test_day_total_conservative_binary_split_pool():
    """F2 day_total 保守二值（_split_pool 层）：同帧带软 p_contrib=0.5，
    use_p_contrib=False → 二值自算（rem 1800≤窗 → hit=1），不采软计数 0.5。"""
    from spike_w3.alert_engine import AlertEngine
    bv = [{"body_id": "78202C0001", "station": "A1", "flag": "0",
           "body_type": "YM33J", "rem_sec": 1800.0, "stale": False,
           "p_contrib": 0.5, "last_event_ts": "2026-09-08T09:00:00+08:00"}]
    hit_soft, _, _ = AlertEngine._split_pool(bv, DAY_T, _day_shift().end, 1.0, use_p_contrib=True)
    hit_bin, _, _ = AlertEngine._split_pool(bv, DAY_T, _day_shift().end, 1.0, use_p_contrib=False)
    assert hit_soft == pytest.approx(0.5)   # shift-scope 软计数
    assert hit_bin == 1                      # day_total 保守二值（不接生存表）


def test_engine_day_total_conservative_binary():
    """F2 引擎级：21:30 中班 5h 锚点，10 车 rem=1800s（二值全命中）+ p_contrib=0.5（软半命中）。
    shift-scope（mid）用 Σp_contrib=5 → pred=200+5=205；
    day_total 保守二值=10 → pred=300+10=310（若误用软计数会 305，本断言钉死 F2）。"""
    from spike_w3.alert_engine import AlertEngine
    from test_w3_alert import DAY_SHIFT, MID_SHIFT, PLAN_11_11, _t, _a_fn_map
    bv = [{"body_id": f"78202C{i:04d}", "station": "A1", "flag": "0",
           "body_type": "YM33J", "rem_sec": 1800.0, "stale": False,
           "p_contrib": 0.5, "last_event_ts": "2026-09-12T21:00:00+08:00"}
          for i in range(10)]

    def pred_fn(shift, t):
        return {"shift_id": "x", "t": t, "A": 0, "inproc": len(bv),
                "pred": 0, "no_eta": 0, "stale": 0, "by_vehicle": bv}

    eng = AlertEngine(plan=PLAN_11_11, cfg=DSSConfig(), section_map={"A1": "顶涂"})
    alerts = eng.evaluate(_t(21, 30), [DAY_SHIFT, MID_SHIFT], [DAY_SHIFT],
                          pred_fn, _a_fn_map(day_A=300, mid_A=200))
    got = {a.sid: a for a in alerts}
    mid, tot = got["2026-09-12_mid"], got["2026-09-12"]
    assert mid.scope == "shift" and abs(mid.delta - (205 - 450) / 450) < 1e-9
    assert tot.scope == "day_total" and abs(tot.delta - (310 - 900) / 900) < 1e-9


# ---------- load_tables 注入 upstream_survival（N-03 接线同源） ----------

class _MapCursor:
    def __init__(self, mapping):
        self._m = mapping
        self._last = ""
        self.queries = []

    def execute(self, sql, params=None):
        self._last = sql
        self.queries.append(sql)
        return self

    def fetchall(self):
        return self._m.get(self._last, [])


class _MapConn:
    def __init__(self, mapping):
        self._cur = _MapCursor(mapping)

    def cursor(self):
        return self._cur


def _load_tables(mapping):
    import importlib.util
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent
    spec = importlib.util.spec_from_file_location(
        "_02_replay_shift_upstream_test", root / "spike_w2" / "02_replay_shift.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    conn = _MapConn(mapping)
    return m.load_tables(conn), conn._cur, m


def test_load_tables_missing_upstream_table_gives_empty_dict():
    """缺表（to_regclass → None）→ upstream_survival = 空 dict，且不触发装载 SELECT。"""
    mapping = {"SELECT to_regclass('dss.dim_upstream_survival')": [(None,)]}
    tables, cur, _m = _load_tables(mapping)
    assert "upstream_survival" in tables
    assert tables["upstream_survival"] == {}
    assert "SELECT station, shift_kind, gap_bucket, n, rem_s FROM dss.dim_upstream_survival" not in cur.queries


def test_load_tables_present_upstream_table_shape():
    """表在 → 键值形状 = {(station, shift_kind, gap_bucket): (n, rem_s list)}（与 load_upstream_survival 同源）。"""
    mapping = {
        "SELECT to_regclass('dss.dim_upstream_survival')": [("dss.dim_upstream_survival",)],
        "SELECT station, shift_kind, gap_bucket, n, rem_s FROM dss.dim_upstream_survival": [
            ("14IS260", "day", "0-15m", 40, [100, 200]),
            ("14IS260", "ALL", "1-2h", 50, [300, 400, 500]),
            ("ALL", "ALL", "ALL", 60, [600, 700]),
        ],
    }
    tables, cur, _m = _load_tables(mapping)
    assert tables["upstream_survival"] == {
        ("14IS260", "day", "0-15m"): (40, [100, 200]),
        ("14IS260", "ALL", "1-2h"): (50, [300, 400, 500]),
        ("ALL", "ALL", "ALL"): (60, [600, 700]),
    }
    assert "SELECT station, shift_kind, gap_bucket, n, rem_s FROM dss.dim_upstream_survival" in cur.queries


def test_load_tables_real_db_upstream_matches_replay_loader():
    """只读实库对拍：load_tables 的 upstream_survival 与 replay 路径 load_upstream_survival 逐键一致。"""
    try:
        from spike_w1 import common as w1_common
        conn = w1_common.connect()
    except Exception as e:
        pytest.skip(f"无库连接: {e!r}")
    import importlib.util
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent
    spec = importlib.util.spec_from_file_location(
        "_02_replay_shift_upstream_realdb", root / "spike_w2" / "02_replay_shift.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    from spike_w3.predictor import load_upstream_survival
    try:
        tables = m.load_tables(conn)
        ref = load_upstream_survival(conn)
    finally:
        conn.close()
    assert tables["upstream_survival"] == ref, "生产装载与 replay 装载行形状必须一致（N-03 接线同源）"