# -*- coding: utf-8 -*-
"""F3（2026-11-09）：version_lock.check_approved 审批闸测试（纯函数，无 DB）。

全量学表覆盖须走显式用户批准（AGENTS.md 学表版本锁定）。check_approved 是批准闸：
默认 "user"/空 → 拒跑（False）；真实批准人 → 放行（True）。对齐 run_2d_learn_pipeline.py 的 --approved-by 硬闸。
"""
from __future__ import annotations

import importlib

vlock = importlib.import_module("spike_w3.version_lock")


def test_check_approved_rejects_default_user():
    assert vlock.check_approved("user") is False, "默认 'user' 须拒跑"


def test_check_approved_rejects_empty():
    assert vlock.check_approved("") is False, "空批准人须拒跑"
    assert vlock.check_approved(None) is False, "None 批准人须拒跑"


def test_check_approved_rejects_whitespace_and_case_variants():
    """R-01/R-03：空白 / 带空格 'user' / 大小写变体均拒。"""
    assert vlock.check_approved("  ") is False, "纯空白须拒跑"
    assert vlock.check_approved(" user ") is False, "带空格 user 须拒跑"
    assert vlock.check_approved("USER") is False, "大写 USER 须拒跑（大小写归一）"
    assert vlock.check_approved("User") is False, "首字母大写 User 须拒跑"


def test_check_approved_rejects_non_str():
    """R-02：非 str 输入（0/数字/列表）须拒跑，避免 str() 放宽。"""
    assert vlock.check_approved(0) is False, "整数 0 须拒跑（旧版 str(0)='0' 会误放行）"
    assert vlock.check_approved(123) is False, "整数须拒跑"
    assert vlock.check_approved(["julius"]) is False, "列表须拒跑"


def test_check_approved_accepts_real_approver():
    assert vlock.check_approved("julius(20261109)") is True, "真实批准人须放行"
    assert vlock.check_approved("cc(20261109)") is True
