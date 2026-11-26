"""工单B Phase2：plan-anchor（H_plan+条件门控）TDD 单测。
先写测试（红），再实现（绿）。纯内存 mock，不连库。
"""
import sys
from datetime import datetime, timedelta
sys.path.insert(0, "F:/000_dev/Python/workplace/paint-dss-w5-3")
from spike_w3.predictor import plan_anchor_predict
from spike_w3.common import DSSConfig


def _cfg(**kw):
    base = dict(eta_stale_hours=120.0, dead_vehicle_hours=120.0, bootstrap_hours=168.0,
                alpha_mode="on", console=False, run_tag="t", snapshot_dir="output/snapshots",
                seg_survival_enabled=0, seg_survival_min_n=30, seg_survival_budget="stop",
                cdf_hit_enabled=0, plan_anchor_enabled=1)
    base.update(kw)
    return DSSConfig(**base)


class _Shift:
    """最小 Shift mock。"""
    def __init__(self, kind, day, work_start, attr_start, end, type="11h"):
        self.kind = kind; self.day = day; self.work_start = work_start
        self.attr_start = attr_start; self.end = end; self.type = type


def test_day_anchor_no_gate():
    """日班：计划 1000×0.65=650，dprog 不触发 → pred=650。"""
    day = datetime(2026, 10, 13)
    s = _Shift("day", day.date(), day.replace(hour=5), day.replace(hour=4, minute=45), day.replace(hour=16, minute=30))
    t = day.replace(hour=10)  # 5h 锚点
    tables = {"plan": {"2026-10-13": (11, 11, 1000)}, "share": {"2026-10-13": 0.65},
              "day_act": {}, "p5": {"day": 0.472, "mid": 0.556}, "A": 300}
    r = plan_anchor_predict(None, s, t, tables, _cfg())
    # H_plan = 1000×0.65 = 650；dprog = 300/(650×0.472)−1 = 300/306.8−1 = −0.022（不触发）
    assert abs(r["pred"] - 650) < 1, f"pred={r['pred']}"
    assert r["source"] == "plan_anchor"


def test_day_gate_triggered():
    """日班：A 明显落后（dprog<−0.15）→ 下调。plan 1000×0.65=650，A=200 → dprog=200/306.8−1=−0.348 → ×max(0.652,0.70)=0.70 → 650×0.70=455。"""
    day = datetime(2026, 10, 15)
    s = _Shift("day", day.date(), day.replace(hour=5), day.replace(hour=4, minute=45), day.replace(hour=16, minute=30))
    t = day.replace(hour=10)
    tables = {"plan": {"2026-10-15": (11, 11, 1040)}, "share": {"2026-10-15": 0.65},
              "day_act": {}, "p5": {"day": 0.472, "mid": 0.556}, "A": 200}
    r = plan_anchor_predict(None, s, t, tables, _cfg())
    # H_plan=1040×0.65=676；dprog=200/(676×0.472)−1=200/319.1−1=−0.373 → ×max(0.627,0.70)=0.70 → 676×0.70=473.2
    assert r["source"] == "plan_anchor_gated"
    assert abs(r["pred"] - 676 * 0.70) < 2, f"pred={r['pred']}"
    # 工单B F1 修复断言（codebuddy N1 复审）：h_plan=未门控基线 676，≠pred（473.2）
    assert abs(r["h_plan"] - 676) < 2, f"h_plan={r['h_plan']}（应为未门控 676，非覆盖后的 pred）"
    assert r["h_plan"] != r["pred"], "门控帧 h_plan 必须≠pred（否则 N1 delta 恒 0、门控告警死代码）"


def test_mid_anchor_no_gate():
    """中班：plan 1000 − day_act 600 = 400；e_day/mprog 不触发 → pred=400。"""
    day = datetime(2026, 10, 13)
    s = _Shift("mid", day.date(), day.replace(hour=16, minute=30), day.replace(hour=16, minute=30), (day + timedelta(days=1)).replace(hour=4))
    t = day.replace(hour=21, minute=30)  # 5h 锚点
    tables = {"plan": {"2026-10-13": (11, 11, 1000)}, "share": {"2026-10-13": 0.65},
              "day_act": {"2026-10-13": 600}, "p5": {"day": 0.472, "mid": 0.556}, "A": 200}
    r = plan_anchor_predict(None, s, t, tables, _cfg())
    # H_plan=1000−600=400；plan_day=650；e_day=600/650−1=−0.077(不<−0.10)；mprog=200/(400×0.556)−1=200/222.4−1=−0.101(边界)
    assert abs(r["pred"] - 400) < 1, f"pred={r['pred']} src={r['source']}（门控误触发则 pred≠400，单一断言防 or 掩盖）"


