# -*- coding: utf-8 -*-
"""T6-lite（docs/07 v1.2/v1.3）：控制台四件套 + 5min JSON 快照 + 工位 ETA 菜单。

红线（docs/07 §6）：
- 02/03/predictor/stream_pipeline/common 零改动；本模块**零库写**（T6 v1 全量，
  快照/控制台/ETA 全内存或只读 SQL）。
- 活跃班次一律动态解析 active_shifts_at（attr_start <= t < end，同 02 run_rolling
  语义）；禁用 is_complete/_shifts_for_window 静态过滤（round 1 F-BLK-02 整改：
  24h 干跑窗 is_complete 会把跨日中班整条丢掉）。
- 冻结代码唯一允许微动 = alert_engine 纯读 deb_state()（docs/07 拍板⑥，T6.4 实施）。
- 口径单一事实源：池三分 = AlertEngine._split_pool（静态方法直接复用）；
  班次目标 = plan_loader.WeeklyPlan.plan_target（split_target 分摊，同引擎/M9 门）。
"""
from __future__ import annotations

import json
import logging
import logging.handlers
import os
from datetime import date, datetime, timedelta
from pathlib import Path

from spike_w2 import eta_v2
from spike_w3.alert_engine import AlertEngine, grade as _grade_fn
from spike_w3.common import CST, EXIT_STATIONS, iso_week_label
from spike_w3.plan_loader import WeeklyPlan
from spike_w3.predictor import (
    cap_line, derive_nominal_takt, effective_work_seconds, stop_line,
)

WEEKDAY_CN = "一二三四五六日"
ANCHOR_HOURS = (3, 4, 5, 6)

# 工单B 工作项1 L8：报警事件行 logger（[ALARM] 走 logger，测试用 caplog 断言；
# 在线由 TimedRotatingFileHandler 落 logs/dss_online.log，单 sink）。
_alarm_logger = logging.getLogger("dss.online.alarm")
# 工单B 工作项1：每帧状态 log logger（与 [ALARM] 事件行分离：状态行连续可查、事件行醒目）。
_frame_logger = logging.getLogger("dss.online.frame")


def setup_online_logging(log_dir="logs", retention_days=14):
    """工单B 工作项1 N8：在线日志单 sink 配置（启动调用）。

    mkdir logs/ + TimedRotatingFileHandler（按天轮转，retention_days 保留）+ utf-8 编码。
    [ALARM]（dss.online.alarm）与每帧状态（dss.online.frame）落同一文件（单 sink）。
    propagate=False 防 stdout 重复。零新第三方依赖（Python 标准库 logging）。
    fail-safe：配置异常不抛（不阻塞启动）。
    """
    try:
        os.makedirs(log_dir, exist_ok=True)
        log_path = os.path.join(log_dir, "dss_online.log")
        handler = logging.handlers.TimedRotatingFileHandler(
            log_path, when="midnight", backupCount=retention_days,
            encoding="utf-8", utc=False)
        handler.setFormatter(logging.Formatter(
            "%(asctime)s %(name)s %(levelname)s %(message)s"))
        for _name in ("dss.online.alarm", "dss.online.frame"):
            _lg = logging.getLogger(_name)
            _lg.setLevel(logging.INFO)
            _lg.propagate = False  # 单 sink：不向 root 传播（避免 stdout 重复）
            if not any(isinstance(h, logging.handlers.TimedRotatingFileHandler)
                       for h in _lg.handlers):
                _lg.addHandler(handler)
    except Exception as e:
        print(f"⚠️ [在线日志] 配置失败（不阻塞启动）：{e}")


def _require_aware(t: datetime):
    if t.tzinfo is None:
        raise TypeError("t 必须 aware（R7 同纪律）")


def active_shifts_at(plan, t: datetime) -> list:
    """t 时刻活跃班次（docs/07 v1.2 动态解析，round 1 F-BLK-02 整改核心）。

    语义（与 02 run_rolling 的 `s.attr_start <= cur < s.end` 逐字同义）：
    取 t 当日 + 前一日两日的 plan.shift_windows，过滤 attr_start <= t < end。
    前一日并集 = 跨日中班覆盖（中班 attr 16:30，end 次日 04:00——09-10 00:00–03:59
    仍属 09-09 中班）；日班/中班窗口不重叠（16:30 边界恰一班，日班 end 不含）。

    plan = plan_loader.WeeklyPlan 或 None；缺计划日 shift_windows 返 []（T1-lite
    兜底语义在 resolve 层，本函数纯班次窗口，不猜数）。
    """
    _require_aware(t)
    if plan is None:
        return []
    out = []
    for d in (t.date(), t.date() - timedelta(days=1)):
        for s in plan.shift_windows(d):
            if s.attr_start <= t < s.end:
                out.append(s)
    return out


def _next_shift(plan, t: datetime):
    """t 之后最近将开的班次（当日 + 次日 shift_windows，attr_start > t 最小者）。"""
    if plan is None:
        return None
    cands = []
    for d in (t.date(), t.date() + timedelta(days=1)):
        cands.extend(plan.shift_windows(d))
    nxt = [s for s in cands if s.attr_start > t]
    return min(nxt, key=lambda s: s.attr_start) if nxt else None


def _day_shift_for(plan, t: datetime):
    """day_total 轨 A 窗锚（[D 04:45, t]）：计划有日班用之；无（单中班日）→
    合成 04:45 attr 窗（F10 口径：A 窗起点恒 = 归属日 04:45）。"""
    ds = [s for s in (plan.shift_windows(t.date()) if plan else []) if s.kind == "day"]
    if ds:
        return ds[0]
    from spike_w3.common import Shift
    base = t.replace(hour=0, minute=0, second=0, microsecond=0)
    return Shift(kind="day", day=t.date(), type="11h",
                 work_start=base + timedelta(hours=5),
                 attr_start=base + timedelta(hours=4, minutes=45),
                 end=base + timedelta(hours=16, minutes=30))


def _jsonable(obj):
    """diagnose dict → JSON 可序列化（datetime → iso，None 保持）。"""
    if isinstance(obj, datetime):
        return obj.isoformat()
    if isinstance(obj, dict):
        return {k: _jsonable(v) for k, v in obj.items()}
    return obj


