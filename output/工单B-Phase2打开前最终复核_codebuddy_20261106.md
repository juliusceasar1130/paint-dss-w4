# 工单 B — Phase2 打开开关前最终复核（N-a / N-b 选项 B / bottleneck=[]） — 独立复核（codebuddy）

> **复核方**：codebuddy（独立；修复代码逐行审读 + 新单测审读 + 811 全量重跑 + 影子回放复现 + 零 diff 重放对拍改动前备份）。**日期**：2026-11-06（收尾 11-07）。
> **输入**：复核任务书（全文已读）、我上轮 `output/工单B-Phase2修复复验_codebuddy_20261106.md`。
> **本轮改动审读**：`spike_w3/alert_engine.py:222-231`（N-a continue）、`:252-258`（N-b 选项 B）、`tests/test_w3_alert.py:503`（选项 B 单测）、bottleneck=[]（:229/:256）。
> **独立产物**：`scratch/codebuddy_p1p3_recheck_final.log`（最终零 diff 重放）+ 本报告。

---

## 〇、一句话裁定

**N-b 选项 B 与 bottleneck=[] 修复正确，零 diff 守卫未破（重放五臂逐位一致 + 811 全量绿 + 影子回放 26 班不变）——但有条件通过：N-a 的 continue 只修了 shift scope，day_total 的 r_day 不可靠分支仍落回 `pred=A_all+0` 原路径（不对称缺口，reachable 窄但一旦发生是持续红误报），建议补一行对称跳过后再翻开关；若主 agent 评估 reachable 可忽略并拍板接受，须把残余风险记入 BM。**

---

## 一、逐项复核（任务书 5 项）

### 1. N-a 修复正确性（shift scope） — **正确**

`alert_engine.py:222-231`：`if r.get("plan_source"): 可靠→采信 pred/bottleneck=[]；不可靠→continue`。
- **不误跳可靠帧** ✓：`plan_reliable` 缺省 True（`.get(..., True)`）——即使某帧漏带 reliable 键也按可靠采信（安全方向）；reliable=False 才跳。
- **不漏跳不可靠帧** ✓：三种 fallback（no_plan/nonpositive/day_act_missing）与 stale 帧全部 reliable=False → 都 continue。
- **continue 位置正确**（任务书 5 前半）：在 shift scope 的 `for s in shifts_today` 循环体内，只跳当前班；day_total 是独立的 `if mids:` 块，**不受该 continue 影响** ✓。
- **去抖语义合理**：不可靠班整段不 feed 去抖器 → 状态冻结（与 STALE 冻结同构）；无计划日不出逐班告警（无可靠预测就没有缺口判断基础，预期行为）。

### 2. N-b 选项 B 正确性（day_total） — **实现与拍板一致；语义自洽；1 个行为点确认**

`alert_engine.py:252-257`：r_day 可靠（plan_source 非空且 plan_reliable）→ `pred = float(total)` → `delta = 0` → grade(0)="green"（`grade` 实现 :400-407 确认 0 > alert_yellow=−0.05）。
- **语义**：选项 B（用户拍板）= "plan-anchor 下整日目标就是 total_plan，中线恒等（day_act + (total−day_act) ≡ total），整日告警不触发；逐班日/中告警是主信号"。代码与拍板一致 ✓；**且不再调 `pred_fn(ms, t)`**（上轮的"日+中之和"实现被替换）——少一次纯计算调用，无副作用 ✓。
- **debouncer 状态机**（任务书 5 后半）：`Debouncer.feed`（:427-441）**首档即确认**（current=None → return (None, level)）→ day_total 恒 green 时，**每个新日期 sid 的第一次 evaluate 会出 1 条 green 基线告警**，之后 green==current → 同档清 pending → 不重报。**无状态机异常**（green→green 无转换、无 pending 积累）✓。新单测恰好断言了这一点（day_total 应在且 green）——行为已被测试钉死。
- **逐班仍是主信号** ✓：同单测断言 mid scope 用 plan-anchor pred（400 vs 450 → red）——两条断言并存，证明选项 B 不吞逐班告警。

### 3. 零 diff 守卫 — **未破**

- **predict()**（开关关）：`plan_anchor_predict` 首行 return None → 原路径；predictor.py 本轮未改——我用当前代码重放**五臂 26+11 班 vs 改动前备份逐位一致（maxabs=0.000000）**（第 3 次独立重放确认）。
- **alert_engine**（开关关）：帧无 `plan_source` 键 → 两个分支的 `.get("plan_source")` 均为 falsy → 走 `_split_pool` 原路径，**逐行未动**（审读确认 :228-231/:259-264 与改前一致）；alert 系测试全绿。
- **811 全量**（我重跑）：811 passed，唯一失败 `test_db_smoke`（ODS 数据续更至 11-02 所致的既有失败，与本改动无关，历轮一致披露）。
- **影子回放**（我复跑）：KW42 5.07%(9/11)max19.4 / KW43/44 1.40%(15/15)max8.3 / 全26 3.04%(24/26)max19.4 —— 26 班数字不变 ✓。

### 4. bottleneck=[] 修复 — **正确且必要**