def test_mid_gate_triggered():
    """中班：day_act 低 + mprog 低（双条件）→ 下调。plan 1040, day_act 460, A 208。"""
    day = datetime(2026, 10, 15)
    s = _Shift("mid", day.date(), day.replace(hour=16, minute=30), day.replace(hour=16, minute=30), (day + timedelta(days=1)).replace(hour=4))
    t = day.replace(hour=21, minute=30)
    tables = {"plan": {"2026-10-15": (11, 11, 1040)}, "share": {"2026-10-15": 0.65},
              "day_act": {"2026-10-15": 460}, "p5": {"day": 0.472, "mid": 0.556}, "A": 208}
    r = plan_anchor_predict(None, s, t, tables, _cfg())
    # H_plan=1040−460=580；plan_day=676；e_day=460/676−1=−0.320(<−0.10)；mprog=208/(580×0.556)−1=208/322.5−1=−0.355(<−0.10)
    # → ×max(1−0.320,0.50)=0.680 → 580×0.680=394.4
    assert r["source"] == "plan_anchor_gated"
    assert abs(r["pred"] - 580 * 0.680) < 2, f"pred={r['pred']}"
    # 工单B F1 修复断言：h_plan=未门控基线 580，≠pred（394.4）
    assert abs(r["h_plan"] - 580) < 2, f"h_plan={r['h_plan']}（应为未门控 580，非覆盖后的 pred）"
    assert r["h_plan"] != r["pred"], "门控帧 h_plan 必须≠pred（否则 N1 delta 恒 0、门控告警死代码）"


def test_mid_gate_not_triggered_mprog_ok():
    """中班：e_day 低但 mprog 正常（10-20 型）→ 不下调。plan 340, day_act 150, A 104。"""
    day = datetime(2026, 10, 20)
    s = _Shift("mid", day.date(), day.replace(hour=16, minute=30), day.replace(hour=16, minute=30), (day + timedelta(days=1)).replace(hour=4))
    t = day.replace(hour=21, minute=30)
    tables = {"plan": {"2026-10-20": (8, 8, 340)}, "share": {"2026-10-20": 0.65},
              "day_act": {"2026-10-20": 150}, "p5": {"day": 0.472, "mid": 0.556}, "A": 104}
    r = plan_anchor_predict(None, s, t, tables, _cfg())
    # H_plan=340−150=190；plan_day=221；e_day=150/221−1=−0.321(<−0.10)；mprog=104/(190×0.556)−1=104/105.6−1=−0.015(不<−0.10)
    # → 双条件不满足 → 不下调 → pred=190
    assert r["source"] == "plan_anchor", f"src={r['source']} pred={r['pred']}"
    assert abs(r["pred"] - 190) < 1, f"pred={r['pred']}"


def test_day_before_anchor_no_gate():
    """B3：日班 t<5h 锚点（work_start+5h=10:00）→ 不门控，pred=H_plan（即使 A 很低）。
    在线每 5min 调用，锚点前 A(t) 很小 → 无守卫会虚假门控（B3 阻断）。"""
    day = datetime(2026, 10, 15)
    s = _Shift("day", day.date(), day.replace(hour=5), day.replace(hour=4, minute=45), day.replace(hour=16, minute=30))
    t = day.replace(hour=6)  # 06:00 < 锚点 10:00
    tables = {"plan": {"2026-10-15": (11, 11, 1040)}, "share": {"2026-10-15": 0.65},
              "day_act": {}, "p5": {"day": 0.472, "mid": 0.556}, "A": 50}  # A 很低
    r = plan_anchor_predict(None, s, t, tables, _cfg())
    assert r["source"] == "plan_anchor", f"src={r['source']}（锚点前不应门控）"
    assert r["gated"] is False
    assert abs(r["pred"] - 1040 * 0.65) < 1, f"pred={r['pred']}（应=H_plan 不修）"


def test_mid_before_anchor_no_gate():
    """B3：中班 t<5h 锚点（16:30+5h=21:30）→ 不门控，pred=H_plan（即使 e_day/mprog 很负）。"""
    day = datetime(2026, 10, 15)
    s = _Shift("mid", day.date(), day.replace(hour=16, minute=30), day.replace(hour=16, minute=30),
               (day + timedelta(days=1)).replace(hour=4))
    t = day.replace(hour=18)  # 18:00 < 锚点 21:30
    tables = {"plan": {"2026-10-15": (11, 11, 1040)}, "share": {"2026-10-15": 0.65},
              "day_act": {"2026-10-15": 500}, "p5": {"day": 0.472, "mid": 0.556}, "A": 30}
    r = plan_anchor_predict(None, s, t, tables, _cfg())
    # H_plan = 1040−500 = 540；e_day=500/676−1=−0.26、mprog=30/(540×.556)−1=−0.90 双负
    # 但锚点前不门控（B3 守卫）→ pred=540（非 540×max(1−0.26,0.5)=399.6）
    assert r["source"] == "plan_anchor", f"src={r['source']}"
    assert r["gated"] is False
    assert abs(r["pred"] - 540) < 1, f"pred={r['pred']}（锚点前应=H_plan 不修）"


