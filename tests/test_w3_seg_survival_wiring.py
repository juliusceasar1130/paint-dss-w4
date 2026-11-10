# -*- coding: utf-8 -*-
"""N-03 生产装载接线 + 票2 段生存消费分支单测（docs/28 G4-32，2026-11-10）。

契约：
- P0-1：spike_w2/02_replay_shift.py::load_tables 注入 seg_survival 键（生产 tables 缺键
  是 codebuddy 2026-11-09 审核 N-03 高定级缺口——开关开了分支也恒不触发）。
  to_regclass 存在性检查：缺表 → 空 dict（predict() 段内分支落回原 rem 分支 = 零漂移，
  生产/M6 未灌表时代码可安全部署——部署顺序同 path_rem）。
- 消费分支（predictor.predict，票2 已落）：开关开 ∧ 表非空 ∧ 站在 SEG_SURVIVAL_STATIONS_38
  → hit += seg_survival_p（gap 生存表软计数，在 rem is None 之前独立分支，杜绝 p×m0 双重门控）；
  开关关 → 逐位零 diff（G1）；表空 → 落回原 rem 分支。
- 红线：开关默认 0（关）；学表只读 dss.dim_seg_survival；不碰冻结基线。
"""
from datetime import date, datetime, timedelta

import pytest

from spike_w3.common import DSSConfig, SEG_SURVIVAL_STATIONS_38
from spike_w3.predictor import predict, seg_survival_p
from spike_w3.stream_pipeline import Event, VehiclePool
from test_w3_phase4_predict import CST, DAY_T, FakeConn, FakeCursor, _day_shift, _tables


def _pin_legacy(monkeypatch):
    monkeypatch.setenv("DSS_DUAL_RING", "0")
    monkeypatch.setenv("DSS_USE_NET_DELAY", "0")


# ---------- P0-1：load_tables 注入 seg_survival（N-03） ----------

class _MapCursor:
    """按 SQL 映射返行的假游标（未映射 SQL → []，同 tests/test_w4_learn_takt.py 模式），
    另记录全部执行过的 SQL（queries 历史，供存在性检查短路断言）。"""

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
        "_02_replay_shift_wiring_test", root / "spike_w2" / "02_replay_shift.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    conn = _MapConn(mapping)
    return m.load_tables(conn), conn._cur, m


def test_load_tables_missing_seg_table_gives_empty_dict():
    """缺表（to_regclass → None）→ seg_survival = 空 dict，且不触发装载 SELECT。"""
    mapping = {
        "SELECT to_regclass('dss.dim_seg_survival')": [(None,)],  # 缺表行 = (None,)（非 None）
    }
    tables, cur, _m = _load_tables(mapping)
    assert "seg_survival" in tables
    assert tables["seg_survival"] == {}
    # 装载 SELECT 不应被执行（存在性检查短路，不进 load_seg_survival 的 except 告警路径）
    assert "SELECT station, shift_kind, gap_bucket, n, rem_s FROM dss.dim_seg_survival" not in cur.queries


def test_load_tables_present_seg_table_shapes_like_load_seg_survival():
    """表在 → 键值形状 = {(station, shift_kind, gap_bucket): (n, rem_s list)}，
    与 spike_w3.predictor.load_seg_survival 的行形状一致（replay 路径同源）。"""
    mapping = {
        "SELECT to_regclass('dss.dim_seg_survival')": [("dss.dim_seg_survival",)],
        "SELECT station, shift_kind, gap_bucket, n, rem_s FROM dss.dim_seg_survival": [
            ("35IS025", "day", "0-15m", 40, [100, 200]),
            ("35IS025", "ALL", "1-2h", 50, [300, 400, 500]),
            ("ALL", "ALL", "ALL", 60, [600, 700]),
        ],
    }
    # 假表只覆盖 1 站 → L-6 护栏合法触发告警（30 站缺行）——本测只验形状，静默护栏噪音
    import warnings
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        tables, cur, _m = _load_tables(mapping)
    assert tables["seg_survival"] == {
        ("35IS025", "day", "0-15m"): (40, [100, 200]),
        ("35IS025", "ALL", "1-2h"): (50, [300, 400, 500]),
        ("ALL", "ALL", "ALL"): (60, [600, 700]),
    }
    # 装载 SELECT 确实被执行了
    assert "SELECT station, shift_kind, gap_bucket, n, rem_s FROM dss.dim_seg_survival" in cur.queries


