# -*- coding: utf-8 -*-
"""W5-P1 票5 G1 静态参照侧同钳（2026-10-16 拍板 a）：静态参照与滚动臂同 stop_cut。

全离线：FakeConn 固定行集驱动 static_reference（SQL 按形状路由；load_tables 系
空表——ETA 估计器 monkeypatch 为按车型合成 ETA，不触学习表）；gates() 同 prior art
（test_w3_m9 合成行）判 G1 容差。
场景 = 中班夜 02:00–04:00 带虚假在制（真实形状：D2 中 361 台 vs 名义 474 台）：
- 同钳（stop_map 提供，学习停工 02:00）：静态 5h pred 剔掉 4 台带内虚假在制，
  与滚动臂 5h pred（同 stop_cut 构造恒等）逐班 |roll−static| 在 p3+2 容差内
  → G1 过（同地平线 apples-to-apples 一致）；
- 静态侧不钳（stop_map=None，名义班末 04:00）：静态 5h pred 含 4 台 02:00–04:00
  带虚假在制 → |roll−static| 超容差 → G1 假红（证明同钳是必要的，量地平线差是 G2 的活）；
- 日班硬守卫：提供 stop_map 时日班 pred 逐字节不变（16:30 名义班末）。
"""
from __future__ import annotations

import importlib.util
import sys
from datetime import date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from spike_w2 import eta_v2
from spike_w3.common import CST
from spike_w3.predictor import stop_source_of

TZ = ZoneInfo("Asia/Shanghai")
D = date(2026, 10, 13)          # 周二（11h/11h 合成排班日）
EP = {dt: dt.timestamp() for dt in [
    datetime(2026, 10, 13, 6, 0, tzinfo=TZ),   # 06:00 入口（日班 DA）
    datetime(2026, 10, 13, 6, 30, tzinfo=TZ),  # 06:30 入口（日班 DW）
    datetime(2026, 10, 13, 9, 0, tzinfo=TZ),   # 09:00 出口（日班 DA）/ 末事件（DW）
    datetime(2026, 10, 13, 15, 0, tzinfo=TZ),  # 15:00 出口（日班 DW）
    datetime(2026, 10, 13, 17, 30, tzinfo=TZ), # 17:30 入口（中班 A1）
    datetime(2026, 10, 13, 18, 0, tzinfo=TZ),  # 18:00 入口（中班 W1）
    datetime(2026, 10, 13, 19, 0, tzinfo=TZ),  # 19:00 出口（中班 A1）
    datetime(2026, 10, 13, 20, 0, tzinfo=TZ),  # 20:00 入口（W2..W5）/ 末事件（W1）
    datetime(2026, 10, 13, 21, 0, tzinfo=TZ),  # 21:00（W2..W5 已过，保留占位）
    datetime(2026, 10, 13, 21, 15, tzinfo=TZ), # 21:15 IS 过站（W2..W5 末事件）
    datetime(2026, 10, 13, 21, 30, 30, tzinfo=TZ),  # 21:30:30 出口（W1）
    datetime(2026, 10, 13, 23, 0, tzinfo=TZ),   # 23:00 IS 事件（W2..W5 锚点后保活，避免 no_eta 桶）
]}


def _ep(dt: datetime) -> int:
    return int(dt.timestamp())


# 车型 → 合成 ETA 偏移秒（末事件 + 偏移 = 绝对 ETA；不触学习表）
ETA_OFFSET = {
    "78202B": 5400.0,    # W1：20:00 + 1.5h = 21:30（≤ 02:00，名义/同钳均计）
    "78202C": 19800.0,   # W2：21:15 + 5.5h = 02:45（接纳 21:30+5.5h=03:00 落 02:00–04:00 带）
    "78202D": 19800.0,   # W3：同上
    "78202E": 19800.0,   # W4：同上
    "78202F": 19800.0,   # W5：同上
    "78202G": 21600.0,   # DW：09:00 + 6h = 15:00（≤ 16:30 日班计）
}