def test_day_at_anchor_uses_anchor_a():
    """B3：日班 t=锚点（10:00）→ 用 A(anchor) 评估门控（注入 A=200 为 anchor A）→ 门控。"""
    day = datetime(2026, 10, 15)
    s = _Shift("day", day.date(), day.replace(hour=5), day.replace(hour=4, minute=45), day.replace(hour=16, minute=30))
    t = day.replace(hour=10)  # = 锚点
    tables = {"plan": {"2026-10-15": (11, 11, 1040)}, "share": {"2026-10-15": 0.65},
              "day_act": {}, "p5": {"day": 0.472, "mid": 0.556}, "A": 200}
    r = plan_anchor_predict(None, s, t, tables, _cfg())
    assert r["source"] == "plan_anchor_gated"  # A=200 → dprog<−0.15 → 门控


def test_day_after_anchor_holds_gate():
    """B3：日班 t>锚点（11:00）→ 门控结果持有（用 anchor A，非当前 A）。tables[anchor_A]=200 → 门控。
    当前 A(t) 可能更高，但门控用 anchor_A=200 → 仍门控（不随 A(t) 变化）。"""
    day = datetime(2026, 10, 15)
    s = _Shift("day", day.date(), day.replace(hour=5), day.replace(hour=4, minute=45), day.replace(hour=16, minute=30))
    t = day.replace(hour=11)  # > 锚点 10:00
    tables = {"plan": {"2026-10-15": (11, 11, 1040)}, "share": {"2026-10-15": 0.65},
              "day_act": {}, "p5": {"day": 0.472, "mid": 0.556}, "A": 400, "anchor_A": 200}
    r = plan_anchor_predict(None, s, t, tables, _cfg())
    assert r["source"] == "plan_anchor_gated"  # 用 anchor_A=200 门控（非当前 A=400）


def test_day_prediction_respects_current_actual_after_gate():
    day = datetime(2026, 10, 15)
    shift = _Shift("day", day.date(), day.replace(hour=5), day.replace(hour=4, minute=45),
                   day.replace(hour=16, minute=30))
    tables = {"plan": {"2026-10-15": (11, 11, 1000)}, "share": {"2026-10-15": 0.65},
              "A": 550, "anchor_A": 200}

    result = plan_anchor_predict(None, shift, day.replace(hour=14), tables, _cfg())

    assert result["pred"] == 550.0
    assert result["h_plan"] == 650.0
    assert result["source"] == "plan_anchor_gated"
    assert result["gated"] is True


def test_mid_prediction_respects_current_actual_only_when_reliable():
    day = datetime(2026, 10, 15, 16, 30)
    shift = _Shift("mid", day.date(), day, day, (day + timedelta(days=1)).replace(hour=4, minute=0))
    tables = {"plan": {"2026-10-15": (11, 11, 1000)}, "share": {"2026-10-15": 0.65},
              "day_act": {"2026-10-15": 600}, "A": 430, "anchor_A": 250}
    now = day + timedelta(hours=9)

    result = plan_anchor_predict(None, shift, now, tables, _cfg())
    stale = plan_anchor_predict(None, shift, now, tables, _cfg(), stale=True)
    fallback = plan_anchor_predict(
        None, shift, now, dict(tables, day_act={}, fallback_binary_eta=390.0), _cfg()
    )

    assert result["pred"] == 430.0
    assert (result["h_plan"], result["gated"]) == (400.0, False)
    assert (stale["pred"], stale["plan_reliable"]) == (400.0, False)
    assert (fallback["pred"], fallback["source"], fallback["plan_reliable"]) == (390.0, "fallback_rem", False)


def test_8h_union_gate_catches_slowdown():
    """工单B 8h 联合门：日班 5h 健康（dprog5>-0.15）但 8h 落后（dprog8<-0.15）→ 8h 门触发，pred 用 dprog8 下调。
    抓 10-11 型真减速漏判（5h 快照健康、后程崩）。"""
    day = datetime(2026, 10, 15)
    s = _Shift("day", day.date(), day.replace(hour=5), day.replace(hour=4, minute=45), day.replace(hour=16, minute=30))
    t = day.replace(hour=13, minute=30)  # > 8h 锚点（13:00）
    # h_plan=650（1000×0.65），p5=0.472，p8=0.70
    # A(5h)=300 → dprog5=300/(650×.472)−1=−0.022（健康，5h 不门控）
    # A(8h)=350 → dprog8=350/(650×.70)−1=−0.231（落后，8h 门控）
    tables = {"plan": {"2026-10-15": (11, 11, 1000)}, "share": {"2026-10-15": 0.65},
              "day_act": {}, "p5": {"2026-10-15": {"day": 0.472, "mid": 0.556}},
              "p8": {"2026-10-15": {"day": 0.70, "mid": 0.85}}, "A": 400,
              "anchor_A": 300, "anchor8_A": 350}
    r = plan_anchor_predict(None, s, t, tables, _cfg())
    assert r["gated"] is True, f"8h 门应触发：{r}"
    assert r["source"] == "plan_anchor_gated"
    assert r["dprog8"] is not None and r["dprog8"] < -0.15, f"dprog8={r['dprog8']}"
    assert r["dprog"] is not None and r["dprog"] > -0.15, f"5h dprog 应健康：{r['dprog']}"  # F4：dprog=5h dprog（不覆写）
    # pred 用 dprog8 下调：650×max(1−0.231, 0.70)=650×0.769=500
    assert abs(r["pred"] - 650 * 0.769) < 5, f"pred={r['pred']}"


