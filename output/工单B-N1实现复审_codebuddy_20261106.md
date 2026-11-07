# 工单 B — N1 实现复审（alert_engine shift-scope 目标=H_plan）（codebuddy）

> 2026-11-06。实证脚本 `scratch/codebuddy_n1_recheck.py`（plan_anchor_predict 边界帧 + AlertEngine 全班仿真）；五门控班 delta 用 `scratch/codebuddy_multi_anchor_recheck.py` 的 V-prod 口径精确复算。
> **一句话裁定：引擎侧改对了，但生产者侧有一个阻断级 bug——门控时 `h_plan` 变量被覆盖，返回的 `"h_plan"` 等于 pred → delta 恒 0 → 门控缺口告警永远不触发（N1 实际是死代码）；外加 predict() 不透传 h_plan 的 KeyError 地雷。单测用手造帧掩盖了这两者。修复（两行）后语义才能成立。**

---

## 一、逐问裁定

### 1. 实现正确性：引擎侧 ✓，生产者侧 ✗（F1 阻断）

**引擎侧（alert_engine.py:222-241）正确**：
- `:229 target = float(r["h_plan"])`（可靠帧分支内）；`:241 delta=(pred−target)/target`——逻辑本身对；
- `:217` 原路径 target=split_target 未动；`:236` 不可靠帧 continue（N-a）未动。

**但 F1（阻断级）：plan_anchor_predict 返回的 `"h_plan"` 在门控帧上等于 pred，不是未门控 H_plan。**
`predictor.py` 日班分支（:300-307）与中班分支（:313-317）同一模式：
```python
h_plan = total_plan * s_eff          # 或 total_plan - day_act
if gated:
    h_plan = h_plan * max(...)       # ← 变量被覆盖成门控后值
return {"pred": float(h_plan), ..., "h_plan": h_plan, ...}   # 两个键同值！
```
实测坐实（plan=1040, day_act=460, share=0.65, A=200 → 应 h_plan=580/pred=394.7）：
```
gated=True pred=394.7 h_plan=394.7  → h_plan==pred? True
```
**后果（引擎仿真，规范 merged 帧喂 AlertEngine，5 分钟步进全班）**：
- 真实帧：告警 **1 条（green@16:30 基线）——门控班零红**。N1 语义（门控→红）完全失效；
- 对照（手造帧 h_plan=580 未门控）：green@16:30 + **red@21:40 Δ=−0.321**（5h+10min 去抖）——预期语义在引擎侧是通的，只差生产者把未门控 H_plan 交出来。

**修复建议（一行/分支，`predictor.py`）**：覆盖前存基线 `h_plan_base = h_plan`，return 里 `"h_plan": h_plan_base`（"h_plan" 语义=未门控水平项；pred 照旧）。引擎无需再动。

### 2. 零漂移 ✓

开关关 → `r.get("plan_source")` 为假 → `:237` else 分支（by-vehicle）→ target=split_target（:217）逐行未动；by-vehicle 帧同路径。全量 813 测试过（唯一失败 db_smoke 既有数据快照，无关）。

### 3. 边界（target<=0 → continue）：正确但是死代码 ✓

h_plan≤0 的帧在 plan_anchor_predict 内部已被 B1 回退（`nonpositive_h_plan`，:283/:305）→ `plan_reliable=False` → 引擎走 `:236` continue，**永远到不了 ：229-231**。`:230-231` 的 `if target<=0: continue` 是防御性死代码——无害，保留可以（防未来契约变化）。

### 4. 单测充分性：不够，且现有单测掩盖了 F1（F4）

`test_evaluate_n1_shift_scope_target_h_plan`（tests/test_w3_alert.py:549-589+）手造帧 `"h_plan": 350.0, "pred": 300.0`——**这是真实 plan_anchor_predict 造不出来的组合**（F1 下恒 h_plan==pred）。单测验证了引擎算术，但对生产者 bug 零覆盖。
**建议补**：
- 集成测试：`plan_anchor_predict`（构造门控场景）→ 引擎 evaluate，断言门控班出红、正常班不出——该测试在当前代码下**必然 FAIL**（正好网住 F1）；
- day 班用例（target=h_plan_day 路径）；
- `predict()` 输出直喂引擎的契约测试（网住 F2）；
- 缺 h_plan 键的帧：当前会 KeyError（`:229`）——见 F2。

### 5. 与 day_total 选项 B 的一致性：自洽（按设计）✓

