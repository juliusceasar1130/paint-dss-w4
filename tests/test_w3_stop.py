# -*- coding: utf-8 -*-
"""M1 停工钳制 build_stop_baseline 启动聚合（W5-P1 票2，docs/21 §1.2.1）。

全离线：不连库（FakeConn 固定行集，prior art = test_w3_alpha.py::
test_build_takt_baseline_p50_and_fallback）。覆盖：
- SQL 形状：elapsed-sec P99 口径（SQL 零排序——禁 timestamptz 直排
  UndefinedFunction / 禁 ::time 排序跨午夜 23:55 错移）、站名单引号、归班口径；
- P99 计算（_percentile_cont = Postgres percentile_cont 线性插值同口径）；
- 跨午夜口径：合成 16:30→04:00 跨午夜行集，P99 落次日 02:00 带（非 23:55）；
- 样本不足（n<min_samples）回退最近班次型（同 takt 回退模式）；
- 漂移标志写入（学习窗 P99 vs 近 4 周 P99，差>30min → True、不自动改）。
"""
from datetime import date, datetime, timedelta

from spike_w3.common import EXIT_STATIONS
from test_w3_alpha import CST, FakeConn, FakeCursor


def _mid_start(day: date) -> datetime:
    return datetime(day.year, day.month, day.day, 16, 30, tzinfo=CST)


def _day_start(day: date) -> datetime:
    return datetime(day.year, day.month, day.day, 5, 0, tzinfo=CST)


# 学习窗 03-01 → 04-15（46 天）：recent_lo = 04-16 − 28d = 03-19 00:00。
# - 日型：46 天均 11h（c05=30 ≥ 30）
# - 中型：03-01..03-16 = 8h（last_min 420 ∈ [300,510)）；03-17..04-15 = 10h（570 ∈ [510,630)）
# - 出口事件（kind, shift_day, ts）：
#   中班 8h  03-05: 3 台 elapsed [30000,30100,30200]（n=3 <5 → 回退 10h；均早于 recent_lo）
#   中班 10h 03-17: 6 台 elapsed [30000..30300, 44000, 44100]（极端值 = 03-18 04:43/04:45，
#          跨午夜但 hh=4 <5 仍归中班；ts 均早于 recent_lo → 只进学习池）
#   中班 10h 04-01: 6 台 elapsed [30000..30500]（晚于 recent_lo → 只进近 4 周池）
#          → 学习 P99 = 44089.0 / 近 4 周 P99 = 30495.0 → 差 13594s > 1800s → is_drift=True
#   日班 11h 04-10: 5 台 elapsed [10000..14000]（全晚于 recent_lo）
#          → 学习 P99 = 近 4 周 P99 = 13960.0 → is_drift=False
DT_0301 = datetime(2026, 3, 1, 0, 0, tzinfo=CST)
DAYTYPE_ROWS_46 = [(DT_0301 + timedelta(days=i), 5000, 30, 0, 0) for i in range(46)]
MIDLAST_ROWS_46 = [
    (DT_0301 + timedelta(days=i), 420 if i < 16 else 570) for i in range(46)
]
EVENT_ROWS_46 = (
    [("mid", date(2026, 3, 5), _mid_start(date(2026, 3, 5)) + timedelta(seconds=e))
     for e in (30000, 30100, 30200)]
    + [("mid", date(2026, 3, 17), _mid_start(date(2026, 3, 17)) + timedelta(seconds=e))
       for e in (30000, 30100, 30200, 30300, 44000, 44100)]
    + [("mid", date(2026, 4, 1), _mid_start(date(2026, 4, 1)) + timedelta(seconds=e))
       for e in (30000, 30100, 30200, 30300, 30400, 30500)]
    + [("day", date(2026, 4, 10), _day_start(date(2026, 4, 10)) + timedelta(seconds=e))
       for e in (10000, 11000, 12000, 13000, 14000)]
)


def _conn46():
    cur = FakeCursor([DAYTYPE_ROWS_46, MIDLAST_ROWS_46, EVENT_ROWS_46])
    return FakeConn(cur), cur


