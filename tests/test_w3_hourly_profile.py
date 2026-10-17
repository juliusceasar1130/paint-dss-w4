# -*- coding: utf-8 -*-
"""W5-P4 票1 build_hourly_profile 聚合流速剖面学习（spec v2 2026-10-17，
长窗 PG 学全厂 (班次型 × 工时档 × 日内小时) 出口速率 P50 剖面）。

离线单测不连库（FakeConn 固定行集，prior art = test_w3_alpha.py /
test_w3_stop.py 模式）：
- P50 分桶正确：合成出口事件流 → 日班 早高峰高/午餐低/交接低/收班降，中班晚间凹陷；
- 归班边界：04:45 切日班/前日中班，16:30:00 整归中班（左闭右开划分）；
- 工时档优先级：dss.dim_weekly_plan 行存在 → 用计划值（覆盖自学）；
  行在而该侧 NULL（休息日）→ 当日出口事件剔除；无行 → detect_* 自学回退；
- SQL 形状：4 下线点单引号站名单、LIKE '78202%%'（psycopg2 %% 转义）、零排序、
  占位符与查询次序（4 查：计划 → 日型自学 → 中型自学 → 出口事件流）。
真库 smoke：全生产日窗 2026-04-15..10-15（04-14 首事件 16:36 为残日、
10-16 截断 14:38 非完整日），断言日班 11h 10 点 P50 < 早高峰、15 点 P50 <
午后——行政作息凹陷存在（DB 不可达自动 skip）。
"""
import socket
from datetime import date, datetime, timedelta

import pytest

from spike_w3 import common
from spike_w3.common import EXIT_STATIONS
from test_w3_alpha import CST, FakeConn, FakeCursor


def _ev(day: date, h: int, m: int = 0, s: int = 0):
    """出口事件行（单列 DATE_EVT，aware Asia/Shanghai）。"""
    return (datetime(day.year, day.month, day.day, h, m, s, tzinfo=CST),)


# 学习窗 04-13..04-16（4 天）：无周计划行 → 全走类型自学回退。
# - 日型：4 天均 11h（c05=30 ≥ 30）
# - 中型：04-13/04-14/04-16 = 10h（末事件 570min ∈ [510,630)）；04-15 = 8h（420min ∈ [300,510)）
D13, D14, D15, D16 = (date(2026, 4, d) for d in (13, 14, 15, 16))
DAYTYPE_ROWS = [(datetime(d.year, d.month, d.day, tzinfo=CST), 5000, 30, 0, 0)
                for d in (D13, D14, D15, D16)]
MIDLAST_ROWS = [(D13, 570), (D14, 570), (D15, 420), (D16, 570)]

# 日班 11h 日内形状（一日一桶，计数 = 那生产小时出车速率）：
# 早高峰 06-09h 冲量 → 午餐 10h 断崖 → 午后 11-14h → 交接 15h 凹陷 → 收班 16h 降
DAY_SHAPE = {5: 50, 6: 100, 7: 110, 8: 105, 9: 100,
             10: 30, 11: 90, 12: 95, 13: 100, 14: 90, 15: 25, 16: 15}
# 中班 10h 日内形状：晚高峰 16-17h → 就餐 18h 凹陷 → 19-21h → 拖尾 22-23h →
# 次日凌晨 0-1h（归前日中班）
MID10_SHAPE = {16: 120, 17: 130, 18: 40, 19: 110, 20: 115, 21: 110, 22: 60, 23: 30,
               0: 20, 1: 15}
# 中班 8h（04-15）：窗末 01:00，无 2h 后拖尾
MID8_SHAPE = {16: 120, 17: 130, 18: 40, 19: 110, 20: 115, 21: 50, 22: 20, 0: 20}


def _exit_rows() -> list:
    rows = []
    for d in (D13, D14, D15, D16):
        for h, n in DAY_SHAPE.items():
            rows += [_ev(d, h) for _ in range(n)]
    for d in (D13, D14, D16):          # 10h 中班（04-16 的凌晨拖尾落 04-17，窗外无）
        for h, n in MID10_SHAPE.items():
            day = d + timedelta(days=1) if h < 5 else d
            if day >= D16 + timedelta(days=1):  # 凌晨拖尾落 04-17 窗外（FakeConn 不真执行 SQL 窗过滤，手动剔）
                continue
            m = 30 if h == 16 else 0   # 中班 16h 事件 16:30 起（中班固定开班），16:00-16:30 属日班交班尾
            rows += [_ev(day, h, m) for _ in range(n)]
    for h, n in MID8_SHAPE.items():    # 8h 中班 04-15（拖尾 0h 落 04-16，窗内）
        day = D15 + timedelta(days=1) if h < 5 else D15
        m = 30 if h == 16 else 0
        rows += [_ev(day, h, m) for _ in range(n)]
    return rows


