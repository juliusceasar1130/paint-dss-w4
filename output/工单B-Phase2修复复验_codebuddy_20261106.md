# 工单 B — Phase2 修复复验（4 前置 + 2 测试补强） — 独立复验（codebuddy）

> **复验方**：codebuddy（独立；修复代码逐行审读 + 我自建的 11 个边界用例直调验证 + 测试全量重跑 + 零 diff 重放对拍改动前备份）。
> **日期**：2026-11-06（收尾 11-07）。**输入**：复验任务书（全文已读）、我上轮 `output/工单B-Phase2落地-复审_codebuddy_20261106.md`。
> **独立产物**：`scratch/codebuddy_p1p3_recheck_fixreverify.log`（修复后 predictor 全量重放）+ 边界用例（inline）+ 本报告。

---

## 〇、一句话裁定

**8 项修复全部真修了**（逐行核对 + 我的边界用例 10/11 通过，唯一 FAIL 是我自己预期算错、实现与约定公式一致），零 diff 未破（修复后 predictor 全量重放五臂 26+11 班 vs 改动前备份**逐位一致 maxabs=0.000000**，影子回放 26 班数字不变），12/12 单测 + 810 全量全绿。**修复没有引入算错；遗留 2 个口径级问题（reliable=False 帧落回原路径的 pred=A+0 误报、day_total 的日班部分预测/实际口径不一致）+ 2 个小边界，均不阻断但需在打开开关前拍板。**

---

## 一、逐条复验（任务书 5 项）

### 1. 四前置真修核对 — **全部落实（代码行号 + 我的独立边界用例双重验证）**

| 缺口 | 修复实现 | 我的环境用例结果 |
|---|---|---|
| **B1 负/零 H_plan** | 日班 `predictor.py:286-287`、中班 `:303-304`：`h_plan<=0 → _fallback("nonpositive_h_plan")` | ✅ 日 plan=0→回退；中 day_act(400)>plan(300)→回退，均 reliable=False |
| **B2 share 缺失** | `:272-273` `share_missing` 标记 + 默认 0.65；返回 `share_defaulted`（:297/:314），predict() 透传 `plan_share_defaulted`（:397） | ✅ 缺失→True 且 pred 用 0.65；在→False 且 pred 随 share 变（650/630 双验证） |
| **B3 day_act 缺失** | `:299-300` `date_key not in day_act_tbl → _fallback("day_act_missing")`（缺失≠真零） | ✅ 缺失→回退；**day_act=0（在表）→ 不回退**（真零语义保留） |
| **N4 stale 熔断** | `:291` 日 `gated = mid_h is not None and (not stale) and dprog<−0.15`；`:308` 中同；`:297/:314` `plan_reliable=not stale`；predict() `:377` 传 `stale=stale` | ✅ stale + dprog=−1.0（A=0，即 10-20_day 型）→ gated=False、pred=676 不砍、reliable=False；中班同；非 stale 同输入 gated=True（回归） |
| **N1 回退不可靠标记** | `:275-278` `_fallback` 统一 `plan_reliable=False` + `fallback_reason`（no_plan / nonpositive_h_plan / day_act_missing 三细分） | ✅ 三种 reason 各自验证通过 |

（我 11 个用例中 1 个"FAIL"复盘：day_act=0 真零时 e_day=−1.0、mprog=−0.82 双条件满足 → 门控 ×0.50 → pred=500——**实现与约定公式一致，是我预期写成 1000 算错了**；该行为引出一个语义问题见 §一.5 N-c。）

### 2. N2 alert_engine 修复 — **逻辑正确；2 个遗留口径问题点名**

