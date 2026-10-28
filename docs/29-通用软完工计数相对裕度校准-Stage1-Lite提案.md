# 通用软完工计数（相对裕度校准）— Stage 1-Lite 提案与规格说明

> **编号**：docs/29 ｜ **起稿**：2026-10-25 ｜ **状态**：~~提案（待 Stage 1-Lite 执行 / 用户拍板）~~ → **已封存（负结果，2026-10-28）**
> **版本**：v0.7（按 Pi v0.6/docs29 复验 3 条非阻断建议修订：pilot 仅 eff、10 桶数据驱动/相邻合并、伪代码 car=v 注释）
> **关联 BM**：`paint-dss 通用软完工计数（状态条件完成概率校准）spec 卡` · `paint-dss 通用软完工计数 Stage 1 离线校准 pilot`
> **真相源**：本文件持**设计细节**（稳定）；当前状态 / 拍板 / 验收以 BM 线程笔记与任务卡为准（同 docs/21 §7 纪律，不在此复制状态）。
> **来源**：B 域前瞻优化实验封存后的下一步；综合 Claude 独立审计、pi/dsh 复核、`softcount_agy` 独立评审（v0.4 4 阻断）与 v0.5 复验 PASS TO STAGE 1-LITE。
> **工作副本**：`scratch/b_domain_soft_completion_spec.md` v0.6；本文件为正式提案。

> **封存说明（2026-10-28）**：Stage 1-Lite 校准完成（PRE 窗 04-21~10-09，226,590 样本，ODS 真完工标签），kill 判据触发（B0 不胜 A0，裕度无增益）。agy 独立复审确认：脚本 5 处缺陷（排班全错/budget 恒等/isotonic 分桶错/P_MAX 不对称/缺 G2 配对）；B0 在过渡带内实际优于 A0（修复后 0.0762 < 0.0799）；**A0 全局常数危险**（p_const=0.4259 被死车拉低，启用会把 G2 从 6.70% 暴增到 27.39%）。结论：w(r) 曲线无额外工程价值，封存。tag `soft-completion-experiment-20261026`，分支 `soft-completion` 保留，不合入 w5-3，`DSS_SOFT_COMPLETION_ENABLED=0` 默认关。审核报告：`output/通用软完工计数-Stage1-Lite校准结果-复审_agy_20261026.md`。

---

## 0. 摘要

**问题**：`predictor.predict` 用硬 0/1 判定“是否当班完工”：

```python
elif (rem / alpha) <= budget_seconds:
    hit += 1
```

`rem` 是点估计，`budget_seconds` 是 M1 停工 + 作息掩码后的有效工时；边界附近的车辆被粗暴判为“会/不会完工”。审计/GLOSSARY：真过乐观 1187 车，进环码可修仅 20 车，其余 1167 车主线路径。

**提案**：Stage 1-Lite 用**双侧相对裕度** `r = alpha * budget_seconds / rem_sec`（硬阈值 ⇔ `r ≥ 1`）定义软完工计数：

- `r ≥ r_hi`（初值 1.3）：贡献 `p_max`（默认 1.0，可评估经验平台值）；
- `r ≤ r_lo`（初值 0.8）：贡献 0.0；
- `r ∈ (r_lo, r_hi)`：贡献 `w(r, group) = P(exit_by_end=1 | r, group)`（10 桶保序回归或 2 参数 Logistic；`group` 仅 `eff` 或前/中/后 3 段，2–6 参数）。

**关键点**：不是 v0.4 的 counted-only 单侧折减（恒 `pred_soft ≤ pred_hard`，必然恶化低估班）；带内 `r<1` 可救回、`r>1` 折减，带外硬 0/1，不引入远端尾部噪声。α、有效工时、rem 统一到一个无量纲标尺。

**范围**：Stage 1-Lite 1–2 天离线校准 + A/A0/B0/B1 对打；不接生产、不建 PG 表、默认关闭。5h 法定门当前已 PASS（现态 6.70%、稳态 9 班 4.57%）；本提案是精度/过乐观改善，不是过门，不承诺 1–3pp。

---

## 1. 背景与问题