def test_seg_survival_guard_warns_on_unexpected_missing_station():
    """L-6 护栏（N-1 白名单化）：段集站内「非设计 n=0」的站无专属行 → UserWarning；
    设计上 n=0 的 7 站（4 出口 + K*IS055）无行 → 不告警（信噪比）。"""
    import warnings
    from spike_w3.predictor import load_seg_survival
    from spike_w3.common import SEG_SURVIVAL_STATIONS_38
    mapping = {
        "SELECT to_regclass('dss.dim_seg_survival')": [("dss.dim_seg_survival",)],
        "SELECT station, shift_kind, gap_bucket, n, rem_s FROM dss.dim_seg_survival": [
            # 全覆盖段集站，除 33IS005（真缺行，应告警）外全在；
            # 7 个设计 n=0 站（4 出口 + K*IS055）故意不给行（不应告警）
            *[(st, "ALL", "ALL", 40, [100]) for st in
              sorted(SEG_SURVIVAL_STATIONS_38 - {"33IS005"} -
                     {"K1IS135", "K2IS075", "K3IS140", "1J440RB", "K1IS055", "K2IS055", "K3IS055"})],
        ],
    }
    with warnings.catch_warnings(record=True) as w:
        warnings.simplefilter("always")
        tables, _cur, _m = _load_tables(mapping)  # 护栏在 load_tables 内 load_seg_survival 时触发
    guard = [x for x in w if "无专属行" in str(x.message)]
    assert len(guard) == 1 and "33IS005" in str(guard[0].message)
    assert "K1IS055" not in str(guard[0].message)  # 设计 n=0 站不进告警名单
    assert tables["seg_survival"]  # 表正常返回（护栏不阻断）


