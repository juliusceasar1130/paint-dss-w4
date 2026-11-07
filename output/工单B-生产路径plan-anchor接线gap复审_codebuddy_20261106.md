# 工单 B — 生产路径 plan-anchor 接线 gap 复审（codebuddy）

> **复审方**：codebuddy（独立；自己的 grep/读代码 + 最小实验实锤，未照抄主 agent 结论）。**日期**：2026-11-06（收尾 11-07）。
> **输入**：复审任务书（全文已读）、我上轮 `output/工单B-Phase2落地-复审/修复复验/打开前最终复核` 三轮报告。
> **核实手段**：代码路径追踪（load_tables 键清单 → 5 个入口的 predict 调用图）+ **最小实验**（真实 `load_tables(conn)` + 开关开 + 真实班直接调 `predict()`）。**未跑法定回放**（避免写 `dss.dim_replay_log` 留痕）——最小实验完全只读且足以实锤。

---

## 〇、一句话裁定

**Gap 真实且比"空转"更严重**：`.env` 当前 `DSS_PLAN_ANCHOR_ENABLED=1`（实测确认），而 `load_tables` 的 27 键不含 plan/share/day_act/p5/A（实测确认）——**任何走 `predictor.predict` 的回放（法定 `replay_m5_w5` → `run_rolling` → `run_anchor_predict`）每班都会进 `plan_anchor_fallback`：pred=A、plan_reliable=False**（最小实验实锤：2026-10-22_day pred=316 vs act=753，误差 **−58%**）。**危害不是"无效果"，而是"下一次法定 G2 回放会静默产出 pred=A 的崩坏数字"**——建议立即把 `.env` 拨回 0，接线完成后再翻。在线帧路径则**根本不走 predict()**（alert_engine 的 pred_fn=池直推 _pool_view）——plan-anchor 在在线路径是完全无感，连 fallback 都不进。

---

## 一、Gap 独立核实（要求 1/2/3）

### 1.1 load_tables 键清单（实测）

`spike_w2/02_replay_shift.py:137-205`：返回 rem/loop_rem/loop_dur/takt/fut/fut_week/fut_all/cohort/lineprob/quality/expected_delay/expected_delay_shift/path_rem/rem_2d/cohort_2d/lineprob_2d/delay_2d/delay_shift_2d/purple_whitelist/active_set_id/model_stability/seg_map/gateway_station/cohort_vol_2d/cohort_post_2d（27 键，我实测 len=27）。**无 plan/share/day_act/p5**（A 本就不该是静态表）。✓ 主 agent 结论成立。

### 1.2 生产路径图（要求 2）——predict() 的真实调用方全查

| 入口 | 预测路径 | tables 来源 | plan-anchor 现状 |
|---|---|---|---|
| **法定 G2 回放** `replay_m5_w5.py:79` | `sr.run_rolling(...)` → `02_shadow_replay.py:573 run_anchor_predict(predict,...)` → `:435/:440 predict_fn(...tables...)` | `:268 tables = w2m.load_tables(conn)`（+ seg_survival） | **进 predict → 永远 fallback pred=A**（开关=1 时） |
| **验收回放** `04_m5_acceptance.py` | **不调 predict()**——消费在线帧快照（alerts/pred 数组）做验收判定（:67-120） | 无 | 与在线路径同性质（吃快照） |
| **在线帧** `dashboard.py:660` | `alert_engine.evaluate(pred_fn=(lambda t_: pv), ...)`——**pred_fn 是池直推 `_pool_view`（:603），不是 predictor.predict** | 无 | **完全无感**（不进 plan_anchor_predict，也无 fallback） |
| `stream_pipeline.py` | **是数据管道**（WIP 池/EventStream 状态机，R1-R7），无预测——任务书猜测属实 | — | — |
| `01_boot_online.py` | 引导装配（stream/池/engine），无 predict 调用 | load_tables | — |

**结论**：调 `predictor.predict` 的生产形态只有**回放路径**；在线帧走 alert_engine 的 by_vehicle 直推（这是 Phase2 复审 N2 已知事实的延续：alert 引擎不采信 pred/A）。✓ 主 agent"好数字全来自影子探针"成立。

### 1.3 回退行为核实（要求 3）——最小实验实锤