def test_5h_gate_still_works():
    """工单B 8h 联合门：5h 就落后（dprog5<-0.15）且 t≥8h 锚点 → 5h 门触发（不变），pred 用 dprog5，8h 不重复评估。
    （F6 修复：t 改到 ≥8h 锚点，真覆盖「5h 已触发不重评」——若删 not gated 守卫，8h 块会执行。）"""
    day = datetime(2026, 10, 15)
    s = _Shift("day", day.date(), day.replace(hour=5), day.replace(hour=4, minute=45), day.replace(hour=16, minute=30))
    t = day.replace(hour=13, minute=30)  # ≥ 8h 锚点（13:00），8h 块本会执行
    # A(5h)=200 → dprog5=200/(676×.472)−1=−0.373（落后，5h 门控）；A(8h)=350
    tables = {"plan": {"2026-10-15": (11, 11, 1040)}, "share": {"2026-10-15": 0.65},
              "day_act": {}, "p5": {"2026-10-15": {"day": 0.472, "mid": 0.556}},
              "p8": {"2026-10-15": {"day": 0.70, "mid": 0.85}}, "A": 400,
              "anchor_A": 200, "anchor8_A": 350}
    r = plan_anchor_predict(None, s, t, tables, _cfg())
    assert r["source"] == "plan_anchor_gated"  # 5h 门触发
    assert r["dprog8"] is None  # 5h 已触发，8h 不重复评估（not gated 守卫生效）
    # pred 用 dprog5：676×max(1−0.373,0.70)=676×0.70=473.2
    assert abs(r["pred"] - 676 * 0.70) < 2, f"pred={r['pred']}"


def test_union_gate_no_false_trigger():
    """工单B 8h 联合门：5h 和 8h 都健康 → 不门控。"""
    day = datetime(2026, 10, 15)
    s = _Shift("day", day.date(), day.replace(hour=5), day.replace(hour=4, minute=45), day.replace(hour=16, minute=30))
    t = day.replace(hour=13, minute=30)  # > 8h 锚点
    # A(5h)=400 → dprog5=400/(650×.472)−1=+0.304（健康）；A(8h)=450 → dprog8=450/(650×.70)−1=+0.167（健康）
    tables = {"plan": {"2026-10-15": (11, 11, 1000)}, "share": {"2026-10-15": 0.65},
              "day_act": {}, "p5": {"2026-10-15": {"day": 0.472, "mid": 0.556}},
              "p8": {"2026-10-15": {"day": 0.70, "mid": 0.85}}, "A": 500,
              "anchor_A": 400, "anchor8_A": 450}
    r = plan_anchor_predict(None, s, t, tables, _cfg())
    assert r["gated"] is False, f"不应门控：{r}"
    assert r["source"] == "plan_anchor"
    assert abs(r["pred"] - 650) < 1  # pred=H_plan 不修


def test_8h_gate_p8_missing_skips():
    """工单B 8h 联合门：p8 缺失（样本不足）→ 8h 门跳过，只走 5h 门。"""
    day = datetime(2026, 10, 15)
    s = _Shift("day", day.date(), day.replace(hour=5), day.replace(hour=4, minute=45), day.replace(hour=16, minute=30))
    t = day.replace(hour=13, minute=30)
    # 5h 健康（A(5h)=400 → dprog5=+0.304），p8 缺失 → 8h 门跳过 → 不门控
    tables = {"plan": {"2026-10-15": (11, 11, 1000)}, "share": {"2026-10-15": 0.65},
              "day_act": {}, "p5": {"2026-10-15": {"day": 0.472, "mid": 0.556}},
              "p8": None, "A": 500, "anchor_A": 400, "anchor8_A": 350}
    r = plan_anchor_predict(None, s, t, tables, _cfg())
    assert r["gated"] is False, f"p8 缺失不应门控：{r}"