SPANS = [
    # (body, bt, entry_t, exit_t)
    ("78202DA", "78202A", _ep(datetime(2026, 10, 13, 6, 0, tzinfo=TZ)),
     _ep(datetime(2026, 10, 13, 9, 0, tzinfo=TZ))),
    ("78202DW", "78202G", _ep(datetime(2026, 10, 13, 6, 30, tzinfo=TZ)), None),
    ("78202A1", "78202A", _ep(datetime(2026, 10, 13, 17, 30, tzinfo=TZ)),
     _ep(datetime(2026, 10, 13, 19, 0, tzinfo=TZ))),
    ("78202W1", "78202B", _ep(datetime(2026, 10, 13, 18, 0, tzinfo=TZ)),
     _ep(datetime(2026, 10, 13, 21, 30, 30, tzinfo=TZ))),
    ("78202W2", "78202C", _ep(datetime(2026, 10, 13, 20, 0, tzinfo=TZ)), None),
    ("78202W3", "78202D", _ep(datetime(2026, 10, 13, 20, 0, tzinfo=TZ)), None),
    ("78202W4", "78202E", _ep(datetime(2026, 10, 13, 20, 0, tzinfo=TZ)), None),
    ("78202W5", "78202F", _ep(datetime(2026, 10, 13, 20, 0, tzinfo=TZ)), None),
]

# 21:15 IS 过站 + 23:00 过站：末事件前于锚点 21:30 的在制车（真实带车形状：
# 线 02:00 停后不再出口，但 02:00 前已过 IS 站）；锚点后无事件 → W2 口径 no_eta 不计，
# 故给 23:00 非出口保活事件（不改变在制集、不产生出口，只让 ETA 可估）
W2W5_IS2 = [(b, "10IS255", EP[datetime(2026, 10, 13, 21, 15, tzinfo=TZ)], "1")
            for b in ("78202W2", "78202W3", "78202W4", "78202W5")]

EVENTS = [
    # (body, station, epoch, flag)
    ("78202DA", "01IS205", EP[datetime(2026, 10, 13, 6, 0, tzinfo=TZ)], "0"),
    ("78202DA", "K3IS140", EP[datetime(2026, 10, 13, 9, 0, tzinfo=TZ)], "2"),
    ("78202DW", "01IS205", EP[datetime(2026, 10, 13, 6, 30, tzinfo=TZ)], "0"),
    ("78202DW", "10IS255", EP[datetime(2026, 10, 13, 9, 0, tzinfo=TZ)], "1"),
    ("78202DW", "K3IS140", EP[datetime(2026, 10, 13, 15, 0, tzinfo=TZ)], "2"),
    ("78202A1", "01IS205", EP[datetime(2026, 10, 13, 17, 30, tzinfo=TZ)], "0"),
    ("78202A1", "K3IS140", EP[datetime(2026, 10, 13, 19, 0, tzinfo=TZ)], "2"),
    ("78202W1", "01IS205", EP[datetime(2026, 10, 13, 18, 0, tzinfo=TZ)], "0"),
    ("78202W1", "10IS255", EP[datetime(2026, 10, 13, 20, 0, tzinfo=TZ)], "1"),
    ("78202W1", "K3IS140", EP[datetime(2026, 10, 13, 21, 30, 30, tzinfo=TZ)], "2"),
    ("78202W2", "01IS205", EP[datetime(2026, 10, 13, 20, 0, tzinfo=TZ)], "0"),
    ("78202W3", "01IS205", EP[datetime(2026, 10, 13, 20, 0, tzinfo=TZ)], "0"),
    ("78202W4", "01IS205", EP[datetime(2026, 10, 13, 20, 0, tzinfo=TZ)], "0"),
    ("78202W5", "01IS205", EP[datetime(2026, 10, 13, 20, 0, tzinfo=TZ)], "0"),
] + W2W5_IS2 + [
    ("78202W2", "11IS010", EP[datetime(2026, 10, 13, 23, 0, tzinfo=TZ)], "1"),
    ("78202W3", "11IS010", EP[datetime(2026, 10, 13, 23, 0, tzinfo=TZ)], "1"),
    ("78202W4", "11IS010", EP[datetime(2026, 10, 13, 23, 0, tzinfo=TZ)], "1"),
    ("78202W5", "11IS010", EP[datetime(2026, 10, 13, 23, 0, tzinfo=TZ)], "1"),
]