- `_mk_alert`（:179-190）迭代 `for v in bottleneck: v["flag"]...`——上轮的整数 0 会 TypeError，**[] 修复必要** ✓。
- plan-anchor 帧（bottleneck=[]）：`rework_n=0 / blacktop_n=0 / sections={} / bottleneck_n=0` ✓（sum 对空 list=0）；`gap_n = max(0, target−pred)` 语义正常（shift 帧按 H_plan 算真实 gap；day_total 选项 B 恒 0）✓。
- 小注：plan-anchor 帧 pred 为 float → `gap_n` 为 float（原路径 int）——JSON/显示兼容，无实害。

### 5. 新发现 / 漏掉的边界

| # | 发现 | 严重度 |
|---|---|---|
| **N-g（本轮主要新发现）** | **N-a 修复不对称：day_total 的 r_day 不可靠分支仍误报**。`alert_engine.py:251` 条件 `r_day.get("plan_source") and r_day.get("plan_reliable", True)`——r_day **reliable=False**（帧不可靠）时条件为 False → else 原路径 `_split_pool(r_day["by_vehicle"]={})` → `pred = A_all + 0` → delta 深负 → **day_total 持续红误报**。这正是 N-a 在 shift scope 修掉的那个洞，day_total 版本没修。reachable 窄：需 guard FRESH 但 pred_fn 帧 reliable=False（predict 的 stale 参数与引擎 guard 脱节、或 nonpositive_h_plan——日班 total_plan×share≤0 需 share≤0，正常因果 share∈(0,1) 不可达；中班帧不参与该条件）。**建议一行修复：day_total 对 plan_source 非空但 reliable=False 的帧同样跳过（pred=None）**；若主 agent 评估 reachable 可忽略并拍板接受，须记入 BM 残余风险 | 中（建议翻开关前修） |
| N-h | day_total 选项 B 下每天（每新 sid）会出 **1 条 green 基线告警**（debouncer 首档即确认）——下游若把所有 Alert 当"告警"展示，会每天多一条绿色"无缺口"行。语义正确（docs/05 首档基线设计），但下游展示/统计要能消化 | 低 |
| N-i | 选项 B 分支不再检查 r_mid（上轮"中班不可靠则跳过"被替换为恒 total）——中班帧状态（fallback/门控）不再影响 day_total。与拍板语义自洽，如实记录 | 无害，确认 |
| N-j | plan-anchor 帧 `gap_n` 为 float（原 int） | 极低 |

---

## 二、总裁定

| 复核项 | 裁定 |
|---|---|
| N-a（shift scope continue） | **正确**（不误跳/不漏跳/去抖冻结合理） |
| N-b 选项 B | **正确**（pred=total→delta=0→green；逐班主信号不吞；debouncer 首档基线行为已被单测钉死） |
| 零 diff | **未破**（重放五臂逐位一致第 3 次确认 + alert else 路径逐行未动 + 811 全量绿 + 影子回放不变） |
| bottleneck=[] | **正确**（迭代安全、四项计数归零、gap_n 语义正常） |
| **总体** | **有条件通过**：N-g（day_total 不可靠帧误报，一行对称修复）建议翻开关前修掉；修完即可翻 `DSS_PLAN_ANCHOR_ENABLED=1`。**本复核未翻开关**（红线遵守） |

**完成。**

---

## 三、红线自检

| 项 | 状态 | 证据 |
|---|---|---|
| DB 只读 | ✅ | 影子回放/重放仅 SELECT + SET TIME ZONE；测试不连库（db_smoke 只读） |
| 生产学表 | ✅ | dim_remaining_time 未触碰 |
| 冻结基线 | ✅ | `.scratch/replay_m5_w5.json` md5=`0e9844477727bad79b9925f250658427`（收尾复验） |
| α 冻结/法定口径 | ✅ | 未动 |
| **不翻开关** | ✅ | `.env` 未改、`DSS_PLAN_ANCHOR_ENABLED` 仍默认 0（`.env.example:197` =0 未动）；开关翻转留给主 agent |
| 受跟踪文件 | ✅ 我零修改 | alert_engine/tests 改动均为主 agent 交付；我未改任何受审文件 |
| 我的产物 | ✅ | `scratch/codebuddy_p1p3_recheck_final.log`、本报告 |

## 四、证据与复现

```bash
python -m pytest tests/ -q                            # 811 passed, 1 failed（db_smoke 既有）
python -u scratch/phase2_shadow_replay.py             # 5.07%(9-11)/1.40%(15-15)/3.04%(24-26) 不变
python -u scratch/codebuddy_p1p3_recheck.py           # 零 diff：五臂 26+11 班 vs 改动前备份 maxabs=0.000000
```
- 关键行号：`alert_engine.py:222-231`（N-a continue）、`:251-257`（N-b 选项 B + **N-g 缺口所在 else 分支 :259-264**）、`:179-190`（_mk_alert 迭代）、`:400-407`（grade）、`:427-441`（debouncer 首档即确认）；`tests/test_w3_alert.py:503-521`（选项 B 单测：mid 红 + day_total green 并存断言）。