- B 域前瞻优化（分支 `b-domain-forward`，tag `b-domain-forward-experiment-20261025`）已封存：5h 法定门不显著（−0.1274pp，CI 含 0）；6h 跨锚点小信号（−0.2162pp，非 per-6h 机制验证）；7h/8h 不显著；旧 +2.129pp 是 10-16_mid 单班中位槽。状态见 BM，本文不复制。
- 根因不是某一个码，而是**硬阈值 + 点估计 rem**：
  - rem/α 在 budget 附近的车被 0/1 截断，边界两侧都有误判：近端过乐观（计了但没完工）、远端过悲观（没计但提前完工）。
  - 审计的 8 高估/3 低估班、两个异常班（10-12_day +27.86%、10-17_mid +39.62%）说明单侧下压会“改善高估、恶化低估”。
- 5h 法定门已 PASS；本提案的价值在于压低过乐观、改善 6h/7h/8h 边界行为，以及为后续连续预测提供统一表述。

---

## 2. 目标与非目标

### 2.1 目标

1. 用相对裕度 `r = alpha * budget_seconds / rem_sec` 定义双侧软计数；带内概率化、带外硬 0/1。
2. 直接对二元 `exit_by_end` 校准 `P(exit | r, group)`（保序/Logistic），不做 3 分位绝对耗时 CDF。
3. Stage 1-Lite（1–2 天）用 A / A0 / B0 / B1 阶梯对打，先证明“状态/裕度信号”是否胜过零自由度基线。
4. 5h 法定门 + 稳态 9 班 paired CI 为主；6h 次级；Brier/Log-loss/AUC 车级诊断；默认关闭；关闭时 G1 零 diff。
5. 不改 ETA/rem；不新建学表；不消费封存路径表；Stage 1/2 不建 PG 表。

### 2.2 非目标

- 不做 B 域环码折扣/新环表/确定性“>95% 翻转⇒按进环”/per-(code,anchor) 运行时 2D 表。
- 不做 counted-only 单侧折减；不做 3 分位绝对耗时 CDF（自然时间 vs 有效工分量纲、右删失、counted 选择偏差）。
- 不声称 `predictor.predict` 是唯一生产接缝；Stage 1/2 只离线，Stage 3 生产接线另立任务（在线 `dashboard`/`AlertEngine` 不走 `predict`）。
- 不改 5h 法定门为 6h；不承诺 1–3pp；不做在线学习/全车间事件仿真；不写 `ods/dim/fct/mart/meta`。

---

## 3. 机制（Stage 1-Lite）

### 3.1 相对裕度

\[
r = \frac{\alpha \cdot \text{budget\_seconds}}{\text{rem\_sec}}
\]

- 硬阈值 `rem/α ≤ budget` ⇔ `r ≥ 1`。
- `α` 是当前 committed α；`budget_seconds` 已含 M1 `stop_cut` 与作息掩码（`effective_work_seconds`）。
- `eff` 必须显式派生：`eta_v2.resolve_effective_flag(v.station, v.flag_137, v.flag, v.passed_oven, v.loop_exited)`；**严禁裸 `v.flag`**（`VehicleState` 无 `.eff`；裸 139 出环后残留会破坏 C3 同源状态机）。

### 3.2 双侧过渡带

- `r ≥ r_hi`：贡献 `p_max`（默认 1.0；同时评估经验平台 `p_max = P(exit | r≥r_hi)`，可能 0.88–0.92）。
- `r ≤ r_lo`：贡献 0.0。
- `r ∈ (r_lo, r_hi)`：贡献 `w(r, group) = P(exit_by_end=1 | r, group)`，Clamp `[0,1]`。
- 初值 `r_lo=0.8`、`r_hi=1.3`；敏感性 0.7/0.8/0.9 × 1.2/1.3/1.4；**不得用测试窗调参**。
- 可靠性曲线 `r∈[0.5,2.5]`：检查 `w(r_hi) ≤ p_max`，避免“0.88→1.0”的过置信阶跃。

### 3.3 运行时伪代码（Stage 1/2 仅离线 `predict`）