# stop_map 五元组（票1/票2 共享契约）：学习停工 = 16:30 + 34200s = 次日 02:00
STOP_MAP = {("mid", "11h"): (34200.0, 50, "direct", 33960.0, False)}


class FakeCursor:
    """按 SQL 形状路由的假游标（static_reference 全序列 + load_tables 系空表）。"""

    def __init__(self, spans, events):
        self._spans, self._events = spans, events
        self._rows = []

    def execute(self, sql, params=None):
        s = sql.strip()
        if "tmp_ev_base" in s and "CREATE" in s.upper():
            self._rows = []                     # ev_base 建表（3 张 TEMP）
        elif s.startswith("SELECT count(*) FROM tmp_ev_base"):
            self._rows = [(100,)]
        elif s.startswith("SELECT body, max(bt)"):
            self._rows = self._spans
        elif s.startswith("SELECT body, station, EXTRACT"):
            # 工单A：事件流加 flag_137 列（门控默认 off，补 '0' 不影响本场景断言）
            self._rows = [tuple(r) + ("0",) if len(r) == 4 else tuple(r)
                          for r in self._events]
        elif s.startswith('SELECT "BODY_ID"'):
            self._rows = []                     # p3 候选 = 空（无入口站事件车）
        else:
            self._rows = []                     # load_tables 系 / v2_comp_excl → 空
            # （ETA 估计器已 monkeypatch，学习表内容不参与本场景）

    def fetchall(self):
        return self._rows

    def fetchone(self):
        return self._rows[0] if self._rows else None

    def close(self):
        pass


class FakeConn:
    def __init__(self, spans, events):
        self._spans, self._events = spans, events

    def cursor(self):
        return FakeCursor(self._spans, self._events)

    def close(self):
        pass


def _load_m9():
    p = Path(__file__).resolve().parent.parent / "spike_w3" / "02_shadow_replay.py"
    name = "w3_shadow_replay_same_clamp"
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, p)
    m = importlib.util.module_from_spec(spec)
    sys.modules[name] = m
    spec.loader.exec_module(m)
    return m


def _schedule():
    """回放窗 [D 00:00, D+1 04:00] 覆盖的两天排班（日 11h / 中 11h）。"""
    return {D: ("11h", "11h"), D + timedelta(days=1): ("11h", "11h")}


def _window():
    return (datetime.combine(D, time(0, 0), tzinfo=TZ),
            datetime.combine(D + timedelta(days=1), time(4, 0), tzinfo=TZ))


def _fake_estimate(t, station, flag_purified, model, week, tables,
                   comp_excl=frozenset(), entry_shift=None, dual_ring=None,
                   flag137=None):
    """按车型合成 ETA（末事件 + ETA_OFFSET）；未知车型 = no-ETA。"""
    off = ETA_OFFSET.get(model)
    return (None, False) if off is None else (t + off, True)