def build_frame_ctx(pool, conn, guard, plan, cfg, t: datetime, pred_fn, a_fn, *,
                    section_map=None, alpha_value=1.0, alpha_mode="off",
                    alerts=None, alert_state=None, mode="wall",
                    max_ts=None, data_extras=None, stop_cut=None,
                    stop_source=None, stop_recent_p99_hm=None,
                    stop_drift=False, cap_rate=None, cap_source=None,
                    hourly_profile=None, nominal_takt=None) -> dict:
    """每 5min 帧上下文（= §2.2 快照 schema 同构；控制台与快照共用，T6.2 直写）。

    参数：
    - pool：VehiclePool（.snapshot() → {body_id: VehicleState}）
    - guard：FreshnessGuard（.status/.label/.lag_minutes/.is_anomaly/.diagnose）
    - plan：WeeklyPlan 或 None（T1.4 load_week_plan）
    - pred_fn(t) → {"by_vehicle": [...]}（hook 侧 03._pool_view 闭包，零新增池外查询）
    - a_fn(shift, t) → int（predictor.a_of 有界 SQL）
    - alpha_value：off 模式恒 1.0；on = tracker committed 值
    - alerts / alert_state：hook 侧引擎产物透传（T6.4；本函数不评引擎）
    - mode：'wall' | 'replay'（replay → diagnose 零调用 + note 拦截，F-MED-05）
    - stop_cut / stop_source / stop_recent_p99_hm / stop_drift：M1 停工钳制（票4）——
      hook 侧 effective_stop_cutoff + stop_source_of 派生后传入。stop_cut 非空时
      池三分与 pred 的 scope_end 从名义班末换成停工截止（与 predict() 同钳制）；
      全空 → 原逻辑（名义班末）+ 展示字段 nominal_end（未钳制）。
    - cap_rate / cap_source：M2 Cap（票4 帧显示；票3 契约同式钳制）——hook 侧从
      cap_map 三元组解包 [0]/[2] 传入（predict 只解包 [0]，source 在票4 侧消费）。
      cap_rate 非空时 pred = A + min(hit, Cap×max(0, 工时))，工时绑 cut_disp − t
      （M1 协同：stop_cut 提供时用停工截止、否则名义班末，与 predict 的 stop_cut − t
      同口径；W5-P4 绑有效工时）；钳制生效时 pred 为 float（票3 open risk：帧显示/报告/快照校验容纳）；
      cap_rate=None → 原逻辑（不钳制，向后兼容）+ 展示字段 null/False。
      全天累计轨（day_total）同钳（A_all + 可完工，与 predict 的 A + 可完工同式）。
    - hourly_profile / nominal_takt：W5-P4 作息工时掩码（在线接线）。提供时，池三分
      与 M2 Cap 统一消费 effective_work_seconds 积分工时，消除早高峰线性外推虚增。

    口径（docs/07 v1.3 §2.1/2.2）：
    - pred.shift.target = split_target 分摊班次目标（同引擎/M9 门）；班外整对象 None。
    - pred.day_total 仅中班时段填充（A 窗 [D 04:45, t]，target = 全天 total 预填）。
    - 池三分 scope_end：M1 stop_cut（提供时）；否则活跃班次 end；班外 = 下一班次 end；
      无下一班次 = 有 rem 全瓶颈。
    - 锚点 = work_start+{3,4,5,6}h；pre 首锚点前 shift.grade=None（观测进度）。
    - shift payload 含停工截止四字段（stop_cut_hm/stop_source/stop_recent_p99_hm/
      stop_drift，快照可审计「为什么这次用 02:00/04:00」，票4 定案）+ M2 Cap 三字段
      （cap_rate/cap_bound/cap_source，票4 定案，快照可审计「Cap 多少/哪个基线/是否被钳」）。
    """
    _require_aware(t)
    if mode not in ("wall", "replay"):
        raise ValueError(f"mode 必须 wall/replay，当前: {mode!r}")
    if alpha_value is None or alpha_value <= 0:
        raise ValueError(f"alpha_value 必须 > 0，当前: {alpha_value!r}")

    acts = active_shifts_at(plan, t)
    active = acts[0] if acts else None
    nxt = _next_shift(plan, t) if active is None else None
    pa_ctx = pred_fn(t)                     # 工单B 在线接线：merged 帧（plan-anchor headline + by_vehicle）或 pv
    by_v = pa_ctx["by_vehicle"]
    snap = pool.snapshot()

    # —— 池 flag 分布（产品车） ——
    from spike_w3.predictor import PRODUCT_PREFIX
    flag_dist = {"0": 0, "1": 0, "2": 0}
    for bid, v in snap.items():
        if bid.startswith(PRODUCT_PREFIX) and v.flag in flag_dist:
            flag_dist[v.flag] += 1

    # —— 池三分（_split_pool 单一事实源）—— M1：stop_cut 提供时 scope_end 换停工截止
    scope_end = stop_cut if stop_cut is not None else \
        (active.end if active is not None else (nxt.end if nxt else None))

    # W5-P4 作息工时掩码有效工时预算积分
    budget_sec = None
    if active is not None and hourly_profile is not None and scope_end is not None:
        sub_profile = {
            hour: p50
            for (k, tt, hour), (p50, _n) in (hourly_profile or {}).items()
            if k == active.kind and tt == active.type
        }
        if sub_profile:
            if nominal_takt is not None:
                nominal = float(nominal_takt)
            else:
                nominal = derive_nominal_takt(sub_profile, active)
            budget_sec = effective_work_seconds(t, scope_end, sub_profile, nominal)

    if scope_end is not None:
        hit, bottleneck, no_eta = AlertEngine._split_pool(
            by_v, t, scope_end, alpha_value, budget_sec=budget_sec)
    else:
        hit = 0
        no_eta = sum(1 for v in by_v if v.get("rem_sec") is None)
        bottleneck = [v for v in by_v if v.get("rem_sec") is not None]
    bottleneck_sections: dict = {}
    bot_flag = {"1": 0, "2": 0}
    for v in bottleneck:
        sec = (section_map or {}).get(v["station"], v["station"])
        bottleneck_sections[sec] = bottleneck_sections.get(sec, 0) + 1
        if v.get("flag") in bot_flag:
            bot_flag[v["flag"]] += 1

    # —— pred.shift 轨 ——
    shift_obj = None
    if active is not None:
        cut_disp = stop_cut if stop_cut is not None else active.end
        A = a_fn(active, t)
        # M2 Cap（票3 契约同式，票4 帧消费）：cap_rate=None → 不钳制（原逻辑）；
        # 工时绑 cut_disp − t（M1 协同，与 predict 的 stop_cut − t 同口径；W5-P4 绑有效工时）
        if cap_rate is None:
            completable = hit
            cap_bound = False
        else:
            eff_hours = (budget_sec / 3600.0) if budget_sec is not None else max(0.0, (cut_disp - t).total_seconds() / 3600.0)
            cap_budget = cap_rate * eff_hours
            cap_bound = hit > cap_budget
            completable = min(hit, cap_budget)
        pred = A + completable
        targets = plan.plan_target(active.day) if plan is not None else (None, None)
        target = targets[1] if active.kind == "mid" else targets[0]
        delta = (pred - target) / target if target else None
        first_anchor = active.work_start + timedelta(hours=ANCHOR_HOURS[0])
        pre = t < first_anchor
        if pre:
            anchor_in = round((first_anchor - t).total_seconds() / 60)
        else:
            na = next((active.work_start + timedelta(hours=h) for h in ANCHOR_HOURS
                       if active.work_start + timedelta(hours=h) > t), None)
            anchor_in = round((na - t).total_seconds() / 60) if na else None
        shift_obj = {
            "shift_sid": f"{active.day.isoformat()}_{active.kind}",
            "kind": active.kind, "type": active.type,
            "attr_hm": active.attr_start.strftime("%H:%M"),
            "end_hm": active.end.strftime("%H:%M"),
            "A": A, "pred": pred, "target": target, "delta": delta,
            # 工单B 快照可观测性：actual_so_far = A = a_of(active,t) = [attr_start,t] 内已过下线口的产品车数
            # （本班截至当前的实际完工数，班中后顾累计；班末 = 最终 a_of/G2 用它）。显式别名，免“A 像预测”的误读。
            "actual_so_far": A,
            # 工单B 工作项1 L5：影子臂 = by-vehicle pred（含 M1/M2/P4，头部覆盖前已算出，零新增查询）。
            # 三开关（seg/upstream/cdf）全关时 = 老方法 pred（实测 171=171）；分列记录，不参与告警/headline。
            "pred_by_vehicle": pred,
            "grade": None if pre else (None if delta is None else _grade_fn(delta, cfg)),
            "anchor_state": "pre" if pre else "post",
            "anchor_in_min": anchor_in,
            "anchor_first_hm": first_anchor.strftime("%H:%M"),
            # M1 停工钳制（票4：停工截止 + 来源，快照可审计）
            "stop_cut_hm": cut_disp.strftime("%H:%M"),
            "stop_source": stop_source or "nominal_end",
            "stop_recent_p99_hm": stop_recent_p99_hm,
            "stop_drift": bool(stop_drift),
            # M2 Cap（票4：Cap 值 + 来源 + 是否绑，快照可审计「Cap 多少/哪个基线/是否被钳」）
            "cap_rate": cap_rate,
            "cap_bound": cap_bound,
            "cap_source": cap_source,
            # 工单B B2 修复：plan-anchor 标注键默认 None/False（by-vehicle 帧也带，schema 要求）；
            # 可靠 plan-anchor 帧时下方覆盖。
            "plan_source": None, "gated": False,
        }
        # 工单B 在线接线：plan-anchor 可靠帧 → 覆盖 pred.shift 头部（pred/target/delta = plan-anchor 值）
        # + plan_source 标注（5h 前尤其，日班不伪装成投影）。不可靠/无 plan_source → 保持 by-vehicle（零漂移）。
        if pa_ctx.get("plan_source") and pa_ctx.get("plan_reliable", True):
            _pa_pred = float(pa_ctx["pred"])
            _pa_target = float(pa_ctx["h_plan"]) if pa_ctx.get("h_plan") else target
            _pa_delta = (_pa_pred - _pa_target) / _pa_target if _pa_target else None
            shift_obj["pred"] = _pa_pred
            shift_obj["target"] = _pa_target
            shift_obj["delta"] = _pa_delta
            shift_obj["grade"] = None if pre else (None if _pa_delta is None
                                                   else _grade_fn(_pa_delta, cfg))
            shift_obj["plan_source"] = pa_ctx["plan_source"]
            shift_obj["gated"] = bool(pa_ctx.get("gated", False))

    # —— pred.day_total 轨（仅中班时段） ——
    row = plan.rows.get(t.date()) if plan is not None else None
    total = row.total if row is not None else None
    if active is not None and active.kind == "mid":
        A_all = a_fn(_day_shift_for(plan, t), t)
        pred_all = A_all + completable
        delta_all = (pred_all - total) / total if total else None
        day_total = {"A_all": A_all, "pred": pred_all, "target": total,
                     "delta": delta_all,
                     "grade": None if delta_all is None else _grade_fn(delta_all, cfg)}
    else:
        day_total = {"A_all": None, "pred": None, "target": total,
                     "delta": None, "grade": None}
    # 工单B R2 修复（cc 在线 hook 接线复审）：可靠 plan-anchor 帧时帧 day_total 轨用 pred=total/delta=0
    # （与引擎 option B 一致）——否则帧显示 by-vehicle 红（pred=A_all+completable）但引擎无 day_total
    # 告警，操作员看到红但无告警。不可靠/无 plan_source → 保持 by-vehicle（零漂移）。
    if (pa_ctx.get("plan_source") and pa_ctx.get("plan_reliable", True)
            and active is not None and active.kind == "mid" and total):
        day_total["pred"] = float(total)
        day_total["delta"] = 0.0
        day_total["grade"] = _grade_fn(0.0, cfg)

    # —— guard 块（replay 显示层拦截，F-MED-05） ——
    if mode == "wall":
        g = {"status": guard.status, "label": guard.label,
             "lag_min": guard.lag_minutes, "is_anomaly": guard.is_anomaly,
             "diagnose": _jsonable(guard.diagnose(conn, t)),
             "diagnose_note": None}
    else:
        g = {"status": guard.status, "label": guard.label,
             "lag_min": guard.lag_minutes, "is_anomaly": guard.is_anomaly,
             "diagnose": None,
             "diagnose_note": "replay 模式: ETL 诊断不适用（时间穿透）"}

    return {
        "ts": t.isoformat(),
        "week": iso_week_label(t.date()),
        "weekday": f"周{WEEKDAY_CN[t.weekday()]}",
        "mode": mode,
        "next_shift": (None if nxt is None else
                       {"kind": nxt.kind, "attr_hm": nxt.attr_start.strftime("%H:%M")}),
        "pool": {"size": len(snap), "flag_dist": flag_dist,
                 "inproc_n": hit, "bottleneck_n": len(bottleneck), "no_eta_n": no_eta,
                 "bottleneck_flag_dist": bot_flag,
                 "bottleneck_sections": bottleneck_sections},
        "pred": {"shift": shift_obj, "day_total": day_total},
        "alpha": {"mode": alpha_mode, "value": alpha_value},
        "alert_state": alert_state,
        "alerts": alerts or [],
        "guard": g,
        "data": {"max_ts": max_ts.isoformat() if max_ts is not None else None,
                 **(data_extras or {})},
    }