`alert_engine.py`：
- **shift scope（:222-230）**：`r.get("plan_source") and r.get("plan_reliable", True)` → 采信 `r["pred"]`、bottleneck=0；否则原路径 `_split_pool(by_vehicle)` ✓。开关关（无 plan_source 键）走原路径 ✓ 零 diff。
- **day_total scope（:249-265）**：r_day reliable → 调 `pred_fn(ms, t)` 取中班；r_mid 也 reliable → `pred = r_day.pred + r_mid.pred`（日+中之和，对整日 target）；**r_mid 不可靠 → pred=None 跳过该 scope**（:258, :265 `if pred is not None`）✓ 与任务书一致。
- **性能/副作用 ✓**：pred_fn 双调用只发生在 plan-anchor 路径（shift scope + day_total 各一次）= 纯计算无副作用；开关关不触发第二次调用。

**遗留 2 项（修复没修全，需打开开关前拍板）**：
- **N-a reliable=False 帧落回原路径 = pred=A+0 误报**：无计划日/断流日的 plan-anchor 帧（reliable=False）走 `_split_pool(by_vehicle={})` → `pred = A + 0`——A 在 5h 锚点欠 40~55%，delta 深负 → **告警误报**。原路径对 rem 帧（by_vehicle 是真池）是对的，对 plan-anchor 不可靠帧必错。建议：`plan_source` 存在但 `reliable=False` → **跳过该 scope**（同 day_total 的跳过语义），而不是落回必错路径。
- **N-b day_total 的日班部分口径不一致**：plan-anchor 下 day_total = 日班**预测**（plan×share）+ 中班预测；而中班 H_plan 残量法用的是日班**实际**（day_act）。同一引擎内"日班贡献"一个用预测、一个用实际——day_total 的 delta 语义漂移（若日班部分改用实际 day_act，day_total pred ≡ plan，delta≡0 恒无告警，也无意义）。**这是口径层问题，建议 BM 拍板 day_total 在 plan-anchor 下的定义**（或暂保持现状并在帧上标注）。

### 3. 零 diff 守卫 — **未破（复验通过）**

- 用**修复后**的 `predictor.py` 重跑全量回放（4m02s），与**改动前备份**逐班对拍：**D0/P_U3only/P_SEGonly/P0/P3 五臂 26+11 班 pred 逐位一致（maxabs=0.000000）**，act 无差异。
- alert_engine 开关关路径代码一致（无 plan_source → 原 `_split_pool` 分支逐行未动）；全量套件 alert 系测试全绿。
- 影子回放（enabled=1）26 班数字**不变**：KW42 5.07%(9/11)max19.4、KW43/44 1.40%(15/15)max8.3、全26 3.04%(24/26)max19.4——我复跑逐格复现 ✓（修复只加守卫/标志，不动 26 班公式，验证成立）。
- 12/12 plan_anchor 单测 + **810 全量**（唯一失败 db_smoke 数据快照，既有，与本改动无关）。

### 4. 测试有效性 — **T1 收紧有效；5 新测试真测边界；1 个半格如实指出**

- **T1（or 掩盖）已修**：`test_mid_anchor_no_gate` 现为单一断言 `abs(pred−400)<1`（注释明示"门控误触发则 pred≠400"）——plan_day 解读 bug（e_day 误用 raw plan=−0.40 → 误触发 → pred=200）现在**会 FAIL** ✓。
- **5 个新测试逐一核实为真边界**：PF 日 share=1.0（含 share 表空）；负 H_plan→回退；day_act 缺失→回退（断言 fallback_reason）；stale 跳门控（A=0 场景=我上轮 N1 的 10-20_day 复刻）；predict() 集成（开关开 dict 组装 + plan_reliable 透传）。**无 mock 掩盖**。
- 半格：`test_predict_integration` 的"开关关"部分只断言 `plan_anchor_predict(...) is None`，**未真正走 predict() 原路径**（注释自认 pool=None 会报错）——集成层开关关覆盖靠全量回归套 + 我的零 diff 重放兜底（已补上）。可接受。

### 5. 新发现 / 漏掉的边界