用真实 `load_tables(conn)` + `cfg=load_config()`（实测 plan_anchor_enabled=**1**）+ 真实班 2026-10-22_day（锚点 10:00）直接调 `predict()`：

```
tables 键数=27 | plan/share/p5/A/day_act 全部缺失
返回 source=plan_anchor_fallback | plan_reliable=False | pred=316 (=A) | act=753 → 误差 −58%
```

- **回放路径**：开关=1 时每班 pred=A（5h 锚点 A≈act 的 45~60%）→ 法定 G2 必崩（中位 ~40%+、PASS≈0）——**静默污染门判数字**。
- **下游告警**：plan_reliable=False 帧 → 我上轮 N-a/N-b 修复后 alert_engine **跳过 shift scope / day_total 走原池直推路径**——不会拿 fallback pred 出告警 ✓（这个保护是好的），但**回放的 G2 层没有任何保护**——fallback pred 会直接进 per-shift 误差统计。
- **在线帧路径**：不走 predict → 无 fallback、无告警影响，plan-anchor 完全空转 ✓。

### 1.4 危害定级（与主 agent"空转"表述的差异）

| 路径 | 危害 | 定级 |
|---|---|---|
| 回放（法定 G2 门判） | 开关=1 时 pred=A、G2 崩、**静默**（无报错，数字只是变得极差，若没人对拍探针会被当真） | **高——建议立即 .env 拨回 0** |
| 在线帧 | 无感空转（不走 predict） | 低（功能未达，但无害） |

---

## 二、修法复审（§三 5 问）

### 1. 该在哪接线 — **不进 load_tables；在"调用方/回放引擎"层接线**

`load_tables` 是 W2 学习表加载器：语义 = "预测时点已发布的**静态学表**、per-conn 一次装载、全程不变"；被 W2 静态回放/多个老回放共用。plan-anchor 表是 **per-date 动态滚动量**（share/p5 按预测日变、day_act 封口、A 实时）——**语义、生命周期、泄漏边界三者都不同**，塞进 load_tables 会：① 污染 W2 契约（老回放被迫为用不到的表付查询成本）；② 把"按预测日滚动"硬塞进"一次装载"的形状里。✓ 主 agent 的疑虑成立。

### 2. 更干净的接法（要求 5） — **独立构建函数 + 每班按需计算 + A 由 predict 内部对称求取**

建议三层拆分：

```
① build_plan_anchor_tables(conn, cfg)            # 静态部分：plan 全表（dim_weekly_plan→dict）一次装载
② plan_anchor_daily(conn, shift, tables_pa)      # per-date 滚动部分：share/p5（56d+act≥50+班型分键，我上轮
                                                   #   结论）/day_act（16:30 封口），按 (date,kind) 缓存，
                                                   #   只用 shift 日期之前数据
③ A：predict() 内部对称求取——plan-anchor 分支缺 tables["A"] 时自己 a_of(conn, shift, t)
   （原路径 :401 本来就在 predict 内查 a_of；tables["A"] 降级为探针注入的可选覆盖）
```

- 接线点：**回放** = `replay_m5_w5` 调 `run_rolling` 前构建 ①，`run_rolling` 每班进锚点前调 ②（或 run_anchor_predict 内）；**在线** = dashboard/alert 服务每日批预计算 ①②（次日值），A 实时。
- **注意 run_rolling 的 tables 是单一 dict 引用贯穿全程**（:449 形参 → :573 直传）——**绝不能在 run_rolling 内就地更新 tables["share"]/["p5"]**（同日两班共享没问题，但跨日覆盖会污染"同 tables 引用"的其他消费者）。用键按日期命名（`tables["pa_share"][date]`）或 per-date 局部 dict 传入。

### 3. 防泄漏（要求 2） — **回放天然因果，需加断言；在线天然因果，需注意封口**

- 回放：share/p5 滚动窗只用 shift 日期之前数据（上轮 share/p5 的逐日断言模式沿用）；p5 用 56d + act≥50 + 同班型（我上轮结论，主 agent 修法已含"56d/act≥50" ✓，**班型分键仍缺**——M3 提醒）。
- 在线：预测时刻实时算，窗内只含已完成班——天然因果；**day_act 必须在日班 s.end（16:30）后封口**，中班锚 21:30 前日班必已完结 ✓；反例要防：日班进行中（<16:30）若触发中班 scope 计算要用"日班尚未完结"分支（实际不会——中班 scope 只在中班时段激活）。
- **p5 的停线日污染**（上轮 N2）：r5∈合理域过滤或按 plan 标记停线日，接线时一并带上。

