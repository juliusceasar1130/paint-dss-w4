"""工单B 工作项1 L0 方案A：_fallback_binary_eta 纯函数单测（spec P0-2/P1-10）。

纯函数契约（spec Implementation Decisions）：
- 签名 (pool, shift, t, alpha, tables, comp_excl) → int 或 None。
- 防御：tables is None or "rem" not in tables → None（防现有 hook 回退测试崩）。
- pool=None → None。
- 非产品车（body_id 不以 78202 开头）排除。
- no-ETA（rem_of 返 None）计 0。
- 预算 = max(0, shift.end − t) 秒（回退是安全网，不用 effective_work_seconds）。
- rem/α ≤ budget（含等号）计 1。
- 调模块级 rem_of（保 monkeypatch 生效）。
- 不写 tables 键（纯函数无副作用）。
不连库，纯内存 mock。
"""
import sys
from datetime import datetime
sys.path.insert(0, "F:/000_dev/Python/workplace/paint-dss-w5-3")
import spike_w3.predictor as P
from spike_w3.stream_pipeline import VehicleState
from zoneinfo import ZoneInfo

CST = ZoneInfo("Asia/Shanghai")


class _Shift:
    def __init__(self, kind, day, work_start, attr_start, end, type="11h"):
        self.kind = kind; self.day = day; self.work_start = work_start
        self.attr_start = attr_start; self.end = end; self.type = type


class _MockPool:
    def __init__(self, vehs):
        self._v = vehs
    def snapshot(self):
        return dict(self._v)


def _veh(tag, station="25IS010", flag="0"):
    ts0 = datetime(2026, 10, 13, 6, 0, tzinfo=CST)
    return VehicleState(body_type="24390", station=station, flag=flag,
                        last_event_ts=ts0, entry_ts=ts0, exits_seen=0, loop_count=0)


def _shift_end_1630():
    day = datetime(2026, 10, 13, tzinfo=CST)
    return _Shift("day", day.date(), day.replace(hour=5, tzinfo=CST),
                  day.replace(hour=4, minute=45, tzinfo=CST),
                  day.replace(hour=16, minute=30, tzinfo=CST)), day


def test_pool_none_returns_none():
    """pool=None → None（调用方不覆盖，落回 pred=A）。"""
    s, day = _shift_end_1630()
    t = day.replace(hour=10, tzinfo=CST)
    assert P._fallback_binary_eta(None, s, t, 1.0, {"rem": {}}, frozenset()) is None


def test_tables_none_returns_none():
    """tables=None → None（防御，防现有 hook 回退测试崩）。"""
    s, day = _shift_end_1630()
    t = day.replace(hour=10, tzinfo=CST)
    vehs = {"78202A0001": _veh("1")}
    pool = _MockPool(vehs)
    assert P._fallback_binary_eta(pool, s, t, 1.0, None, frozenset()) is None


def test_tables_without_rem_returns_none():
    """tables 无 "rem" 键 → None（防御）。"""
    s, day = _shift_end_1630()
    t = day.replace(hour=10, tzinfo=CST)
    vehs = {"78202A0001": _veh("1")}
    pool = _MockPool(vehs)
    assert P._fallback_binary_eta(pool, s, t, 1.0, {"share": {}}, frozenset()) is None


def test_binary_sum_counts_rem_le_budget():
    """2 车 rem≤budget 计 1、1 车 rem>budget 计 0、1 车 rem=None 计 0 → 二值和=2。"""
    s, day = _shift_end_1630()
    t = day.replace(hour=10, tzinfo=CST)  # budget = 16:30−10:00 = 6.5h
    vehs = {
        "78202A0001": _veh("1"),  # rem=1h ≤ 6.5h → 1
        "78202A0002": _veh("2"),  # rem=1h → 1
        "78202A0003": _veh("3"),  # rem=100h → 0
        "78202A0004": _veh("4"),  # rem=None → 0
    }
    pool = _MockPool(vehs)
    rem_seq = iter([3600.0, 3600.0, 360000.0, None])
    real = P.rem_of
    P.rem_of = lambda v, t, tables, comp_excl: next(rem_seq)
    try:
        got = P._fallback_binary_eta(pool, s, t, 1.0, {"rem": {}}, frozenset())
    finally:
        P.rem_of = real
    assert got == 2, f"二值和={got}（期望 2）"


