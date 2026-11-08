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


if __name__ == "__main__":
    import pytest
    sys.exit(pytest.main([__file__, "-v"]))
