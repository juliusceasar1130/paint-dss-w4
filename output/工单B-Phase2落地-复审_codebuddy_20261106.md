# 工单 B — Phase2 plan-anchor 落地（predict() 接入 + 开关） — 独立复审（codebuddy）

> **复审方**：codebuddy（独立；代码逐行审读 + 测试全量重跑 + 影子回放复现 + 自补开关关零 diff 重放）。**日期**：2026-11-06（收尾 11-07）。
> **输入**：复审任务书（全文已读）；交付物 `spike_w3/common.py:204,285`、`spike_w3/predictor.py:238-296,354-378`、`tests/test_w3_plan_anchor.py`、`scratch/phase2_shadow_replay.py`、`.env.example:197`。
> **独立产物**：`scratch/codebuddy_p1p3_recheck_zerodiff.log`（当前 predictor.py 全量重放）+ 对拍脚本（inline）+ 本报告。

---

## 〇、一句话裁定

**实现正确、零 diff 铁证、可以保留在默认关状态**——但**不可以按现状打开开关**：`plan_anchor` 作为新 `stop_source` 不在 dashboard 枚举白名单（`dashboard.py:857`）、alert_engine 的 `by_vehicle` 直推会被空池静默破坏（`alert_engine.py:99-100`）、plan-anchor 分支完全忽略 `stale`（B3 新鲜度熔断未接，上轮 N1 未落地）、无计划回退 `pred=A` 在 5h 锚点系统性欠 40~55%。**4 个打开前置条件 + 2 个测试补强后才能进影子→生产的下一阶段。**

---

## 一、逐项裁定（任务书六项）

### 1. 实现正确性 — **公式与 pi §三 一致，逐条核对无算错；4 个边界缺口**

`plan_anchor_predict`（`predictor.py:238-296`）逐条对照：

| 公式项 | 实现 | 裁定 |
|---|---|---|
| 开关关 → None | `:262-263` 首行返回 | ✓ |
| 无计划 → fallback pred=A | `:268-271` source=plan_anchor_fallback | ✓（安全性见 §一.6） |
| 日班 share：PF 日=1.0 | `:276` `s_eff = 1.0 if mid_h is None else share` | ✓（10-12/10-19 直取语义正确） |
| 日班门控 `mid_h is not None 且 dprog<−0.15 → ×max(1+dprog,0.70)` | `:280-281` | ✓（PF 日不启用 ✓） |
| 中班 H_plan=plan−day_act；plan_day=plan×share | `:287-288` | ✓——**关键解读正确**：e_day 用份额隐含日班计划（若用 raw plan 会得 e_day=−0.56→floor 0.50→290≠410，与三方数字全不合） |
| 中班双条件 `e_day<−0.10 且 mprog<−0.10` | `:291` | ✓ |
| p5 缺省 0.472/0.556、tables 可覆盖 | `:267` | ✓ |
| 除零守卫 | `:279` plan_day>0、`:289` plan_day>0、`:290` h_plan>0 → 信号记 0.0 | ✓（0.0 不满足 <−0.15/−0.10，门控不会误触发） |

**边界缺口（4 条）**：
- **B1 负 H_plan 无防护**：中班 `h_plan = total_plan − day_act`，若 `day_act > total_plan`（如停产日 plan=0 却有生产数据）→ **pred 为负数**原样返回（mprog 守卫使门控不触发）。下游 gap 计算会出负缺口。建议 `max(0, h_plan)` 或转 fallback。
- **B2 share 缺失静默 0.65**：`:273` `.get(date_key, 0.65)`——部分覆盖日/漏算日无声降级到常数，无 source 标记、无日志。应显式标记（如 source 附 `share_defaulted`）。
- **B3 day_act 缺失静默 0**：`:274`——"缺失"与"真零"不区分：day_act=0 → h_plan=total_plan（高估）且 e_day=−1.0，若 mprog 同低会触发 ×0.50 门控。缺 day_act 应转 fallback 而非用 0。
- **B4 stale 被忽略（B3 熔断未接）**：`predict()` 的 plan-anchor 分支在 `:359` 于 stop_cut/stale 逻辑**之前**返回，`stale`/`guard` 参数完全不消费——A=0（ETL 断流）会触发 dprog=−1.0 → ×0.70 错砍 30%。**这是我上轮 N1 的明确要求，本轮未落地**，是打开开关的硬前置。

### 2. 防泄漏 — **全部通过**