def test_f1_fallback_rem_via_predict():
    """F1 回退臂：无计划日经 predict() → 回退逐车二值 ETA（pred_source=fallback_rem，pred=二值和，≠A）。
    monkey-patch rem_of 控制每车 rem：2 车 rem≤budget 计 1、1 车 rem>budget 计 0、1 车 rem=None 计 0 → 二值和=2。
    A=300（tables 注入），pred 应=2（非 A）。plan_reliable=False。"""
    from spike_w3.predictor import predict, rem_of as _real_rem_of
    import spike_w3.predictor as P
    from spike_w3.stream_pipeline import VehicleState
    from zoneinfo import ZoneInfo
    CST = ZoneInfo("Asia/Shanghai")
    day = datetime(2026, 10, 13, tzinfo=CST)
    s = _Shift("day", day.date(), day.replace(hour=5, tzinfo=CST), day.replace(hour=4, minute=45, tzinfo=CST), day.replace(hour=16, minute=30, tzinfo=CST))
    t = day.replace(hour=10, tzinfo=CST)
    # mock 池：4 车（2 车 rem≤budget、1 车 rem>budget、1 车 rem=None）
    class _MockPool:
        def __init__(self, vehs):
            self._v = vehs
        def snapshot(self):
            return dict(self._v)
    ts0 = day.replace(hour=6, tzinfo=CST)
    vehs = {
        "78202A0001": VehicleState(body_type="24390", station="25IS010", flag="0", last_event_ts=ts0, entry_ts=ts0, exits_seen=0, loop_count=0),
        "78202A0002": VehicleState(body_type="24390", station="25IS010", flag="0", last_event_ts=ts0, entry_ts=ts0, exits_seen=0, loop_count=0),
        "78202A0003": VehicleState(body_type="24390", station="25IS010", flag="0", last_event_ts=ts0, entry_ts=ts0, exits_seen=0, loop_count=0),
        "78202A0004": VehicleState(body_type="24390", station="25IS010", flag="0", last_event_ts=ts0, entry_ts=ts0, exits_seen=0, loop_count=0),
    }
    pool = _MockPool(vehs)
    # rem 值：A0001/A0002 rem=1h（≤budget 6h→计 1）、A0003 rem=100h（>budget→计 0）、A0004 rem=None（no-ETA→计 0）
    rem_map = {"78202A0001": 3600.0, "78202A0002": 3600.0, "78202A0003": 360000.0, "78202A0004": None}
    def _mock_rem_of(v, t, tables, comp_excl):
        return rem_map.get(v.body_id if hasattr(v, "body_id") else None)
    # VehicleState 无 body_id 字段（pool 键才是 body_id）→ 用 station+flag 区分不了，改用调用序
    _order = ["78202A0001", "78202A0002", "78202A0003", "78202A0004"]
    _it = iter(rem_map[b] for b in _order)
    def _mock_rem_of_seq(v, t, tables, comp_excl):
        return next(_it)
    P.rem_of = _mock_rem_of_seq
    try:
        tables = {"plan": {}, "share": {}, "day_act": {}, "p5": {"day": 0.472, "mid": 0.556}, "A": 300, "rem": {}}
        r = predict(None, pool, s, t, tables, frozenset(), _cfg(plan_anchor_enabled=1))
        assert r["plan_source"] == "fallback_rem", f"src={r['plan_source']}"
        assert r["plan_reliable"] is False
        assert abs(r["pred"] - 2.0) < 1e-9, f"pred={r['pred']}（期望二值和=2，非 A=300）"
        assert r["A"] == 300
    finally:
        P.rem_of = _real_rem_of

def test_f1_fallback_zero_drift_plan_day():
    """F1 零漂移：有计划日 → 走 plan_anchor（不触发回退），pred=H_plan（650），pred_source=plan_anchor。"""
    from spike_w3.predictor import predict
    from zoneinfo import ZoneInfo
    CST = ZoneInfo("Asia/Shanghai")
    day = datetime(2026, 10, 13, tzinfo=CST)
    s = _Shift("day", day.date(), day.replace(hour=5, tzinfo=CST), day.replace(hour=4, minute=45, tzinfo=CST), day.replace(hour=16, minute=30, tzinfo=CST))
    t = day.replace(hour=10, tzinfo=CST)
    tables = {"plan": {"2026-10-13": (11, 11, 1000)}, "share": {"2026-10-13": 0.65},
              "day_act": {}, "p5": {"day": 0.472, "mid": 0.556}, "A": 300}
    r = predict(None, None, s, t, tables, frozenset(), _cfg(plan_anchor_enabled=1))
    assert r["plan_source"] == "plan_anchor", f"src={r['plan_source']}（有计划日不应回退）"
    assert r["plan_reliable"] is True
    assert abs(r["pred"] - 650) < 1, f"pred={r['pred']}（期望 H_plan=650）"