### 4. 部分覆盖（要求 3 后半） — **回退语义对，但 fallback pred 不得进 G2 统计**

- 无计划日 → fallback（pred=A、plan_reliable=False）作为**语义标记**正确（不静默用错值）✓。
- 但两个下游要配套：① **G2 回放统计**：fallback 班应从 per-shift 误差统计中**剔除或单列**（pred=A 的 −58% 混进中位数会污染任何含无计划日的班集）——建议回放报告按 plan_source 分列；② **告警**：N-a 已跳过 ✓。法定 11 计门班恰全有计划，短期无实际影响，但部分覆盖期（如 KW45 后某周计划缺失）会先在 G2 层爆。
- **dim_weekly_plan 的 09-05 前空窗**：若回放窗含 09-05 前（如老回放），全窗 fallback——回放窗与 plan 覆盖的交集要在报告标注。

### 5. A 的实时性（要求 4） — **判断正确；接法见 ②③**

A 是"预测时刻已下线数"——**必须实时算（回放=锚点时刻现查、在线=实时 a_of），不可预计算** ✓ 主 agent 判断对。推荐 predict 内部对称求取（§2 第③点）而非 tables["A"] 注入：tables 是"预计算容器"，塞一个"必须实时"的量进 tables 是契约违和（影子探针的 tables["A"]=A 注入是为绕过"纯计算"契约的权宜）。

---

## 三、裁定汇总与行动建议

| 项 | 裁定 |
|---|---|
| Gap 真实性 | **坐实**（27 键无 plan-anchor 表 + 最小实验 fallback pred=A=316 vs act 753） |
| 危害 | **回放路径高（G2 静默崩）、在线路径低（无感空转）**——比主 agent"空转"表述更严重 |
| 接线位置 | **不进 load_tables**；独立 `build_plan_anchor_tables` + per-date 滚动函数 + A 由 predict 内部对称 a_of |
| 泄漏 | 回放在线均天然因果 + 断言；p5 用 56d/act≥50/**补班型分键**（主 agent 修法缺此项）+ 停线日 r5 合理域过滤 |
| 部分覆盖 | 回退语义对；**fallback 班从 G2 统计剔除/单列**（新要求） |
| A 实时性 | 判断正确；tables["A"] 降级为可选覆盖，predict 内部对称求取 |

**行动建议（有序）**：
1. **立即**：`.env` `DSS_PLAN_ANCHOR_ENABLED` 拨回 **0**（当前 =1 + 现状代码 = 任何法定回放静默产出 pred=A 数字，这是最危险组合）。
2. 接线实现按 §二.2 三层拆分（独立函数、不进 load_tables、A 对称求取、per-date 键避免引用污染）。
3. 回放报告按 plan_source 分列 fallback 班（部分覆盖保护）。
4. 接线完成后：法定回放 + 影子探针对拍（应复现 5.07/1.40/3.04，p5 56d 版 ≈4.79/1.40/3.05）再谈翻开关。
5. 按 2026-11-04 重训协议同步约定：p5 若走 56d 滚动学（tables 形态）不属学表，但窗长/样本规则记入 `docs/retrain_protocol.md` 口径段。

**完成。**

---

## 四、红线自检

| 项 | 状态 | 证据 |
|---|---|---|
| DB 只读 | ✅ | 最小实验仅 load_tables（SELECT）+ a_of（SELECT）+ predict fallback 分支（不查库）；SET TIME ZONE 'Asia/Shanghai'；**未跑法定回放**（避免 dim_replay_log 留痕写入） |
| 生产学表 | ✅ | 未触碰 |
| 冻结基线 | ✅ | `.scratch/replay_m5_w5.json` md5=`0e9844477727bad79b9925f250658427`（收尾复验） |
| 审核产物只读 | ✅ | 未改任何受审/生产文件（.env 未动——拨回 0 是给主 agent 的建议，非我执行）；产物 = 本报告 |
| 复审边界 | ✅ | gap 核实 + 修法复审，未做实现 |