- `causal_share`（`phase2_shadow_replay.py:36-42`）：循环 `i in range(1,29)` → dd=D−i，**严格只用预测日之前**的日期 ✓（逐日断言通过）。
- `day_act_q`（`:23-28`）：窗口 `[D 04:45, D 16:30)` **16:30 封口** ✓；对中班 21:30 锚点而言日班已完结 5h ✓。
- `whole_act_q`（`:29-35`）：`[D 04:45, D+1 04:45)`——比中班 s.end 04:00 多 45min 尾巴，属口径小瑕（share 比值影响微小），建议对齐 04:00。
- `plan_anchor_predict` **不查库** ✓：`conn` 参数全程未用（纯计算，测试以 `conn=None` 直调证实）；share/day_act 由调用方预计算、契约写在 docstring `:253-258` ✓。
- 影子回放 A/act 来自 `pi_candidate_inputs.json`——**我逐班核对该 JSON 与我独立重算的 A 完全一致**（10-13_day 277、10-20_day 0 等）✓。

### 3. 零 diff 守卫 — **通过（最强证据级）**

任务书要求"跑一个开关关的回放对比 D0 基线"——主 agent 的影子回放**只有 enabled=1 臂，没做这一步**；我补做：
- 用**当前**（含 plan-anchor 代码、开关默认关）的 `predictor.py` 重跑我的全量回放（`codebuddy_p1p3_recheck.py`，4m11s），与**改动前备份**逐班对拍：**D0 / P_U3only / P_SEGonly / P0 / P3 五臂 26+11 班 pred 逐位一致（maxabs=0.000000），act 无差异**。
- 佐证：① 代码为纯插入（predict() 内仅 `:357-378` 新增块，原行未改）；② 全量测试 805 通过（唯一失败 `test_db_smoke` flag 分布快照——我核实是 ODS 数据已续更至 11-02 所致的既有失败，与本改动无关，主 agent 披露属实）；③ `.env` 未设 `DSS_PLAN_ANCHOR_ENABLED` → 默认 0；`.env.example:197` 登记=0 ✓；`common.py:204,285` 字段+load_config 读取 ✓。
- **裁定：开关关逐位零 diff 成立。**

### 4. 测试有效性 — **7/7 绿（我重跑证实），但有一个会掩盖真 bug 的断言 + 覆盖洞**

- 我重跑 `pytest tests/test_w3_plan_anchor.py -v` → **7 passed** ✓；全量 `pytest tests/ -q` → **805 passed, 1 failed（db_smoke 既有）** ✓ 与主 agent 披露一致。
- **T1（必须修）`test_mid_anchor_no_gate`（`tests/:62`）断言 `abs(pred−400)<1 OR source=="plan_anchor_gated"`**——`or` 使测试在门控误触发时**仍然通过**：若实现把 e_day 误算成 raw plan 口径（600/1000−1=−0.40<−0.10）且 mprog=−0.101<−0.10，门控触发 pred≈240，该测试照样绿。**这正是最可能发生的 plan_day 解读 bug，测试网不住**。收紧为单一断言 `abs(r["pred"]−400)<1`。
- 覆盖洞（5 条）：PF 日 share=1.0 路径（10-12/10-19 规则）未测；plan_day=0/h_plan=0 守卫未测；day_act 缺失默认未测；负 h_plan 未测；**predict() 集成层完全未测**（7 测全部直调 `plan_anchor_predict(conn=None,...)`，`predict()` 的接线、标准 dict 组装、开关关路径零覆盖——零 diff 目前只靠全量回归测试兜底）。
- 无 mock 掩盖真 bug（实现本身与公式一致），但上述洞意味着**回归防护弱于表面**。

### 5. predict() 接入 — **dict 结构兼容原键 ✓，但 2 个下游消费者会被破坏**

- 返回 dict（`:361-378`）含原 predict **全部 14 个键** + `plan_source`/`plan_gated` 新键 ✓；`stop_cut=shift.end`、`stop_source="plan_anchor"`、`cap_rate=None` 等类型正确。
- **D1（打开开关的硬前置）`dashboard.py:857`**：`_STOP_SOURCES = {"nominal_end","learned_default","realtime_override"}`——**不含 "plan_anchor"**；`:910-911` 帧校验 `stop_source 枚举` 会直接报错。需把 `"plan_anchor"` 加进白名单（或 plan-anchor 帧沿用 nominal_end + 独立 plan_source 字段）。
- **D2（最危险）`alert_engine.py:99-100`**：告警引擎「pred_fn 返回值的 A/pred 字段**不采信**，仅用 by_vehicle 直推自算 pred」——plan-anchor 分支 `by_vehicle={}` → 告警自算 pred = a_fn + 0，**系统性欠 40~55%、静默无错**。若在线帧以 plan_anchor_enabled=1 全局调 predict() 作 pred_fn，告警路径即被静默破坏。**开关打开前必须：告警层感知 plan-anchor（采信 pred）或告警 pred_fn 保持 rem 路径**。
- 次要：`by_vehicle` 类型 list→`{}`（迭代/len 兼容，append 场景无）；`inproc=0/stale=0` 语义变化（显示层应读 plan_source 区分）。

### 6. 新发现 / 漏掉的边界

