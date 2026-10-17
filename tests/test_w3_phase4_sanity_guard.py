# -*- coding: utf-8 -*-
"""W5 Phase 4 票2 TDD：只读核验脚本（行政 Sanity Guard 三门禁 + 凹陷对齐报告）。

全离线：不连库（合成剖面，prior art = test_w3_cap.py 的 FakeConn 模式，但本脚本的
门禁函数吃 HourlyProfile 数据类、不直接吃 conn，故无需 FakeConn）。

覆盖（spec v2 §行政 Sanity Guard 三门禁 + 中班校验）：
- 门禁1  日班午间低谷 hour ∈ [10,12]（午间段 [9,14] 内 P50 argmin 落 [10,12]；
         禁用全局 argmin——15h 交接凹陷深度与 10h 午餐相当，全局 argmin 会错判到 15h）
- 门禁2  午间/晚间流速降幅 (峰P50-谷P50)/峰P50 ∈ [0.25,0.65]（日班取午餐谷、中班取晚间谷）
- 门禁3  非作息平稳段流速 CV<0.2（std/mean；平稳段 = 工作小时 - 开班爬坡 - 凹陷 - 收班尾）
- 中班校验 18-20h 晚间凹陷 + 00h 夜半交接（00h P50 < 0.75×晚间峰；中班 00h 非尖峰局部极小，
         晚餐后流速渐降，故用「显著低于晚间峰」判据）

边界：每门禁各构造 PASS / FAIL（越下界 / 越上界）/ SKIPPED（样本不足）合成剖面。
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from spike_w3.phase4_sanity_guard import (
    HourlyProfile,
    gate1_day_lunch,
    gate2_drop,
    gate3_cv,
    mid_evening_trough,
    mid_midnight_handover,
    _dips,
    _stable_hours,
)


def _prof(data, day_counts=None):
    return HourlyProfile(data=data, day_counts=day_counts or {k: 100 for k in data})


# ---------------------------------------------------------------------------
# 门禁1：日班午间低谷位置
# ---------------------------------------------------------------------------

def test_gate1_day_lunch_pass():
    # 午间段 [9,14] 内 argmin = 10h（36 < 62/55/60.5/56/53）→ 落 [10,12]
    p = _prof({("day", "11h"): {5: 15, 6: 53, 7: 54, 8: 61, 9: 62, 10: 36,
                                11: 55, 12: 60.5, 13: 56, 14: 53, 15: 35, 16: 30}})
    r = gate1_day_lunch(p, 10)
    assert len(r) == 1 and r[0].status == "PASS" and "hour=10" in r[0].measured


def test_gate1_day_lunch_fail_early():
    # 凹陷前移到 9h（不在 [10,12]）→ FAIL
    p = _prof({("day", "11h"): {9: 30, 10: 45, 11: 55, 12: 60.5, 13: 56, 14: 53}})
    r = gate1_day_lunch(p, 10)
    assert r[0].status == "FAIL" and "hour=9" in r[0].measured


def test_gate1_day_lunch_fail_late():
    # 凹陷后移到 13h（不在 [10,12]）→ FAIL
    p = _prof({("day", "11h"): {9: 62, 10: 55, 11: 56, 12: 53, 13: 30, 14: 40}})
    r = gate1_day_lunch(p, 10)
    assert r[0].status == "FAIL" and "hour=13" in r[0].measured


def test_gate1_day_lunch_ignores_handover_trough():
    # 全局最低在 15h（交接 20 < 午餐 36），但午间段 [9,14] argmin = 10h → PASS
    # （验证「禁用全局 argmin」的设计：不被 15h 交接凹陷绑架）
    p = _prof({("day", "11h"): {9: 62, 10: 36, 11: 55, 12: 60.5, 13: 56, 14: 53,
                                15: 20, 16: 10}})
    r = gate1_day_lunch(p, 10)
    assert r[0].status == "PASS" and "hour=10" in r[0].measured


def test_gate1_day_lunch_skipped_insufficient():
    p = _prof({("day", "8h"): {9: 50, 10: 36, 11: 34, 12: 45}}, day_counts={("day", "8h"): 5})
    r = gate1_day_lunch(p, 10)
    assert r[0].status == "SKIPPED"


def test_gate1_day_lunch_skipped_no_midday():
    # 无午间段数据（只有早高峰、9h 也不在）→ SKIPPED
    p = _prof({("day", "11h"): {5: 15, 6: 53, 7: 54, 8: 61}})
    r = gate1_day_lunch(p, 10)
    assert r[0].status == "SKIPPED"


# ---------------------------------------------------------------------------
# 门禁2：午间/晚间流速降幅
# ---------------------------------------------------------------------------

def test_gate2_day_drop_pass():
    # 峰 62（09h）、谷 36（10h）→ 降幅 41.9% ∈ [25,65]
    p = _prof({("day", "11h"): {6: 53, 7: 54, 8: 61, 9: 62, 10: 36, 11: 55, 12: 60.5,
                                13: 56, 14: 53, 15: 35}})
    r = gate2_drop(p, 10)
    assert r[0].status == "PASS" and "41.9%" in r[0].measured


def test_gate2_day_drop_fail_shallow():
    # 谷 50 → 降幅 (62-50)/62 = 19.4% < 25% → FAIL（凹陷太浅，非真作息）
    p = _prof({("day", "11h"): {6: 53, 7: 54, 8: 61, 9: 62, 10: 50, 11: 55, 12: 60.5,
                                13: 56, 14: 53, 15: 35}})
    r = gate2_drop(p, 10)
    assert r[0].status == "FAIL" and "19.4%" in r[0].measured


def test_gate2_day_drop_fail_deep():
    # 谷 10 → 降幅 (62-10)/62 = 83.9% > 65% → FAIL（偶发系统性停线污染）
    p = _prof({("day", "11h"): {6: 53, 7: 54, 8: 61, 9: 62, 10: 10, 11: 55, 12: 60.5,
                                13: 56, 14: 53, 15: 35}})
    r = gate2_drop(p, 10)
    assert r[0].status == "FAIL" and "83.9%" in r[0].measured


def test_gate2_mid_drop_pass():
    # 中班：峰 47（19h）、谷 23（18h）→ 降幅 51.1% ∈ [25,65]
    p = _prof({("mid", "11h"): {16: 34, 17: 46.5, 18: 23, 19: 47, 20: 41, 21: 38,
                                22: 37, 23: 37, 0: 30, 1: 26, 2: 17.5, 3: 6.5}})
    r = gate2_drop(p, 10)
    assert r[0].status == "PASS" and "51.1%" in r[0].measured


def test_gate2_skipped_insufficient():
    p = _prof({("mid", "8h"): {17: 45, 18: 25, 19: 38}}, day_counts={("mid", "8h"): 5})
    assert gate2_drop(p, 10)[0].status == "SKIPPED"


# ---------------------------------------------------------------------------
# 门禁3：非作息平稳段 CV
# ---------------------------------------------------------------------------

def test_gate3_day_cv_pass():
    # 平稳段 = {6,7,8,9,11,12,13,14}（剔开班 5h / 午餐谷 10h / 交接谷 15h / 收班尾 16h）
    # P50=[53,54,61,62,55,60.5,56,53]，CV≈0.066 < 0.2
    p = _prof({("day", "11h"): {5: 15, 6: 53, 7: 54, 8: 61, 9: 62, 10: 36,
                                11: 55, 12: 60.5, 13: 56, 14: 53, 15: 35, 16: 30}})
    r = gate3_cv(p, 10)
    assert r[0].status == "PASS"


def test_gate3_day_cv_fail_line_stop():
    # 平稳段内 8h 停线污染（61→20）→ CV=0.256 > 0.2 → FAIL
    # （61→30 只到 CV=0.186 仍 PASS：停线须够深够久才污染 P50 剖面，8h 跌 2/3 才是系统性停线）
    p = _prof({("day", "11h"): {5: 15, 6: 53, 7: 54, 8: 20, 9: 62, 10: 36,
                                11: 55, 12: 60.5, 13: 56, 14: 53, 15: 35, 16: 30}})
    r = gate3_cv(p, 10)
    assert r[0].status == "FAIL"


def test_gate3_mid_cv_pass():
    # 中班平稳段 = {17,19,20,21,22,23}（剔开班 16h / 晚餐谷 18h / 收班尾 0-4h）
    # P50=[46.5,47,41,38,37,37]，CV≈0.113 < 0.2
    p = _prof({("mid", "11h"): {16: 34, 17: 46.5, 18: 23, 19: 47, 20: 41, 21: 38,
                                22: 37, 23: 37, 0: 30, 1: 26, 2: 17.5, 3: 6.5}})
    r = gate3_cv(p, 10)
    assert r[0].status == "PASS"


def test_gate3_mid_cv_excludes_post_midnight_decay():
    # 关键：若误把 00h-03h 夜半渐降（30/26/17.5/6.5）计入平稳段，CV 会 >0.2 假红。
    # 正确：收班尾 = 小时<5 全部剔除，平稳段只剩 {17,19,20,21,22,23} → PASS。
    # 用 _stable_hours 直接断言剔除逻辑（判别点）。
    hours = {16: 34, 17: 46.5, 18: 23, 19: 47, 20: 41, 21: 38, 22: 37, 23: 37,
             0: 30, 1: 26, 2: 17.5, 3: 6.5}
    stable = _stable_hours("mid", "11h", hours)
    assert stable == {17, 19, 20, 21, 22, 23}, f"收班尾/开班/晚餐谷未正确剔除: {stable}"


def test_gate3_skipped_too_few_stable():
    # 平稳段内实际有数据的小时 <3 → SKIPPED（样本太短不算 CV）。
    # 数据只有 {8,10,15}；平稳段={9..15}（剔开班 8h / 收班尾 16h），凹陷={}（10h=36 非严格局部极小：
    # 36<49 但 36>22），交集 {10,15} 仅 2h → SKIPPED
    p = _prof({("day", "8h"): {8: 49, 10: 36, 15: 22}})
    r = gate3_cv(p, 10)
    assert r[0].status == "SKIPPED"


def test_gate3_skipped_insufficient_days():
    p = _prof({("day", "11h"): {6: 53, 7: 54, 8: 61, 9: 62, 10: 36, 11: 55, 12: 60.5,
                                13: 56, 14: 53}}, day_counts={("day", "11h"): 5})
    assert gate3_cv(p, 10)[0].status == "SKIPPED"


# ---------------------------------------------------------------------------
# 中班校验：18-20h 晚间凹陷
# ---------------------------------------------------------------------------

def test_mid_evening_trough_pass():
    # 晚间段 [17,21] argmin = 18h（23 < 46.5/47/41/38）→ 落 [18,20]
    p = _prof({("mid", "11h"): {16: 34, 17: 46.5, 18: 23, 19: 47, 20: 41, 21: 38,
                                22: 37, 23: 37, 0: 30, 1: 26, 2: 17.5, 3: 6.5}})
    r = mid_evening_trough(p, 10)
    assert r[0].status == "PASS" and "hour=18" in r[0].measured


def test_mid_evening_trough_fail():
    # 凹陷后移到 21h（不在 [18,20]；16h 不在晚间段 [17,21] 内、不参与 argmin）→ FAIL
    p = _prof({("mid", "11h"): {16: 34, 17: 46.5, 18: 40, 19: 47, 20: 41, 21: 20}})
    r = mid_evening_trough(p, 10)
    assert r[0].status == "FAIL" and "hour=21" in r[0].measured


def test_mid_evening_trough_skipped():
    p = _prof({("mid", "8h"): {17: 45, 18: 25}}, day_counts={("mid", "8h"): 5})
    assert mid_evening_trough(p, 10)[0].status == "SKIPPED"


# ---------------------------------------------------------------------------
# 中班校验：00h 夜半交接
# ---------------------------------------------------------------------------

def test_mid_midnight_handover_pass():
    # 00h P50=30 < 0.75×晚间峰 47=35.25 → PASS（夜半流速显著低于晚间峰）
    p = _prof({("mid", "11h"): {17: 46.5, 18: 23, 19: 47, 20: 41, 21: 38, 0: 30}})
    r = mid_midnight_handover(p, 10)
    assert r[0].status == "PASS"


def test_mid_midnight_handover_fail_no_dip():
    # 00h P50=45 不显著低于晚间峰 47（45 > 0.75×47=35.25）→ FAIL（无夜半交接凹陷）
    p = _prof({("mid", "11h"): {17: 46.5, 18: 23, 19: 47, 20: 41, 21: 38, 0: 45}})
    r = mid_midnight_handover(p, 10)
    assert r[0].status == "FAIL"


def test_mid_midnight_handover_skipped_no_00h():
    # 8h 中班 00:30 收、无 00h 数据 → SKIPPED（不适用）
    p = _prof({("mid", "8h"): {16: 28, 17: 45, 18: 25, 19: 38, 20: 40, 21: 31, 22: 22.5, 23: 8}})
    r = mid_midnight_handover(p, 10)
    assert r[0].status == "SKIPPED"


def test_mid_midnight_handover_skipped_insufficient():
    p = _prof({("mid", "10h"): {19: 42, 0: 25}}, day_counts={("mid", "10h"): 5})
    assert mid_midnight_handover(p, 10)[0].status == "SKIPPED"


# ---------------------------------------------------------------------------
# 凹陷识别 / 平稳段辅助函数（判别点单测）
# ---------------------------------------------------------------------------

def test_dips_strict_local_min():
    # 日班 11h：局部极小 = 10h（36<62,36<55）+ 15h（35<53,35<30）；边界 5h/16h 非局部极小
    hours = {5: 15, 6: 53, 7: 54, 8: 61, 9: 62, 10: 36, 11: 55, 12: 60.5, 13: 56, 14: 53, 15: 35, 16: 30}
    order = list(range(5, 17))
    assert _dips(hours, order) == {10, 15}


def test_dips_mid_evening_only():
    # 中班 11h：18h 是局部极小（23<46.5,23<47）；00h 不是（30>26，01h 更低）→ 只识别 18h
    hours = {16: 34, 17: 46.5, 18: 23, 19: 47, 20: 41, 21: 38, 22: 37, 23: 37,
             0: 30, 1: 26, 2: 17.5, 3: 6.5}
    order = list(range(16, 24)) + list(range(0, 5))
    assert _dips(hours, order) == {18}


def test_stable_hours_day():
    hours = {5: 15, 6: 53, 7: 54, 8: 61, 9: 62, 10: 36, 11: 55, 12: 60.5, 13: 56, 14: 53, 15: 35, 16: 30}
    assert _stable_hours("day", "11h", hours) == {6, 7, 8, 9, 11, 12, 13, 14}


def test_stable_hours_mid():
    hours = {16: 34, 17: 46.5, 18: 23, 19: 47, 20: 41, 21: 38, 22: 37, 23: 37,
             0: 30, 1: 26, 2: 17.5, 3: 6.5}
    assert _stable_hours("mid", "11h", hours) == {17, 19, 20, 21, 22, 23}