def _fmt_eta(sec: float) -> str:
    """秒 → '1h 23m 20s'（h=0 省）。"""
    s = int(round(sec))
    h, m, s_ = s // 3600, (s % 3600) // 60, s % 60
    return (f"{h}h {m:02d}m {s_:02d}s" if h else f"{m}m {s_:02d}s")


def _w2_replay_cli():
    """W2 回放模块别名懒加载（W4.3d：compute_eta 统一路径需 load_tables；
    与 predictor/build_t6_components 同模式——sys.modules 首查，单测可预注入 stub）。"""
    import importlib.util
    import sys
    key = "w2_replay_cli_eta"
    if key in sys.modules:
        return sys.modules[key]
    root = Path(__file__).resolve().parent.parent
    spec = importlib.util.spec_from_file_location(
        key, root / "spike_w2" / "02_replay_shift.py")
    m = importlib.util.module_from_spec(spec)
    sys.modules[key] = m
    spec.loader.exec_module(m)
    return m


def _compute_eta_unified(out0, body_id, station, body_type, flag, flag137,
                         ts, target_station, conn, as_of, cur) -> dict:
    """DUAL_RING=1 统一引擎路径（W4.3d）：137 位 + passed_oven 轨迹派生 +
    25IS 出环轨迹派生（W4.4c (α) Doc14 v1.4 出环守卫）+ Doc14 在线状态机 +
    estimate_event_unified(mode='vehicle' 列语义：rem/delay 消费 p50 列，单车 CLI 口径）。
    响应新增 eff_flag/flag_137/eta_kind；in_loop 按 effective flag（原始 139=2 但状态机静默
    '0' 的车 → 主线口径，不误标环内）。
    ⚠️ loop_exited 为无状态单查询（该车 ≤ as_of 是否到过 25IS 出口）——镜像池状态但无
    「最近一次 raw-1 起窗」语义：极罕见的「出环后二次返修」车会误判为主线（真库实测
    KW36/37 窗内 0 辆）；在线滚动池路径有完整状态，不受此简化影响。"""
    # passed_oven 轨迹派生（该车自身轨迹：烘房出口站存在性，≤ as_of）
    cur.execute(
        'SELECT COUNT(*) FROM ods.carbody_history '
        'WHERE "BODY_ID" = %s AND "DATE_EVT" <= %s '
        "AND \"RW_STATION_ID\" IN ('16IS305', '17IS305', '18IS345')",
        (body_id, as_of))
    passed_oven = cur.fetchone()[0] > 0
    # W4.4c (α)：25IS 出环轨迹派生（出环守卫信号；与 passed_oven 同模式单查询）
    cur.execute(
        'SELECT COUNT(*) FROM ods.carbody_history '
        'WHERE "BODY_ID" = %s AND "DATE_EVT" <= %s '
        "AND \"RW_STATION_ID\" IN ('25IS010', '25IS110', '25IS210')",
        (body_id, as_of))
    loop_exited = cur.fetchone()[0] > 0
    # W4.4h：入口事件班次归属（与 passed_oven/loop_exited 同模式单查询；缺 → None = 共享行回退）
    cur.execute(
        'SELECT MIN("DATE_EVT") FROM ods.carbody_history '
        'WHERE "BODY_ID" = %s AND "DATE_EVT" <= %s '
        "AND \"RW_STATION_ID\" IN ('01IS205', '1L360RB', '01IS045')",
        (body_id, as_of))
    _entry_ts = cur.fetchone()[0]
    entry_shift = eta_v2.entry_shift_of(_entry_ts) if _entry_ts is not None else None
    # W5 第三层（docs/27 §P3 Task 3.1 M7）：skiddest = 该车 ≤as_of 最新事件 MDS_DATA 切片
    # [208:213]（M1 切片铁律：Python 0-based 5 字符，与在线流式管道同口径）——单车 ETA 与
    # 班次预测同引擎同路径先验，防口径不一致；None/短报文 → 空串 = 穿透基线（零漂移）
    cur.execute(
        'SELECT "MDS_DATA" FROM ods.carbody_history '
        'WHERE "BODY_ID" = %s AND "DATE_EVT" <= %s '
        'ORDER BY "DATE_EVT" DESC, "ID" DESC LIMIT 1',
        (body_id, as_of))
    _mds = cur.fetchone()
    skiddest = _mds[0][208:213] if _mds and _mds[0] else ""
    tables = _w2_replay_cli().load_tables(conn)
    week = iso_week_label(as_of.date())
    eff = eta_v2.resolve_effective_flag(station, flag137, flag, passed_oven, loop_exited)
    last = int(ts.timestamp())
    eta, used_cohort = eta_v2.estimate_event_unified(
        last, station, flag137, flag, body_type, week, tables,
        mode='vehicle', passed_oven=passed_oven, loop_exited=loop_exited,
        entry_shift=entry_shift, skiddest=skiddest)
    if eta is None:
        return {**out0, "status": "error",
                "error": (f"当前站 {station} 残差样本不足"
                          f"（统一引擎 车型/前缀/ALL 全缺或 n<30），不估")}
    rem_sec = float(eta - last)
    in_loop = eff in ("1", "2")
    # 路径先验命中展示镜像（与引擎 path_prior_admissible + resolve_path_hierarchical 同门同层；
    # 命中时 eta_kind 标 path-prior，优先于 in_loop/mainline 分类——引擎实际消费的是路径行）
    path_hit = bool(eta_v2.path_prior_enabled() and skiddest
                    and eta_v2.path_prior_admissible(skiddest, eff, eta_v2.path_prior_domains())
                    and eta_v2.resolve_path_hierarchical(
                        tables.get("path_rem") or {}, (station, skiddest, eff),
                        body_type, 'vehicle') is not None)
    if path_hit:
        source, n = f"路径先验 {skiddest}", None
        eta_kind = "path-prior"
    elif in_loop:
        source, n = None, None           # 环分布行 n 不在展示层镜像（引擎已 n≥30 门）
        eta_kind = "in-loop"
    elif used_cohort:
        source, n = "cohort 混合", None
        eta_kind = "mainline"
    else:
        # rem 层级展示镜像（车型 → 前缀 → ALL，n≥30；与引擎 resolve_hierarchical 同门）
        tiers = eta_v2._model_tiers(body_type)
        cur.execute(
            'SELECT body_type, p50, n FROM dss.dim_remaining_time '
            'WHERE station = %s AND body_type = ANY(%s)', (station, tiers))
        rem = {r[0]: (r[1], r[2]) for r in cur.fetchall()}
        src = next((m for m in tiers if m in rem and rem[m][1] >= 30), None)
        if src is None:      # 防御（引擎已返回非 None 时不该发生）
            return {**out0, "status": "error",
                    "error": f"当前站 {station} 残差展示镜像缺行（与引擎不一致），不估"}
        source, n = src, int(rem[src][1])
        eta_kind = "mainline"
    loop_note, loop_back = None, None
    if in_loop:
        loop_name = '返修环' if eff == '1' else '黑顶环'
        loop_note = (f"该车在{loop_name}中（effective flag={eff}；原始 139 位={flag}，"
                     f"137 位={flag137}，出炉={'是' if passed_oven else '否'}）")
        cur.execute(
            'SELECT p50, n FROM dss.dim_loop_remaining '
            'WHERE body_type = %s AND flag = %s AND station = %s',
            (body_type, eff, station))
        lr = cur.fetchall()
        if lr:
            loop_back = float(lr[0][0])
    return {**out0, "status": "eta", "target": target_station,
            "station_now": station, "flag": flag, "flag_137": flag137,
            "body_type": body_type, "eff_flag": eff, "eta_kind": eta_kind,
            "eta_sec": rem_sec, "eta_label": _fmt_eta(rem_sec),
            "source": source, "n": n,
            "in_loop": in_loop, "loop_note": loop_note, "loop_back_sec": loop_back,
            "skiddest": skiddest, "path_hit": path_hit}