| # | 发现 | 严重度 |
|---|---|---|
| N1 | **无计划回退 `pred=A` 不安全**：5h 锚点 A≈act 的 45~60%，回退即系统性欠 40~55%（10-20_day 型 A=0 → pred=0）。当前 26 班全有计划未触发，但部分覆盖一旦发生即出错。落地前必须接 H_tp2（形态归一吞吐锚，我上轮已验 日7.16%）或显式标"不可用" | 高（打开前） |
| N2 | **alert_engine 静默破坏**（§一.5 D2） | 高（打开前） |
| N3 | **dashboard stop_source 枚举**（§一.5 D1） | 中（打开前） |
| N4 | **stale/熔断未接**（§一.1 B4） | 高（打开前） |
| N5 | 影子回放是**薄壳 harness**：A/act 从 JSON 注入、`predict(None, None, ...)`（conn/pool 为 None）、无开关关对照臂、无新鲜度路径——作为"臂公式验证"够用，作为"落地验证"偏弱；建议补：真实 a_of 取 A 的端到端臂 + 开关关对照臂 | 中 |
| N6 | cap/α/seg_survival 在 plan-anchor 臂被绕过：**设计上合理**（top-down 不消费逐车机械；α 未被消费=α 冻结纪律不违反；cap/seg 语义不适用）——但返回 dict 应让下游能区分（plan_source 已可区分 ✓） | 无害，确认 |
| N7 | `whole_act_q` 窗口到次日 04:45（比 s.end 04:00 多 45min）——share 口径小瑕 | 低 |

---

## 二、总裁定与打开开关的前置清单

**裁定：交付物合格（公式对、零 diff 铁证、防泄漏达标、默认关安全）；但"可以合并"≠"可以打开"——打开 `DSS_PLAN_ANCHOR_ENABLED=1` 前必须完成：**

| # | 前置 | 依据 |
|---|---|---|
| 1 | alert_engine 感知 plan-anchor（采信 pred）或告警 pred_fn 隔离 | §一.5 D2 |
| 2 | dashboard `_STOP_SOURCES` 加 `plan_anchor`（或帧层改造） | §一.5 D1 |
| 3 | stale/B3 熔断接入 plan-anchor 分支（STALE → 禁用门控/转 fallback） | §一.1 B4 |
| 4 | 无计划回退接 H_tp2（或标不可用），`pred=A` 不作为可发布预测 | §四 N1 |
| 5 | 修 `test_mid_anchor_no_gate` 的 or 断言 + 补 PF/守卫/predict() 集成测试 | §一.4 |
| 6 | 负 H_plan 防护 + share/day_act 缺失显式化 | §一.1 B1~B3 |

---

## 三、红线自检

| 项 | 状态 | 证据 |
|---|---|---|
| DB 只读 | ✅ | 影子回放复跑 + 我的对拍脚本均仅 SELECT（ods/dss dim）+ SET TIME ZONE；全量测试套不连库（db_smoke 例外，只读） |
| 生产学表 | ✅ | 未触碰（dim_remaining_time 未读未写） |
| 冻结基线 | ✅ | `.scratch/replay_m5_w5.json` md5=`0e9844477727bad79b9925f250658427`（收尾复验） |
| α 冻结/法定口径 | ✅ | 未动；α 在 plan-anchor 分支不被消费（冻结纪律不违反） |
| 受跟踪文件 | ✅ 我零修改 | `predictor.py/common.py/.env.example` 的改动均为主 agent 本轮交付；我未改任何受审文件；测试/回放重跑不写受跟踪文件 |
| 审核只读 | ✅ | 全程未修改主 agent 交付物；发现以「位置+证据」列入本报告 |
| 我的产物 | ✅ | `scratch/codebuddy_p1p3_recheck_zerodiff.log`（重放日志）、inline 对拍、本报告 |

---

## 四、证据与复现

```bash
python -m pytest tests/test_w3_plan_anchor.py -v        # 7 passed（我重跑）
python -m pytest tests/ -q                              # 805 passed, 1 failed（db_smoke 既有，数据续更所致）
python -u scratch/phase2_shadow_replay.py               # 5.07%(9/11)max19.4 / 1.40%(15-15)max8.3 / 3.04%(24-26)max19.4（我复现逐格一致）
python -u scratch/codebuddy_p1p3_recheck.py             # 零 diff 重放：当前 predictor.py 五臂 26+11 班 vs 改动前备份 maxabs=0.000000
```
- 关键行号：`predictor.py:238-296`（plan_anchor_predict）、`:357-378`（predict 接入）、`:262-263`（开关关）、`:273-274`（share/day_act 默认）、`:287-291`（中班双条件）；`common.py:204,285`；`tests/test_w3_plan_anchor.py:62`（or 断言）；`dashboard.py:857,910`；`alert_engine.py:99-100`；`phase2_shadow_replay.py:23-42,52,66`。

**完成。**
