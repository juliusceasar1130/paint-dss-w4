# Phase 4 集成 worktree 探索笔记（票1/2/3 并行派发前）

日期：2026-10-17 ｜ 集成分支 `w5-p4-integration` @ `23d04dc`

## 关键 seam（已探明，供 worker 参考）

### 票1：build_hourly_profile（新纯函数）
- 位置：`spike_w3/predictor.py`（或同级新模块 `spike_w3/hourly_profile.py`）。
- 签名：`build_hourly_profile(conn, win_start: date, win_end: date) -> dict`。
- 返回：`(kind, ttype, hour) -> P50`（kind=day/mid，ttype=8h/10h/11h，hour=0..23，P50=该小时产品车出口速率中位数 JPH）+ 每桶 n。
- 口径：4 下线点（EXIT_STATIONS = ('K3IS140','1J440RB','K2IS075','K1IS135')）产品车（`BODY_ID LIKE '78202%%'`）出口事件，per (班次型×工时档×日内小时) 分桶，取 P50。
- 班次型判定：日班 = 出口事件时刻在 [04:45,16:30]；中班 = [16:30, 次日04:45)（见 `spike_w2/shifts.py` 的 ATTR_DAY_START/TANK_DAY_END/MID_START）。
- 工时档：从 `dss.dim_weekly_plan`（或周计划表）读当日 (day, mid) 工时档；回放窗无周计划时回退自学（detect_day_type/detect_mid_type）。
- **注意 psycopg2 的 `%` 转义**：`LIKE '78202%%'`（`%` 是占位符须转义成 `%%`）。
- 参考：`spike_w1/01_learn_takt.py` 的 connect/学习口径 + `spike_w3/predictor.py` 的 build_stop_baseline/build_cap_baseline（同级纯函数模式）。

### 票2：只读核验脚本（Sanity Guard）
- 位置：`scratch/tmp_phase4_sanity_guard.py`（或 `spike_w3/`）。
- 三门禁：① 日班午间低谷 hour ∈ [10,12] ② 降幅 (峰P50-谷P50)/峰P50 ∈ [0.25,0.65] ③ 非作息段 CV<0.2。
- 纯只读，零库写。输入 build_hourly_profile 产物（或直查库）。
- 中班：18-20h 晚间凹陷 + 00h 夜半交接。

### 票3：effective_work_seconds（新纯函数）
- 位置：`spike_w3/predictor.py`。
- 签名：`effective_work_seconds(t: datetime, stop_cut: datetime, profile: dict, nominal_takt: float) -> float`。
- 返回：`budget_seconds` = ∫_t^stop_cut w(s) ds × 3600，w(h) = P50(h)/nominal_takt。
- O(1) 零逐车仿真：按小时权重积分。
- 边界：t ≥ stop_cut → 0；缺 hour → fallback 1.0。
- 参考：agy 实测 10-14 10:00 锚点（自然 6.5h → 有效 5.61h，权重 10h=0.69/15h=0.55/16h=0.63）。

## 红线（agy 裁定，worker 不得碰）
- 不改 `build_takt_baseline`（=被否决的修 2 覆辙）。
- 不改 G2 actual（=篡改地面真值）。
- 票1/2/3 都是独立纯函数/只读脚本，无相互依赖 → 可并行。

## 环境
- conda 环境 `paint-dss`，连库脚本用 `conda run --no-capture-output -n paint-dss python <脚本>`。
- 所有时间查询 `SET TIME ZONE 'Asia/Shanghai'`。
- 列名大写需双引号（`"BODY_ID"`/`"RW_STATION_ID"`/`"MDS_DATA"`/`"DATE_EVT"`）。