def test_no_plan_fallback():
    """无计划 → 回退（source=plan_anchor_fallback，pred=A 外推或 0）。"""
    day = datetime(2026, 10, 9)
    s = _Shift("day", day.date(), day.replace(hour=5), day.replace(hour=4, minute=45), day.replace(hour=16, minute=30))
    t = day.replace(hour=10)
    tables = {"plan": {}, "share": {}, "day_act": {}, "p5": {"day": 0.472, "mid": 0.556}, "A": 250}
    r = plan_anchor_predict(None, s, t, tables, _cfg())
    assert r["source"] == "plan_anchor_fallback", f"src={r['source']}"
    assert r["pred"] is not None


def test_disabled_returns_none():
    """plan_anchor_enabled=0 → plan_anchor_predict 返回 None（predict 走原逐车逻辑）。"""
    day = datetime(2026, 10, 13)
    s = _Shift("day", day.date(), day.replace(hour=5), day.replace(hour=4, minute=45), day.replace(hour=16, minute=30))
    t = day.replace(hour=10)
    tables = {"plan": {"2026-10-13": (11, 11, 1000)}, "share": {"2026-10-13": 0.65},
              "day_act": {}, "p5": {"day": 0.472, "mid": 0.556}, "A": 300}
    r = plan_anchor_predict(None, s, t, tables, _cfg(plan_anchor_enabled=0))
    assert r is None


def test_pf_day_share_one():
    """PF 日（mid_hours=None）→ share=1.0，日班门控不启用。plan 220，A 83。"""
    day = datetime(2026, 10, 12)
    s = _Shift("day", day.date(), day.replace(hour=5), day.replace(hour=4, minute=45), day.replace(hour=16, minute=30))
    t = day.replace(hour=10)
    tables = {"plan": {"2026-10-12": (11, None, 220)}, "share": {}, "day_act": {},
              "p5": {"day": 0.472, "mid": 0.556}, "A": 83}
    r = plan_anchor_predict(None, s, t, tables, _cfg())
    # PF 日 share=1.0 → H_plan=220；门控不启用（mid_h is None）→ pred=220
    assert abs(r["pred"] - 220) < 1, f"pred={r['pred']}"
    assert r["plan_reliable"] is True


def test_negative_h_plan_fallback():
    """B1：day_act > total_plan → 负 H_plan → 回退（plan_reliable=False）。"""
    day = datetime(2026, 10, 19)
    s = _Shift("mid", day.date(), day.replace(hour=16, minute=30), day.replace(hour=16, minute=30), (day + timedelta(days=1)).replace(hour=4))
    t = day.replace(hour=21, minute=30)
    tables = {"plan": {"2026-10-19": (8, None, 120)}, "share": {"2026-10-19": 0.65},
              "day_act": {"2026-10-19": 200}, "p5": {"day": 0.472, "mid": 0.556}, "A": 50}
    r = plan_anchor_predict(None, s, t, tables, _cfg())
    # H_plan=120−200=−80 <0 → 回退，pred=A=50，plan_reliable=False
    assert r["source"] == "plan_anchor_fallback"
    assert r["plan_reliable"] is False
    assert abs(r["pred"] - 50) < 1


def test_day_act_missing_fallback():
    """B3：day_act 缺失（不在表里）→ 回退（非静默 0）。"""
    day = datetime(2026, 10, 21)
    s = _Shift("mid", day.date(), day.replace(hour=16, minute=30), day.replace(hour=16, minute=30), (day + timedelta(days=1)).replace(hour=4))
    t = day.replace(hour=21, minute=30)
    tables = {"plan": {"2026-10-21": (11, 11, 1000)}, "share": {"2026-10-21": 0.65},
              "day_act": {}, "p5": {"day": 0.472, "mid": 0.556}, "A": 150}
    r = plan_anchor_predict(None, s, t, tables, _cfg())
    assert r["source"] == "plan_anchor_fallback"
    assert r["plan_reliable"] is False
    assert r.get("fallback_reason") == "day_act_missing"


def test_stale_skips_gate():
    """N4：stale=True（ETL 断流）→ 跳过门控（A 不可信）+ plan_reliable=False。"""
    day = datetime(2026, 10, 15)
    s = _Shift("day", day.date(), day.replace(hour=5), day.replace(hour=4, minute=45), day.replace(hour=16, minute=30))
    t = day.replace(hour=10)
    tables = {"plan": {"2026-10-15": (11, 11, 1040)}, "share": {"2026-10-15": 0.65},
              "day_act": {}, "p5": {"day": 0.472, "mid": 0.556}, "A": 0}
    r = plan_anchor_predict(None, s, t, tables, _cfg(), stale=True)
    # A=0 → dprog=−1.0，但 stale → 跳过门控 → pred=H_plan=676（不被错砍 30%），plan_reliable=False
    assert r["source"] == "plan_anchor"
    assert r["gated"] is False
    assert r["plan_reliable"] is False
    assert abs(r["pred"] - 676) < 1, f"pred={r['pred']}"