def test_non_product_excluded():
    """非产品车（body_id 不以 78202 开头）排除，不计入二值和。"""
    s, day = _shift_end_1630()
    t = day.replace(hour=10, tzinfo=CST)
    vehs = {
        "78202A0001": _veh("1"),   # 产品车，rem=1h → 1
        "00000FAKE1": _veh("f"),   # 非产品车，rem=1h → 排除
        "99999X9999": _veh("x"),   # 非产品车，rem=1h → 排除
    }
    pool = _MockPool(vehs)
    rem_seq = iter([3600.0, 3600.0, 3600.0])
    real = P.rem_of
    P.rem_of = lambda v, t, tables, comp_excl: next(rem_seq)
    try:
        got = P._fallback_binary_eta(pool, s, t, 1.0, {"rem": {}}, frozenset())
    finally:
        P.rem_of = real
    assert got == 1, f"二值和={got}（非产品车应排除，期望 1）"


def test_no_eta_counts_zero():
    """全池 rem=None（no-ETA）→ 二值和=0（非 None）。"""
    s, day = _shift_end_1630()
    t = day.replace(hour=10, tzinfo=CST)
    vehs = {"78202A0001": _veh("1"), "78202A0002": _veh("2")}
    pool = _MockPool(vehs)
    real = P.rem_of
    P.rem_of = lambda v, t, tables, comp_excl: None
    try:
        got = P._fallback_binary_eta(pool, s, t, 1.0, {"rem": {}}, frozenset())
    finally:
        P.rem_of = real
    assert got == 0, f"二值和={got}（no-ETA 全计 0，期望 0）"


def test_rem_alpha_eq_budget_counts():
    """rem/α == budget（含等号）→ 计 1。budget=6.5h=23400s，rem=23400s，α=1 → 23400≤23400 计 1。"""
    s, day = _shift_end_1630()
    t = day.replace(hour=10, tzinfo=CST)  # budget = 6.5h = 23400s
    vehs = {"78202A0001": _veh("1")}
    pool = _MockPool(vehs)
    real = P.rem_of
    P.rem_of = lambda v, t, tables, comp_excl: 23400.0
    try:
        got = P._fallback_binary_eta(pool, s, t, 1.0, {"rem": {}}, frozenset())
    finally:
        P.rem_of = real
    assert got == 1, f"二值和={got}（rem/α==budget 含等号应计 1）"


def test_budget_zero_only_rem_zero_counts():
    """budget=0（t=shift.end）→ 仅 rem=0 计 1，rem>0 计 0。"""
    s, day = _shift_end_1630()
    t = day.replace(hour=16, minute=30, tzinfo=CST)  # t=shift.end → budget=0
    vehs = {"78202A0001": _veh("1"), "78202A0002": _veh("2")}
    pool = _MockPool(vehs)
    rem_seq = iter([0.0, 3600.0])  # A0001 rem=0 → 1；A0002 rem=1h → 0
    real = P.rem_of
    P.rem_of = lambda v, t, tables, comp_excl: next(rem_seq)
    try:
        got = P._fallback_binary_eta(pool, s, t, 1.0, {"rem": {}}, frozenset())
    finally:
        P.rem_of = real
    assert got == 1, f"二值和={got}（budget=0 仅 rem=0 计 1，期望 1）"


def test_alpha_not_one():
    """α=0.5：rem/0.5 ≤ budget。budget=6.5h=23400s，rem=12000s → 12000/0.5=24000 > 23400 → 0。rem=10000s → 10000/0.5=20000 ≤ 23400 → 1。"""
    s, day = _shift_end_1630()
    t = day.replace(hour=10, tzinfo=CST)
    vehs = {"78202A0001": _veh("1"), "78202A0002": _veh("2")}
    pool = _MockPool(vehs)
    rem_seq = iter([12000.0, 10000.0])
    real = P.rem_of
    P.rem_of = lambda v, t, tables, comp_excl: next(rem_seq)
    try:
        got = P._fallback_binary_eta(pool, s, t, 0.5, {"rem": {}}, frozenset())
    finally:
        P.rem_of = real
    assert got == 1, f"二值和={got}（α=0.5：12000/0.5=24000>23400 计 0、10000/0.5=20000≤23400 计 1，期望 1）"


def test_no_side_effect_on_tables():
    """纯函数不写 tables 键（无副作用）：调用后 tables 无 fallback_binary_eta。"""
    s, day = _shift_end_1630()
    t = day.replace(hour=10, tzinfo=CST)
    vehs = {"78202A0001": _veh("1")}
    pool = _MockPool(vehs)
    tables = {"rem": {}}
    real = P.rem_of
    P.rem_of = lambda v, t, tables, comp_excl: 3600.0
    try:
        P._fallback_binary_eta(pool, s, t, 1.0, tables, frozenset())
    finally:
        P.rem_of = real
    assert "fallback_binary_eta" not in tables, f"纯函数不应写 tables 键：{tables.keys()}"
