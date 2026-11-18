# -*- coding: utf-8 -*-
"""T6.2（docs/07 v1.2 §2.2）：5min JSON 快照 —— 原子写 / schema 校验 / tag 防覆盖。

口径：
- 文件名 snap_{ts紧凑}.json（ts = 游标/轮询时刻 aware → 20260909T050000）。
- 原子写 = tmp（同目录 .tmp 前缀）→ os.replace；不残留 tmp。
- tag 防覆盖（F-LOW-01）：启动检测目标目录已有 snap_* → -r2/-r3 递增 + 返回注记。
- validate_snapshot = 结构校验（键/类型/枚举/可空性/恒等式），G1 门逐文件调用。
"""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from spike_w3.common import DSSConfig
from spike_w3.dashboard import (resolve_run_tag, validate_snapshot,
                                write_snapshot)

TZ = ZoneInfo("Asia/Shanghai")
CFG = DSSConfig()
TS = datetime(2026, 9, 9, 5, 0, tzinfo=TZ)


def _valid_ctx() -> dict:
    return {
        "ts": TS.isoformat(),
        "week": "2026-W37",
        "weekday": "周三",
        "mode": "replay",
        "next_shift": None,
        "pool": {"size": 3, "flag_dist": {"0": 1, "1": 1, "2": 1},
                 "inproc_n": 1, "bottleneck_n": 1, "no_eta_n": 1,
                 "bottleneck_flag_dist": {"1": 1, "2": 0},
                 "bottleneck_sections": {"12IS015": 1}},
        "pred": {
            "shift": {"shift_sid": "2026-09-09_day", "kind": "day", "type": "11h",
                      "attr_hm": "04:45", "end_hm": "16:30",
                      "A": 87, "pred": 88, "target": 478,
                      "delta": 88 / 478 - 1, "grade": None,
                      "anchor_state": "pre", "anchor_in_min": 180,
                      "anchor_first_hm": "08:00",
                      # M1 停工钳制（W5-P1 票4）：停工截止 + 来源可审计字段
                      # （日班硬守卫 → 名义班末、未钳制、无近 4 周 P99 消费）
                      "stop_cut_hm": "16:30", "stop_source": "nominal_end",
                      "stop_recent_p99_hm": None, "stop_drift": False,
                      # M2 Cap（W5-P2 票4）：Cap 值/来源/是否绑可审计字段
                      # （无该型 Cap 基线 → cap_rate/cap_source null、未绑；
                      # 已绑时 pred 可为 float = A + Cap×工时，票3 契约）
                      "cap_rate": None, "cap_bound": False,
                      "cap_source": None,
                      # 工单B B2：plan-anchor 标注键（by-vehicle 帧 = None/False）
                      "plan_source": None, "gated": False,
                      # 工单B 工作项1 L5：影子臂 by-vehicle pred（= pred，分列）
                      "pred_by_vehicle": 88},
            "day_total": {"A_all": None, "pred": None, "target": 956,
                          "delta": None, "grade": None},
        },
        "alpha": {"mode": "off", "value": 1.0},
        "alert_state": {"2026-09-09_day": {"current_level": "green",
                                           "pending_level": None,
                                           "pending_min": None}},
        "alerts": [],
        "guard": {"status": "NORMAL", "label": "数据新鲜", "lag_min": 2.0,
                  "is_anomaly": False, "diagnose": None,
                  "diagnose_note": "replay 模式: ETL 诊断不适用（时间穿透）"},
        "data": {"max_ts": "2026-09-09T04:58:00+08:00", "watermark": 119996978},
    }


# ---------------------------------------------------------------------------

def test_write_snapshot_roundtrip(tmp_path):
    ctx = _valid_ctx()
    p = write_snapshot(ctx, "kw37_0909", tmp_path, TS)
    assert p == tmp_path / "kw37_0909" / "snap_20260909T050000.json"
    assert p.exists()
    obj = json.loads(p.read_text(encoding="utf-8"))
    assert obj["run_tag"] == "kw37_0909"
    obj.pop("run_tag")
    assert obj == ctx
    # 原子写无 tmp 残留
    assert not list((tmp_path / "kw37_0909").glob(".*.tmp"))
    assert not list((tmp_path / "kw37_0909").glob(".tmp*"))


def test_write_snapshot_overwrite_same_ts_ok(tmp_path):
    """同 run 内同 ts 重写 = 幂等覆盖（单进程 5min 一写，无竞争）；跨 run 由 tag 防覆盖拦。"""
    ctx = _valid_ctx()
    p1 = write_snapshot(ctx, "r1", tmp_path, TS)
    p2 = write_snapshot(ctx, "r1", tmp_path, TS)
    assert p1 == p2 and p2.exists()