def test_build_stop_baseline_sql_shape_and_p99_fallback_drift():
    from spike_w3.predictor import _STOP_ELAPSED_SQL, build_stop_baseline

    # SQL 形状（elapsed-sec P99 唯一口径，agy 隐患①② 2026-10-16 实证坐实）：
    # 站名是字符串值 → 单引号（Postgres 双引号 = 标识符，2026-09-25 M9 实测炸过）
    for st in EXIT_STATIONS:
        assert f"'{st}'" in _STOP_ELAPSED_SQL and f'"{st}"' not in _STOP_ELAPSED_SQL
    # 占位符恰 2 个（窗边界）
    assert _STOP_ELAPSED_SQL.count("%s") == 2
    # 禁两种错法：① timestamptz 直排 → UndefinedFunction（SQL 内无任何 percentile/排序）；
    # ② ::time 排序 → 跨午夜逆转、P99 错移 23:55。P99 在 Python 对流逝秒数取
    assert "WITHIN GROUP" not in _STOP_ELAPSED_SQL
    assert "ORDER BY" not in _STOP_ELAPSED_SQL
    assert "::time" not in _STOP_ELAPSED_SQL
    # 归班口径同 takt 小时桶：hh 5..15 → 当日日班；hh ≥ 16 → 当日中班；hh ≤ 4 → 前日中班
    assert 'extract(hour FROM "DATE_EVT") >= 16' in _STOP_ELAPSED_SQL
    assert '"DATE_EVT"::date - 1' in _STOP_ELAPSED_SQL

    # 三条查询：前两条 = W2 类型自学（参数 = 窗边界），第三条 = 逐车流逝秒数
    _conn, cur = _conn46()
    r = build_stop_baseline(_conn, "2026-03-01", "2026-04-15", 5)
    assert len(cur.queries) == 3
    win = (datetime(2026, 3, 1, tzinfo=CST), datetime(2026, 4, 16, tzinfo=CST))
    assert [q[1] for q in cur.queries] == [win, win, win]

    # min_samples=5（stop_map 五元组 = (stop_sec, n, source, recent_p99_sec, is_drift)）：
    #  ('mid','10h') 直接：n=12 ≥5 → 学习 P99=44089.0，近 4 周 P99=30495.0 → is_drift=True
    #  ('mid','8h')  n=3 <5 → 回退最近班次型 10h（工时距离 2 < 3）→ 值全抄直接数据
    #  ('mid','11h') 无直接数据 → 回退 10h（距离 1 最近）
    #  ('day','11h') 直接：n=5 ≥5 → P99=13960.0，近 4 周同池 → is_drift=False
    #  ('day','8h'/'10h') 无直接数据 → 回退 11h
    assert r[("mid", "10h")] == (44089.0, 12, "direct", 30495.0, True)
    assert r[("mid", "8h")] == (44089.0, 12, "fallback_10h", 30495.0, True)
    assert r[("mid", "11h")] == (44089.0, 12, "fallback_10h", 30495.0, True)
    assert r[("day", "11h")] == (13960.0, 5, "direct", 13960.0, False)
    assert r[("day", "10h")] == (13960.0, 5, "fallback_11h", 13960.0, False)
    assert r[("day", "8h")] == (13960.0, 5, "fallback_11h", 13960.0, False)
    # 六键齐全（回退键存在，票1 effective_stop_cutoff 用 stop_map.get 一行绑定）
    assert set(r) == {(k, t) for k in ("day", "mid") for t in ("8h", "10h", "11h")}

    # min_samples=13（> 池内最大 n=12）：无直接、回退目标亦不足 → 无基准（键缺失）
    r2 = build_stop_baseline(_conn46()[0], "2026-03-01", "2026-04-15", 13)
    assert r2 == {}