```python
# 此处 car 对应 predictor.py 中的 VehicleState 对象 v（rem_of(v, ...)）
for car in pool:
    rem = rem_of(car)                       # 原始 rem_sec；内部已算 eff，但不暴露
    if rem is None:
        no_eta += 1
        continue
    if budget_seconds <= 0:                 # 与 t≥stop_cut 预算 0 契约一致
        hit += 0.0
        continue
    if rem <= 0:                            # 防御：r=+inf
        hit += 1.0
        continue
    eff = eta_v2.resolve_effective_flag(
        car.station, car.flag_137, car.flag, car.passed_oven, car.loop_exited)
    r = alpha * budget_seconds / rem
    if r >= R_HI:
        hit += P_MAX
    elif r <= R_LO:
        hit += 0.0
    else:
        hit += w(r, group=eff)
completable = min(hit, Cap × effective_hours)
pred = A + completable
```

- M1/作息/Cap/rem=None 顺序不变；Cap 在 `hit` 后；A(t) 不变；只改完工计数。
- 开关关：走原 `hit += 1` 整数路径，G1 零 diff；开关开是实验臂。
- Stage 1/2 不接在线 `dashboard`/`AlertEngine`/快照；生产接线见 §6。

### 3.4 分组

- **pilot**：`group = eff ∈ {0,1,2}`（2–6 个参数）；前/中/后 3 段映射**延后到 Stage 2**（仅当 B1 用 eff 不显著胜 B0 时再引入）；不用 `(station,eff,body_type,code)` 高维表，不用 `rem_bucket`，不用 `skiddest`。
- **Stage 2 可选**：仅 B1 显著胜出后，再评估 `(station,eff,body_type)` 状态校准；station 优先 5 级回退、无 `rem_bucket`；`skiddest` 若用，先定义哨兵集 `{"", "00000", "-----", "99999"}`，从 Level 2 起查。
- **绝不**在回退链退化到 `(body_type)`：工位是剩余工时的绝对主因。

### 3.5 与 B 域折扣、第三层路径先验的区别

| 维度 | 第三层路径先验（已封存） | B 域前瞻折扣（已封存） | 本提案（Stage 1-Lite） |
|:--|:--|:--|:--|
| 干预层 | ETA 层（改 rem） | 计数层（带章车 ×(1−branch_prob)） | 计数层（全部 counted 车的软概率） |
| 概率 | 无（点估计替换） | 锚点条件完工率（仍单侧） | 双侧相对裕度条件完工概率 |
| 方向 | 双侧可移但路径污染 | 纯单边下调 | 双侧：带内 r<1 救回、r>1 折减 |
| 数据 | 路径表（封存） | per-code 矩阵 | PRE 窗二元 `exit_by_end` |
| 风险 | 主线尾穿透 | 恶化低估班、中位槽 | 带参数需校准、A0 对打 |

---

## 4. 校准

### 4.1 数据与口径

- **窗口**：PRE 04-21~10-09；排除 04-14~04-20 warmup 与 10-10~10-18 回放窗。
- **排班**：`plan_inbox` 覆盖 09-05~10-25；04-21~09-04 用 `detect_day_type`/`detect_mid_type` 自学；记录 `schedule_source`。
- **同源数据**：用与运行时相同的 `predict`/`rem_of` 取每车 `rem_sec`、`alpha`、`budget_seconds`；**所有 `rem is not None` 的产品车**（不只 counted），因为带内 `r<1` 样本必须覆盖。
- **标签**：`exit_by_end` = 班末从 ODS 4 出口 `DISTINCT BODY_ID` 下线（`(anchor, shift_end]`）；与 G2 actual 同口径。
- **表 vintage**：
  - `dim_remaining_time` 学习窗 04-14~08-15：04-21~08-15 in-sample，08-16~10-09 out-of-sample；
  - `dim_loop_remaining` eff=1 学习窗 08-22~09-30：08-22~09-30 in-sample，04-21~08-21、10-01~10-09 out-of-sample；eff=2 学习窗 04-14~08-15：04-21~08-15 in-sample，08-16~10-09 out-of-sample；
  - **2026-10-22 重训的是 `dim_loop_remaining`（eff 键/分环窗），不是 `dim_remaining_time`**；报告必须写清 per-table vintage 与 in-sample 区间。