def test_static_side_same_clamp_g1_within_tolerance(monkeypatch):
    """同钳：静态臂与滚动臂同 stop_cut（学习停工 02:00）——静态 5h pred 剔掉
    02:00–04:00 带 4 台虚假在制，与滚动臂 5h pred 逐班 |roll−static| ≤ p3+2 →
    G1 过（同地平线 apples-to-apples 一致，不再量地平线差）。"""
    m = _load_m9()
    monkeypatch.setattr(eta_v2, "estimate_for_replay", _fake_estimate)
    start, end = _window()
    out = m.static_reference(FakeConn(SPANS, EVENTS), start, end, _schedule(),
                             stop_map=STOP_MAP)
    mid, day = out["shifts"][f"{D.isoformat()}_mid"], out["shifts"][f"{D.isoformat()}_day"]
    # 静态侧门锚点停工截止 = 学习停工 02:00（次日），来源 learned_default
    assert mid["stop_cut"] == datetime(2026, 10, 14, 2, 0, tzinfo=TZ)
    assert mid["stop_source"] == "learned_default"
    # 静态 5h pred = A(1：A1 19:00；W1 出口 21:30:30 晚于锚点不计 A) + 1
    # （W1 接纳 21:30+1.5h=23:00 ≤ 02:00）；4 台带内虚假在制（W2..W5 接纳
    # 21:30+5.5h=次日 03:00 落 02:00–04:00 带）被剔 → pred 5h = 2，actual = 2
    assert mid["pred"][5] == 2 and mid["actual"] == 2
    # 日班硬守卫：stop_map 提供但日班不走学习停工（16:30 名义班末）
    assert day["stop_cut"] == datetime(2026, 10, 13, 16, 30, tzinfo=TZ)
    assert day["stop_source"] == "nominal_end"

    # G1 场景行：滚动臂 5h pred 与静态同钳值构造恒等（同 stop_cut、同引擎）
    rows = [
        {"shift_id": f"{D.isoformat()}_mid", "kind": "mid", "actual": mid["actual"],
         "pred_static": mid["pred"][5], "pred_roll_off": mid["pred"][5],
         "pred_roll_on": mid["pred"][5], "p3_inproc": 0},
        {"shift_id": f"{D.isoformat()}_day", "kind": "day", "actual": day["actual"],
         "pred_static": day["pred"][5], "pred_roll_off": day["pred"][5],
         "pred_roll_on": day["pred"][5], "p3_inproc": 0},
    ]
    g = m.gates(rows, alpha_mode="off")
    assert g["G1"] is True, g["detail"]
    assert g["detail"]["g1_per_shift_bad"] == []
    assert g["detail"]["g1_full_pp"] == 0.0 and g["detail"]["g1_mid_pp"] == 0.0


def test_static_side_unclamped_g1_false_red(monkeypatch):
    """静态侧不钳（stop_map=None，名义班末 04:00）：静态 5h pred 含 02:00–04:00
    带 4 台虚假在制 → |roll−static| = 4 > 容差 min(p3,25)+2 = 2 → G1 假红
    （证明同钳是必要的——量地平线差是 G2 的活，不是 G1 引擎一致性门）。"""
    m = _load_m9()
    monkeypatch.setattr(eta_v2, "estimate_for_replay", _fake_estimate)
    start, end = _window()
    out = m.static_reference(FakeConn(SPANS, EVENTS), start, end, _schedule())
    mid = out["shifts"][f"{D.isoformat()}_mid"]
    # 名义班末：4 台带内虚假在制（W2..W5 接纳 21:30+5.5h=03:00 ≤ 04:00）全计
    # → pred 5h = 2 + 4 = 6
    assert mid["pred"][5] == 6
    assert mid["stop_cut"] == datetime(2026, 10, 14, 4, 0, tzinfo=TZ)
    assert mid["stop_source"] == "nominal_end"

    # 滚动臂（同钳，pred 5h = 2）vs 静态不钳（pred 5h = 6）：地平线差 → 假红
    rows = [
        {"shift_id": f"{D.isoformat()}_mid", "kind": "mid", "actual": mid["actual"],
         "pred_static": mid["pred"][5], "pred_roll_off": 2,
         "pred_roll_on": 2, "p3_inproc": 0},
        {"shift_id": f"{D.isoformat()}_day", "kind": "day", "actual": 2,
         "pred_static": 2, "pred_roll_off": 2, "pred_roll_on": 2, "p3_inproc": 0},
    ]
    g = m.gates(rows, alpha_mode="off")
    assert g["G1"] is False
    assert g["detail"]["g1_per_shift_bad"] == [f"{D.isoformat()}_mid"]