def compute_eta(conn, body_id: str, target_station: str, as_of: datetime) -> dict:
    """工位 ETA（v1 仅 4 下线点；docs/07 v1.2 §2.3；独立连库只读，不读内存池）。

    返回 dict：
    - status='eta'：eta_sec/eta_label/source(车型|ALL)/n/station_now/flag/in_loop/
      loop_note/loop_back_sec（dim_loop_remaining 参考，可 None）
    - status='exited'：exit_ts（下线点事件时刻；最新事件在延续站时 = 下线点 MAX）
    - status='error'：error 文案（中间站未开放 / 残差样本不足 / 非产品车 / 不存在）

    口径（r2 F-R2-01 整改）：已出站判定 = 库内最近事件 ∈ EXIT ∪ POST_EXIT
    （实测 76% 出站车最新事件在延续站，仅判下线点会误判「仍在车间」）。
    残差 n≥30 纪律（W1 同口径）：车型行 n≥30 优先 → ALL → 报错不估。
    """
    _require_aware(as_of)
    from spike_w3.common import EXIT_STATIONS as _EX
    from spike_w3.common import POST_EXIT_STATIONS as _PX
    from spike_w3.predictor import PRODUCT_PREFIX
    out0 = {"body_id": body_id, "as_of": as_of.isoformat()}
    if not body_id.startswith(PRODUCT_PREFIX):
        return {**out0, "status": "error",
                "error": f"非产品车（无 {PRODUCT_PREFIX} 前缀）：{body_id}"}
    cur = conn.cursor()
    # —— 最近事件（<= as_of；同 ts 取 ID 大 = 消费顺序一致；W4.3d +137 位） ——
    cur.execute(
        'SELECT "DATE_EVT", "RW_STATION_ID", "BODY_TYPE", '
        'SUBSTRING("MDS_DATA" FROM 139 FOR 1), SUBSTRING("MDS_DATA" FROM 137 FOR 1) '
        'FROM ods.carbody_history '
        'WHERE "BODY_ID" = %s AND "DATE_EVT" <= %s '
        'ORDER BY "DATE_EVT" DESC, "ID" DESC LIMIT 1', (body_id, as_of))
    rows = cur.fetchall()
    if not rows:
        return {**out0, "status": "error",
                "error": f"车 {body_id} 不存在或 as-of 前无事件"}
    ts, station, body_type, flag, flag137 = rows[0]
    # —— 已出站判定（F-R2-01：下线点 ∪ 出站延续站） ——
    if station in _EX:
        return {**out0, "status": "exited", "exit_ts": ts.isoformat(),
                "station_now": station}
    if station in _PX:
        cur.execute(
            'SELECT MAX("DATE_EVT") FROM ods.carbody_history '
            'WHERE "BODY_ID" = %s AND "RW_STATION_ID" IN (%s, %s, %s, %s)',
            (body_id, *_EX))
        exit_ts = cur.fetchall()[0][0]
        return {**out0, "status": "exited",
                "exit_ts": exit_ts.isoformat() if exit_ts else None,
                "station_now": station}
    # —— 目标校验（v1 仅 4 下线点，F-BLK-01 范围收缩） ——
    if target_station not in _EX:
        return {**out0, "status": "error",
                "error": (f"中间站 ETA v1 未开放（Phase 3：takt 图最短路）："
                          f"目标 {target_station} ∉ 4 下线点")}
    # —— W4.3d 双环门：DUAL_RING=1 → 统一引擎（137 位 + 出炉轨迹 + 状态机）；
    #     =0 → 旧路径零漂移（下方 n≥30 纪律原逻辑） ——
    if eta_v2.dual_ring_enabled():
        return _compute_eta_unified(out0, body_id, station, body_type, flag,
                                    flag137, ts, target_station, conn, as_of, cur)
    # —— 残差 n≥30 纪律：车型优先 → ALL ——
    cur.execute(
        'SELECT body_type, p50, n FROM dss.dim_remaining_time '
        'WHERE station = %s AND body_type IN (%s, %s)', (station, body_type, "ALL"))
    rem = {r[0]: (r[1], r[2]) for r in cur.fetchall()}
    src = None
    if body_type in rem and rem[body_type][1] >= 30:
        src = body_type
    elif "ALL" in rem and rem["ALL"][1] >= 30:
        src = "ALL"
    if src is None:
        return {**out0, "status": "error",
                "error": f"当前站 {station} 残差样本不足（n<30），不估"}
    p50, n = rem[src]
    in_loop = flag in ("1", "2")
    loop_note, loop_back = None, None
    if in_loop:
        loop_name = '返修环' if flag == '1' else '黑顶环'
        loop_note = f"该车在{loop_name}中（flag={flag}）"
        cur.execute(
            'SELECT p50, n FROM dss.dim_loop_remaining '
            'WHERE body_type = %s AND flag = %s AND station = %s',
            (body_type, flag, station))
        lr = cur.fetchall()
        if lr:
            loop_back = float(lr[0][0])
    return {**out0, "status": "eta", "target": target_station,
            "station_now": station, "flag": flag, "body_type": body_type,
            "eta_sec": float(p50), "eta_label": _fmt_eta(float(p50)),
            "source": src, "n": int(n),
            "in_loop": in_loop, "loop_note": loop_note, "loop_back_sec": loop_back}


def main(argv=None, _connect=None) -> int:
    """CLI：python -m spike_w3.dashboard --eta <BODY_ID> <TARGET> [--as-of ISO]
    独立连库只读工具（F-MED-03：不读内存池、不依赖主循环进程）。"""
    import argparse
    import sys
    ap = argparse.ArgumentParser(prog="spike_w3.dashboard")
    ap.add_argument("--eta", nargs=2, metavar=("BODY_ID", "TARGET_STATION"),
                    help="工位 ETA（v1 仅 4 下线点）")
    ap.add_argument("--as-of", default=None, help="ISO 时刻（默认 now aware）")
    args = ap.parse_args(argv)
    if args.eta is None:
        ap.print_usage(sys.stderr)
        return 2
    body_id, target = args.eta
    as_of = (datetime.fromisoformat(args.as_of) if args.as_of
             else datetime.now().astimezone())
    if as_of.tzinfo is None:
        as_of = as_of.astimezone()
    conn = (_connect or _default_connect)()
    r = compute_eta(conn, body_id, target, as_of)   # CLI 短命进程：不显式 close（退出即回收）
    if r["status"] == "eta":
        extra = f"（{r['loop_note']}）" if r["loop_note"] else ""
        ref = (f" | 预计 ~{_fmt_eta(r['loop_back_sec'])} 回主线"
               if r["loop_back_sec"] is not None else "")
        if "eff_flag" in r:      # W4.3d 统一路径（DUAL_RING=1）
            if r["in_loop"]:
                src_label = f"环内分布 | effective flag={r['eff_flag']}"
            else:
                src_label = (f"统一引擎 vehicle（P50+净延误） | {r['source']}"
                             + (f" n={r['n']}" if r["n"] is not None else ""))
            print(f"ETA {r['body_id']} → {r['target']}: {r['eta_label']}"
                  f"（{src_label} | 当前站 {r['station_now']}）"
                  f"{extra}{ref}")
            return 0
        print(f"ETA {r['body_id']} → {r['target']}: {r['eta_label']}"
              f"（P50 | {r['source']} n={r['n']} | 当前站 {r['station_now']}）"
              f"{extra}{ref}")
        return 0
    if r["status"] == "exited":
        print(f"{r['body_id']} 已于 {r['exit_ts']} 出站（当前事件站 {r['station_now']}）")
        return 0
    print(f"ERROR: {r['error']}")
    return 2


def _default_connect():
    from spike_w3.common import connect
    return connect()


# ---------------------------------------------------------------------------
# T6.4：主循环挂接（hook 闭包工厂 + 生产组件装配）
# ---------------------------------------------------------------------------

class EngineGuardAdapter:
    """把属性式 FreshnessGuard（.status 字符串）适配为引擎协议（.status() → 'FRESH'/'STALE')。

    STALE = 断流冻结（引擎零告警、去抖不推进）；NORMAL/RECOVERY = 数据在流 → FRESH。
    """
    def __init__(self, guard):
        self._g = guard

    def status(self):
        return "STALE" if self._g.status == "STALE" else "FRESH"


def make_plan_anchor_fn(build_fn=None, predict_fn=None):
    """工单B 在线 hook 层 plan-anchor_fn 工厂（per-(date,kind) 懒算 + memoize）。

    返回 (conn_, s, t, cfg_, stale) -> plan-anchor 帧或 None。pa_tables（plan/share/p5/day_act）
    因果滚动：share/p5 只含 D-1 及以前（天然无泄漏）；day_act = 当日 [04:45,16:30) 封口计数。
    缓存按 (date, kind) 键（工单B B1 修复）：日班表日班时段建（day_act partial 但日班不消费），
    中班表在中班首帧（16:30 后）建（day_act 已封口，H_plan=total−day_act 正确）。日期/班种翻转重算。
    build_fn/predict_fn 可注入（单测）；默认 = predictor.build_plan_anchor_tables / plan_anchor_predict。
    不合并进 load_tables（W2 契约污染）；per-(date,kind) 缓存防跨日/跨班污染。
    """
    from spike_w3.predictor import plan_anchor_predict, build_plan_anchor_tables
    _build = build_fn if build_fn is not None else build_plan_anchor_tables
    _predict = predict_fn if predict_fn is not None else plan_anchor_predict
    cache = {}  # (date, kind) -> pa_tables（工单B B1 修复：按 kind 分键，中班表 16:30 后首帧构建，day_act 已封口）
    def pa_fn(conn_, s, t, cfg_, stale):
        key = (s.day.isoformat(), s.kind)
        if key not in cache:
            cache[key] = _build(conn_, cfg_, [s.day])
        return _predict(conn_, s, t, cache[key], cfg_, stale=stale)
    return pa_fn