- **敏感性**：PRE 全窗 vs 08-16~10-09 样本外的 `w(r)` 参数对比；若 in-sample 导致曲线过陡，采用样本外拟合/收缩；`r_lo/r_hi` 网格敏感性。

### 4.2 校准函数

\[
w(r, \text{group}) = P(\text{exit\_by\_end}=1 \mid r, \text{group})
\]

- 10 桶保序回归（isotonic）或 2 参数 Logistic；10 桶为初值，桶数由数据驱动（Freedman-Diaconis 或等价）；报告 per-group per-bucket n，n<30 合并相邻桶；带外硬 0/1；带内 Clamp `[0,1]`。
- `group`：`eff`（0/1/2）或前/中/后 3 段；pilot 2–6 参数。
- 报告：Brier Score、Log-Loss、AUC、可靠性曲线、per-group n；B1 vs B0 vs A0。
- **禁止**：3 分位/绝对剩余时间 CDF（自然时间 vs 有效工时、右删失、counted 子集选择偏差）；若未来做，必须先把 `exit_ts - anchor_ts` 积分为有效工时并定义右删失规则。

### 4.3 A0 的 `p_const`

\[
p_{\text{const}} = \frac{\sum \mathbf{1}\{r \ge 1, \text{exit}=1\}}{\sum \mathbf{1}\{r \ge 1\}}
\]

A0 = `hit_hard × p_const`（PRE 窗 5h counted 车的总体经验完工率），作为“全局常数折减”的公平零自由度基线。

### 4.4 `r_hi` 平台 `p_max`

`r ≥ r_hi` 的贡献默认 1.0，但 pilot 同时评估 `p_max = P(exit | r ≥ r_hi)` 的经验值（可能 0.88–0.92）；在可靠性曲线 `r∈[0.5,2.5]` 上检查 `w(r_hi) ≤ p_max`，避免“0.89→1.0”的过置信阶跃；报告硬 1.0 vs 平台 p_max 的差异。

---

## 5. 验证（Stage 1-Lite）

### 5.1 对打臂

| 臂 | 定义 | 目的 |
|:--|:--|:--|
| A | 硬阈值（当前） | 基线 |
| A0 | 全局常数折减 `hit_A0 = hit_hard × p_const` | 0 状态/裕度辨别力；检验“单边下压迎合 8:3 偏态” |
| B0 | 仅相对裕度 `w(r)`，无 eff/状态（2 参数） | 检验裕度本身是否足够 |
| B1 | 裕度 + eff/段（3–6 参数） | 检验分组增益 |
| M2 | 高维状态表 | **仅 B1 显著胜出后** Stage 2 可选；Stage 1-Lite 不做 |

### 5.2 指标

- **5h 法定门**：全 11 班中位 ≤10%；同时报告稳态 9 班（剔 10-12_day / 10-17_mid）。
- **primary paired metric**：稳态 9 班逐班绝对误差差的均值 + bootstrap 95% CI；11 班全集并列报告但不用来单独宣称。
- **6h 次级**（产品明确要求时）；7h/8h 探索性；多锚点做 Bonferroni/FDR。
- **车级**：Brier Score、Log-Loss、AUC、可靠性曲线。
- **班级**：高估班修复量 vs 低估班反噬量；per-group fix/backfire（可复用 B 域矩阵按 code 归因，但 code 不进入模型）。
- **no-op 检查**：若 B1 在 PRE 上退化为 `w≈1`/`w≈0`，停止。

### 5.3 预注册 kill 判据

1. 5h 法定门 ≤10%（现状已 PASS；不是机制价值证明）；
2. 稳态 9 班 paired mean 改善 <0 且 bootstrap CI 上界 <0（显著改善）；
3. B1 必须显著胜过 A0（全局常数）与 B0（仅裕度）在稳态 9 班 paired CI **和** Brier/AUC 上；否则停止，不建状态表/PG；
4. 若 B1 ≈ B0：砍掉 eff/状态，保留 2 参数裕度；若 B0 ≈ A0：停止，机制价值不足；
5. 6h 只在产品明确要求时作为次级主指标；不事后挑锚点。