def test_validate_snapshot_ok(tmp_path):
    p = write_snapshot(_valid_ctx(), "kw37_0909", tmp_path, TS)
    obj = json.loads(p.read_text(encoding="utf-8"))
    assert validate_snapshot(obj) == []


def test_validate_snapshot_old_missing_pred_by_vehicle():
    """工单B 工作项1 P2-3：旧快照（缺 pred_by_vehicle）仍通过 validate_snapshot（历史兼容）；
    新快照（含 pred_by_vehicle）严格校验；未知键仍报错（严格性未被兼容分支破坏）。"""
    import copy
    ctx = _valid_ctx()
    ctx["run_tag"] = "compat_test"   # _SNAP_TOP_KEYS 要求（_valid_ctx 本身不带）
    old = copy.deepcopy(ctx)
    del old["pred"]["shift"]["pred_by_vehicle"]
    assert validate_snapshot(old) == [], f"旧快照缺 pred_by_vehicle 应放行，错误={validate_snapshot(old)}"
    assert validate_snapshot(ctx) == [], "新快照（含 pred_by_vehicle）应通过"
    bad = copy.deepcopy(ctx)
    bad["pred"]["shift"]["bogus_key"] = 1
    errs = validate_snapshot(bad)
    assert any("键集异常" in e for e in errs), f"未知键应报错，错误={errs}"


def test_validate_snapshot_actual_so_far():
    """工单B 快照可观测性：actual_so_far（班中实际完工数 = A = a_of）。
    新快照（含 actual_so_far=int）严格校验通过；旧快照（缺 actual_so_far）历史兼容放行；
    actual_so_far 非 int → 报错。不动 _valid_ctx()，只在本测里加键。"""
    import copy
    base = _valid_ctx()
    base["run_tag"] = "actual_so_far_test"
    # 新快照：加 actual_so_far = A（=87）→ 通过
    new = copy.deepcopy(base)
    new["pred"]["shift"]["actual_so_far"] = 87
    assert validate_snapshot(new) == [], f"新快照含 actual_so_far 应通过，错误={validate_snapshot(new)}"
    # 旧快照：缺 actual_so_far → 历史兼容放行
    old = copy.deepcopy(base)
    assert "actual_so_far" not in old["pred"]["shift"]
    assert validate_snapshot(old) == [], f"旧快照缺 actual_so_far 应放行，错误={validate_snapshot(old)}"
    # 类型错：actual_so_far 非 int → 报错
    bad = copy.deepcopy(new)
    bad["pred"]["shift"]["actual_so_far"] = "87"
    errs = validate_snapshot(bad)
    assert any("actual_so_far 须 int" in e for e in errs), f"actual_so_far 非 int 应报错，错误={errs}"
    # P3-3：别名恒等 actual_so_far != A → 报错（防后处理/手改裂别名）
    bad2 = copy.deepcopy(new)
    bad2["pred"]["shift"]["actual_so_far"] = 99  # A=87，别名≠A
    errs2 = validate_snapshot(bad2)
    assert any("actual_so_far 须 == A" in e for e in errs2), f"actual_so_far≠A 应报错，错误={errs2}"


def test_validate_snapshot_plan_anchor_frame_ok():
    """B2：plan-anchor 帧（plan_source/gated 键 + float pred/target）validate_snapshot==[]。
    修前：_SHIFT_KEYS 不含 plan_source/gated、pred/target float 不满足 int 门 → 3 条错。"""
    ctx = _valid_ctx()
    ctx["run_tag"] = "pa_test"
    sh = ctx["pred"]["shift"]
    sh["pred"] = 350.0          # plan-anchor float
    sh["target"] = 500.0        # N1 target=h_plan（float）
    sh["delta"] = 350.0 / 500.0 - 1
    sh["grade"] = "red"
    sh["anchor_state"] = "post"
    sh["anchor_in_min"] = None
    sh["plan_source"] = "plan_anchor_gated"   # 新增键
    sh["gated"] = True                        # 新增键
    assert validate_snapshot(ctx) == [], f"errs={validate_snapshot(ctx)}"


def test_validate_snapshot_plan_source_enum():
    """B2：plan_source 枚举校验（非法值报错）。"""
    ctx = _valid_ctx()
    ctx["run_tag"] = "pa_enum"
    sh = ctx["pred"]["shift"]
    sh["plan_source"] = "bogus_source"
    sh["gated"] = False
    errs = validate_snapshot(ctx)
    assert any("plan_source" in e for e in errs), f"errs={errs}"