def make_t6_hook(plan, cfg, guard, engine=None, tracker=None, mode="replay",
                 run_tag="run", snapshot_dir=None, sink=None,
                 pv_fn=None, a_fn=None, a_map=None, tables=None,
                 comp_excl=None, section_map=None, exit_count_fn=None,
                 get_watermark=None, write_snapshots=True, stop_map=None,
                 cap_map=None, hourly_profile=None, nominal_takt_map=None,
                 plan_anchor_fn=None):
    """主循环每 5min 一帧的 hook 闭包工厂（T6.4；零库写，快照本地）。

    返回 hook(t, pool, conn_, cfg_, st) -> ctx（同 build_frame_ctx schema）。
    每轮顺序：pv（单次，注入或 _pool_view 真算）→ α（on 模式先 update 再取
    committed，同 02 run_rolling）→ M1 停工钳制（票4：recent_flow = 近 30min
    出口计数，stale = guard STALE，effective_stop_cutoff → stop_cut）→ 引擎
    evaluate（STALE→[]）→ build_frame_ctx → write_snapshot → sink(render_frame)。

    注入点（测试）：pv_fn(t)->by_vehicle / a_fn(s,t)->int / a_map((kind,day)->int)
    （a_map 优先于 a_fn 推导）/ engine / tracker / exit_count_fn / stop_map / hourly_profile。
    生产：pv_fn=a_fn=None → _pool_view + predictor.a_of（conn 来自 hook 参数）；
    stop_map 由 build_t6_components 启动学出（build_stop_baseline，票4 在线接线）；
    hourly_profile 由 build_t6_components 启动学出（build_hourly_profile，W5-P4 在线接线）。
    """
    from spike_w3.predictor import (effective_stop_cutoff, obs_window,
                                    stop_source_of, _fallback_binary_eta)

    if a_fn is None and a_map is not None:
        a_fn = lambda s, t_: a_map.get((s.kind, s.day), 0)

    # 工单B 工作项1 L8：3 类报警 on-change 状态机（8h门/F1/STALE）。
    # _alarm_state: key -> 当前态（bool）。首次进入/恢复发 [ALARM]，同态不重复。
    # key = 8h:<sid> / f1:<date>_<kind> / stale。发射点在 hook 层 active_pa 后（每帧一次），
    # 不在 _pa_frame 内（_pa_frame 每帧被调 2-3 次，会重复发 + bogus 0）。
    # 重启后重复告警接受（不持久化，记注释）。[ALARM] 走 _alarm_logger（测试 caplog 断言）。
    _alarm_state = {}

    def _alarm_on_change(key, active, label, detail=""):
        """L8 on-change：只有实际翻转才发 [ALARM]——None→True（触发）、True→False（恢复）。
        初始态 None→False 不发（无前置态可恢复）。同态不重复。返回是否触发。"""
        prev = _alarm_state.get(key)
        _alarm_state[key] = active
        if active and prev is not True:
            _alarm_logger.warning(f"[ALARM] {label} 触发 {detail}".rstrip())
            return True
        if (not active) and prev is True:
            _alarm_logger.warning(f"[ALARM] {label} 恢复 {detail}".rstrip())
            return True
        return False

    def hook(t, pool, conn_, cfg_, st):
        _require_aware(t)
        acts = active_shifts_at(plan, t)
        active = acts[0] if acts else None
        # pv 单次（引擎与 ctx 共用，F9 零新增查询）
        if pv_fn is not None:
            pv = pv_fn(t)
        else:
            pv = _w3_03()._pool_view(pool, t, tables, comp_excl, cfg_)
        # 工单B 在线 hook 层接线：plan-anchor merged 帧（开关开 + 注入了 plan_anchor_fn 时）。
        # plan_anchor_fn(conn_, s, t, cfg_, stale) -> plan-anchor 帧（source/pred/h_plan/plan_reliable）或 None；
        # merged 帧 = plan-anchor headline + by_vehicle（保车辆表，不清空——predict() 早退分支 by_vehicle={} 会清表）。
        # 引擎 shift-scope 采信 plan_source 分支（pred + N1 目标=h_plan）；build_frame_ctx 用 by_vehicle + 头部覆盖。
        # 开关关 / 未注入 → _pa_frame 恒 None → pred_fn 返回 pv（原 by-vehicle 路径，逐位零漂移）。
        # 工单B ③8h 影子指标：8h 门在生产生效、影响预测，但法定 G2 构造性看不到。每班 8h 门首次评估时记录
        # dss.work_8h_gate_log（logged_8h 集去重，防每 5min 重复记录）。不新增法定门。
        logged_8h = set()
        def _pa_frame(s, t_):
            if cfg_.plan_anchor_enabled and plan_anchor_fn is not None:
                stale = (guard.status == "STALE")
                r = plan_anchor_fn(conn_, s, t_, cfg_, stale)
                if r is not None:
                    # 工单B 工作项1 L0 方案A（spec P0-2）：回退帧懒算 F1 二值和，覆盖 merged 帧 pred。
                    # 仅 source==plan_anchor_fallback（无计划/计划不可靠日）算二值和；正常计划日不算（零漂移）。
                    # _fallback_binary_eta 防御：tables is None/无 "rem" → None → 不覆盖（落回 pred=A、
                    # source=plan_anchor_fallback，向后兼容）。alpha 用 hook 内层变量（调用时已赋值，off=1.0/on=学习 α）。
                    # log_8h_gate 与帧标注不变：回退帧仍 dprog8/mprog8 None → 早退，不记 work_8h_gate_log。
                    # 帧 headline（ctx.shift.pred）保持 by-vehicle（build_frame_ctx:242 回退帧不覆盖，plan_reliable=False）。
                    if r.get("source") == "plan_anchor_fallback":
                        _fb = _fallback_binary_eta(pool, s, t_, alpha, tables, comp_excl)
                        if _fb is not None:
                            r["pred"] = float(_fb)
                            r["source"] = "fallback_rem"
                    # 工单B ③8h 影子指标：记录 8h 门评估（每班只记一次）
                    try:
                        from spike_w3.predictor import log_8h_gate
                        log_8h_gate(conn_, s, t_, r, logged_8h)
                    except Exception as _e8h:
                        # 工单B ③M-2 修复（cc 复审）：INSERT 失败回滚，防共享 conn 中毒后续 a_of
                        try:
                            conn_.rollback()
                        except Exception:
                            pass
                        print(f"⚠️ [8h 影子指标] 记录失败（不阻塞预测）：{_e8h}")
                    return {**r, "plan_source": r.get("source"),
                            "by_vehicle": pv["by_vehicle"]}
            return None
        if a_fn is None:
            from spike_w3 import predictor
            a_fn_local = lambda s, t_: predictor.a_of(conn_, s, t_)
        else:
            a_fn_local = a_fn
        # α（on 模式：先 update 再取 committed；off 恒 1.0 且 tracker 不推进）
        alpha = 1.0
        if tracker is not None and cfg_.alpha_mode == "on" and active is not None:
            w = obs_window(t, active, tracker.window_hours)
            if w is not None:
                n = exit_count_fn(conn_, w[0], w[1]) if exit_count_fn else 0
                tracker.update(t, active, n, w[2])
            alpha = tracker.alpha()
        # M1 停工钳制（票4 在线接线；与回放同参，不重蹈 Phase 0 α 接线缺口）：
        # recent_flow = 近 30min 产品车出口计数（同 α 观察出口计数 helper 口径）；
        # stale = guard STALE（冻结覆盖判定 → 回退学习默认）
        stop_cut = stop_source = stop_recent_p99_hm = None
        stop_drift = False
        if active is not None and stop_map is not None:
            recent_flow = exit_count_fn(conn_, t - timedelta(minutes=30), t) \
                if exit_count_fn else 0
            stale = guard.status == "STALE"
            stop_cut = effective_stop_cutoff(active, t, recent_flow, stop_map, stale)
            stop_source = stop_source_of(active, t, recent_flow, stop_map, stale)
            entry = stop_map.get((active.kind, active.type))
            if entry is not None and active.kind == "mid" and entry[3]:
                stop_recent_p99_hm = (active.attr_start
                                      + timedelta(seconds=entry[3])).strftime("%H:%M")
                stop_drift = bool(entry[4])
        # M2 Cap（票4 在线接线）：cap_map 三元组解包 [0]rate/[2]source（predict 只解包
        # [0]，source 在票4 侧消费做帧显示）。cap_map=None → cap_rate=None（不钳制，向后兼容）。
        cap_rate = cap_source = None
        if active is not None and cap_map is not None:
            cap_entry = cap_map.get((active.kind, active.type))
            if cap_entry is not None:
                cap_rate = cap_entry[0]
                cap_source = cap_entry[2]
        # W5-P4 作息工时掩码：名义节拍标尺（None → stable median 53 fallback；支持 cfg.nominal_takt 覆盖）
        nom_takt = (nominal_takt_map or {}).get((active.kind, active.type)) if active else None
        if nom_takt is None and getattr(cfg_, "nominal_takt", None) is not None:
            nom_takt = float(cfg_.nominal_takt)
        # 引擎（STALE 冻结 → []；去抖按 scope-key 隔离）
        alerts_d = []
        if engine is not None and active is not None:
            day_done = []
            for d_ in (t.date(), t.date() - timedelta(days=1)):
                day_done.extend(s for s in plan.shift_windows(d_)
                                if s.kind == "day" and s.end <= t)

            def pred_fn(s, t_):
                f = _pa_frame(s, t_)
                return f if f is not None else pv
            m03 = _w3_03()
            alerts_d = [m03.alert_to_dict(a) for a in
                        engine.evaluate(t, [active], day_done, pred_fn, a_fn_local)]
        # 工单B 在线接线：帧显示 pred_fn 用 active 班的 merged 帧（plan-anchor headline + by_vehicle）；
        # 开关关/无 plan-anchor → active_pa=None → 返回 pv（原 by-vehicle，零漂移）。
        active_pa = _pa_frame(active, t) if active is not None else None
        # 工单B 工作项1 L8：3 类报警 on-change 评估（每帧一次，hook 层 active_pa 后）。
        # ① F1 回退：只认回退 source（plan_anchor_fallback/fallback_rem）或 fallback_reason 非 None。
        #    **不认 plan_reliable is False**（P0-2 修复：STALE 正常计划帧也返回 False，会误报 F1）。
        # ② STALE：数据断流冻结（guard.status==STALE）——**移出 if active**（P2-1 修复：
        #    无活跃班/休日帧也评估，班间/休日断流不报警的盲区消除）。
        # ③ 8h 门：gated 且 8h 型（dprog8/mprog8 非 None）——与 5h 门区分（事件行带下调量，P2-2 修复）。
        # fail-safe（N8）：报警评估 try/except 包裹，异常不崩主循环。
        try:
            # STALE（P2-1：移出 if active，无活跃班帧也评估）
            _alarm_on_change("stale", guard.status == "STALE", "STALE数据断流",
                             "数据陈旧冻结(停产/断流待确认,先问车间)" if guard.status == "STALE" else "数据恢复新鲜")
            if active is not None:
                _f1_key = f"f1:{active.day.isoformat()}_{active.kind}"
                # P0-2：F1 只认回退 source / 回退原因，不认 plan_reliable（STALE 正常计划帧也 False）。
                # fallback_rem 覆盖 L0 覆盖后的回退帧；plan_anchor_fallback 覆盖 tables 不可用/未覆盖时的回退帧。
                _f1_src = active_pa.get("source") if active_pa else None
                _f1_reason = active_pa.get("fallback_reason") if active_pa else None
                _f1_active = bool(_f1_src in ("plan_anchor_fallback", "fallback_rem")
                                  or _f1_reason is not None)
                _alarm_on_change(_f1_key, _f1_active, "F1回退",
                                 f"{active.day.isoformat()} {active.kind}"
                                 + (f" reason={_f1_reason} source={_f1_src}" if _f1_active else ""))
                # 8h 门（P2-2：事件行带下调量 dprog8/mprog8/pred，自解释“下调了多少”）
                _g8 = bool(active_pa is not None and active_pa.get("gated")
                           and (active_pa.get("dprog8") is not None or active_pa.get("mprog8") is not None))
                if _g8:
                    _d8 = active_pa.get("dprog8") if active_pa.get("dprog8") is not None else active_pa.get("mprog8")
                    _g8_detail = (f"{active.day.isoformat()} {active.kind} 门控下调 dprog8/mprog8={_d8} "
                                  f"pred={active_pa.get('pred')}（待班末核对）")
                else:
                    _g8_detail = "门控解除"
                _alarm_on_change(f"8h:{active.day.isoformat()}_{active.kind}", _g8, "8h门触发", _g8_detail)
                # 工单B 工作项2：plan_gap——生产日（有活跃班）但计划量缺失/0（数据缺口，运维需补）。
                # 与 F1 区分：F1=plan-anchor 回退（方法级），plan_gap=生产日无计划量（数据级）。
                # key=plan_gap:<date>_<kind>，on-change。plan 为 None（无文件）或当日本班 total 缺失/0 → 触发。
                _pg_row = plan.rows.get(active.day) if (plan is not None and hasattr(plan, "rows")) else None
                _pg_total = _pg_row.total if (_pg_row is not None and hasattr(_pg_row, "total")) else None
                _pg_active = bool(plan is None or _pg_row is None or not _pg_total)
                _alarm_on_change(f"plan_gap:{active.day.isoformat()}_{active.kind}", _pg_active, "plan_gap计划量缺失",
                                 f"{active.day.isoformat()} {active.kind} 生产日无计划量"
                                 + (f"（total={_pg_total}）" if _pg_row is not None else "（无计划文件/无当日行）")
                                 if _pg_active else "计划量已补")
        except Exception as _e_alarm:
            # N8 fail-safe：报警评估异常不崩主循环（run_wall_clock 无 try）
            _alarm_logger.warning(f"[ALARM] 评估失败（不阻塞预测）：{_e_alarm}")
        ctx = build_frame_ctx(pool, conn_, guard, plan, cfg_, t,
                              pred_fn=(lambda t_: active_pa if active_pa is not None else pv),
                              a_fn=a_fn_local,
                              section_map=section_map, alpha_value=alpha,
                              alpha_mode=cfg_.alpha_mode, alerts=alerts_d,
                              alert_state=(engine.deb_state(t)
                                           if engine is not None else None),
                              mode=mode, max_ts=(st or {}).get("max_ts"),
                              data_extras={"watermark":
                                           get_watermark() if get_watermark else None},
                              stop_cut=stop_cut, stop_source=stop_source,
                              stop_recent_p99_hm=stop_recent_p99_hm,
                              stop_drift=stop_drift,
                              cap_rate=cap_rate, cap_source=cap_source,
                              hourly_profile=hourly_profile,
                              nominal_takt=nom_takt)
        # 工单B 工作项1：每帧状态 log（每帧一次，hook 层，在 ctx 构建后——需 ctx 的 pred/pred_by_vehicle
        # + active_pa 的 plan_anchor_pred/诊断字段）。三列分列：pred=帧 headline、plan_anchor_pred=merged 帧、
        # shadow_old_pred=pred_by_vehicle。按 kind 取字段（日班 dprog/dprog8、中班 mprog/mprog8/e_day，缺者 null）。
        # fail-safe（N8）：try/except 包裹，异常不崩主循环。
        try:
            _sh = ctx["pred"]["shift"]
            if _sh is None:
                # 无活跃班/休日/PF/班外 → 占位行（无 bogus 0）
                _frame_logger.info(
                    f"[FRAME] {t.isoformat()} no_active run_tag={run_tag} stale={guard.status == 'STALE'}")
            else:
                _kind = _sh["kind"]
                _pa = active_pa or {}
                _p8 = _pa.get("p8")
                _p8_val = _p8.get(_kind) if isinstance(_p8, dict) else _p8
                _frame_logger.info(
                    f"[FRAME] {t.isoformat()} {_sh['shift_sid']}({_sh['type']}) run_tag={run_tag} "
                    f"plan_source={_sh.get('plan_source')} pred={_sh.get('pred')} "
                    f"plan_anchor_pred={_pa.get('pred')} shadow_old_pred={_sh.get('pred_by_vehicle')} "
                    f"A={_sh.get('A')} H_plan={_pa.get('h_plan')} gated={_sh.get('gated')} "
                    f"dprog={_pa.get('dprog')} dprog8={_pa.get('dprog8')} mprog={_pa.get('mprog')} "
                    f"mprog8={_pa.get('mprog8')} e_day={_pa.get('e_day')} p8={_p8_val} "
                    f"plan_reliable={_pa.get('plan_reliable')} hplan_floored={_pa.get('hplan_floored')} "
                    f"source={_pa.get('source')} fallback_reason={_pa.get('fallback_reason')} "
                    f"a_g8={_pa.get('a_g8')} share_defaulted={_pa.get('share_defaulted')} "
                    f"stale={guard.status == 'STALE'} alpha={alpha}")
        except Exception as _e_frame:
            _frame_logger.warning(f"[FRAME] 记录失败（不阻塞预测）：{_e_frame}")
        if write_snapshots and snapshot_dir is not None:
            write_snapshot(ctx, run_tag, snapshot_dir, t)
        if sink is not None:
            sink(render_frame(ctx))
        return ctx
    return hook


