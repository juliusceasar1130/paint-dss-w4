# -*- coding: utf-8 -*-
"""W6-T1.3 零未来穿越审计框架（§6.3 六项）+ DSS_* 冻结哈希。

六项：裁剪一致性 / 静态 SQL / 未来扰动 / 在线水位 / artifact lineage / DSS 冻结。
骨架期对 Layer 0 可执行；artifact/DSS 冻结待 T1.3 标定交付后消费（只校验结构，不冻结任何 artifact）。
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timedelta

from .line_mode_events import EVENT_SELECT_SQL, normalize_rows


def audit_truncation_consistency(rows, t1: datetime, t2: datetime) -> tuple:
    """裁剪一致性：t1<t2 时，normalize(t1) == normalize(t2) 再裁 ≤t1。"""
    if t1 >= t2:
        return (False, "要求 t1 < t2")
    a = normalize_rows(rows, t1)
    b = [e for e in normalize_rows(rows, t2) if e.t <= t1]
    return (a == b, f"len(t1)={len(a)} len(t2裁)={len(b)}")


def audit_static_sql(sql: str = EVENT_SELECT_SQL) -> tuple:
    """静态 SQL 审计：无 LEAD、无 date_trunc('month') 在线标签、有 DATE_EVT 上界、有 '-%' 排除、
    LAG 先开窗后过滤（CTE seq 内 LAG，外层 WHERE station）。"""
    up = sql.upper()
    checks = {
        "no_LEAD": "LEAD(" not in up,
        "no_month_trunc": "DATE_TRUNC('MONTH'" not in up,
        "has_cutoff": "DATE_EVT\" <= %(T_NOW)S" in up,
        "has_dash_exclude": "NOT LIKE '-%%'" in sql,
        "lag_in_cte": "LAG(" in up and "WITH SEQ AS" in up,
    }
    ok = all(checks.values())
    return (ok, "; ".join(f"{k}={v}" for k, v in checks.items()))


def audit_future_perturbation(rows, t_now: datetime, future_rows) -> tuple:
    """未来扰动：追加 t>t_now 的事件，normalize 输出不变。"""
    base = normalize_rows(rows, t_now)
    perturbed = normalize_rows(list(rows) + list(future_rows), t_now)
    return (base == perturbed, f"base={len(base)} perturbed={len(perturbed)}")


def audit_online_watermark(events: list, t_now: datetime, lag_min: float) -> tuple:
    """在线水位：max(DATE_EVT) ≤ t_now − lag（B3 新鲜度）。空事件集 → 通过（无数据）。"""
    if not events:
        return (True, "空事件集")
    mx = max(e.t for e in events)
    limit = t_now - timedelta(minutes=lag_min)
    return (mx <= limit, f"max={mx.isoformat()} limit={limit.isoformat()}")


def audit_artifact_lineage(artifact: dict) -> tuple:
    """artifact lineage 框架：阈值 artifact 必带 calibration_window_start/end + version + hash，
    且 calibration_window_end < replay_t（否则 IN_SAMPLE 拒作验收）。
    骨架期不冻结任何 artifact（B2+N2 禁）；本函数只校验结构，供 T1.3 标定交付后消费。"""
    required = ("calibration_window_start", "calibration_window_end", "version", "hash")
    missing = [k for k in required if k not in artifact]
    if missing:
        return (False, f"缺字段: {missing}")
    replay_t = artifact.get("replay_t")
    if replay_t is not None:
        # P2-3: 类型归一（calibration_window_end 可能为 str、replay_t 可能为 datetime；naive/aware 都归 CST）
        from datetime import datetime as _dt, timezone as _tz, timedelta as _td
        cst = _tz(_td(hours=8))
        win_end = artifact["calibration_window_end"]
        if isinstance(win_end, str):
            win_end = _dt.fromisoformat(win_end)
            # P3：date-only（如 "2026-08-31"）归一到当日 23:59:59（训练窗实际用到当日末），防同日回放绕过 IN_SAMPLE
            if len(win_end.isoformat()) == 10:
                win_end = win_end.replace(hour=23, minute=59, second=59)
        if win_end.tzinfo is None:
            win_end = win_end.replace(tzinfo=cst)
        if isinstance(replay_t, str):
            replay_t = _dt.fromisoformat(replay_t)
        if replay_t.tzinfo is None:
            replay_t = replay_t.replace(tzinfo=cst)
        if win_end >= replay_t:
            return (False, "IN_SAMPLE：calibration_window_end >= replay_t，拒作验收")
    return (True, "lineage 字段齐全")


def dss_snapshot_hash(snapshot: dict) -> str:
    """DSS_* 冻结框架：配置快照（键值 dict）→ 稳定 md5。回放前后比对，漂移即告警。"""
    return hashlib.md5(json.dumps(snapshot, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()


def audit_dss_frozen(snapshot: dict, baseline_hash: str) -> tuple:
    """DSS_* 冻结审计：当前快照哈希 == 冻结基线哈希。"""
    h = dss_snapshot_hash(snapshot)
    return (h == baseline_hash, f"current={h[:12]} baseline={baseline_hash[:12]}")


__all__ = [
    "audit_truncation_consistency", "audit_static_sql", "audit_future_perturbation",
    "audit_online_watermark", "audit_artifact_lineage", "dss_snapshot_hash",
    "audit_dss_frozen",
]