def test_mid_clamp_removes_band_vehicles_day_invariant(monkeypatch):
    """钳制收窄量 = 02:00–04:00 带虚假在制台数（4 台），且日班 pred 逐字节不变
    （日班硬守卫：提供 stop_map 也不走学习停工）——M1 只削中班地平线，不白日班。"""
    m = _load_m9()
    monkeypatch.setattr(eta_v2, "estimate_for_replay", _fake_estimate)
    start, end = _window()
    nom = m.static_reference(FakeConn(SPANS, EVENTS), start, end, _schedule())
    clamped = m.static_reference(FakeConn(SPANS, EVENTS), start, end, _schedule(),
                                 stop_map=STOP_MAP)
    mid_sid, day_sid = f"{D.isoformat()}_mid", f"{D.isoformat()}_day"
    # 中班：名义 6 → 同钳 2（剔 4 台带内虚假在制；A 分母与 actual 不变）
    assert nom["shifts"][mid_sid]["pred"][5] - clamped["shifts"][mid_sid]["pred"][5] == 4
    assert nom["shifts"][mid_sid]["actual"] == clamped["shifts"][mid_sid]["actual"] == 2
    # 全锚点钳制：5h/6h 剔 4 台；3h（W2..W5 未入口）与 4h（接纳恰落 02:00 边界
    # 仍计）两臂一致——收敛轨迹不破坏、只削带内虚假在制
    for h in (5, 6):
        assert nom["shifts"][mid_sid]["pred"][h] - clamped["shifts"][mid_sid]["pred"][h] == 4
    for h in (3, 4):
        assert nom["shifts"][mid_sid]["pred"][h] == clamped["shifts"][mid_sid]["pred"][h]
    # 日班：提供 stop_map 与不提供逐锚点 pred 逐字节相同（硬守卫）
    for h in (3, 4, 5, 6):
        assert nom["shifts"][day_sid]["pred"][h] == clamped["shifts"][day_sid]["pred"][h]
    # 来源派生单一事实源交叉断言（静态侧与 predict/在线帧共用 stop_source_of）
    from spike_w3.common import Shift
    mid_shift = Shift(kind="mid", day=D,
                      work_start=datetime.combine(D, time(16, 30), tzinfo=TZ),
                      attr_start=datetime.combine(D, time(16, 30), tzinfo=TZ),
                      end=datetime.combine(D + timedelta(days=1), time(4, 0), tzinfo=TZ),
                      type="11h")
    assert stop_source_of(mid_shift, datetime(2026, 10, 13, 21, 30, tzinfo=TZ),
                          0, STOP_MAP, False) == "learned_default"


def test_static_recent_flow_catchup_override(monkeypatch):
    """静态侧 recent_flow 同口径消费（票5 接线不重蹈 Phase 0 α 缺口）：门锚点
    21:30 落在学习停工 02:00 之前，近 30min 有出口也不触发覆盖（t ≤ 学习停工 →
    学习停工）；覆盖判据由票1 effective_stop_cutoff 单测全四态覆盖，此处只钉
    静态侧真的在算 recent_flow（W1 21:30:30 出口在 [21:00, 21:30) 外、W1 入口
    车 21:00 前无出口 → recent_flow=0；构造 21:20 出口则 recent_flow=1）。"""
    m = _load_m9()
    monkeypatch.setattr(eta_v2, "estimate_for_replay", _fake_estimate)
    start, end = _window()
    out0 = m.static_reference(FakeConn(SPANS, EVENTS), start, end, _schedule(),
                              stop_map=STOP_MAP)
    # 基础场景：门锚点 21:30 的近 30min 窗 [21:00, 21:30] 无出口（W1 出口 21:30:30 在窗外）
    assert out0["shifts"][f"{D.isoformat()}_mid"]["stop_source"] == "learned_default"

    events2 = [list(e) for e in EVENTS]
    # 给 W2 加一条 21:20 出口（落在 [21:00, 21:30] 窗内 → recent_flow=1，
    # 但 t=21:30 仍 ≤ 学习停工 02:00 → 覆盖不触发，截止仍是学习停工）
    events2.append(["78202W2", "K3IS140", _ep(datetime(2026, 10, 13, 21, 20, tzinfo=TZ)), "2"])
    spans2 = [list(s) for s in SPANS]
    for s in spans2:
        if s[0] == "78202W2":
            s[3] = _ep(datetime(2026, 10, 13, 21, 20, tzinfo=TZ))
    out1 = m.static_reference(FakeConn(spans2, events2), start, end, _schedule(),
                              stop_map=STOP_MAP)
    mid1 = out1["shifts"][f"{D.isoformat()}_mid"]
    assert mid1["stop_source"] == "learned_default"          # 覆盖判据不触发（t ≤ 停工）
    assert mid1["stop_cut"] == datetime(2026, 10, 14, 2, 0, tzinfo=TZ)