def test_build_stop_baseline_midnight_p99_band():
    from spike_w3.predictor import _percentile_cont, build_stop_baseline

    # 跨午夜口径：合成 16:30→04:00 跨午夜行集（04-15 16:30 → 04-16 02:00 含端点、
    # 6min 步长、96 台）→ 流逝秒 [0, 360, ..., 34200] → P99 = 33858.0s = 次日 01:54:18。
    # 02:00 末车跨午夜（hh=2 <5 → 归前日中班、流逝 34200s）——若按 ::time 排序该事件会
    # 落到排序前端、P99 错移至 23:55 带（≈72000s+），elapsed-sec 口径下必落次日 02:00 带。
    start = _mid_start(date(2026, 4, 15))
    events = [("mid", date(2026, 4, 15), start + timedelta(minutes=6 * i))
              for i in range(96)]
    conn = FakeConn(FakeCursor([
        [(datetime(2026, 4, 15, tzinfo=CST), 5000, 30, 0, 0)],  # 日班 11h
        [(datetime(2026, 4, 15, tzinfo=CST), 660)],            # 末事件 660min ≥ 630 → 11h
        events,
    ]))
    r = build_stop_baseline(conn, "2026-04-15", "2026-04-15", 10)
    stop_sec, n, source, recent_sec, drift = r[("mid", "11h")]
    assert (stop_sec, n, source, recent_sec, drift) == (33858.0, 96, "direct", 33858.0, False)
    # P99 落次日 02:00 带（01:00–04:00 = 32400–36000s），非 23:55 错移带
    assert 32400.0 < stop_sec < 36000.0
    assert stop_sec < 43200.0  # 23:55 伪影 ≈ 72000s+，明显不在本区
    # 02:00 末车流逝 = 34200s（非负、非 24h 偏移）；P99 线性插值精确复核
    assert _percentile_cont([i * 360.0 for i in range(96)], 0.99) == 33858.0
    # 样本不足型回退 11h（五元组全抄直接数据、仅 source 变）
    assert r[("mid", "8h")] == (33858.0, 96, "fallback_11h", 33858.0, False)
    assert r[("mid", "10h")] == (33858.0, 96, "fallback_11h", 33858.0, False)
    # 无日班事件 → 日班无键（无基准语义同 takt，票1 日班硬守卫本就不消费日班停工时刻）
    assert set(r) == {("mid", t) for t in ("8h", "10h", "11h")}


def test_build_stop_baseline_no_recent_sample_sentinel():
    from spike_w3.predictor import build_stop_baseline

    # 全样本在 03-05（早于 recent_lo=03-19，近 4 周窗内 0 样本）：
    # recent_p99_sec = 0.0（无漂移证据哨兵）、is_drift = False。
    # 中型 46 天均 10h（last_min 570）；中班 10h 03-05 10 台 elapsed [30000..30900]
    # → 学习 P99 = 30800 + 0.91*100 = 30891.0。
    events = [("mid", date(2026, 3, 5), _mid_start(date(2026, 3, 5)) + timedelta(seconds=e))
              for e in range(30000, 31000, 100)]
    conn = FakeConn(FakeCursor([DAYTYPE_ROWS_46,
                                [(DT_0301 + timedelta(days=i), 570) for i in range(46)],
                                events]))
    r = build_stop_baseline(conn, "2026-03-01", "2026-04-15", 5)
    assert r[("mid", "10h")] == (30891.0, 10, "direct", 0.0, False)
    assert r[("mid", "8h")] == (30891.0, 10, "fallback_10h", 0.0, False)
    assert r[("mid", "11h")] == (30891.0, 10, "fallback_10h", 0.0, False)
    assert set(r) == {("mid", t) for t in ("8h", "10h", "11h")}


def test_percentile_cont_linear_interpolation():
    from spike_w3.predictor import _percentile_cont

    # Postgres percentile_cont 同口径（R-7 线性插值，rank = q*(n-1)）
    assert _percentile_cont([float(i) for i in range(1, 101)], 0.99) == 99.01
    assert _percentile_cont([0.0, 100.0], 0.99) == 99.0
    assert _percentile_cont([5.0], 0.99) == 5.0
    assert _percentile_cont([], 0.99) is None