def build_t6_components(conn, cfg, plan, guard, mode="replay",
                        snapshot_dir=None, sink=None, run_tag_src_ts=None,
                        get_watermark=None, hourly_profile=None,
                        nominal_takt_map=None):
    """生产路径装配（真库只读，零库写）：tables/comp_excl/section_map/engine/tracker/
    stop_map + cap_map + hourly_profile + run_tag 防覆盖 + hook。返回 dict(hook,
    run_tag, tag_note, engine, tracker, stop_map, cap_map, hourly_profile)。

    plan = plan_loader.WeeklyPlan（build_frame_ctx 用）；引擎 plan dict 由其派生。
    """
    import importlib.util
    from pathlib import Path as _P
    from spike_w3.predictor import (AlphaTracker, build_cap_baseline,
                                    build_stop_baseline, build_takt_baseline,
                                    build_hourly_profile)
    from spike_w3.alert_engine import AlertEngine, build_station_section
    root = _P(__file__).resolve().parent.parent
    spec = importlib.util.spec_from_file_location(
        "w2_replay_main_t6", root / "spike_w2" / "02_replay_shift.py")
    w2m = importlib.util.module_from_spec(spec)
    import sys as _sys
    _sys.modules["w2_replay_main_t6"] = w2m
    spec.loader.exec_module(w2m)

    tables = w2m.load_tables(conn)
    cur = conn.cursor()
    cur.execute('SELECT body_type, station FROM dss.v2_comp_excl')
    comp_excl = frozenset(cur.fetchall())
    cur.close()
    section_map = {r["station"]: r["section"] for r in build_station_section(conn)}
    # 引擎 plan dict（由 WeeklyPlan 派生）
    engine_plan = {}
    for d, r in (plan.rows if plan is not None else {}).items():
        engine_plan[d] = {"total": r.total,
                          "day": f"{r.day_h}h" if r.day_h else None,
                          "mid": f"{r.mid_h}h" if r.mid_h else None}
    eng_guard = EngineGuardAdapter(guard)
    engine = AlertEngine(engine_plan, cfg, section_map, guard=eng_guard, alpha=1.0)
    tracker = None
    if cfg.alpha_mode == "on":
        baseline = build_takt_baseline(conn, cfg.learn_win_start, cfg.learn_win_end,
                                       cfg.alpha_min_samples)
        tracker = AlphaTracker(baseline, window_hours=cfg.alpha_window_hours,
                               ema_beta=cfg.alpha_ema_beta,
                               clamp_min=cfg.alpha_clamp_min,
                               clamp_max=cfg.alpha_clamp_max)
    # M1 停工钳制（票4 在线接线）：启动学出 stop_map（学习窗与 takt 同源、同
    # min_samples；与 α 开关无关——M1 调地平线、α 调节奏，互补不双修）
    stop_map = build_stop_baseline(conn, cfg.learn_win_start, cfg.learn_win_end,
                                   cfg.alpha_min_samples)
    # M2 Cap（票4 在线接线）：启动学出 cap_map（同 stop_map，学习窗与 takt 同源、同
    # min_samples；α/M1/M2 正交——Cap 调吞吐上限、M1 调地平线、α 调节奏）
    cap_map = build_cap_baseline(conn, cfg.learn_win_start, cfg.learn_win_end,
                                 cfg.alpha_min_samples)
    # Phase 4 作息工时掩码剖面（W5-P4 在线接线）：None = 内部尝试自建；失败（如 FakeConn）回退 None
    if hourly_profile is None:
        try:
            from datetime import date
            p_start = getattr(cfg, "profile_start", "2026-04-15")
            p_end = getattr(cfg, "profile_end", "2026-10-15")
            d0 = date.fromisoformat(p_start) if isinstance(p_start, str) else p_start
            d1 = date.fromisoformat(p_end) if isinstance(p_end, str) else p_end
            hourly_profile = build_hourly_profile(conn, d0, d1)
        except Exception:
            hourly_profile = None

    # run_tag 防覆盖（F-LOW-01）
    snap_root = snapshot_dir or "output/snapshots"
    ts_src = run_tag_src_ts or datetime.now().astimezone()
    run_tag, tag_note = resolve_run_tag(cfg, ts_src, _P(snap_root))

    def _exit_count(conn_, a, b):
        c = conn_.cursor()
        c.execute(
            'SELECT COUNT(DISTINCT "BODY_ID") FROM ods.carbody_history '
            'WHERE "RW_STATION_ID" IN (%s,%s,%s,%s) '
            'AND "DATE_EVT" >= %s AND "DATE_EVT" <= %s',
            (*EXIT_STATIONS, a, b))
        r = c.fetchall()
        c.close()
        return int(r[0][0]) if r else 0

    # 工单B 在线 hook 层接线：plan-anchor_fn（开关开才注入；关 → None，逐位零漂移）。
    # per-date 懒算 + memoize pa_tables（因果滚动，只含 D-1 及以前，天然无泄漏；日期翻转重算）。
    pa_fn = make_plan_anchor_fn() if cfg.plan_anchor_enabled else None
    hook = make_t6_hook(plan, cfg, guard, engine=engine, tracker=tracker,
                        mode=mode, run_tag=run_tag, snapshot_dir=snap_root,
                        sink=sink, tables=tables, comp_excl=comp_excl,
                        section_map=section_map, exit_count_fn=_exit_count,
                        get_watermark=get_watermark, stop_map=stop_map,
                        cap_map=cap_map, hourly_profile=hourly_profile,
                        nominal_takt_map=nominal_takt_map, plan_anchor_fn=pa_fn)
    return {"hook": hook, "run_tag": run_tag, "tag_note": tag_note,
            "engine": engine, "tracker": tracker, "stop_map": stop_map,
            "cap_map": cap_map, "hourly_profile": hourly_profile}


