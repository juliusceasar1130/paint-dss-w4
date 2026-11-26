# -*- coding: utf-8 -*-
"""W6-T1.3 阈值 artifact（标定快照加载/保存 + calibration_window 元数据 + 指纹）。

artifact = 训练窗（≤8/31）标定的阈值快照，带 calibration_window_start/end + version + hash +
每站单跳 P50/P90（R3b 存储账龄代理 / P2-8 BYPASS 驻留代理）+ 冻结 DSS_* 阈值。
**§3/§7.3 全窗数字是探索性描述，不作验收阈值**；artifact 只用训练窗/walk-forward 重标。
回放前校验 calibration_window_end < replay_t（audit_artifact_lineage），否则 IN_SAMPLE 拒作验收。

指纹 = 阈值 + 每站 P90 的稳定 md5（漂移即告警）。DB 全程只读 SELECT。
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime
from pathlib import Path
from typing import Optional

from .line_mode_audit import audit_artifact_lineage, dss_snapshot_hash
from .line_mode_config import STATION_UNIT, ModeConfig
from .line_mode_features import dwell_percentiles, load_single_hop_dwells_bulk

# 训练窗默认（v5.1 §6.2：训练 ≤8/31，验证 9/1~11/13）
DEFAULT_TRAIN_START = "2026-04-14"
DEFAULT_TRAIN_END = "2026-08-31"
# P2-1：非长停切点用物理上界（min），非 3×P50 粗代理（紧分布过严/长驻站过宽）。
# 90min = 烘房正常带上界，作"正常过路"物理上界；>90min 判长停（存储/停放）。
NONLONGSTOP_MAX_MIN = 90.0


def _canonical_hash(payload: dict) -> str:
    return hashlib.md5(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()


def compute_station_dwells(conn, stations, t_now: datetime, window_start: datetime) -> dict:
    """DB 只读：每站训练窗单跳驻留 {station: {n, p50, p90, p90_nonlongstop}}（全车序列 LEAD，一次开窗）。
    P2-1: p90_nonlongstop = 剔除长停尾部（dwell>3×P50）后的 P90（BYPASS 驻留门用"生产态"P90，非全样本 P90）。"""
    stations = list(stations)
    bulk = load_single_hop_dwells_bulk(conn, stations, t_now, window_start)
    out = {}
    for st in stations:
        samples = bulk.get(st, [])
        pct = dwell_percentiles(samples)
        # P2-1：非长停切点用物理上界（dwell≤90min），非 3×P50；P3：`is not None` 防 P50=0.0 静默退化。
        nonlong = [d for d in samples if d is not None and d >= 0 and d <= NONLONGSTOP_MAX_MIN]
        pct["p90_nonlongstop"] = dwell_percentiles(nonlong)["p90"]
        pct["nonlongstop_rule"] = f"dwell<={NONLONGSTOP_MAX_MIN}min"
        out[st] = pct
    return out


def thresholds_snapshot(cfg: ModeConfig) -> dict:
    """冻结 DSS_* 阈值快照（artifact 携带；回放前后比对漂移）。"""
    return {
        "heartbeat_l1_prod": cfg.heartbeat_l1_prod,
        "heartbeat_l2": cfg.heartbeat_l2,
        "frozen_age_min": cfg.frozen_age_min,
        "oven_normal_min": cfg.oven_normal_min,
        "oven_normal_max": cfg.oven_normal_max,
        "rework_share_hi": cfg.rework_share_hi,
        "rework_dwell_max": cfg.rework_dwell_max,
        "rework_out_rate_min": cfg.rework_out_rate_min,
        "netflow_window_min": cfg.netflow_window_min,
        "bypass_netflow_max": cfg.bypass_netflow_max,
        "bypass_stock_delta_max": cfg.bypass_stock_delta_max,
        "mode_window_h": cfg.mode_window_h,
        "mode_share_window_h": cfg.mode_share_window_h,
        "mode_enter_n": cfg.mode_enter_n,
        "mode_exit_n": cfg.mode_exit_n,
        "mode_hyst_low": cfg.mode_hyst_low,
        "mode_min_dwell_min": cfg.mode_min_dwell_min,
        "mixed_share_lo": cfg.mixed_share_lo,
        "mixed_share_hi": cfg.mixed_share_hi,
        "idle_rate_max": cfg.idle_rate_max,
        "storage_age_min": dict(cfg.storage_age_min),
    }


def build_artifact(
    conn,
    cfg: ModeConfig,
    *,
    calibration_window_start: str = DEFAULT_TRAIN_START,
    calibration_window_end: str = DEFAULT_TRAIN_END,
    version: str = "w6-t1.3-v1",
    t_now: Optional[datetime] = None,
    stations=None,
) -> dict:
    """训练窗标定 → artifact dict（DB 只读）。t_now 缺省 = 训练窗末（≤8/31，零未来）。
    每站单跳 P50/P90 用训练窗 [start, end]；阈值取 cfg 冻结快照。"""
    from datetime import timezone, timedelta
    cst = timezone(timedelta(hours=8))
    win_start = datetime.fromisoformat(calibration_window_start).replace(tzinfo=cst)
    win_end = datetime.fromisoformat(calibration_window_end).replace(hour=23, minute=59, second=59, tzinfo=cst)
    if t_now is None:
        t_now = win_end
    stations = list(stations) if stations is not None else sorted(STATION_UNIT)
    dwells = compute_station_dwells(conn, stations, t_now, win_start)
    thr = thresholds_snapshot(cfg)
    station_p90 = {st: dwells[st]["p90"] for st in stations}
    station_p90_nonlongstop = {st: dwells[st]["p90_nonlongstop"] for st in stations}
    nonlongstop_rule = dwells[stations[0]]["nonlongstop_rule"] if stations else f"dwell<={NONLONGSTOP_MAX_MIN}min"
    station_p50 = {st: dwells[st]["p50"] for st in stations}
    payload = {"thresholds": thr, "station_p90": station_p90,
               "station_p90_nonlongstop": station_p90_nonlongstop, "nonlongstop_rule": nonlongstop_rule}
    artifact = {
        "version": version,
        "calibration_window_start": calibration_window_start,
        "calibration_window_end": calibration_window_end,
        "calibrated_at": datetime.now(cst).isoformat(),
        "data_until": t_now.isoformat(),
        "station_p50": station_p50,
        "station_p90": station_p90,
        "station_p90_nonlongstop": station_p90_nonlongstop,
        "nonlongstop_rule": nonlongstop_rule,
        "station_n": {st: dwells[st]["n"] for st in stations},
        "thresholds": thr,
        "dss_snapshot_hash": dss_snapshot_hash(thr),
        "hash": _canonical_hash(payload),
    }
    return artifact


def save_artifact(artifact: dict, path) -> str:
    """保存 artifact JSON（UTF-8）。返回路径。"""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(artifact, sort_keys=True, ensure_ascii=False, indent=2), encoding="utf-8")
    return str(p)


def load_artifact(path, *, replay_t=None) -> dict:
    """加载 artifact JSON + lineage 校验（缺字段/IN_SAMPLE 拒作验收）。
    replay_t 传入时校验 calibration_window_end < replay_t。"""
    artifact = json.loads(Path(path).read_text(encoding="utf-8"))
    if replay_t is not None:
        artifact = dict(artifact, replay_t=replay_t)
    ok, msg = audit_artifact_lineage(artifact)
    if not ok:
        raise ValueError(f"artifact lineage 校验失败: {msg}")
    return artifact


def resolve_storage_age(station: str, cfg: ModeConfig, artifact: Optional[dict]) -> Optional[float]:
    """站级存储账龄阈值（R3b）：DSS_* 配置值优先；缺 → artifact 训练窗 P90 代理；无 artifact → None。"""
    v = cfg.storage_age_for(station)
    if v is not None:
        return v
    if artifact and artifact.get("station_p90", {}).get(station) is not None:
        return float(artifact["station_p90"][station])
    return None


def resolve_bypass_dwell(station: str, cfg: ModeConfig, artifact: Optional[dict]) -> Optional[float]:
    """站级 BYPASS 驻留上限（P2-8）：DSS_* 配置值优先；缺 → artifact 训练窗 P90 代理（不运行时算）。
    P2-1: 用"非长停"P90（剔除长停尾部）；缺则回退全样本 P90。"""
    v = cfg.bypass_dwell_max
    if v is not None:
        return v
    if artifact:
        nl = artifact.get("station_p90_nonlongstop", {}).get(station)
        if nl is not None:
            return float(nl)
        if artifact.get("station_p90", {}).get(station) is not None:
            return float(artifact["station_p90"][station])
    return None


__all__ = [
    "DEFAULT_TRAIN_START", "DEFAULT_TRAIN_END", "NONLONGSTOP_MAX_MIN", "compute_station_dwells",
    "thresholds_snapshot", "build_artifact", "save_artifact", "load_artifact",
    "resolve_storage_age", "resolve_bypass_dwell",
]