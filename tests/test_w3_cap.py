# -*- coding: utf-8 -*-
"""M2 容量感知 build_cap_baseline 启动聚合（W5-P2 票2，docs/21 §2.2 E2 重标定）。

全离线：不连库（FakeConn 固定行集，prior art = test_w3_alpha.py 的
build_takt_baseline FakeConn 模式 + test_w3_stop.py 的 build_stop_baseline 模式）。
覆盖：
- SQL 形状：复用 build_takt_baseline 的 _EXIT_HOURS_SQL 口径（4 下线点产品车出口
  事件按 (天×小时) 分桶，每桶计数 = 那生产小时下线速率，台/h）——站名单引号、占位符 2 个；
- E2 重标定核心：剔零出车日历天（只留 v>0 的桶，剔停产/节假日/断流零出车天；原
  Cap 40/21 是日历日均含零出车天、非物理吞吐上限）；
- Cap = 生产小时速率的 P95（稳健峰值，不用绝对 max 防单点异常；_percentile_cont =
  Postgres percentile_cont 线性插值同口径）；
- 按 (kind, type) 分算（日/中不同下线画像）；
- n_hours < min_samples → 回退最近班次型（同 build_takt_baseline 回退逻辑：同 kind、
  按工时距离排序；再不足 → 该型无键，调用侧 Cap 不钳制）。
"""
from datetime import date, datetime, timedelta

import pytest

from spike_w3.common import EXIT_STATIONS
from test_w3_alpha import CST, FakeConn, FakeCursor


DT14 = datetime(2026, 4, 14, 0, 0, tzinfo=CST)
DT15 = datetime(2026, 4, 15, 0, 0, tzinfo=CST)

# 学习窗 04-14 → 04-15（2 天）：
# - 日型：两天均 11h（c05=30 ≥ 30）
# - 中型：04-14 = 10h（末事件 570min ∈ [510,630)）；04-15 = 8h（420min ∈ [300,510)）
DAYTYPE_ROWS = [
    (DT14, 5000, 30, 0, 0),   # (d, total, c05, c06, c08)
    (DT15, 5000, 30, 0, 0),
]
MIDLAST_ROWS = [
    (DT14, 570),              # (mid_day, last_min) → 10h
    (DT15, 420),              # → 8h
]


def _hour(day, h):
    return day + timedelta(hours=h)


# 出口事件（天×小时 分桶，计数 = 那生产小时下线速率）：
# 日班 11h 04-14：11 桶（05..15h），9 桶×40 + 2 桶×85（峰值 10/11h）
#   → 速率 [40×9, 85, 85]，n=11，P95 = 85.0（rank 0.95*10=9.5，s[9]=s[10]=85）
# 中班 10h 04-14：16..23h（8 桶）+ 04-15 00..04h（5 桶，凌晨拖尾归前日中班）= 13 桶
#   11 桶×30 + 2 桶×54（20h 与次日 02h 峰值）→ 速率 [30×11, 54, 54]，n=13，
#   P95 = 54.0（rank 0.95*12=11.4，s[11]=s[12]=54）
# 中班 8h 04-15：仅 16/17/18h 三桶×54 → n=3 < min_samples=5 → 回退最近型 10h
EXIT_ROWS = (
    # 日班 11h 04-14（05..15h）
    [(_hour(DT14, h), 85 if h in (10, 11) else 40) for h in range(5, 16)]
    # 中班 10h：04-14 16..23h
    + [(_hour(DT14, h), 54 if h == 20 else 30) for h in range(16, 24)]
    # 中班 10h：04-15 00..04h（凌晨拖尾 → 前日 04-14 中班 10h）
    + [(_hour(DT15, h), 54 if h == 2 else 30) for h in range(0, 5)]
    # 中班 8h 04-15（稀疏：仅 3 桶）
    + [(_hour(DT15, h), 54) for h in (16, 17, 18)]
)


def _conn():
    cur = FakeCursor([DAYTYPE_ROWS, MIDLAST_ROWS, EXIT_ROWS])
    return FakeConn(cur), cur


def test_build_cap_baseline_p95_direct_and_fallback():
    from spike_w3.predictor import _EXIT_HOURS_SQL, build_cap_baseline

    # SQL 形状：复用 takt 下线小时分桶口径（4 站、产品车前缀、(天×小时) GROUP BY）。
    # 站名是字符串值 → 单引号（Postgres 双引号 = 标识符，2026-09-25 M9 实测炸过）
    for st in EXIT_STATIONS:
        assert f"'{st}'" in _EXIT_HOURS_SQL and f'"{st}"' not in _EXIT_HOURS_SQL
    assert _EXIT_HOURS_SQL.count("%s") == 2

    # min_samples=5（返回三元组 = (cap_rate, n_hours, source)）：
    #  ('day','11h') 直接：n=11 ≥5 → P95=85.0 source=direct
    #  ('mid','10h') 直接：n=13 ≥5 → P95=54.0 source=direct
    #  ('mid','8h')  n=3 <5 → 回退最近班次型 10h（工时距离 2 < 3）→ 值全抄直接数据
    #  ('mid','11h') 无直接数据 → 回退 10h（距离 1 最近）
    #  ('day','8h'/'10h') 无直接数据 → 回退 11h
    conn, cur = _conn()
    r = build_cap_baseline(conn, "2026-04-14", "2026-04-15", 5)
    assert len(cur.queries) == 3
    win = (datetime(2026, 4, 14, tzinfo=CST), datetime(2026, 4, 16, tzinfo=CST))
    assert [q[1] for q in cur.queries] == [win, win, win]

    assert r[("day", "11h")] == (85.0, 11, "direct")
    assert r[("mid", "10h")] == (54.0, 13, "direct")
    assert r[("mid", "8h")] == (54.0, 13, "fallback_10h")
    assert r[("mid", "11h")] == (54.0, 13, "fallback_10h")
    assert r[("day", "10h")] == (85.0, 11, "fallback_11h")
    assert r[("day", "8h")] == (85.0, 11, "fallback_11h")
    # 六键齐全（回退键存在，票3 predict 用 cap_map.get 一行绑定）
    assert set(r) == {(k, t) for k in ("day", "mid") for t in ("8h", "10h", "11h")}

    # min_samples=20（> 最大 n=13）：无直接、回退目标亦不足 → 无基准（键缺失，
    # 调用侧 Cap 不钳制，同 takt 无基准语义）
    r2 = build_cap_baseline(_conn()[0], "2026-04-14", "2026-04-15", 20)
    assert r2 == {}