def _w3_03():
    """延迟加载 03_alert_backtest（取 _pool_view / alert_to_dict，单一事实源）。"""
    import importlib.util
    import sys as _sys
    p = Path(__file__).resolve().parent / "03_alert_backtest.py"
    if "w3_03_dashboard" in _sys.modules:
        return _sys.modules["w3_03_dashboard"]
    spec = importlib.util.spec_from_file_location("w3_03_dashboard", p)
    m = importlib.util.module_from_spec(spec)
    _sys.modules["w3_03_dashboard"] = m
    spec.loader.exec_module(m)
    return m


def _alpha_disp(a: dict) -> str:
    return "1.0" if a["mode"] == "off" else f"{a['value']:.2f}"


# ---------------------------------------------------------------------------
# T6.2：快照写入 / schema 校验 / tag 防覆盖（docs/07 §2.2）
# ---------------------------------------------------------------------------

def resolve_run_tag(cfg, ts: datetime, snapshot_dir: Path) -> tuple:
    """(最终 tag, 防覆盖注记)（F-LOW-01，M5 留痕审计不可逆覆盖防护）。

    cfg.run_tag 空 → 自动生成 YYYYMMDD-HHMMSS（ts aware 墙钟/游标）；自动 tag 目标目录
    已有 snap_* → 追加 -r2/-r3 递增（检测时机 = 启动一次，单进程无并发竞争）。
    显式 run_tag（DSS_RUN_TAG 非空）= 操作者意图续跑同目录（M5 准备 agy 阻断 F3）：
    幂等追加（文件名自带时间戳 snap_YYYYMMDDTHHMMSS.json 不重名冲撞），重启自愈不落 -r2。"""
    _require_aware(ts)
    base = cfg.run_tag or ts.strftime("%Y%m%d-%H%M%S")
    if cfg.run_tag:
        return base, None
    tag, n = base, 1
    while any((Path(snapshot_dir) / tag).glob("snap_*")):
        n += 1
        tag = f"{base}-r{n}"
    note = f"快照目录已存在同名 tag，改用 {tag}（首份留痕不动）" if n > 1 else None
    return tag, note


def _json_default(o):
    """快照序列化兜底（T6.2）：DB numeric → Decimal 转 float；date/datetime → ISO。"""
    from decimal import Decimal
    if isinstance(o, Decimal):
        return float(o)
    if isinstance(o, (date, datetime)):
        return o.isoformat()
    return str(o)


def write_snapshot(ctx: dict, run_tag: str, snapshot_dir: Path, ts: datetime) -> Path:
    """原子写 tmp（同目录 .tmp 前缀）→ os.replace；文件名 snap_{ts紧凑}.json。

    同 run 同 ts 重写 = 幂等覆盖（单进程 5min 一写无竞争）；跨 run 由
    resolve_run_tag 防覆盖拦截。ctx 不修改（run_tag 注入在副本上）。
    """
    _require_aware(ts)
    d = Path(snapshot_dir) / run_tag
    d.mkdir(parents=True, exist_ok=True)
    final = d / f"snap_{ts.strftime('%Y%m%dT%H%M%S')}.json"
    obj = dict(ctx)
    obj["run_tag"] = run_tag
    tmp = d / f".tmp_{final.name}"
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=2,
                              default=_json_default), encoding="utf-8")
    os.replace(tmp, final)
    return final


_SNAP_TOP_KEYS = {"ts", "run_tag", "week", "weekday", "mode", "next_shift", "pool",
                  "pred", "alpha", "alert_state", "alerts", "guard", "data"}
_SHIFT_KEYS = {"shift_sid", "kind", "type", "attr_hm", "end_hm", "A", "pred",
               "target", "delta", "grade", "anchor_state", "anchor_in_min",
               "anchor_first_hm",
               # M1 停工钳制（W5-P1 票4）：停工截止 + 来源可审计字段
               "stop_cut_hm", "stop_source", "stop_recent_p99_hm", "stop_drift",
               # M2 Cap（W5-P2 票4）：Cap 值 + 来源 + 是否绑可审计字段
               "cap_rate", "cap_bound", "cap_source",
               # 工单B B2 修复（cc 在线 hook 接线复审）：plan-anchor 帧标注（可靠帧覆盖头部）
               "plan_source", "gated",
 # 工单B 工作项1 L5：影子臂 by-vehicle pred（分列记录，不参与告警/headline）
 "pred_by_vehicle",
 # 工单B 快照可观测性：班中实际完工数（=A=a_of，显式别名；旧快照可缺，新快照严格）
 "actual_so_far"}
_PLAN_SOURCES = {"plan_anchor", "plan_anchor_gated", "plan_anchor_fallback"}
_GUARD_STATES = {"NORMAL", "STALE", "RECOVERY"}
_LEVELS = {"green", "yellow", "red"}
_STOP_SOURCES = {"nominal_end", "learned_default", "realtime_override", "plan_anchor"}
# Cap 来源枚举（票2 build_cap_baseline 三元组 [2]：direct / fallback_最近班次型）
_CAP_SOURCES = {"direct", "fallback_8h", "fallback_10h", "fallback_11h"}


