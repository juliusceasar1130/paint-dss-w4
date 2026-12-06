# 34-W6 非产两段判定 spec（v0.1 草案）

> 状态：草案，待拍板/复审。
> 决策来源：2026-12-02 用户拍板——**机器人数据权威裁定"是否生产"，事件流（T1 特征层）在非产情况下分解子态**；边界参数按默认值。
> 前置文档：docs/31（T6 实时看板 spec）、`output/w6-机器人单表生产判别最终算法-研究报告_20261128.md`（第一级口径）、W6-T1 任务卡（11-08/11-09/11-28，第二级地基）。
> 冲突时以 BM 线程笔记 + 本 spec 的拍板句为准。

## 1. 目标与非目标

**目标**：T6 实时页在机器人判定 = `NON_PRODUCTION` 时，追加显示该线"不喷时在干什么"——计划停产 / 停机 / 储存 / 旁通 / 调序 / 过路瞬态 / 不确认，附证据（车数、进出流量、重点站账龄）。

**非目标**：
- 不改第一级机器人判定（docs/31 已在产口径，零改动）；
- 不改班次聚合（/shifts）与学表；
- 不做 T2 咽喉节拍 / T3 Cap 自适应（另任务）；
- v1 不做告警通道（矛盾/异常只显示）。

## 2. 两级判定契约

### 2.1 第一级（现有，不动）

`line_mode_robot.py::robot_production_snapshot`（规则版本 `w6-robot-production-20261128.2`）：

| 状态 | reason | 是否进第二级 |
|---|---|---|
| `PRODUCTION` | `CONFIRMED_BATCH` | 否（在产，结束） |
| `NON_PRODUCTION` | `NO_ROBOT_JOBS` / `NO_USABLE_POSITIVE_COMPLETION` / `ISOLATED_VALID_SPRAY` | **是** |
| `PROVISIONAL` | `ROBOT_SYNC_STALE` / `ROBOT_SYNC_UNKNOWN` / `POSITIVE_COMPLETIONS_WITHOUT_BATCH` | 否（证据不足，保持"不确认"显示） |

第一级参数（`.env` 生效值 = 代码默认）：`freshness_seconds=360`（水位闸）、`batch_gap_minutes=30`（裁定窗）、`batch_window_minutes=30`、`batch_min_bodies=3`、`standard_min_seconds=45`/`roof_min_seconds=30`、`max_duration_seconds=120`、`duration_tolerance_seconds=1`、`standard_dose_floor=2.0`/`roof_dose_floor=0`、`isolated_min_zero_bodies=5`、`body_prefix=78202`。

### 2.2 第二级触发

仅当第一级 = `NON_PRODUCTION`（三个 reason 均触发）。`PROVISIONAL` 不触发（v1）。
`DSS_W6_NONPROD_ENABLED`（0/1，**默认 0**）关闭时第二级完全不跑，`nonprod_breakdown=null`。

### 2.3 第二级信号（线级，短窗 W）

数据源 `ods.carbody_history`（只读，`SET ROLE agent_ro` + `REPEATABLE READ`；时区 `Asia/Shanghai`；`t_now` 因果上界，零未来）。站集合 = T1 `UNIT_STATIONS` 该线的 13 站 ×3 线（47 站全集在 `line_mode_config.py`）。

| 信号 | 定义 | 取数 |
|---|---|---|
| `stock` | t_now 时线内单元站的在线车数 | T1 Layer 0 单车最后所在站推导（`derive_vehicle_states` 复用），落在该线 4 个单元的站集合 |
| `in_events` | W 内线入口站（13/14/15IS015）过站事件数 | 时间窗 + 站过滤 |
| `out_events` | W 内线出口站（19IS225 / 20IS225 / 21IS565）过站事件数 | 同上（3 线出口含储存线出口 21IS565） |
| `event_fresh` | 该线 47 站集合内最近一次事件距 t_now 的秒数 | max(date_evt) |
| `wip_by_station` | 各缓存/储存站的在线车数与账龄（max 与 P90，分钟） | 站级推导（复用） |
| `dwell_p90` | 喷房路线站（L3ABC/L3ACC + 烘房组）单跳驻留 P90 | T1 artifact（每站 P90 固化，非运行时训练） |
| `planned_idle` | 当前班次窗口是否计划停产 | T1 日历 `planned_idle_status`（`spike_w2/shifts` + plan_inbox） |

### 2.4 第二级判定树（顺序即优先级）

```
0) event_fresh > STALE_MIN(15min)                → UNKNOWN (EVENT_SYNC_STALE)
1) planned_idle = true                            → PLANNED_STOP（附 stock 证据）
2) stock < MIN_WIP(3) 且 in+out ≤ NOFLOW(2)       → IDLE_STOP
3) stock < MIN_WIP(3) 且 in+out >  NOFLOW(2)      → TRANSIENT（过路瞬态，下一周期复查）
4) stock ≥ MIN_WIP(3) 且 in+out ≤ NOFLOW(2)       → STORAGE
5) stock ≥ MIN_WIP(3) 且 in+out >  NOFLOW(2)      → 细判：
   a) LOOP 站(260/330/400) 有事件 且 喷房入口(L3ABC*IS02) W 内进站 = 0
                                              → DISPATCH
   b) 其余按证据：
      STORAGE 证据：缓存/储存站(19/20IS010、21IS010、15IS330/400) 有在线车
                    且账龄 > storage_age_min（站级阈值：19/20/21IS010=120、
                    15IS330=180，缺站取 T1 artifact 训练窗 P90）
      BYPASS  证据：喷房路线站单跳驻留 ≤ dwell_p90 且 |in−out| ≤ 2
                    （bypass_netflow_max）且 |Δstock| ≤ 3（bypass_stock_delta_max）
      主态 = 证据强者；两证均成立 → 并列（主态在前，如 STORAGE+BYPASS）
      证据矛盾或均弱 → UNKNOWN
6) 任何 DB 读取失败                              → UNKNOWN (READ_ERROR)，不影响第一级
```

