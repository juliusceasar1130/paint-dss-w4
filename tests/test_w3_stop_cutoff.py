# -*- coding: utf-8 -*-
"""M1 停工钳制 effective_stop_cutoff 纯函数单测（W5-P1 票1；Phase 1 spec 2026-10-16 agy 复审定案）。

全离线：不连库；全合成驱动（Shift + stop_map 五元组 + t / recent_flow / stale）。
四态 + 日班硬守卫 + stop_map tuple 解包。
E1 修：默认截止 = 学习停工（P99≈02:00），非名义 shift.end（旧逻辑 21:30 锚点不触发钳制）。
"""
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from spike_w3.common import Shift

CST = ZoneInfo("Asia/Shanghai")

# 中班 11h（09-08 开班 16:30 → 09-09 04:00 收，MID_END_TIMES 口径）；
# 学习停工 P99 ≈ 02:00（本周 5 夜实测中心）→ stop_sec = 次日02:00 − 16:30 = 9.5h = 34200s
ATTR = datetime(2026, 9, 8, 16, 30, tzinfo=CST)
END = datetime(2026, 9, 9, 4, 0, tzinfo=CST)
LEARNED_STOP = ATTR + timedelta(seconds=34200)  # 09-09 02:00


def _mid(type_="11h"):
    return Shift(kind="mid", day=date(2026, 9, 8), work_start=ATTR,
                 attr_start=ATTR, end=END, type=type_)


def _day():
    return Shift(kind="day", day=date(2026, 9, 8),
                 work_start=datetime(2026, 9, 8, 5, 0, tzinfo=CST),
                 attr_start=datetime(2026, 9, 8, 4, 45, tzinfo=CST),
                 end=datetime(2026, 9, 8, 16, 30, tzinfo=CST), type="11h")


def _stop_map():
    """stop_map 五元组契约（父 spec 定案）：(stop_sec, n, source, recent_p99_sec, is_drift)。"""
    return {("mid", "11h"): (34200.0, 120, "direct", 34200.0, False)}


def test_normal_night_returns_learned_stop():
    """正常夜：t=21:30 考核锚点（≤ 学习停工）、无流水 → 学习停工 02:00（E1 修，非 04:00）。"""
    from spike_w3.predictor import effective_stop_cutoff

    assert effective_stop_cutoff(_mid(), datetime(2026, 9, 8, 21, 30, tzinfo=CST),
                                 0, _stop_map(), False) == LEARNED_STOP


def test_catchup_night_returns_shift_end():
    """追赶夜：t>学习停工 且 近30min 有真实流水（线未停）→ 名义 shift.end 04:00。

    边界：t 恰等于学习停工（02:00:00）不触发覆盖 → 仍学习停工。"""
    from spike_w3.predictor import effective_stop_cutoff

    assert effective_stop_cutoff(_mid(), datetime(2026, 9, 9, 2, 30, tzinfo=CST),
                                 3, _stop_map(), False) == END
    # t == 学习停工（不 >）→ 不覆盖
    assert effective_stop_cutoff(_mid(), LEARNED_STOP,
                                 3, _stop_map(), False) == LEARNED_STOP


def test_pf_night_no_override():
    """PF 停产夜：t>学习停工 但 无流水 → 不触发覆盖，返回学习停工。"""
    from spike_w3.predictor import effective_stop_cutoff

    assert effective_stop_cutoff(_mid(), datetime(2026, 9, 9, 3, 0, tzinfo=CST),
                                 0, _stop_map(), False) == LEARNED_STOP


def test_stale_freezes_override_falls_back_learned():
    """STALE：新鲜度 guard 冻结流水，即使 t>学习停工 且 recent_flow>0 也不覆盖 → 学习默认。"""
    from spike_w3.predictor import effective_stop_cutoff

    assert effective_stop_cutoff(_mid(), datetime(2026, 9, 9, 2, 30, tzinfo=CST),
                                 3, _stop_map(), True) == LEARNED_STOP


def test_normal_night_with_flow_still_learned_stop():
    """覆盖三条件缺一即不触发：t≤学习停工 但有流水 → 仍学习停工。"""
    from spike_w3.predictor import effective_stop_cutoff

    assert effective_stop_cutoff(_mid(), datetime(2026, 9, 8, 21, 30, tzinfo=CST),
                                 7, _stop_map(), False) == LEARNED_STOP


def test_day_shift_hard_guard():
    """日班硬守卫：kind=day 首行直接返回 shift.end（16:30），零侵入——
    不查 stop_map、不消费流水，不依赖「学出的日班 P99 恰好≈16:30」的巧合。"""
    from spike_w3.predictor import effective_stop_cutoff

    day = _day()
    assert effective_stop_cutoff(
        day, datetime(2026, 9, 8, 10, 0, tzinfo=CST), 7, _stop_map(), False) == day.end


def test_stop_map_tuple_unpack_aware():
    """五元组解包 [0] 流逝秒数 → aware datetime；严禁 datetime 与 tuple 直比（不抛类型错）。"""
    from spike_w3.predictor import effective_stop_cutoff

    t = datetime(2026, 9, 8, 21, 30, tzinfo=CST)
    cut = effective_stop_cutoff(_mid(), t, 0, _stop_map(), False)
    assert isinstance(cut, datetime) and cut.tzinfo is not None  # aware Asia/Shanghai
    assert cut == LEARNED_STOP  # = attr_start + timedelta(seconds=34200.0) 精确相等
    # 元数据位不被误消费：stop_sec 取整边界仍按 [0] 秒数（34199.5 → attr+34199.5s）
    sm = {("mid", "11h"): (34199.5, 120, "direct", 34200.0, True)}
    assert effective_stop_cutoff(_mid(), t, 0, sm, False) == ATTR + timedelta(seconds=34199.5)


def test_stop_map_none_or_missing_key_returns_end():
    """stop_map=None 或该 (kind,type) 无条目 → 名义 shift.end（不钳制，W4 既有行为）。"""
    from spike_w3.predictor import effective_stop_cutoff

    t = datetime(2026, 9, 8, 21, 30, tzinfo=CST)
    assert effective_stop_cutoff(_mid(), t, 0, None, False) == END
    assert effective_stop_cutoff(_mid(), t, 0, {}, False) == END
    assert effective_stop_cutoff(_mid(), t, 0, {("mid", "8h"): (18000.0, 50, "direct", 18000.0, False)}, False) == END


def test_tz_discipline():
    """tz 纪律同 T2/T3：naive t / naive shift 抛 TypeError。"""
    from spike_w3.predictor import effective_stop_cutoff

    try:
        effective_stop_cutoff(_mid(), datetime(2026, 9, 8, 21, 30), 0, _stop_map(), False)
        raise AssertionError("naive t 未抛 TypeError")
    except TypeError:
        pass
    naive = Shift(kind="mid", day=date(2026, 9, 8), work_start=ATTR.replace(tzinfo=None),
                  attr_start=ATTR.replace(tzinfo=None), end=END.replace(tzinfo=None), type="11h")
    try:
        effective_stop_cutoff(naive, datetime(2026, 9, 8, 21, 30, tzinfo=CST), 0, _stop_map(), False)
        raise AssertionError("naive shift 未抛 TypeError")
    except TypeError:
        pass