**不承诺 1–3pp**；5h 已 PASS 6.70%，机制是精度改善；不达标就归档为负结果/资产。

---

## 6. Stage 3 生产接线段（明确 out of scope，另立任务）

v0.4 的“唯一生产接缝 = `predictor.predict`”不成立，代码事实：

- 在线 `dashboard.build_frame_ctx` 用 `AlertEngine._split_pool` 算 `hit`（`dashboard.py:174-176`），`_split_pool` 里硬 `hit += 1`（`alert_engine.py:160-177`）；
- `dashboard.validate_snapshot` 要求 `pool.inproc_n` 为 int（`dashboard.py:883-885`），未绑 Cap 时 `shift.pred` 必须 int（`:932-934`）；
- `03_alert_backtest.gate_g5` 要求 `pool_n == hit + bottleneck + no_eta`（`03_alert_backtest.py:146-151`）。

因此：

- **Stage 1/2 只离线改 `predict`**，不接在线 dashboard/AlertEngine/快照；不声称生产生效。
- **Stage 3** 另立任务，二选一或组合：
  - 在线 `_split_pool` 同步软计数，`hit` 为 float；快照新增 `soft_hit` 字段，`inproc_n` 保持硬计数；G5 恒等式用 `inproc_n` 而非 float `hit`；
  - 或汇总层 `int(round(hit))`，并同步 `validate_snapshot`/`gate_g5` 契约；
  - 无论哪种，都必须保留“池产品车 = 在制 + 瓶颈 + no-ETA”恒等式与 `pred` 类型契约。
- `DSS_SOFT_COMPLETION_ENABLED` 默认 0；关闭时 `hit += 1` 整数路径，G1 零 diff；开关写入 `.env.example`。

---

## 7. 与 B 域/主线/异常/α 的关系

- **B 域**：已封存，不合入；`eff/code/mark` 只作为可选 `group`/诊断，不再独立折扣。
- **主线过乐观**：1187 辆中 1167 辆主线车；裕度带直接覆盖边界两侧，是比 B 域折扣更宽的池子。
- **异常班/停工/α**：10-12_day（低产 201，+27.86%）与 10-17_mid（提前停产 260，+39.62%）在五件套下仍高估；**不是 M1 已覆盖**。软计数不解决突发停产；需 M1/M3/第四层 pace-to-plan 单独杠杆。
- **α**：6h 10.06% 尖峰与 α 放大有关；`r` 把 α 放进横坐标，但 α 边界杠杆阻尼/第四层是独立方向。
- **A-lite**：进环码喂缺口预警，零 G2 风险，可与 Stage 1-Lite 并行。
- **5h 现状**：已 PASS（6.70%/稳态 4.57%）；真正的大头是两异常班和 6h α 谷，不要用软计数掩盖。

---

## 8. 风险与开放问题

1. **单侧 vs 双侧**：本提案用双侧带；带外硬 0/1；`r_lo/r_hi` 需敏感性，不能测试窗调参。
2. **A0 全局偏置**：必须与 A0 对打；否则无法区分“辨别力”与“整体下砍”。
3. **3 分位/绝对 CDF**：本提案不做；若未来做，必须统一有效工时单位、定义右删失、处理 counted 选择偏差。
4. **α**：`r = alpha*budget/rem`；不要漏乘 α；α 变化时带的位置随之移动。
5. **eff**：必须显式 `resolve_effective_flag`；禁止裸 `v.flag`。
6. **在线双轨**：Stage 1/2 不接在线；Stage 3 另立任务修 `dashboard`/`AlertEngine`/`validate_snapshot`/`gate_g5`。
7. **11 班小样本/异常班**：稳态 9 primary；bootstrap 相邻班自相关需报告；两异常班不劫持均值。
8. **状态表稀疏**：Stage 1 不用；Stage 2 若用，n≥30、station 优先回退、无 rem_bucket。
9. **收益不确定**：5h 已 PASS；若 B1 不胜 A0/B0，停止；不生产化。
10. **数据 vintage**：按 §4.1 标注；PRE 全窗 vs 样本外敏感性。