def test_build_cap_baseline_zero_exit_hour_excluded():
    from spike_w3.predictor import build_cap_baseline

    # E2 重标定核心：剔零出车日历天——只留 v>0 的桶，剔停产/节假日/断流零出车天。
    # 日班 11h 04-14：6 个非零桶（05..10h：40×4 + 85×2）+ 5 个零出车桶（11..15h×0，
    # 模拟停产/断流）。正确：n_hours=6、P95 只在 6 个非零速率上取 → 85.0。
    # 若误把零桶计入：n_hours 会 = 11（判别点）。
    day_rows = [(_hour(DT14, h), 85 if h in (9, 10) else 40) for h in range(5, 11)] \
        + [(_hour(DT14, h), 0) for h in range(11, 16)]
    # 中班 10h 04-14：8 桶非零（30×7 + 54×1）
    mid_rows = [(_hour(DT14, h), 54 if h == 20 else 30) for h in range(16, 24)]
    conn = FakeConn(FakeCursor([DAYTYPE_ROWS,
                                [(DT14, 570), (DT15, 570)],  # 两天均中班 10h
                                day_rows + mid_rows]))
    r = build_cap_baseline(conn, "2026-04-14", "2026-04-15", 5)
    # 零桶被剔：n_hours=6（非 11）、P95 在非零速率 [40×4, 85, 85] 上取
    # rank=0.95*5=4.75，s[4]=s[5]=85 → 85.0
    assert r[("day", "11h")] == (85.0, 6, "direct")
    # 中班不受影响（无非零桶全零场景）：n=8，P95：rank 0.95*7=6.65，s[6]=30,s[7]=54
    # → 30 + 0.65*24 = 45.6
    assert r[("mid", "10h")] == (pytest.approx(45.6), 8, "direct")


def test_build_cap_baseline_all_zero_day_no_key():
    from spike_w3.predictor import build_cap_baseline

    # 整天零出车（停产日历天）：日型行存在但下线事件零行 → 该型零桶 → 无直接键；
    # 中班 8h 仅 2 桶 < min_samples=5、且无 10h/11h 直接数据可回退 → 该型无键。
    # 结果：仅日班 11h 有键（中班稀疏无回退目标）。
    day_rows = [(_hour(DT14, h), 50) for h in range(5, 16)]  # 11 桶×50 → P95=50.0
    mid8_rows = [(_hour(DT15, h), 54) for h in (16, 17)]    # 仅 2 桶
    conn = FakeConn(FakeCursor([DAYTYPE_ROWS,
                                [(DT14, 570), (DT15, 420)],  # 10h / 8h
                                day_rows + mid8_rows]))
    r = build_cap_baseline(conn, "2026-04-14", "2026-04-15", 5)
    assert r[("day", "11h")] == (50.0, 11, "direct")
    assert r[("day", "10h")] == (50.0, 11, "fallback_11h")
    assert r[("day", "8h")] == (50.0, 11, "fallback_11h")
    # 中班 8h n=2<5、10h/11h 无直接数据 → 三个中班型全无键
    assert not any(k[0] == "mid" for k in r)


def test_build_cap_baseline_p95_not_max():
    from spike_w3.predictor import build_cap_baseline, _percentile_cont

    # 稳健峰值防单点异常：10 桶，9 桶×40 + 1 桶×108（单点尖峰 MAX 108）。
    # P95（rank 0.95*9=8.55，s[8]=40, s[9]=108 → 40+0.55*68=77.4），
    # 而非绝对 max 108。验证用 _percentile_cont 线性插值、非 max。
    day_rows = [(_hour(DT14, h), 40) for h in range(5, 14)]  # 9×40
    day_rows.append((_hour(DT14, 15), 108))                  # +1×108
    conn = FakeConn(FakeCursor([DAYTYPE_ROWS,
                                [(DT14, 570), (DT15, 570)],
                                day_rows]))
    r = build_cap_baseline(conn, "2026-04-14", "2026-04-15", 5)
    cap, n, src = r[("day", "11h")]
    assert n == 10 and src == "direct"
    rates = [40] * 9 + [108]
    assert cap == _percentile_cont(rates, 0.95)  # = 77.4（插值），非 108
    assert cap == pytest.approx(77.4)
    assert cap < 108.0                            # 稳健峰值 < 绝对 max（单点尖峰不绑架 Cap）