| # | 发现 | 严重度 |
|---|---|---|
| N-a | **reliable=False 的 plan-anchor 帧 → shift 告警 pred=A+0 误报**（§一.2）——修复只覆盖 reliable=True；建议不可靠帧跳过 scope | 中（打开前） |
| N-b | **day_total 口径不一致**（日班预测 vs 中班残量法的日班实际）——delta 语义需 BM 拍板 | 中（打开前） |
| N-c | **day_act=0（真零在表）→ 门控 ×0.50**（e_day=−1.0）：日班真停产时"中班预期砍半"是否合理未拍板；若 0 是数据填充伪影则错砍。B3 只防"缺失"，不防"伪零" | 低 |
| N-d | PF 日 share_defaulted 标志噪声：PF 不消费 share，但 share 缺失仍标 True（`predictor.py:272` 在 PF 分支前计算）——语义噪声，无实害 | 极低 |
| N-e | fallback_reason 三细分（no_plan/nonpositive/day_act_missing）未透传到 predict() 返回 dict（只有 plan_reliable）——下游无法区分"计划缺失"与"断流"，告警策略若需区分则缺信息 | 极低 |
| N-f | `whole_act_q` 45min 尾巴（上轮已提）未修——share 口径小瑕持续存在 | 低 |

---

## 二、总裁定

| 复验项 | 裁定 |
|---|---|
| 4 前置（B1/B2/B3/N4/N1） | **全部真修**（代码行号 + 我的独立边界用例双重验证） |
| N2 alert_engine | **修复正确**（shift 采信/day_total 日+中/不可靠跳过）；遗留 N-a 误报路径 + N-b 口径不一致，打开开关前拍板 |
| 零 diff | **未破**（修复后重放五臂逐位一致 + 810 全量绿 + 影子回放 26 班不变） |
| 测试有效性 | **T1 有效收紧、5 新测试真边界**；predict() 集成的开关关半格靠回归套+我的重放兜底 |
| 新问题 | 修复未引入算错；N-a~N-f 如上（均不阻断"保持默认关"，但 N-a/N-b 应进打开开关前置清单） |

**完成。**

---

## 三、红线自检

| 项 | 状态 | 证据 |
|---|---|---|
| DB 只读 | ✅ | 影子回放/零 diff 重放均仅 SELECT + SET TIME ZONE；测试不连库（db_smoke 只读） |
| 生产学表 | ✅ | dim_remaining_time 未触碰 |
| 冻结基线 | ✅ | `.scratch/replay_m5_w5.json` md5=`0e9844477727bad79b9925f250658427`（收尾复验） |
| α 冻结/法定口径 | ✅ | 未动；α 在 plan-anchor 分支不被消费 |
| 受跟踪文件 | ✅ 我零修改 | predictor/alert_engine/dashboard/tests 的改动均为主 agent 修复交付；我未改任何受审文件 |
| 审核只读 | ✅ | 全程未修改交付物；发现以「位置+证据」列本报告 |
| 我的产物 | ✅ | `scratch/codebuddy_p1p3_recheck_fixreverify.log`、inline 边界用例、本报告 |

## 四、证据与复现

```bash
python -m pytest tests/test_w3_plan_anchor.py -v   # 12 passed
python -m pytest tests/ -q                          # 810 passed, 1 failed（db_smoke 既有）
python -u scratch/phase2_shadow_replay.py           # 5.07%(9-11)/1.40%(15-15)/3.04%(24-26) 不变
python -u scratch/codebuddy_p1p3_recheck.py         # 零 diff：修复后五臂 vs 改动前备份 maxabs=0.000000
```
- 关键行号：`predictor.py:238-314`（修复版 plan_anchor_predict：`:272-273` B2、`:275-278` N1、`:286-287/:303-304` B1、`:291/:308` N4、`:299-300` B3）、`:377`（stale 透传）、`:396-397`（dict 透传）；`alert_engine.py:222-230`（shift 采信）、`:249-265`（day_total）、`:258`（跳过）；`dashboard.py:857`（枚举已加）；`tests/test_w3_plan_anchor.py`（12 测，:33-38 T1 单一断言）。