**3 线定案样本**（11-09 现场拍板）：常态 = 储存（21IS010 账龄 P90 38h ≫ 120min）+ 旁通（L3ABC/18IS 链短驻留过路）→ 并列，主态 STORAGE。

### 2.5 输出契约（每线）

```json
{
  "nonprod_state": "PLANNED_STOP|IDLE_STOP|STORAGE|BYPASS|DISPATCH|TRANSIENT|UNKNOWN",
  "states": ["STORAGE", "BYPASS"],
  "reason": null | "EVENT_SYNC_STALE" | "READ_ERROR" | "WEAK_EVIDENCE",
  "window_h": 3,
  "evidence": {
    "stock": 12, "in_events": 4, "out_events": 5, "event_fresh_s": 90,
    "top_stations": [{"station": "21IS010", "wip": 10, "age_p90_min": 2280}],
    "loop_events": 0, "booth_in_events": 0
  },
  "rule_version": "w6-nonprod-20261202.1"
}
```

## 3. 参数与默认（2026-12-02 锁定，全部可环境变量覆盖）

| 键 | 默认 | 说明 |
|---|---|---|
| `DSS_W6_NONPROD_ENABLED` | 0 | 总开关（off-by-default；验收通过后内网 .env 置 1） |
| `DSS_W6_NONPROD_WINDOW_H` | 3 | 短窗 W |
| `DSS_W6_NONPROD_MIN_WIP` | 3 | 残车容差 n₀（< n₀ 且无流 = 没车） |
| `DSS_W6_NONPROD_NOFLOW_MAX_EVENTS` | 2 | 窗内 in+out ≤ 该值 = 无流 |
| `DSS_W6_NONPROD_EVENT_STALE_MIN` | 15 | 事件流新鲜度闸（超过 → UNKNOWN） |

复用不改：T1 `storage_age_min` 站级阈值、bypass 驻留/净流/Δstock 阈值（`DSS_BYPASS_NETFLOW_MAX=2`、`DSS_BYPASS_STOCK_DELTA_MAX=3`）、日历 planned_idle。

## 4. 模块与集成

- 新增 `spike_w6/line_mode_nonprod.py`（W6 扁平模块约定）：
  - `classify_nonprod(signals, cfg) -> NonProdResult`（纯函数，判定树 2.4）
  - `load_nonprod_signals(conn, line, t_now, cfg) -> dict`（只读 loader）
  - `nonprod_breakdown(conn, line, as_of, robot_state, cfg) -> dict | None`（门面：robot_state 非 NON_PRODUCTION 或开关关 → None）
- `spike_w6/monitor_collector.py`：每周期机器人快照后，对 `NON_PRODUCTION` 的线级联调用；`live_snapshot.payload` 增加 `nonprod_breakdown`（不适用 = null）。
- `spike_w6/monitor_static/shared.js` + `live.html`：非产行展开子态 + 证据摘要（车数 / 进出 / 重点站账龄）。
- 规则页（`rules.html/rules.js`）：暴露 §3 新参数。
- `.env.example` 与 `deploy/w6-monitor.env.example`：同步新增 §3 五键（有效赋值 = 代码默认；跑 `pytest tests/test_env_coverage.py` 守门）。
- 内网发布包（`deploy/app/`）：补 T1 模块（`line_mode_events/features/unit_state/line_state/artifact/calendar`）——当前发布包未含。

## 5. 红线

- 第一级机器人判定、班次聚合、学表：零改动。
- 只读：`SET ROLE agent_ro`、`REPEATABLE READ`、`t_now` 上界（零未来）。
- 第二级纯附加：任何失败 → `UNKNOWN(READ_ERROR)`，不得拖垮采集周期或第一级显示。
- 不写 `output/` 之外的状态；不新增 conda 依赖。

## 6. 测试与验收

1. **单测**（`tests/test_w6_nonprod_breakdown.py`）：判定树每分支（0~6 + 3 线并列样本 + 开关/READ_ERROR/PROVISIONAL 不触发）。
2. **历史回归**（复用 T1.4 的 701 班回放中 **430 个非产班**）：
   - 3 线全部非产班 → STORAGE（可并列 BYPASS），0 例外；
   - 交接班间隙（04:00~05/06:00）非产班 → IDLE_STOP；
   - 计划停产日 → PLANNED_STOP；
   - 其余 1/2 线非产班逐班人工核对标注后入回归基线。
3. **内网前置检查**：部署账号对 `ods.carbody_history` 的只读权限（站+时间窗 SQL）；3h × 47 站查询耗时实测（目标 < 5s，60s 周期内安全）。
4. **内网验收**：下一次非产时段现场核对子态与证据；开关 0/1 切换行为正确。

## 7. 未决（v1 之后）

- 机器人×事件流矛盾旗标升级为告警（v1 只显示：在产但喷房无车 / 不喷但事件流活跃）。
- PROVISIONAL 第一级下第二级参考显示。
- 3 线首次真实开喷时：第一级转 PRODUCTION，第二级自动停用（天然验证）。