def _conn():
    cur = FakeCursor([[], DAYTYPE_ROWS, MIDLAST_ROWS, _exit_rows()])  # 无周计划行
    return FakeConn(cur), cur


def test_build_hourly_profile_p50_buckets_dips():
    from spike_w3.predictor import build_hourly_profile

    r = build_hourly_profile(_conn()[0], D13, D16)

    # 日班 11h：12 个日内小时桶、n=4 天、P50 = 逐日计数中位数（同值日 = 该值）
    # agy 复审 Bug 2：16h 桶只收 16:00-16:30（0.5h）→ 归一化为 JPH = 计数/0.5 = 2×计数
    for h, n in DAY_SHAPE.items():
        expected = float(n) / 0.5 if h == 16 else float(n)
        assert r[("day", "11h", h)] == (expected, 4)
    # 凹陷结构：早高峰高 / 午餐低 / 交接低 / 收班降
    assert r[("day", "11h", 10)][0] < min(r[("day", "11h", h)][0] for h in (6, 7, 8, 9))
    assert r[("day", "11h", 15)][0] < min(r[("day", "11h", h)][0] for h in (11, 12, 13, 14))
    # agy 复审 Bug 2：16h 归一化后 = 15/0.5 = 30.0 JPH（原断言 16h<15h 是绝对计数比较，
    # 归一化后量纲统一为 JPH，合成数据 15台/30min=30 JPH 高于 15h 的 25 JPH，收班降断言失效）
    assert r[("day", "11h", 16)][0] == 30.0

    # 中班 10h：就餐 18h 凹陷；凌晨 0/1h 拖尾归前日中班（04-16 的拖尾在窗外 → n=2）
    assert r[("mid", "10h", 17)] == (130.0, 3)
    assert r[("mid", "10h", 18)][0] == 40.0 and r[("mid", "10h", 18)][1] == 3
    assert r[("mid", "10h", 18)][0] < min(r[("mid", "10h", h)][0] for h in (16, 19, 20))
    assert r[("mid", "10h", 0)] == (20.0, 2) and r[("mid", "10h", 1)] == (15.0, 2)
    # 中班 8h：单日稀疏，n=1
    assert r[("mid", "8h", 18)] == (40.0, 1) and r[("mid", "8h", 0)] == (20.0, 1)
    # 日班剖面不含 04:45 前小时（04:45 切点），本流无 04:45–05:00 事件 → 无 4h 键
    assert {k[2] for k in r if k[0] == "day"} == set(DAY_SHAPE)


def test_build_hourly_profile_attribution_boundaries():
    from spike_w3.predictor import build_hourly_profile

    # 四条边界事件：04:30 → 前日中班 4h；04:45 整 → 当日日班 4h；
    # 16:29:59 → 当日日班 16h；16:30:00 整 → 当日中班 16h（左闭右开划分）
    conn = FakeConn(FakeCursor([[],
                                [(datetime(2026, 4, 13, tzinfo=CST), 5000, 30, 0, 0),
                                 (datetime(2026, 4, 14, tzinfo=CST), 5000, 30, 0, 0)],
                                [(D13, 570), (D14, 570)],
                                [_ev(D14, 4, 30), _ev(D14, 4, 45),
                                 _ev(D14, 16, 29, 59), _ev(D14, 16, 30, 0)]]))
    r = build_hourly_profile(conn, D13, D14)
    # agy 复审 Bug 2：半整点桶归一化为 JPH（日班 4h=0.25h → 1/0.25=4.0；
    # 日班 16h=0.5h → 1/0.5=2.0；中班 16h=0.5h → 2.0；中班 4h 不特殊化 = 1.0）
    assert r == {
        ("mid", "10h", 4): (1.0, 1),
        ("day", "11h", 4): (4.0, 1),
        ("day", "11h", 16): (2.0, 1),
        ("mid", "10h", 16): (2.0, 1),
    }