def test_predict_integration():
    """predict() 集成层：开关开走 plan-anchor（返回 plan_source/plan_reliable），开关关走原逐车（None）。"""
    from spike_w3.predictor import predict
    from zoneinfo import ZoneInfo
    CST = ZoneInfo("Asia/Shanghai")
    day = datetime(2026, 10, 13)
    s = _Shift("day", day.date(), day.replace(hour=5, tzinfo=CST), day.replace(hour=4, minute=45, tzinfo=CST), day.replace(hour=16, minute=30, tzinfo=CST))
    t = day.replace(hour=10, tzinfo=CST)
    tables = {"plan": {"2026-10-13": (11, 11, 1000)}, "share": {"2026-10-13": 0.65},
              "day_act": {}, "p5": {"day": 0.472, "mid": 0.556}, "A": 300}
    # 开关开 → 走 plan-anchor
    r_on = predict(None, None, s, t, tables, frozenset(), _cfg(plan_anchor_enabled=1))
    assert r_on["plan_source"] == "plan_anchor"
    assert r_on["plan_reliable"] is True
    assert abs(r_on["pred"] - 650) < 1
    # 开关关 → 原逐车逻辑（pool=None 会报错，但 plan_anchor_predict 返回 None 后走原逻辑）
    # 这里只验证开关关时 plan_anchor_predict 返回 None（不短路）
    assert plan_anchor_predict(None, s, t, tables, _cfg(plan_anchor_enabled=0)) is None


def test_b080_floor_binding():
    """工单B P1 B080：日班超产（day_act/total>阈值）→ h_plan 托底到公平份额，不门控。
    total=780, day_act=627, share=0.6048 → h_plan_raw=153, fair_mid=0.8×780×0.3952=246.6。
    托底后 h=246.6，e_day=627/471.7−1=+0.329（>0），mprog 健康 → 不门，pred=246.6。hplan_floored=True。"""
    day = datetime(2026, 9, 29)
    s = _Shift("mid", day.date(), day.replace(hour=16, minute=30), day.replace(hour=16, minute=30), (day + timedelta(days=1)).replace(hour=4), type="10h")
    t = day.replace(hour=21, minute=30)  # 5h 锚点
    tables = {"plan": {"2026-09-29": (11, 10, 780)}, "share": {"2026-09-29": 0.6048},
              "day_act": {"2026-09-29": 627}, "p5": {"2026-09-29": {"day": 0.472, "mid": 0.556}},
              "p8": {"2026-09-29": {"day": 0.70, "mid": 0.85}}, "A": 137, "anchor_A": 137}
    r = plan_anchor_predict(None, s, t, tables, _cfg())
    fair_mid = 0.8 * 780 * (1 - 0.6048)  # =246.63
    assert abs(r["h_plan"] - fair_mid) < 1, f"h_plan={r['h_plan']}（应托底到 fair_mid={fair_mid}）"
    assert r["hplan_floored"] is True, f"hplan_floored={r['hplan_floored']}（应 True）"
    assert abs(r["pred"] - fair_mid) < 1, f"pred={r['pred']}（不门控，=托底后 h）"
    assert r["source"] == "plan_anchor", f"source={r['source']}（不门控）"


def test_a8_10_blindspot_8h_single_condition():
    """工单B P1 A8_10：日班达标（e_day=0≥0）+ 中班 8h 慢（mprog8<-0.10）→ 5h 双条件不触发，
    8h mprog8 单条件触发，pred 用 mprog8 下调。修 11-03 mid 型盲区。
    total=1000, day_act=650（share=0.65，e_day=0），h=350（无托底）。A5=194→mprog=0（5h 健康）。
    A8=185, p8_mid=0.60 → mprog8=185/210−1=−0.119（<−0.10）→ 8h 门控。pred=350×0.881=308.4。
    （旧双条件：e_day=0 不<−0.10 → 8h 不触发 → pred=350。A8_10 改为 308.4。）"""
    day = datetime(2026, 10, 15)
    s = _Shift("mid", day.date(), day.replace(hour=16, minute=30), day.replace(hour=16, minute=30), (day + timedelta(days=1)).replace(hour=4))
    t = (day + timedelta(days=1)).replace(hour=0, minute=30)  # ≥ 8h 锚点
    tables = {"plan": {"2026-10-15": (11, 11, 1000)}, "share": {"2026-10-15": 0.65},
              "day_act": {"2026-10-15": 650}, "p5": {"2026-10-15": {"day": 0.472, "mid": 0.556}},
              "p8": {"2026-10-15": {"day": 0.70, "mid": 0.60}}, "A": 194, "anchor_A": 194, "anchor8_A": 185}
    r = plan_anchor_predict(None, s, t, tables, _cfg())
    assert r["gated"] is True, f"8h mprog8 单条件应触发：{r}"
    assert abs(r["mprog8"] - (185 / (350 * 0.60) - 1)) < 1e-6, f"mprog8={r['mprog8']}"
    # pred 用 mprog8 下调：350×max(1+mprog8, 0.50)；mprog8=185/210−1=−0.119
    expected = 350 * (1 + (185 / 210 - 1))
    assert abs(r["pred"] - expected) < 1, f"pred={r['pred']} 期望={expected}（mprog8 下调）"
    # 若仍用 e_day 下调（旧行为）：350×max(1+0,0.50)=350，与 mprog8 下调可区分
    assert abs(r["pred"] - 350) > 5, f"pred={r['pred']}（应≠350，证 mprog8 下调非 e_day）"