---

## 9. 阶段与交付物

| 阶段 | 内容 | 退出条件 |
|:--|:--|:--|
| **0（现在）** | 提案评审；不改代码 | 评审：可启动 Stage 1-Lite / 仍需修订 |
| **1-Lite（1–2 天）** | PRE 窗裕度校准；A/A0/B0/B1 对打；Brier/AUC/稳态 9 paired CI；不建 PG/不接生产 | B1 显著胜 A0 且胜 B0 → 继续；否则停止 |
| **2（若通过）** | 可选状态表/漂移监控；6h/7h/8h 次级；更多数据 | 5h/稳态稳定；状态表胜 B1；不破坏 G1 |
| **3（若通过）** | 在线接线：`_split_pool`/dashboard/snapshot/G5 契约；默认关→灰度 | 在线/回放同源；pred 类型/G5 恒等式；5h ≤10% |

**交付物**：本提案、裕度校准脚本/曲线、A/A0/B0/B1 报告、决策备忘；Stage 1/2 不建 PG 表。

---

## 10. 红线

- 只读复核；不修改代码/文档/学表/BM；不 commit/merge。
- 不改 ETA/rem；只改完工计数；默认关；关闭时 G1 零 diff。
- 不新建学表；不写 `ods/dim/fct/mart/meta`；不消费封存路径表。
- Stage 1/2 不接在线 dashboard/AlertEngine/快照；不声称 `predict` 是唯一接缝。
- 不做全车间事件级仿真/在线学习/每班每码表/确定性高翻转进环。
- 5h 法定门不变；6h 只作次级；中位只作法定门。

---

## 11. 评审链与证据

| 环节 | 结论/发现 | 报告 |
|:--|:--|:--|
| Claude 独立审计（B 域） | +2.129pp 中位槽单班；15025 主导；加权反噬 111.33 > 修复 77.44 | `output/B域前瞻优化-独立审计_claude_20261024.md` |
| 方案复核一期 | 测量/阈值/验证门三阻断 | `scratch/b_domain_optimization_plan_review.md` |
| pi v2 复核 | 5h 不显著、6h 跨锚点、per-anchor 未验证 | `scratch/b_domain_optimization_review_v2.md` |
| dsh v0.1/v0.2 | D/B/C 修订闭合；PASS TO STAGE 1 | `output/B域软完工计数规格-复审_dsh_20261025.md` |
| pi v0.3 核实 | 可启动；3 条非阻断 | `output/B域软完工计数提议-复审_pi_20261025.md` |
| softcount_agy v0.4 独立评审 | 4 阻断：counted-only 单侧折减、在线双轨、3 分量纲/右删失、A0 缺失 | `output/通用软完工计数机制-独立评审_softcount_agy_20261025.md` |
| softcount_agy v0.5 复验 | **PASS TO STAGE 1-LITE**；3 条实现防护 | 同上报告 v0.5 复验节 |
| v0.6 | 双侧裕度、二元校准、α/eff、A/A0/B0/B1、1–2 天、无 PG/无生产 | `scratch/b_domain_soft_completion_spec.md` v0.6 |

---

## 12. 变更记录

- **2026-10-25 v0.6 / docs/29**：由 B 域封存后的通用软完工计数提案固化；采用 softcount_agy v0.4 评审的 Stage 1-Lite（双侧相对裕度 + 二元校准 + A/A0/B0/B1），替代 v0.3 的 3 分位 CDF/2–4 周高维状态矩阵；补 α/eff、Stage 3 双轨契约、A0 对照、除零/零预算守卫、α=off 诊断、r_hi 平台 p_max。
- **2026-10-25 v0.7**：按 Pi v0.6/docs29 复验 3 条非阻断建议——pilot 仅用 `eff`（段映射延后 Stage 2）、10 桶数据驱动/相邻合并、伪代码 `car` 注释为 `VehicleState v`。Pi 复验：**可启动 Stage 1-Lite，无阻断**。