def validate_snapshot(obj: dict) -> list:
    """快照 schema 结构校验（键/类型/枚举/可空性/恒等式）→ 错误清单（空 = 通过）。

    只验结构不验业务值（target/delta 数值合理性归 G2 事后重算门）。G1 门逐文件调用。
    """
    errs = []
    if not isinstance(obj, dict):
        return ["根不是 dict"]
    missing = _SNAP_TOP_KEYS - set(obj)
    if missing:
        errs.append(f"缺顶层键: {sorted(missing)}")
        return errs
    # mode / week / weekday
    if obj["mode"] not in ("wall", "replay"):
        errs.append(f"mode 枚举: {obj['mode']!r}")
    try:
        datetime.fromisoformat(obj["ts"])
    except Exception:
        errs.append(f"ts 非法 ISO: {obj['ts']!r}")
    # pool
    p = obj["pool"]
    if not all(isinstance(p.get(k), int) and p[k] >= 0 for k in
               ("size", "inproc_n", "bottleneck_n", "no_eta_n")):
        errs.append("pool 计数字段须 int≥0")
    elif p["inproc_n"] + p["bottleneck_n"] + p["no_eta_n"] > p["size"]:
        errs.append("pool 三分和 > size（产品车 ⊆ 全池）")
    if sum(p.get("bottleneck_sections", {}).values()) != p["bottleneck_n"]:
        errs.append("bottleneck_sections 和 != bottleneck_n（恒等式）")
    if set(p.get("flag_dist", {})) != {"0", "1", "2"}:
        errs.append("flag_dist 键须 0/1/2")
    # pred
    pr = obj["pred"]
    if set(pr) != {"shift", "day_total"}:
        errs.append("pred 须恰好 shift/day_total 双轨")
    sh = pr["shift"]
    if sh is not None:
        # 工单B 工作项1 L5：pred_by_vehicle 为新版影子臂键，旧快照（本版前）缺该键 → 校验兼容
        # （忽略缺失，只对新快照严格要求）。新快照（含 pred_by_vehicle/actual_so_far）仍走完整 _SHIFT_KEYS 严格校验。
        _optional = {"pred_by_vehicle", "actual_so_far"}
        _shift_keys = _SHIFT_KEYS - (_optional - set(sh))
        if set(sh) != _shift_keys:
            errs.append(f"shift 键集异常: {sorted(set(sh) ^ _shift_keys)}")
        else:
            if sh["kind"] not in ("day", "mid"):
                errs.append(f"shift.kind 枚举: {sh['kind']!r}")
            if sh["anchor_state"] not in ("pre", "post"):
                errs.append(f"anchor_state 枚举: {sh['anchor_state']!r}")
            if sh["grade"] is not None and sh["grade"] not in _LEVELS:
                errs.append(f"grade 枚举: {sh['grade']!r}")
            if sh["grade"] is not None and sh["anchor_state"] != "post":
                errs.append("pre 锚点 grade 必须 null（观测进度，F-MED-04）")
            # M1 停工钳制（票4：停工截止 + 来源，快照可审计）
            if sh["stop_source"] not in _STOP_SOURCES:
                errs.append(f"stop_source 枚举: {sh['stop_source']!r}")
            if not isinstance(sh["stop_cut_hm"], str) or not sh["stop_cut_hm"]:
                errs.append("stop_cut_hm 须非空字符串（HH:MM 时钟点）")
            if (sh["stop_recent_p99_hm"] is not None
                    and not isinstance(sh["stop_recent_p99_hm"], str)):
                errs.append("stop_recent_p99_hm 须字符串或 null")
            if not isinstance(sh["stop_drift"], bool):
                errs.append("stop_drift 须布尔")
            # M2 Cap（票4：Cap 值 + 来源 + 是否绑，快照可审计）
            if sh["cap_source"] is not None and sh["cap_source"] not in _CAP_SOURCES:
                errs.append(f"cap_source 枚举: {sh['cap_source']!r}")
            if sh["cap_rate"] is not None and (
                    isinstance(sh["cap_rate"], bool)
                    or not isinstance(sh["cap_rate"], (int, float))
                    or sh["cap_rate"] < 0):
                errs.append("cap_rate 须非负数或 null")
            if not isinstance(sh["cap_bound"], bool):
                errs.append("cap_bound 须布尔")
            # 工单B B2 修复：plan-anchor 帧标注校验（plan_source 枚举 + gated 布尔）
            if sh["plan_source"] is not None and sh["plan_source"] not in _PLAN_SOURCES:
                errs.append(f"plan_source 枚举: {sh['plan_source']!r}")
            if not isinstance(sh["gated"], bool):
                errs.append("gated 须布尔")
            if not isinstance(sh["A"], int):
                errs.append("shift A 须 int")
            # 工单B 快照可观测性：actual_so_far 须 int（=A，仅新快照存在；旧快照缺则跳过）
            if "actual_so_far" in sh and not isinstance(sh["actual_so_far"], int):
                errs.append("actual_so_far 须 int")
            # P3-3（claudecode 复审）：别名恒等 actual_so_far == A（写入端 =A 不可变 int，防后处理/手改裂别名；
            # 顺带挡 bool 穿透——True≠A 会报）
            if "actual_so_far" in sh and sh["actual_so_far"] != sh["A"]:
                errs.append("actual_so_far 须 == A")
            # pred 须 int；Cap 已绑 或 plan-anchor 时例外 = float（票3 契约 + 工单B B2）
            _pa = sh.get("plan_source") is not None
            if not (isinstance(sh["pred"], int)
                    or (isinstance(sh["pred"], float)
                        and (sh["cap_bound"] or _pa))):
                errs.append("shift pred 须 int（Cap 已绑/plan-anchor 时 float 例外）")
            if sh["target"] is not None and not isinstance(sh["target"], int) \
                    and not (isinstance(sh["target"], float) and _pa):
                errs.append("shift.target 须 int 或 null（plan-anchor 时 float 例外）")
    dt = pr["day_total"]
    if set(dt) != {"A_all", "pred", "target", "delta", "grade"}:
        errs.append("day_total 键集异常")
    else:
        if dt["pred"] is not None and dt["A_all"] is None:
            errs.append("day_total.pred 非 null → A_all 必非 null")
        if dt["grade"] is not None and dt["grade"] not in _LEVELS:
            errs.append(f"day_total.grade 枚举: {dt['grade']!r}")
    # alpha
    a = obj["alpha"]
    if not (set(a) == {"mode", "value"} and a["mode"] in ("off", "on")
            and isinstance(a["value"], (int, float)) and a["value"] > 0):
        errs.append(f"alpha 结构异常: {a!r}")
    # alert_state
    st = obj["alert_state"]
    if st is not None:
        for k, v in st.items():
            if (set(v) != {"current_level", "pending_level", "pending_min"}
                    or v["current_level"] not in _LEVELS
                    or (v["pending_level"] is not None and v["pending_level"] not in _LEVELS)
                    or (v["pending_min"] is not None
                        and not isinstance(v["pending_min"], (int, float)))):
                errs.append(f"alert_state[{k}] 结构异常: {v!r}")
                break
    # alerts / guard / data
    if not isinstance(obj["alerts"], list):
        errs.append("alerts 须 list")
    g = obj["guard"]
    if g["status"] not in _GUARD_STATES:
        errs.append(f"guard.status 枚举: {g['status']!r}")
    if obj["mode"] == "replay" and g["diagnose"] is not None:
        errs.append("replay 快照 diagnose 必须 null（F-MED-05）")
    if obj["mode"] == "wall" and g["diagnose"] is None:
        errs.append("wall 快照 diagnose 必须非 null")
    return errs


def render_frame(ctx: dict) -> str:
    """帧渲染（纯函数，T6.1；§2.1 四件套；首行固定 [DSS] 前缀 = G1 机械判据）。"""
    ts_hm = ctx["ts"][11:16]
    p, pr, a, g = ctx["pool"], ctx["pred"], ctx["alpha"], ctx["guard"]
    L = []
    max_hm = ctx["data"]["max_ts"][11:16] if ctx["data"].get("max_ts") else "—"
    lag = g.get("lag_min")
    lag_s = f"{lag:.1f}" if isinstance(lag, (int, float)) else "—"
    alpha_s = f"α {a['mode']}" if a["mode"] == "off" else f"α {a['value']:.2f}"
    L.append(f"[DSS] {ctx['ts'][:10]} {ts_hm} | {ctx['week']} {ctx['weekday']} | "
             f"数据截至 {max_hm}（lag {lag_s}min）| {g['status']} {g['label']} | {alpha_s}")

    # ① 新鲜度横幅（replay → 不适用注记）
    if g.get("diagnose") is None:
        L.append("  诊断: ETL 诊断不适用·时间穿透（replay 模式）")
    else:
        d = g["diagnose"]
        s1 = "✓" if d["s1_sync_job"]["status"] == "success" else "✗"
        gap = d["s2_watermark"]["gap"]
        s2 = f"✓(缺口0)" if gap == 0 else f"✗(缺口{gap})"
        s3l = d["s3_lag_min"]
        s3 = f"✓(lag {s3l:.1f})" if s3l is not None else "✗"
        s4 = "✓" if d["s4_lag_min"] is not None else "✗"
        L.append(f"  诊断: 在线 S1{s1} S2{s2} S3{s3} S4{s4} | 判定 {d['verdict']}")

    # ②③ 班次进度 + Δ 语义分层
    sh = pr["shift"]
    if sh is None:
        ns = ctx.get("next_shift")
        if ns is not None:
            kind_cn = "日班" if ns["kind"] == "day" else "中班"
            L.append(f"  班外（下一班次 {ns['attr_hm']} {kind_cn}开）")
        else:
            L.append("  班外（无计划班次）")
    else:
        kind_cn = "日班" if sh["kind"] == "day" else "中班"
        target_s = "—" if sh["target"] is None else str(sh["target"])
        # 工单B R1 修复（cc 在线 hook 接线复审）：plan-anchor 帧控制台标注（快照 JSON 有字段，
        # 但 console 之前看不到「计划锚」，日班伪装成投影）。
        _pa_tag = ""
        if sh.get("plan_source"):
            _pa_tag = " [计划锚]" + (" [门控]" if sh.get("gated") else "")
        L.append(f"  班次 {kind_cn} {sh['type']} {sh['attr_hm']}–{sh['end_hm']}{_pa_tag} | "
                 f"A={sh['A']} pred(α={_alpha_disp(a)})={sh['pred']} 目标={target_s}")
        # M1 停工钳制（票4）：停工截止 + 来源行（追赶夜 flow 时刻 = 帧 ts 的 HH:MM，
        # 近 30min 流水截至帧时刻；与回放报告 (vi) 同措辞 stop_line 共用）
        flow_at = ctx["ts"][11:16] if sh["stop_source"] == "realtime_override" else None
        L.append("  " + stop_line(sh["stop_cut_hm"], sh["stop_source"],
                                  sh["stop_recent_p99_hm"], sh["stop_drift"], flow_at))
        # M2 Cap（票4）：Cap 值 + 来源 + 是否绑行（与回放报告 (vii) 同措辞 cap_line 共用）
        L.append("  " + cap_line(sh["cap_rate"], sh["cap_source"], sh["cap_bound"]))
        delta_s = "—" if sh["delta"] is None else f"{sh['delta']:+.0%}"
        if sh["anchor_state"] == "pre":
            L.append(f"  Δ={delta_s} 观测进度（首锚点 {sh['anchor_first_hm']} 剩 "
                     f"{sh['anchor_in_min']}min·爬坡期）")
        else:
            grade_cn = {"red": "红", "yellow": "黄", "green": "绿"}.get(sh["grade"], "—")
            L.append(f"  Δ={delta_s} {grade_cn}")
        dt = pr["day_total"]
        if dt["pred"] is not None:
            dt_delta = "—" if dt["delta"] is None else f"{dt['delta']:+.0%}"
            dt_grade = {"red": "红", "yellow": "黄", "green": "绿"}.get(dt["grade"], "—")
            L.append(f"  全天累计: A={dt['A_all']} pred={dt['pred']} 目标={dt['target']} "
                     f"Δ={dt_delta} {dt_grade}")

    # ④ 池三分 + 瓶颈 flag 分层 + 瓶颈段 top5
    bfd = p.get("bottleneck_flag_dist", {"1": 0, "2": 0})
    L.append(f"  池 {p['size']}：在制 {p['inproc_n']} / 瓶颈 {p['bottleneck_n']}"
             f"（返修 {bfd.get('1', 0)} 黑顶 {bfd.get('2', 0)}）/ no-ETA {p['no_eta_n']}")
    if p["bottleneck_sections"]:
        top = sorted(p["bottleneck_sections"].items(), key=lambda kv: (-kv[1], kv[0]))[:5]
        L.append("  瓶颈段 top" + str(len(top)) + ": "
                 + " ".join(f"{k}×{v}" for k, v in top))

    # 最近确认告警
    if ctx.get("alerts"):
        fa = ctx["alerts"][0]
        extra = f"（+{len(ctx['alerts']) - 1} 条）" if len(ctx["alerts"]) > 1 else ""
        L.append(f"  最近确认告警: {fa.get('level', '?')} {fa.get('sid', '?')}{extra}")
    else:
        L.append("  最近确认告警: —")
    return "\n".join(L)


if __name__ == "__main__":
    raise SystemExit(main())