门控班"shift 红 + day_total 绿"并存是 N-b 的既定形态：day_total delta≡0 是定义使然（整日目标=计划量），shift-scope 是主信号。修复 F1 后 shift 红恰好补上选项 B 的 documented 盲区（整日告警不触发）——两者互补而非矛盾。无需改动，建议在 docs/05 注记里写明这个预期组合。

### 6. KW42-44 五门控班：集合与 delta 精确复核 ✓（但当前实现下实际是 0 红）

V-prod（生产规格：双条件+e_day 倍率）5h 锚点精确复算：

| 班 | gated | pred | h_plan(未门控) | Δ | 判级 |
|---|---|---|---|---|---|
| 10-15_day | ✓ | 475.9 | 650.8 | −0.269 | RED |
| 10-16_day | ✓ | 517.1 | 665.3 | −0.223 | RED |
| 10-20_day | ✓（floor 0.70） | 151.8 | 216.9 | −0.300 | RED |
| 10-15_mid | ✓ | 410.0 | 580.0 | −0.293 | RED |
| 10-16_mid | ✓ | 427.4 | 578.0 | −0.261 | RED |

非门控班（抽核 10-12_day/10-22_mid/10-27_mid/10-28_mid）：Δ=0 → green。
**裁定：我上轮"5 个门控班各 1 红"的集合与幅度成立（−0.223~−0.300 全 ≤−0.10）；但在当前 F1 下生产实际会出 26 绿 0 红——修 F1 才能兑现。**

## 二、其他新发现

**F2（阻断级，与 F1 同波次修）**：`predict()` plan-anchor 早退分支（predictor.py:446-466）**不透传 `h_plan`**（只有 plan_source/plan_gated/plan_reliable/plan_share_defaulted）。而引擎 docstring 明言 pred_fn 返回 "M9 predict() 形状 dict"（alert_engine.py:199）——任何用 predict() 输出当 pred_fn 的接线，可靠帧一进门就 `KeyError: 'h_plan'`（alert_engine.py:229）。修复：predict() return 加一行 `"h_plan": _pa["h_plan"]`。

**F3（提示级）**：plan_anchor_predict 裸帧不满足引擎契约——键是 `"source"`（引擎查 `plan_source`）且无 `"by_vehicle"` → 裸帧直喂引擎会**静默落入 by-vehicle 分支**再 `KeyError: 'by_vehicle'`（我仿真第一步即踩中）。滚动预测复审给的 merged 帧配方已规避，但建议：引擎对 `r` 缺 `by_vehicle` 且缺 `plan_source` 的形态给出显式报错，或在 plan_anchor_predict return 里加 `plan_source` 别名，消除静默错路。

**F4**：见 §一.4——mock 掩盖真 bug 的典型（与 p5 复审里 `or` 断言同类）；建议把"producer→engine 集成测试"作为 plan-anchor 告警链的常备回归。

## 三、结论与行动清单

1. **修 F1**（predictor.py 两分支各一行：保留未门控 h_plan）+ **修 F2**（predict() 透传 h_plan）——同一波次；
2. **补集成测试**（§一.4 三条；第一条在当前代码下应 FAIL，修复后转绿——TDD 顺序）；
3. F3 二选一处理（显式报错或别名键）；
4. 修完后重跑：N1 单测 + 新集成测试 + 全量；门控语义可用 §一.1 的 10-15_mid 场景手核（预期 green 基线 + red@5h+去抖）；
5. docs/05 注记补一句"门控班 shift 红 + day_total 绿为预期组合"（§一.5）。

## 四、红线自检

- DB 只读（全程 SELECT）✓；生产学表未触碰 ✓
- 冻结基线 md5 未变（0e9844477727bad79b9925f250658427）✓
- 受跟踪文件零修改（git M 清单 3 项均为主 agent 在途改动；我只新增 scratch/codebuddy_n1_recheck.py 与本报告）✓
- 审核只读：未改 alert_engine.py / predictor.py / 任何测试 ✓

## 五、证据与复现

- 实证脚本：`scratch/codebuddy_n1_recheck.py`（h_plan==pred 坐实 + 引擎仿真 真实帧 1 绿 0 红 vs 手造帧 1 绿 1 红@21:40 Δ=−0.321）
- 五门控班 delta：`scratch/codebuddy_multi_anchor_recheck.py` predict_one(mode="prod") 精确复算（§一.6 表）
- 代码位置：alert_engine.py:222-241（N1 改动）/ predictor.py:300-317（F1：h_plan 覆盖）/ :446-466（F2：predict 不透传）/ :283-294（B1 回退→:230 守卫不可达）
- 测试：tests/test_w3_alert.py:549-589（手造帧）；13 targeted + 813 全量过（db_smoke 既有失败无关）

**完成**