def test_validate_snapshot_bad(tmp_path):
    def _bad(mut):
        c = _valid_ctx()
        mut(c)
        p = write_snapshot(c, "bad", tmp_path, TS)
        obj = json.loads(p.read_text(encoding="utf-8"))
        return validate_snapshot(obj)

    def m1(c):
        del c["alpha"]
    def m2(c):
        c["mode"] = "banana"
    def m3(c):
        c["pred"]["shift"]["grade"] = "red"          # pre 锚点 grade 必须 null
    def m4(c):
        c["pool"]["bottleneck_sections"] = {"X": 99}  # 恒等式：sum != bottleneck_n
    def m5(c):
        c["pred"]["day_total"]["pred"] = 10          # pred 非 null → A_all 非 null
    def m6(c):
        c["guard"]["status"] = "MAYBE"
    def m7(c):
        c["pred"]["shift"]["target"] = 956           # 类型仍 int，值不校验（快照不含计划源）
    def m8(c):
        c["pred"]["shift"]["stop_source"] = "banana"  # M1 来源枚举（票4 停工截止可审计）

    assert any("alpha" in e for e in _bad(m1))
    assert any("mode" in e for e in _bad(m2))
    assert any("grade" in e for e in _bad(m3))
    assert any("bottleneck" in e for e in _bad(m4))
    assert any("A_all" in e for e in _bad(m5))
    assert any("status" in e for e in _bad(m6))
    assert _bad(m7) == []                             # 值不校验，只校验结构
    assert any("stop_source" in e for e in _bad(m8))


def test_validate_snapshot_mid_stop_fields(tmp_path):
    """M1 停工钳制（票4）：中班 shift payload 停工截止四字段——学习默认（含漂移）
    与实时覆盖两态均过结构校验；近 4 周 P99 时钟点为字符串、漂移标志为布尔。"""
    for source, p99, drift in (("learned_default", "01:56", False),
                               ("learned_default", "02:40", True),
                               ("realtime_override", None, False)):
        c = _valid_ctx()
        c["pred"]["shift"].update({
            "shift_sid": "2026-09-09_mid", "kind": "mid",
            "attr_hm": "16:30", "end_hm": "04:00",
            "stop_cut_hm": "02:00" if source != "realtime_override" else "04:00",
            "stop_source": source, "stop_recent_p99_hm": p99, "stop_drift": drift})
        p = write_snapshot(c, "midstop", tmp_path, TS)
        assert validate_snapshot(json.loads(p.read_text(encoding="utf-8"))) == []

    # 类型漂移拦截：stop_drift 非布尔 / stop_recent_p99_hm 非字符串非 null
    c = _valid_ctx()
    c["pred"]["shift"]["stop_drift"] = "yes"
    c["pred"]["shift"]["stop_recent_p99_hm"] = 15960.0
    p = write_snapshot(c, "midbad", tmp_path, TS)
    errs = validate_snapshot(json.loads(p.read_text(encoding="utf-8")))
    assert any("stop_drift" in e for e in errs)
    assert any("stop_recent_p99_hm" in e for e in errs)


def test_resolve_run_tag_auto_and_collision(tmp_path):
    """run_tag 空 → 自动生成；目录已有 snap_* → -r2/-r3 递增 + 注记。"""
    d = tmp_path / "snapshots"
    d.mkdir()
    tag, note = resolve_run_tag(CFG, TS, d)
    assert tag == "20260909-050000" and note is None

    (d / tag).mkdir()
    (d / tag / "snap_20260909T050000.json").write_text("{}", encoding="utf-8")
    tag2, note2 = resolve_run_tag(CFG, TS, d)
    assert tag2 == f"{tag}-r2" and note2 and "r2" in note2

    (d / tag2).mkdir()
    (d / tag2 / "snap_20260909T050005.json").write_text("{}", encoding="utf-8")
    tag3, _ = resolve_run_tag(CFG, TS, d)
    assert tag3 == f"{tag}-r3"


def test_resolve_run_tag_explicit(tmp_path):
    """显式 run_tag（M5 准备 agy 阻断 F3 改语义）：目录已有 snap_* 也幂等追加同目录，
    不落 -r2（文件名自带时间戳不冲撞；重启自愈不落新目录）。"""
    d = tmp_path / "snapshots"
    d.mkdir()
    cfg2 = DSSConfig(run_tag="kw37_0909")
    tag, note = resolve_run_tag(cfg2, TS, d)
    assert tag == "kw37_0909" and note is None
    (d / tag).mkdir()
    (d / tag / "snap_x.json").write_text("{}", encoding="utf-8")
    tag2, note2 = resolve_run_tag(cfg2, TS, d)
    assert tag2 == "kw37_0909" and note2 is None          # 显式 tag：追加，不 -r2