def test_a8_10_eff_switch_mprog8():
    """工单B P1 A8_10：eff 切换——e_day 与 mprog8 都<−thr 但 5h 未触发（mprog 健康），
    8h 门触发时下调用 mprog8 非 e_day。e_day=−0.05、mprog8=−0.15 → pred=h×0.85（非 h×0.95）。
    total=1000, share=0.65, day_act=617.5（e_day=617.5/650−1=−0.05），h=382.5。
    A5=202→mprog=202/212.7−1=−0.05（健康，5h 不门）；A8=195, p8_mid=0.60→mprog8=195/229.5−1=−0.15。"""
    day = datetime(2026, 10, 16)
    s = _Shift("mid", day.date(), day.replace(hour=16, minute=30), day.replace(hour=16, minute=30), (day + timedelta(days=1)).replace(hour=4))
    t = (day + timedelta(days=1)).replace(hour=0, minute=30)
    tables = {"plan": {"2026-10-16": (11, 11, 1000)}, "share": {"2026-10-16": 0.65},
              "day_act": {"2026-10-16": 617.5}, "p5": {"2026-10-16": {"day": 0.472, "mid": 0.556}},
              "p8": {"2026-10-16": {"day": 0.70, "mid": 0.60}}, "A": 202, "anchor_A": 202, "anchor8_A": 195}
    r = plan_anchor_predict(None, s, t, tables, _cfg())
    assert r["gated"] is True, f"8h 门应触发：{r}"
    # pred 用 mprog8=−0.15 下调：382.5×0.85=325.1；若用 e_day=−0.05 则 382.5×0.95=363.4
    expected = 382.5 * 0.85
    assert abs(r["pred"] - expected) < 1, f"pred={r['pred']} 期望={expected}（mprog8 下调）"
    assert abs(r["pred"] - 382.5 * 0.95) > 5, f"pred={r['pred']}（应≠363.4，证 eff=mprog8 非 e_day）"


def test_b080_binding_blocks_5h_gate():
    """工单B P1 B080 绑定交互：绑定⇒e_day>0⇒5h 双条件（需 e_day<−0.10）数学上不触发。
    total=780, day_act=627, share=0.6048→e_day=+0.329（>0），托底 h=246.6。
    A5=100→mprog=100/137.1−1=−0.271（<−0.10，但 e_day>0 → 5h 不门）；A8 健康（mprog8≥−0.10）→ 8h 不门。
    ⇒ gated=False（证 5h 被绑定阻挡，8h 也健康）。"""
    day = datetime(2026, 9, 29)
    s = _Shift("mid", day.date(), day.replace(hour=16, minute=30), day.replace(hour=16, minute=30), (day + timedelta(days=1)).replace(hour=4), type="10h")
    t = (day + timedelta(days=1)).replace(hour=0, minute=30)  # ≥8h 锚点，8h 块会执行
    tables = {"plan": {"2026-09-29": (11, 10, 780)}, "share": {"2026-09-29": 0.6048},
              "day_act": {"2026-09-29": 627}, "p5": {"2026-09-29": {"day": 0.472, "mid": 0.556}},
              "p8": {"2026-09-29": {"day": 0.70, "mid": 0.85}}, "A": 100, "anchor_A": 100, "anchor8_A": 200}
    # mprog=100/(246.6×0.556)−1=100/137.1−1=−0.271（<−0.10，但 e_day=+0.329>0 → 5h 不门）
    # mprog8=200/(246.6×0.85)−1=200/209.6−1=+0.046（健康，8h 不门）
    r = plan_anchor_predict(None, s, t, tables, _cfg())
    assert r["gated"] is False, f"绑定⇒e_day>0⇒5h 不门，8h 健康不门 → gated=False：{r}"
    assert r["source"] == "plan_anchor", f"source={r['source']}"


if __name__ == "__main__":
    import pytest
    sys.exit(pytest.main([__file__, "-v"]))