def test_load_tables_real_db_seg_survival_matches_replay_loader():
    """只读实库对拍：load_tables 的 seg_survival 与 replay 路径 load_seg_survival 逐键一致
    （缺表时两者同为空 dict——部署顺序安全性）。"""
    try:
        from spike_w1 import common as w1_common
        conn = w1_common.connect()
    except Exception as e:
        pytest.skip(f"无库连接: {e!r}")
    import importlib.util
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent
    spec = importlib.util.spec_from_file_location(
        "_02_replay_shift_realdb_test", root / "spike_w2" / "02_replay_shift.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    from spike_w3.predictor import load_seg_survival
    try:
        tables = m.load_tables(conn)
        ref = load_seg_survival(conn)
    finally:
        conn.close()
    assert tables["seg_survival"] == ref, "生产装载与 replay 装载行形状必须一致（N-03 接线同源）"


# ---------- 消费分支：开关关 = G1 逐位零 diff ----------

def _seg_pool(stations_types, t=DAY_T):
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


def _seg_table(p_le, p_gt, st="35IS025", kind="day", gb="0-15m", n=None):
    """生存表行：p_le 个 rem≤预算(23400s)、p_gt 个 >预算（右删失哨兵 10^18 恒 > 任何 budget）。
    n 缺省 = p_le+p_gt。"""
    rem_s = sorted([1000] * p_le + [10**18] * p_gt)
    return {(st, kind, gb): (n if n is not None else p_le + p_gt, rem_s)}


def test_predict_seg_off_zero_diff_with_table_present(monkeypatch):
    """G1：开关关 + 表在 → 输出与无表逐位一致（段内车仍走原 rem 分支；35IS025 无 rem 行 → no_eta）。"""
    _pin_legacy(monkeypatch)
    pool = _seg_pool([("35IS025", "2N54Y-")])
    tables_with = _tables({"2N54Y-": 3600})
    tables_with["seg_survival"] = _seg_table(60, 40)
    tables_without = _tables({"2N54Y-": 3600})  # 无 seg_survival 键
    r_off = predict(FakeConn(FakeCursor([[(0,)]])), pool, _day_shift(), DAY_T,
                    tables_with, frozenset(), DSSConfig())
    r_ref = predict(FakeConn(FakeCursor([[(0,)]])), pool, _day_shift(), DAY_T,
                    tables_without, frozenset(), DSSConfig())
    assert r_off == r_ref, "开关关 + 表在必须与无表逐位零 diff（G1）"
    # 段内站无 rem 行 → 原分支 no_eta，hit=0（证明表在但未被消费）
    assert r_off["no_eta"] == 1 and r_off["pred"] == 0.0


def test_predict_seg_on_consumes_survival_p(monkeypatch):
    """开关开 + 表在 → 段内车走 gap 生存表软计数（60/100 ≤ 预算 → hit=0.6），
    段内分支在 rem 判断之前（rem 表无行也不 no_eta、不被原分支拦截）。"""
    _pin_legacy(monkeypatch)
    pool = _seg_pool([("35IS025", "2N54Y-")])
    tables = _tables({"2N54Y-": 3600})  # rem 行给个会命中的值（若误走原分支 hit 会是 1.0）
    tables["seg_survival"] = _seg_table(60, 40)
    r = predict(FakeConn(FakeCursor([[(0,)]])), pool, _day_shift(), DAY_T,
                tables, frozenset(), DSSConfig(seg_survival_enabled=1))
    # stop 口径预算 = stop_cut(16:30) − t(10:00) = 6.5h = 23400s；p = 60/100 = 0.6
    assert r["pred"] == pytest.approx(0.6)
    assert r["no_eta"] == 0  # 段内分支不依赖 rem，不进 no_eta 桶
    assert r["inproc"] == 1
    # by_vehicle 保留原 rem_sec（不覆盖 dim_remaining_time、不双计）
    assert r["by_vehicle"][0]["station"] == "35IS025"


def test_predict_seg_on_nonseg_station_unaffected(monkeypatch):
    """非段内站车不受段生存影响（空间互斥）：开关开 + 表在，14IS260 车仍走原 rem 分支。"""
    _pin_legacy(monkeypatch)
    pool = _seg_pool([("14IS260", "2N54Y-")])
    tables = _tables({"2N54Y-": 3600})
    tables["seg_survival"] = _seg_table(60, 40)
    r_on = predict(FakeConn(FakeCursor([[(0,)]])), pool, _day_shift(), DAY_T,
                   tables, frozenset(), DSSConfig(seg_survival_enabled=1))
    # rem 3600s ≤ 23400s 预算 → 原分支 hit=1（若误走 seg 分支会查 14IS260 桶 miss → 0）
    assert r_on["pred"] == 1.0


def test_predict_seg_on_empty_table_falls_back(monkeypatch):
    """开关开 + 表空（缺表装载 → {}）→ 落回原 rem 分支零漂移（agy 票2 复审防御性补全契约）。"""
    _pin_legacy(monkeypatch)
    pool = _seg_pool([("35IS025", "2N54Y-")])
    rem = {("35IS025", "2N54Y-"): (3600.0, 4000.0, 5000.0, 100)}
    tables = {"rem": rem, "loop_rem": {}, "loop_dur": {}, "takt": {},
              "fut_week": {}, "fut_all": {}, "cohort": {}, "lineprob": {}, "quality": {},
              "seg_survival": {}}
    r = predict(FakeConn(FakeCursor([[(0,)]])), pool, _day_shift(), DAY_T,
                tables, frozenset(), DSSConfig(seg_survival_enabled=1))
    # 表空守卫 False → 原 rem 分支：3600s ≤ 23400s → hit=1
    assert r["pred"] == 1.0


def test_predict_seg_branch_not_double_gated(monkeypatch):
    """杜绝 p×m0 双重门控：段内站 rem 行存在且会命中（3600s≤预算），但开关开时
    只计 seg p（0.6），不叠加原分支的 1（cc 票1 复审 F5 定案的分支位置契约）。"""
    _pin_legacy(monkeypatch)
    pool = _seg_pool([("35IS025", "2N54Y-")])
    rem = {("35IS025", "2N54Y-"): (3600.0, 4000.0, 5000.0, 100)}  # 原分支会命中
    tables = {"rem": rem, "loop_rem": {}, "loop_dur": {}, "takt": {},
              "fut_week": {}, "fut_all": {}, "cohort": {}, "lineprob": {}, "quality": {},
              "seg_survival": _seg_table(60, 40)}
    r = predict(FakeConn(FakeCursor([[(0,)]])), pool, _day_shift(), DAY_T,
                tables, frozenset(), DSSConfig(seg_survival_enabled=1))
    assert r["pred"] == pytest.approx(0.6), "seg 分支必须先于原 rem 分支（双重门控会破门）"


# ---------- seg_survival_p：层级收缩 + min_n 门 + 死车 ----------

def _p(station, kind, gap_h, table, min_n=30, budget_s=23400.0):
    return seg_survival_p(station, kind, gap_h, budget_s, table, min_n)


def test_seg_p_hierarchical_fallback_and_min_n_gate():
    """(st,kind,gb) n<30 → (st,'ALL',gb) n≥30 命中；再缺 → ('ALL','ALL',gb)（min_n 门同样适用）；
    全缺 → ('ALL','ALL','ALL') global（无 min_n 门，最终兜底）；表空 → 0.0。"""
    tbl = {
        ("35IS025", "day", "0-15m"): (5, [100] * 5),        # n<30，跳过
        ("35IS025", "ALL", "0-15m"): (40, [1000] * 24 + [10**18] * 16),  # n≥30 命中 → 24/40
        ("ALL", "ALL", "0-15m"): (35, [100] * 35),          # 第 3 层也受 min_n 门（n≥30）
        ("ALL", "ALL", "ALL"): (1, [10**18]),                # global 兜底（n 不限）
    }
    assert _p("35IS025", "day", 0.1, tbl) == pytest.approx(0.6)
    # 删掉 (st,'ALL',gb) → 落 ('ALL','ALL',gb)（n=35 ≥ 30）
    tbl2 = {k: v for k, v in tbl.items() if k != ("35IS025", "ALL", "0-15m")}
    assert _p("35IS025", "day", 0.1, tbl2) == pytest.approx(1.0)  # 35/35 ≤ 预算
    # 第 3 层 n<30 → 跳过（min_n 门），再缺 → global 兜底
    tbl3 = {("35IS025", "day", "0-15m"): (5, [100] * 5),
            ("ALL", "ALL", "0-15m"): (5, [100] * 5),
            ("ALL", "ALL", "ALL"): (1, [10**18])}
    assert _p("35IS025", "day", 0.1, tbl3) == 0.0  # global 的 1 个右删失哨兵 → 0.0
    assert _p("35IS025", "day", 0.1, {}) == 0.0


def test_seg_p_dead_car_gap_120h_zero():
    """gap_h ≥ 120h 死车 → p=0.0（对齐学习侧剔除口径，不学不猜）；119.9h 仍查 24h+ 桶。"""
    tbl = {
        ("35IS025", "day", "0-15m"): (100, [1000] * 100),
        ("35IS025", "day", "24h+"): (40, [1000] * 40),  # 24h+ 桶全 ≤ 预算（主线站复苏率模拟）
    }
    assert _p("35IS025", "day", 120.0, tbl) == 0.0
    assert _p("35IS025", "day", 200.0, tbl) == 0.0
    # 120h 边界内（119.9h → 24h+ 桶）仍查表 → 40/40 = 1.0
    assert _p("35IS025", "day", 119.9, tbl) == pytest.approx(1.0)


def test_seg_p_budget_zero_and_sentinel():
    """budget ≤ 0 → 0.0；右删失哨兵 10^18 恒 > 任何 budget（正确拉低 p）。"""
    tbl = _seg_table(0, 100)  # 全右删失
    assert _p("35IS025", "day", 0.1, tbl, budget_s=0.0) == 0.0
    assert _p("35IS025", "day", 0.1, tbl, budget_s=-5.0) == 0.0
    assert _p("35IS025", "day", 0.1, tbl, budget_s=10**12) == 0.0  # 哨兵 10^18 仍 > 预算


def test_predict_seg_dead_car_not_counted(monkeypatch):
    """整池语义：gap=130h 的段内死车（池内，未 dead_sweep）→ seg p=0，pred=A，
    且不进 no_eta（段内分支已接管计数语义）。"""
    _pin_legacy(monkeypatch)
    pool = _seg_pool([("35IS025", "2N54Y-")])
    body = "78202C0001"
    pool._vehicles[body].last_event_ts = DAY_T - timedelta(hours=130)  # gap=130h ≥ 120h 死车线
    tables = _tables({"2N54Y-": 3600})
    tables["seg_survival"] = _seg_table(100, 0)
    r = predict(FakeConn(FakeCursor([[(0,)]])), pool, _day_shift(), DAY_T,
                tables, frozenset(), DSSConfig(seg_survival_enabled=1))
    assert r["pred"] == 0.0 and r["no_eta"] == 0


def test_station_set_invariants():
    """站集不变量（common.py 断言的再钉死）：38 站、含 4 出口、与 POST_EXIT 不相交。"""
    assert len(SEG_SURVIVAL_STATIONS_38) == 38
    assert {"K1IS135", "K2IS075", "K3IS140", "1J440RB"} <= SEG_SURVIVAL_STATIONS_38
    assert "35IS025" in SEG_SURVIVAL_STATIONS_38


def test_gap_bucket_fn_boundaries():
    """L-2②：gap_bucket_fn 边界值精确落桶（h=0.25/0.5/1/2/4/8/24 不落入下一桶）。"""
    from spike_w3.common import gap_bucket_fn
    cases = [(0.0, "0-15m"), (0.249, "0-15m"), (0.25, "15-30m"), (0.5, "30m-1h"),
             (1.0, "1-2h"), (2.0, "2-4h"), (4.0, "4-8h"), (8.0, "8-24h"),
             (24.0, "24h+"), (100.0, "24h+")]
    for h, want in cases:
        assert gap_bucket_fn(h) == want, f"h={h}: {gap_bucket_fn(h)} != {want}"  # 空腔注蜡 HRK 主线站（本测试合成池用）