def test_build_hourly_profile_plan_priority():
    from spike_w3.predictor import build_hourly_profile

    # 04-13 计划行 (10, 8)：日班事件入 10h 桶、中班入 8h 桶（覆盖自学 11h/10h）；
    # 04-14 计划行 (None, None) 休息日：尽管有出口事件，全剔出剖面。
    conn = FakeConn(FakeCursor([[(D13, 10, 8), (D14, None, None)],
                                DAYTYPE_ROWS[:2],
                                [(D13, 570), (D14, 570)],
                                [_ev(D13, 6) for _ in range(40)]
                                + [_ev(D13, 7) for _ in range(40)]
                                + [_ev(D13, 17) for _ in range(50)]
                                + [_ev(D13, 18) for _ in range(50)]
                                + [_ev(D14, 6) for _ in range(40)]
                                + [_ev(D14, 17) for _ in range(50)]]))
    r = build_hourly_profile(conn, D13, D14)
    assert r == {
        ("day", "10h", 6): (40.0, 1),
        ("day", "10h", 7): (40.0, 1),
        ("mid", "8h", 17): (50.0, 1),
        ("mid", "8h", 18): (50.0, 1),
    }
    # 计划行存在 → 自学结果（11h/10h）不生效；休息日无键
    assert not any(k[0] == "day" and k[1] != "10h" for k in r)
    assert not any(k[0] == "mid" and k[1] != "8h" for k in r)


def test_build_hourly_profile_sql_shape_and_query_order():
    from spike_w3.predictor import _HOURLY_PROFILE_SQL, _WEEKLY_PLAN_TT_SQL, \
        build_hourly_profile

    # SQL 形状：4 下线点站名是字符串值 → 单引号（Postgres 双引号 = 标识符，
    # 2026-09-25 M9 真库实测炸过）；产品车前缀 %% 转义；零排序（归班在 Python）
    for st in EXIT_STATIONS:
        assert f"'{st}'" in _HOURLY_PROFILE_SQL and f'"{st}"' not in _HOURLY_PROFILE_SQL
    assert "LIKE '78202%%'" in _HOURLY_PROFILE_SQL
    assert _HOURLY_PROFILE_SQL.count("%s") == 2
    assert "ORDER BY" not in _HOURLY_PROFILE_SQL
    assert "dss.dim_weekly_plan" in _WEEKLY_PLAN_TT_SQL
    assert "day_hours" in _WEEKLY_PLAN_TT_SQL and "mid_hours" in _WEEKLY_PLAN_TT_SQL

    conn, cur = _conn()
    build_hourly_profile(conn, D13, D16)
    # 4 查固定次序：周计划（date 闭区间）→ 日型自学 → 中型自学 → 出口事件流
    #（datetime 边界，win_hi = win_end 00:00 + 1 天，与三基线同义）
    assert len(cur.queries) == 4
    assert cur.queries[0][1] == (D13, D16)
    win = (datetime(2026, 4, 13, tzinfo=CST), datetime(2026, 4, 17, tzinfo=CST))
    assert [q[1] for q in cur.queries[1:]] == [win, win, win]


# ---------------------------------------------------------------------- #
# 真库 smoke（全生产日窗；行政作息凹陷存在性）
# ---------------------------------------------------------------------- #
def _db_up() -> bool:
    try:
        socket.create_connection(("127.0.0.1", 5432), timeout=2).close()
        return True
    except OSError:
        return False


@pytest.mark.skipif(not _db_up(), reason="analytics_db 不可达")
def test_build_hourly_profile_real_db_dip():
    from spike_w3.predictor import build_hourly_profile

    # 全生产日窗：04-15 首个完整日（04-14 首事件 16:36 为残日）→ 10-15 末个
    # 完整日（10-16 截断 14:38，中班窗未闭合）。connect() 已 SET TIME ZONE。
    conn = common.connect()
    try:
        prof = build_hourly_profile(conn, date(2026, 4, 15), date(2026, 10, 15))
    finally:
        conn.close()

    day = {h: prof[("day", "11h", h)] for h in range(6, 16) if ("day", "11h", h) in prof}
    assert set(day) == set(range(6, 16)), f"日班 11h 小时桶缺: {sorted(set(range(6, 16)) - set(day))}"
    assert all(n >= 50 for _p, n in day.values()), \
        f"长窗样本不足: {[(h, n) for h, (_p, n) in day.items() if n < 50]}"
    # 行政 Sanity 凹陷：午餐 10h < 早高峰 06-09h；交接 15h < 午后 11-14h
    morning = min(p for h, (p, _n) in day.items() if 6 <= h <= 9)
    lunch = day[10][0]
    afternoon = min(p for h, (p, _n) in day.items() if 11 <= h <= 14)
    handover = day[15][0]
    assert lunch < morning, f"午餐凹陷缺失: 10h P50={lunch:g} ≥ 早高峰 {morning:g} JPH"
    assert handover < afternoon, f"交接凹陷缺失: 15h P50={handover:g} ≥ 午后 {afternoon:g} JPH"
    # 中班剖面有足够样本（凌晨拖尾归前日中班口径生效）
    assert any(k[0] == "mid" and n >= 50 for k, (_p, n) in prof.items()), \
        "中班剖面无 ≥50 天样本（归班口径失效）"
