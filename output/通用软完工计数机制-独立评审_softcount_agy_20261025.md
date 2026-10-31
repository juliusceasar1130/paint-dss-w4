# 通用软完工计数（状态条件完成概率校准）机制 — 独立评审报告（softcount_agy）

> **评审对象**：`scratch/b_domain_soft_completion_spec.md` v0.4（2026-10-25）  
> **评审人**：`softcount_agy`（独立评审，只读）  
> **日期**：2026-10-25  
> **工作目录 / 分支**：`F:/000_dev/Python/workplace/paint-dss-w5-3` / `w5-3`  
> **红线遵守**：全程只读评审；未修改任何代码、文档、学表或 Basic Memory 笔记；未执行 `git commit`/`merge`；仅在 `output/` 生成本报告。

---

## 0. 总体结论速览

| 维度 | 判定 | 核心结论（一句话） |
|:--|:--:|:--|
| **A. 机制本质** | **部分正确（单侧折减，非真软阈值）** | 仅对 `counted`（$\text{rem}/\alpha \le \text{budget}$）赋 $F_s \in [0,1]$ 是**单侧条件阳性预测值校准（PPV 折减）**，并非双侧平滑硬阈值；它只能单向下压 `pred`，在结构上与 B 域折扣同属单边下调，区别仅在于覆盖全池主线车（1187 辆）与校准分母正确。 |
| **B. 内部一致性与可执行性** | **需修订（4 处代码契约阻断）** | ① **“唯一生产接缝”失真**：在线主循环 `dashboard.build_frame_ctx` 与 `AlertEngine._split_pool` 不调 `predictor.predict()`，且 `validate_snapshot` 强制未绑 Cap 时 `pred` 必为 `int`；② **状态键缺 `eff`**：`VehicleState` 仅存裸 `v.flag`（139 原值），`predict()` 未算 `eff`；③ **3 分位 CDF 与二元标签范畴错配**：样本仅有二元 `exit_by_end` 和点估计 `rem_sec`，无单车真实剩余工时连续观测以直接分位出 $p_{25}/p_{50}/p_{75}$。 |
| **C. 校准与验证设计** | **需修订（存在过拟合与单边偏差盲区）** | PRE 窗与表 vintage 划分清晰，但 `per-(state, anchor)` 矩阵若按状态自由拟合，在 11 班（8 高估 / 3 低估）上任何单边下压机制都会天然呈现“改善高估班、恶化低估班”；缺少与“常数全局折减 $\bar{p}$”或“单参数残差 $\sigma$”的自由度对打基线。 |
| **D. 复杂度与设计边界** | **过度设计（Stage 1 状态维过重）** | 涂装车间 `station` 已在 `rem`（主线表/环内表）中被消费，再按 `(station, eff, body_type, code)` 建 5 级回退 3 分位表属于重复建模与高自由度过拟合；用单参数/工段级边界残差平滑 $g((\text{budget} - \text{rem}/\alpha)/\sigma)$ 更简洁且真正双侧对称。 |
| **E. ROI 与替代方向** | **暂缓直接按现 spec 进 Stage 1** | 现网法定 5h G2 已达 **6.70%（PASS $\le 10\%$）**、稳态 9 班 **4.57%**；最大残差在两异常班（+27.86%/+39.62%）和 6h $\alpha$ 放大谷（10.06%）。在修完 B 项 4 个契约漏洞并加入双侧边界缓冲带/极简零参数对打前，不应直接启动 2–4 周的 Stage 1 重型矩阵工程。 |
| **F. 总体判定** | **需修订（REVISE BEFORE STAGE 1）** | 机制概念有价值，但 spec v0.4 存在数学定义错位（二元标签算连续分位、单侧截断伪装软阈值）与生产代码契约冲突（在线双轨脱离 `predict`、快照 `int` 校验、`v.flag` 非 `eff`）。 |

---

## A. 机制是否正确？根因修复 vs 偏差修正，及与既有机制的本质区别

### A.1 是否真正修根因（硬阈值 / 点估计 `rem`），还是另一种形式的偏差修正？

**结论：当前 spec v0.4 定义的机制是“单侧有偏折减（One-sided PPV Calibration）”，只修了一半根因，在数学上仍是单向向下偏差修正。**

1. **硬阈值的真正数学根因是“双侧边界随机性”**：
   令单车真实剩余有效工时为随机变量 $T_i = \mu_i + \epsilon_i$，其中点估计 $\mu_i = \text{rem}_i / \alpha$。真实班末完工指示器为 $\mathbf{1}\{T_i \le B\}$（$B = \text{budget}$），其条件期望为：
   $$P(T_i \le B \mid s_i) = F_{T \mid s_i}(B)$$
   硬阈值用 $\mathbf{1}\{\mu_i \le B\}$ 替代 $F_{T \mid s_i}(B)$，产生的误差包含**两侧**：
   - **近端过乐观（False Positive，$\mu_i \le B$ 但 $T_i > B$）**：车在边界内侧，因正残差 $\epsilon_i > B - \mu_i$ 未能下线（对应 11 班中的 1,187 辆过乐观车）；
   - **远端过悲观（False Negative，$\mu_i > B$ 但 $T_i \le B$）**：车在边界外侧，因负残差 $\epsilon_i \le B - \mu_i$ 提前冲出下线（对应 [`output/多锚点回放分析-法定_20261023.md`](file:///F:/000_dev/Python/workplace/paint-dss-w5-3/output/多锚点回放分析-法定_20261023.md#L84) 揭示的 `10-13_day`、`10-14_mid` 窗口缩小时的低估翻转车）。

2. **spec v0.4 的单侧截断（dsh 修订 D）改变了机制性质**：
   [`scratch/b_domain_soft_completion_spec.md`](file:///F:/000_dev/Python/workplace/paint-dss-w5-3/scratch/b_domain_soft_completion_spec.md#L91-L98) 规定：
   $$\text{hit}_{\text{soft}} = \sum_{i \in \text{pool}} \mathbf{1}\left\{\frac{\text{rem}_i}{\alpha} \le B\right\} \cdot F_s(B), \quad F_s(B) \in [0, 1]$$
   因为对每一辆车都有 $\mathbf{1}\{\text{rem}_i/\alpha \le B\} \cdot F_s(B) \le \mathbf{1}\{\text{rem}_i/\alpha \le B\} \cdot 1$，所以**在任何锚点、任何班次、任何参数下，恒有**：
   $$\text{hit}_{\text{soft}} \le \text{hit}_{\text{hard}} \implies \text{pred}_{\text{soft}} \le \text{pred}_{\text{hard}}$$
   这意味着：
   - 它**永远不可能**把任何一个低估班（如 `10-13_day` 预测 566 vs 实际 637、`10-13_mid` 316 vs 361、`10-17_day` 486 vs 495）往回调高半台；
   - 它对所有低估班**100% 必然劣化**（除非 $F_s \equiv 1$ 退化为 no-op）；
   - 这与 [`output/B域前瞻优化-独立审计_claude_20261024.md`](file:///F:/000_dev/Python/workplace/paint-dss-w5-3/output/B域前瞻优化-独立审计_claude_20261024.md#L256-L260) 批判旧 B 域折扣的第 4.5 节完全同构——*“机制只向下调 pred：对高估班改善、对低估班必然劣化……在 8 高/3 低的特定窗口占优，换一个低估班更多的窗口中位可能反向。”*

3. **为什么 dsh 修订 D 会走到单侧截断？**
   dsh 担心对全池累加 $F_s(B)$ 会让几百辆远端车（$\text{rem}/\alpha \gg B$）贡献 $0.02 \times 400 = +8$ 台虚假尾部噪声。这个担心是对的，但修法不应该是“砍掉 $\text{rem}/\alpha > B$ 的一侧”，而应该是**围绕决策边界 $|\text{rem}/\alpha - B| \le \Delta$ 建立对称转换带（Transition Band）**：
   - 当 $\text{rem}/\alpha \le B - \Delta_1$（深池近端，如距出口 $<3\text{h}$ 且预算 $6\text{h}$）：$p = 1.0$（或极高置信常数）；
   - 当 $\text{rem}/\alpha \ge B + \Delta_2$（远端车，如前处理/电泳刚上线）：硬截断 $p = 0.0$（零远端噪声）；
   - 当 $\text{rem}/\alpha \in (B - \Delta_1, B + \Delta_2)$（跨界模糊带）：赋予连续概率 $p \in (0, 1)$，既折减 $B^-$ 内侧的过乐观车，又补偿 $B^+$ 外侧的提前完工车。
   只有覆盖 $B \pm \Delta$ 双侧，才叫“消除硬 0/1 阈值阶跃”；只折减 $\le B$ 一侧，本质上仍是**通用版单边完工折扣**。

### A.2 与 B 域前瞻折扣、第三层路径先验的本质区别

| 对比维度 | 第三层路径先验（已封存） | B 域前瞻折扣（已封存） | 通用软完工计数（本 spec v0.4） |
|:--|:--|:--|:--|
| **干预层位** | **ETA 层（改 `rem`）**：在 [`eta_v2.estimate_event_unified`](file:///F:/000_dev/Python/workplace/paint-dss-w5-3/spike_w2/eta_v2.py#L435-L440) 用目标位学表替换 `rem` 点估计 | **计数层（改 `hit`）**：在 `predict()` 对带章 counted 车乘 $(1 - \text{branch\_prob})$ | **计数层（改 `hit`）**：在 `predict()` 对全部 counted 车累加 $F_s(\text{budget})$ |
| **目标人群** | 携带准入 `skiddest` 码的分支车 | 携带 B 域 8 码且 `eff=0` 的带章 counted 车（5h 仅 197 辆，真进环可修仅 20 辆） | 全部 `rem/α ≤ budget` 的产品车（含 1,167 辆主线过乐观尾车） |
| **概率语义** | 无（确定性点估计替换，仍走 0/1 硬阈值） | 早期误用决策站翻转率；v2 改为锚点条件完工率 $P(\text{exit} \mid \text{marked, counted, code})$ | 状态条件完工率 $P(\text{exit} \mid s, \text{counted, budget})$ |
| **数学方向** | 双侧可移（`rem` 变长则剔除、变短则纳入），但主线尾穿透引发严重低估 | **纯单边下调**（权重 $\le 1$） | **纯单边下调**（仅对 counted 车赋 $F_s \le 1$） |
| **核心优势** | 试图解决多模态路径的物理耗时差 | 接缝小，不污染单车 ETA | 覆盖全部 1,187 辆过乐观车，跳出 8 码窄池 |
| **核心软肋** | `skiddest` 尾段才写、对偶码/主线尾穿透污染，5h 净效为 0 | 靶量太小（5h CI 含 0），无法撼动主线过乐观大盘 | 单边下调无法救低估班；状态键过细易在 11 班上重演中位槽偶发位移 |

---

## B. spec v0.4 内部一致性与可执行性审查（位置 + 问题 + 建议）

按代码事实逐项核对，发现 **4 处阻断级不一致/契约冲突** 与 **2 处设计歧义**：

### B.1 【阻断】“唯一生产接缝”失真：在线快照、控制台与告警引擎均绕过 `predictor.predict()`，且快照校验强制 `pred` 为 `int`

- **位置**：
  - [`scratch/b_domain_soft_completion_spec.md`](file:///F:/000_dev/Python/workplace/paint-dss-w5-3/scratch/b_domain_soft_completion_spec.md#L66-L105)（§4.1 声称 `predictor.predict` 为“唯一生产接缝”，且软计数 `hit` 为 `float`）
  - [`spike_w3/dashboard.py`](file:///F:/000_dev/Python/workplace/paint-dss-w5-3/spike_w3/dashboard.py#L174-L204)（`build_frame_ctx` 在线每 5min 帧计算）
  - [`spike_w3/dashboard.py`](file:///F:/000_dev/Python/workplace/paint-dss-w5-3/spike_w3/dashboard.py#L883-L934)（`validate_snapshot` 快照 Schema 门禁）
  - [`spike_w3/alert_engine.py`](file:///F:/000_dev/Python/workplace/paint-dss-w5-3/spike_w3/alert_engine.py#L160-L177)（`AlertEngine._split_pool`）
  - [`spike_w3/03_alert_backtest.py`](file:///F:/000_dev/Python/workplace/paint-dss-w5-3/spike_w3/03_alert_backtest.py#L146-L152)（`gate_g5` 自洽恒等式）
- **问题**：
  1. **在线生产循环根本不调 `predictor.predict()`**：在线入口 [`01_boot_online.py`](file:///F:/000_dev/Python/workplace/paint-dss-w5-3/spike_w3/01_boot_online.py#L346-L355) 通过 `dashboard.make_t6_hook` $\to$ `_w3_03()._pool_view` $\to$ `AlertEngine._split_pool` 计算 `hit` 与 `pred`（[`dashboard.py:175-204`](file:///F:/000_dev/Python/workplace/paint-dss-w5-3/spike_w3/dashboard.py#L175-L204)），而 M6 在线收账脚本 [`04_m5_acceptance.py`](file:///F:/000_dev/Python/workplace/paint-dss-w5-3/spike_w3/04_m5_acceptance.py#L77-L88) 读取的正是 `write_snapshot` 落盘的 `pred.shift.pred`！若只改 `predictor.predict()`，则仅离线影子回放（`02_shadow_replay.py`）生效，**在线生产主循环与 M6 验收快照完全不生效（双轨分裂）**。
  2. **快照 Schema 校验硬阻断 `float`**：[`dashboard.py:883-885`](file:///F:/000_dev/Python/workplace/paint-dss-w5-3/spike_w3/dashboard.py#L883-L885) 强制 `inproc_n`（即 `hit`）必须为 `int`；[`dashboard.py:932-934`](file:///F:/000_dev/Python/workplace/paint-dss-w5-3/spike_w3/dashboard.py#L932-L934) 强制 `if not (isinstance(sh["pred"], int) or (isinstance(sh["pred"], float) and sh["cap_bound"]))`——即**当 M2 Cap 未绑定时，`pred` 若为 `float` 会直接触发快照校验失败**！此外，[`03_alert_backtest.py:150`](file:///F:/000_dev/Python/workplace/paint-dss-w5-3/spike_w3/03_alert_backtest.py#L150) 的 M10 G5 门禁要求 `pool_n == hit + bottleneck + no_eta`，若 `hit` 变为小数而 `bottleneck` 仍按硬阈值切分列表，恒等式即刻破裂。
- **建议**：
  - 在 spec §4.1 明确区分**Stage 1/2（仅离线 `predict()` 原型验证）**与**Stage 3（生产全链路接线）**；
  - 若未来进 Stage 3，必须同步定义 `AlertEngine._split_pool`、`dashboard.build_frame_ctx`、`validate_snapshot` 的类型契约（例如：`hit` 累加完后在汇总层 `int(round(hit))` 或允许 `pred` 为 `float`，且 `pool.inproc_n` 保持硬计数在制车数以维持 G5 三分恒等式 `size = inproc_n + bottleneck_n + no_eta_n`）。

### B.2 【阻断】状态键中的 `eff` 在 `predictor.predict()` 循环内并不存在（`v.flag` 是裸 139 位）

- **位置**：
  - [`scratch/b_domain_soft_completion_spec.md`](file:///F:/000_dev/Python/workplace/paint-dss-w5-3/scratch/b_domain_soft_completion_spec.md#L92-L93)（伪代码 `hit += F_s(station, eff, body_type, ...)`）
  - [`spike_w3/predictor.py`](file:///F:/000_dev/Python/workplace/paint-dss-w5-3/spike_w3/predictor.py#L201-L218)（`predict` 循环体）
  - [`spike_w3/stream_pipeline.py`](file:///F:/000_dev/Python/workplace/paint-dss-w5-3/spike_w3/stream_pipeline.py#L64-L83)（`VehicleState` 字段定义）
- **问题**：
  `VehicleState` 仅存储 `v.flag`（裸 139 位）、`v.flag_137`、`v.passed_oven`、`v.loop_exited`，**没有 `.eff` 属性**！在 [`predictor.py:204`](file:///F:/000_dev/Python/workplace/paint-dss-w5-3/spike_w3/predictor.py#L204) 中，`rem_of(v, t, tables, comp_excl)` 在内部调用 `eta_v2.estimate_event_unified` 时通过 `eta_v2.resolve_effective_flag(v.station, v.flag_137, v.flag, v.passed_oven, v.loop_exited)` 临时算出 `eff`，但只返回了 `(eta, used_cohort)`，`predict()` 拿不到 `eff`。如果实现者误把 `v.flag` 当作 `eff` 传给 $F_s$，将直接违反 [`GLOSSARY.md`](file:///F:/000_dev/Python/workplace/paint-dss-w5-3/GLOSSARY.md#L24-L30) 与 C3 同源状态机铁律（出环后 96% 返修车和 45% 黑顶车 raw 139 位残留为 `'1'/'2'`，而真实 `eff='0'`）。
- **建议**：
  在 spec §4.1 与 §4.4 明确写出：`eff` 必须在 `predict()`（及校准脚本）中显式调用 `eta_v2.resolve_effective_flag(v.station, v.flag_137, v.flag, v.passed_oven, v.loop_exited)` 派生，**严禁直接读取 `v.flag`**。

### B.3 【阻断】候选 A（3 分位 CDF）与校准数据定义存在数学范畴错配（二元标签 vs 连续分位数）

- **位置**：
  - [`scratch/b_domain_soft_completion_spec.md`](file:///F:/000_dev/Python/workplace/paint-dss-w5-3/scratch/b_domain_soft_completion_spec.md#L128-L134)（§4.3 候选 A：每状态估计 `p25/p50/p75` 三个剩余时间分位 + `p95` 尾端锚定）
  - [`scratch/b_domain_soft_completion_spec.md`](file:///F:/000_dev/Python/workplace/paint-dss-w5-3/scratch/b_domain_soft_completion_spec.md#L155-L156)（§4.4 样本字段与产出：`per-(state, anchor)` 完工概率矩阵）
  - [`scratch/b_domain_soft_completion_spec.md`](file:///F:/000_dev/Python/workplace/paint-dss-w5-3/scratch/b_domain_soft_completion_spec.md#L165)（§4.5 表结构含 `anchor_h, state_key_json, p25, p50, p75`）
- **问题**：
  spec 在两套完全不同的数学模型之间发生了混写：
  1. **模型一（直接二元频率矩阵）**：在每个 `(state, anchor_h)` 下，统计 `counted` 车中 `exit_by_end == 1` 的比例 $\hat{p}_{s, a} = \frac{1}{n}\sum \text{exit\_by\_end}$。这不需要也不产出 `p25/p50/p75`，但它只能用于离散的 5h/6h/7h/8h 锚点，不能对连续变化的 `budget_seconds`（随 M1 停工和作息掩码变化）插值。
  2. **模型二（连续剩余工时分布 CDF）**：要算某状态 $s$ 的“剩余时间分位数 $p_{25}, p_{50}, p_{75}, p_{95}$”，样本必须有每辆车从锚点时刻 `anchor_ts` 到实际出站时刻 `exit_ts` 的**真实连续耗时** $\tau_i$！但进一步看：
     - `budget_seconds` 的单位是**有效工时秒**（经 `effective_work_seconds` 作息剖面积分折算），而 `exit_ts - anchor_ts` 是**自然流逝日历时间**（含跨班停工、夜半停线、就餐凹陷）。若用自然时间 `exit_ts - anchor_ts` 算 $p_{25}/p_{50}/p_{75}$ 再拿去跟有效工时 `budget_seconds` 插值，**量纲完全错配**！
     - 更严重的是：**仅在 `counted` 车（$\text{rem}/\alpha \le \text{budget}$）子集上算 $\tau_i$ 的分位数存在严重的条件截断偏差（Selection Bias）**——在 8h 锚点（剩余 3.5h），只有 $\text{rem}/\alpha \le 3.5\text{h}$ 的状态/车辆才进入 `counted`；且未在当班下线（或跨多班才下线、甚至 `never_exit` 右删失）的车辆如何计算有效工时 $\tau_i$，spec 完全未定义。
- **建议**：
  必须在 spec §4.3 明确二选一并统一单位：
  - **路径 1（推荐，直接校准残差/比值）**：不对每个状态重新拟合 `exit_ts - anchor_ts` 的绝对分位数（那等于重做一套 `dim_remaining_time` 学表！）。直接利用已有的 `rem_sec`（它本来就是从历史学出的状态耗时估计），定义无量纲裕度比 $r = \frac{\text{budget\_seconds}}{\text{rem\_sec}/\alpha} \ge 1$（或残差 $z = \text{budget\_seconds} - \text{rem\_sec}/\alpha \ge 0$），在 PRE 窗的 `(r, exit_by_end)` 二元观测上用保序回归（Isotonic Regression / 分桶经验频率）或单调 Logistic 拟合 $F(r) = P(\text{exit\_by\_end}=1 \mid r)$。这样既天然对齐 `budget_seconds` 有效工时量纲，又彻底避开右删失与跨班自然时间换算！
  - **路径 2（若坚持算状态绝对耗时分位数）**：必须定义 $\tau_i = \text{effective\_work\_seconds}(\text{anchor\_ts}, \text{exit\_ts}, \text{profile}, \text{nominal})$（将实际下线区间也积分为有效工时秒），明确右删失车（未下线车 $\tau_i = +\infty$）在分位数中的排位规则，并解释为何 `dim_b_soft_completion_param` 既按 `anchor_h` 分键又存与锚点无关的 `p25/p50/p75`。

### B.4 【中危】Level 1 的 `skiddest` 哨兵值与无意义码未定义过滤规则

- **位置**：[`scratch/b_domain_soft_completion_spec.md`](file:///F:/000_dev/Python/workplace/paint-dss-w5-3/scratch/b_domain_soft_completion_spec.md#L113-L120)（§4.2 Level 1 `(station, eff, body_type, code)`，“若 `skiddest` 为空/哨兵，自动回退 Level 2”）
- **问题**：
  代码事实显示，[`stream_pipeline.py:61,82`](file:///F:/000_dev/Python/workplace/paint-dss-w5-3/spike_w3/stream_pipeline.py#L61-L82) 中 `VehicleState.skiddest` 是原始 5 字符（无归一化）。在数据库中，`skiddest` 绝大多数时候是 `00000`、`-----`、空白或当前区段的普通行进目标位码（共 160 个码，随工位每站改写）。若不限定哪些 `code` 允许进入 Level 1，每个 `(station, eff, body_type)` 会被当前工位的默认直行码切碎，或者在哨兵码 `00000`/`-----` 上单独建格。
- **建议**：
  明确哨兵集合（如 `{"", "00000", "-----", "99999"}`），且Pilot 阶段按 §4.2 末句直接固定从 **Level 2 `(station, eff, body_type)`** 起查，不在 Stage 1 引入全厂 160 个 `skiddest` 码的自由分裂。

### B.5 其他一致性核查（均成立 PASS）

- **M1 / 作息 / Cap / `rem=None` 顺序**：`stop_cut` $\to$ `effective_work_seconds` $\to$ `budget_seconds` $\to$ 软计数累加 $\to$ `min(hit, cap_budget)`，`rem=None` 计入 `no_eta` 跳过——与 [`predictor.py:176-233`](file:///F:/000_dev/Python/workplace/paint-dss-w5-3/spike_w3/predictor.py#L176-L233) 完全一致（✅）。
- **G1 零 diff 与默认关**：`DSS_SOFT_COMPLETION_ENABLED=0` 默认关，关闭时走原 `hit += 1` 整数分支，与现网基线 bit 级 0 diff（✅，注：实施时须将该变量写入 `.env.example` 以通过 `tests/test_env_coverage.py`）。
- **红线遵守**：不改 `rem_of` / 单车 ETA、不新建 `v2_*` 学表、不写 `ods/dim/fct/mart/meta`、不消费封存 `dim_remaining_time_by_path`（✅）。

---

## C. 校准与验证设计是否可信？（泄漏、选择偏差、中位槽、过度拟合）

### C.1 值得肯定的设计（PASS 项）

1. **PRE 窗与回放窗严格时间隔离**：PRE 窗 `2026-04-21 ~ 2026-10-09`（剔除首周 7 天池 warmup，早于回放窗 `10-10 ~ 10-18`），配合 `04-21 ~ 09-04` 的 `detect_day_type`/`detect_mid_type` 自学排班，彻底修复了旧方案的回放窗泄漏与 `load_schedule` `KeyError`。
2. **表 vintage 的 in-sample 披露准确**：§4.4 准确区分了主线表 `dim_remaining_time`（`04-14~08-15` in-sample）与 10-22 重训的环内表 `dim_loop_remaining`（`eff=1` 为 `08-22~09-30` in-sample，`eff=2` 为 `04-14~08-15` in-sample），并设置了 `08-16~10-09` 样本外子窗对比，诚实严谨。
3. **同源 `predict` 与 ODS 出口对齐**：用与运行时相同的 `predict` 取 `counted` 车，用 ODS 4 出口 `DISTINCT BODY_ID` 判当班下线，消除了 B 域早期的分子分母错配。

### C.2 潜在统计陷阱与验证漏洞（需补强）

1. **【高风险】单边下调机制在“8 高估 / 3 低估”测试集上的结构性假阳性（方向迎合偏差）**：
   - 法定 11 计门班中，基线在 5h 锚点有 **8 个班高估、3 个班低估**（[`output/多锚点回放分析-法定_20261023.md:66`](file:///F:/000_dev/Python/workplace/paint-dss-w5-3/output/多锚点回放分析-法定_20261023.md#L66)）。
   - 因为单侧软计数（仅对 counted 车乘 $F_s \le 1$）必然下压所有班次的 `pred`，所以**哪怕不用任何状态特征，仅仅给所有 counted 车乘一个全局常数 $\bar{p} = 0.96$（即盲目下调 4%）**，在 11 计门班上也会自动表现为“8 个高估班改善、3 个低估班劣化”，甚至可能让 paired mean $\Delta < 0$ 且 bootstrap CI 全负！
   - **验证漏洞**：spec §4.6 的 A/B 仅对比“Arm A 硬阈值（$p=1$）”与“Arm B 状态条件软计数 $F_s$”。如果 Arm B 胜出，你根本无法区分这是因为“状态条件概率 $F_s$ 识别出了真正不会完工的尾车（辨别力 Discrimination）”，还是仅仅因为“整体把预测往下砍了几个百分点，碰巧迎合了测试集 8:3 的高估偏态（全局偏置 Shift）”！
   - **修复建议**：A/B 验证必须加入一个**零自由度基准臂（Arm A0：全局常数折减 / 仅按剩余预算裕度折减，不区分 station/body_type/code）**，并在车级指标上报告 **Brier Score / Log-Loss / AUC（区分真完工与假阳性车的能力）** 以及 **高估班修复量 vs 低估班反噬量之比**。若复杂状态表 $F_s$ 不能显著击败单参数边界平滑，则证明高维状态键纯属过拟合。

2. **【中风险】跨锚点（5h/6h/7h/8h）的队列选择偏差（Selection Bias）**：
   - 在 5h 锚点（剩余有效工时 $\approx 5.6\text{h}$），`counted` 车覆盖从电泳后段到注蜡前的全车间车辆；而在 8h 锚点（剩余 $\approx 3.0\text{h}$），只有已经走到面漆/报交/注蜡的近端车才满足 $\text{rem}/\alpha \le \text{budget}$。
   - 若将 4 个锚点的样本混在一个池子里拟合与锚点无关的 $F_s(\text{budget})$，那么低 `budget` 区间的样本全部来自晚锚点（8h），高 `budget` 区间的样本全部来自早锚点（5h），这会把**日内时段效应（如收班前赶工 vs 早高峰）**混入 $F_s(\text{budget})$ 的斜率中。
   - **修复建议**：明确校准是按锚点独立拟合 $F_{s, a}$ 还是按裕度比 $r = \text{budget}/(\text{rem}/\alpha)$ 拟合，并检验 5h 单独拟合 vs 4 锚点联合拟合在 5h 法定门上的差异。

3. **【中风险】11 班样本过小与 Bootstrap CI 的自相关问题**：
   - 回放窗仅 11 个计门班（6 天），且相邻日班与中班共享同一在制池（前班未下线的过乐观尾车直接留给后班成为其下线量 $A(t)$，存在显著负自相关）。对 $n=11$ 做简单独立重抽样 bootstrap，95% CI 往往偏窄。
   - 此外，两个异常班（`10-12_day` 低产 201 台、`10-17_mid` 提前停产 260 台）的绝对误差基数极大（28%~40%），任何下调 `pred` 20 台的机制都会在这两个班上产生 $-8\text{pp} \sim -13\text{pp}$ 的巨幅误差下降，从而主导 11 班的“均值差（mean $\Delta$）”！（正如 Claude 审计 §4.1 指出：旧 B 域 11 班均值改善 $-1.92\text{pp}$ 中有 **84% 来自这两个异常班**，稳态 9 班均值仅 $-0.37\text{pp}$）。
   - **修复建议**：预注册 kill 判据与 primary paired metric 必须**以稳态 9 班的配对均值/CI 为核心**（11 班全集并列报告但剔除两异常班对均值 CI 的杠杆劫持），避免机制靠“盲目砍产量碰巧减轻停产班高估”混过验证门。

---

## D. 是否过度设计或欠设计？更简单或更严格的替代方案

### D.1 过度设计之处：在计数层按 `(station, eff, body_type, code)` 重建一套经验耗时分布

1. **物理冗余（与 `dim_remaining_time` 重复建模）**：
   系统已有一套按 `(station, body_type)`（三层回退）学习的主线表 `dim_remaining_time` 和按 `(station, eff, body_type)` 学习的环内表 `dim_loop_remaining`，它们产出了每辆车的点估计 $\text{rem}$。
   为什么硬阈值 $\mathbf{1}\{\text{rem}/\alpha \le \text{budget}\}$ 会在边界出错？因为**点估计 $\text{rem}$ 抹平了该状态剩余耗时的方差/长尾 $\sigma_s$**，而不是因为 $\text{rem}$ 的位置参数（中位数/均值）完全丢失了工位信息！
2. **高维稀疏与自由度膨胀**：
   189 个物理站 $\times 3$ 种 `eff` $\times 8$ 种车型 $\times 4$ 个锚点 $\approx 18,000$ 个潜在状态格；即便退到 Level 2/3，也有数百个状态格、上千个分位参数。在仅有 274 个历史班次（且 `08-16~10-09` 纯样本外仅 ~110 个班次）的数据上拟合上千个分位参数，用来评估仅 11 个测试班次，极易产生**噪声拟合与中位槽跳跃**。
3. **PG 3 张新表（§4.5）在 Stage 1/2 属过度设计**：
   在机制尚未证明能通过 Stage 2 kill 判据之前，完全不需要设计或创建 `dss.dim_b_soft_completion_param` 等 3 张 PG 表（况且本机制覆盖全厂主线车，表名还带 `_b_` 前缀属命名遗留错误）。Stage 1/2 只需内存/本地 JSON 产物即可。

### D.2 欠设计之处：边界对称性与裕度归一化缺失

如 A.1 与 B.3 所述，真正欠设计的是：
1. **未以无量纲裕度（Margin）为核心自变量**：决定一辆车能否在 `budget` 内完工的最强单变量是 **剩余时间裕度** $\Delta t = \text{budget} - \text{rem}/\alpha$（或相对裕度 $r = \frac{\text{budget}}{\text{rem}/\alpha}$）。一辆 $\text{rem}/\alpha = 5.5\text{h}$、$\text{budget} = 5.6\text{h}$ 的车（压线车，$r=1.02$）完工率可能只有 55%；而同一工位在另一班次 $\text{budget} = 6.5\text{h}$ 时（宽裕车，$r=1.18$）完工率可能达 85%。**spec v0.4 在 Pilot 中把 `rem` 从条件中剥离，只查 $F_s(\text{budget})$，反而丢掉了 $\text{rem}/\alpha$ 与 $\text{budget}$ 的相对距离这一最核心信号！**（注：只有当 $F_s(\tau)$ 是真实连续耗时的精确 CDF 且按 $\alpha \cdot \text{budget}$ 查询时才等价，但 `predict` 中 $\alpha$ 缩的是 $\text{rem}$，即 $\text{rem} \le \alpha \cdot \text{budget}$；spec 伪代码 `F_s(station, eff, body_type, budget_seconds)` **甚至漏传了 $\alpha$**，导致在状态 CDF 下 $\alpha$ 只用于门槛判断而未缩放 CDF 的查询横坐标！）
2. **漏传 $\alpha$ 导致的状态 CDF 横坐标失配（数学 Bug）**：
   请看 [`scratch/b_domain_soft_completion_spec.md:92`](file:///F:/000_dev/Python/workplace/paint-dss-w5-3/scratch/b_domain_soft_completion_spec.md#L92)：
   ```python
   elif (rem / alpha) <= budget_seconds:
       hit += F_s(station, eff, body_type, budget_seconds, code=...)
   ```
   如果 $F_s(\tau)$ 是状态 $s$ 在基准流速（$\alpha=1$）下的耗时分布 $P(T_0 \le \tau \mid s)$，那么当产线流速加快为 $\alpha$ 时，单车耗时缩短为 $T = T_0 / \alpha$，在剩余有效工时 $B = \text{budget\_seconds}$ 内完工的条件应当是 $T_0 / \alpha \le B \iff T_0 \le \alpha \cdot B$！
   也就是说，**查询静态耗时 CDF 时横坐标必须是 $\alpha \cdot \text{budget\_seconds}$（或用相对裕度 $r = \frac{\alpha \cdot \text{budget\_seconds}}{\text{rem}}$），而不是裸 `budget_seconds`**！否则当 $\alpha$ 变化时，`elif (rem/alpha) <= budget_seconds` 的准入门槛随 $\alpha$ 移动，但查出来的 $F_s(\text{budget\_seconds})$ 却完全不随 $\alpha$ 变化！

### D.3 更简单、更严格的替代方案（推荐用于 Stage 1 对打）

与其建 5 级回退的高维 `(station, eff, body_type, code)` 分位表，不如在 Stage 1 先测试 **1~2 个参数的“相对裕度校准曲线（Margin Calibration Curve）”**：

- 定义每辆车在锚点的**相对时间裕度**：
  $$m_i = \frac{\alpha \cdot \text{budget\_seconds} - \text{rem}_i}{\text{rem}_i} = \frac{\alpha \cdot \text{budget\_seconds}}{\text{rem}_i} - 1$$
  （硬阈值等价于 $\mathbf{1}\{m_i \ge 0\}$）。
- 在对称缓冲带 $m_i \in [-0.25, +0.50]$（即 $\text{rem}/\alpha \in [0.67 B, 1.25 B]$）内，用 PRE 窗样本拟合单调校准函数 $w(m_i; \text{eff}) = P(\text{exit\_by\_end}=1 \mid m_i, \text{eff})$（可用 10 桶保序回归或 2 参数 Logistic $\sigma(\beta_0 + \beta_1 m_i)$，最多按 `eff ∈ {0, 1, 2}` 或“前段/中段/后段工段”分 3 组，共 6 个参数）：
  - 当 $m_i > +0.50$（深池近端车，预算远大于剩余时间）：$w \approx 1.0$（或经验平台值）；
  - 当 $m_i < -0.25$（远端车）：硬截断 $w = 0.0$（严格保护远端零噪声）；
  - 当 $m_i \in [-0.25, +0.50]$（跨界车）：平滑过渡。
- **为什么这个替代方案更好？**
  1. 它把 `station` 和 `body_type` 的信息留给已经高度打磨的 `rem_of()` 去承担，不在计数层重复建表；
  2. 它天然把 $\alpha$、`budget_seconds` 和 `rem` 统一在一个无量纲变量 $m_i$ 中，修复了 $F_s(\text{budget})$ 漏乘 $\alpha$ 的数学漏洞；
  3. 仅 2~6 个参数，彻底杜绝稀疏格与过拟合，1 天内即可完成 PRE 校准与 11 班 A/B 验证；
  4. 支持双侧缓冲（$m_i \in [-0.25, 0)$ 可救回边界外侧提前完工的低估班车辆），不再是纯单边下压。

---

## E. 新建议：更高 ROI 的方向与 Stage 1 决策

### E.1 全局视角下的 G2 误差归因与 ROI 排序

回顾当前系统的真实处境（据 [`output/多锚点回放分析-法定_20261023.md`](file:///F:/000_dev/Python/workplace/paint-dss-w5-3/output/多锚点回放分析-法定_20261023.md#L33-L76)）：
- **5h 法定门早已达标**：11 班中位 **6.70% $\le 10\%$（PASS）**，稳态 9 班中位仅 **4.57%**（其中 6 个班误差在 $1.8\% \sim 4.6\%$ 之间，已接近物理极限）。
- **真正拉高误差的三大痛点**：
  1. **痛点 ①（最大头）：两个突发异常班**——`10-12_day`（低产 201 台，5h 误差 +27.86%）与 `10-17_mid`（23:08 提前停产 260 台，5h 误差 +39.62%）。如 spec §4.8 正确指出的，它们未被 M1 覆盖，且**任何基于历史稳态分布的 Layer 3 机制（含软完工计数）都不可能解决突发停产/欠产**。这需要 **M1 实时断流/低流速早停感知** 或 **第四层 Pace-to-Plan（按计划目标/实时产出比封顶）**。
  2. **痛点 ②（次大头）：6h 锚点 $\alpha$ 放大谷（10.06%）与 W 形振荡**——`10-16_day` 在 5h 误差仅 2.24%，到 6h 因 $\alpha$ 跳升至 1.231 把 `rem` 缩水 19%，导致大量远端车跨过边界，`pred` 从 503 暴涨到 567（+64 台，误差飙至 15.24%）。这是 **$\alpha$ 在边界处的乘数杠杆效应**（$\alpha$ 变大 10% 不仅说明前面出车快，还把池内边界处几十台车的 `rem/alpha` 一次性推过阈值）。
  3. **痛点 ③：主线尾车硬阈值离散跳变（1,187 辆过乐观车）**——软完工计数（尤其是针对相对裕度 $m_i$ 的平滑）确实能缓解痛点 ② 和 ③ 的边界跳变，因为当 $\alpha$ 从 1.11 跳到 1.23 时，刚跨过边界的车如果只拿到 $w(m_i) \approx 0.3 \sim 0.5$ 的软权重，而不是硬 `+1`，就能直接把 `10-16_day` 6h 的 +64 台虚增削掉一半！

### E.2 应该先做 / 不做 Stage 1？

**建议：不要按当前 spec v0.4 原样启动“2–4 周的高维状态 3 分位矩阵 Stage 1”；改为先做 1–2 天的“Stage 1-Lite（相对裕度平滑 + 单侧 vs 双侧缓冲带消融 Spike）”。**

具体理由与路径：
1. **先修 spec 的 4 个硬漏洞**（B.1 在线双轨/快照类型、B.2 `eff` 状态机调用、B.3 二元标签 vs 连续分位量纲错配、D.2 $F_s$ 漏乘 $\alpha$）。
2. **用 Stage 1-Lite 快速探底天花板**：
   在复用的 PRE 窗 1,092 个快照上，直接对比三个极简模型：
   - `M0`：全局常数折减（0 自由度基线，检验是否只是迎合 8:3 偏态）；
   - `M1`：单变量相对裕度平滑 $w\!\left(\frac{\alpha \cdot \text{budget}}{\text{rem}}\right)$（区分仅 counted 单侧 vs $[0.8B, 1.2B]$ 双侧缓冲带）；
   - `M2`：spec 的 `(station, eff, body_type)` 状态条件矩阵。
   如果 `M1`（几行代码、零稀疏格）在 5h/6h 上的稳态 9 班 paired CI 已经与 `M2` 持平甚至更稳，就根本不需要维护上千格的 `station × eff × body_type × code` 分位表和 3 张 PG 表。
3. **并行推进真正高 ROI 的方向**：
   - **A-lite（进环码喂 `alert_engine` 缺口预警）**：零 G2 风险，直接兑现 B 域前期测量资产的业务价值；
   - **$\alpha$ 边界杠杆阻尼 / 第四层 Pace-to-Plan**：针对 6h 10.06% 尖峰与异常班高估。

---

## F. 总体判定与 Top 3 可执行建议

### F.1 总体判定

**【需修订（REVISE BEFORE STAGE 1）】**

- **机制定性**：将硬阈值 0/1 计数平滑化的方向正确，且把范围从 B 域 8 码扩展到全池在制车切中了 1,167 辆主线过乐观尾车的要害；但 spec v0.4 目前写成“仅对 `counted` 车查与 $\alpha$ 无关的 $F_s(\text{budget})$ 3 分位插值”，在数学上退化为**单边向下折减**且存在**量纲/$\alpha$ 失配**，在工程上与 `dashboard`/`alert_engine` 双轨计数及快照 `int` 门禁冲突。
- **准入条件**：完成下列 Top 3 修订后，以轻量级 Stage 1-Lite 启动离线校准。

---

### F.2 Top 3 可执行修改建议（位置 + 问题 + 建议）

#### 建议 1：修复校准模型与 $\alpha$ / 有效工时的数学错配，改用“无量纲相对裕度 $r = \frac{\alpha \cdot \text{budget}}{\text{rem}}$”并增设双侧缓冲带对比
- **位置**：[`scratch/b_domain_soft_completion_spec.md`](file:///F:/000_dev/Python/workplace/paint-dss-w5-3/scratch/b_domain_soft_completion_spec.md#L91-L98)（§4.1 伪代码）与 [`§4.3 (Lines 127-142)`](file:///F:/000_dev/Python/workplace/paint-dss-w5-3/scratch/b_domain_soft_completion_spec.md#L127-L142)
- **问题**：
  1. §4.1 伪代码 `F_s(station, eff, body_type, budget_seconds)` 未将 `alpha` 传入 $F_s$（准入用 `rem/alpha <= budget`，查询却用裸 `budget`），且把 `(station, eff, body_type)` 的耗时点估计 `rem` 丢在一边不用；
  2. §4.3 候选 A 要求算状态剩余时间的 `p25/p50/p75/p95`，但校准样本只有二元标签 `exit_by_end` 和自然时间 `exit_ts`，没有单车有效工时连续值，且在 `counted` 子集上算分位数有截断偏差；
  3. 仅对 `rem/alpha <= budget` 赋 $F_s \le 1$ 恒有 $\text{pred}_{\text{soft}} \le \text{pred}_{\text{hard}}$，100% 恶化所有低估班。
- **建议**：
  - 将基础校准自变量定义为无量纲裕度比 $r = \frac{\alpha \cdot \text{budget\_seconds}}{\text{rem\_sec}}$（或标准化裕度 $z = \frac{\text{budget\_seconds} - \text{rem\_sec}/\alpha}{\sigma_s}$），在 PRE 窗直接用二元结果 `exit_by_end ∈ {0,1}` 拟合单调概率函数 $P(\text{exit\_by\_end}=1 \mid r, s)$（保序分桶或 Logistic），彻底消除自然时间 vs 有效工时的量纲冲突与右删失分位数难题；
  - 在 Stage 1 同时对比 **方案 D1（仅 counted 车 $r \ge 1.0$ 单侧折减）** 与 **方案 D2（双侧边界缓冲带 $r \in [0.8, 1.3]$ 软概率、$r < 0.8$ 硬截断为 0、$r > 1.3$ 锚定为高置信平台）**，用数据检验双侧平滑是否能减少 3 个低估班的反噬。

#### 建议 2：补齐代码契约（显式派生 `eff`、明确离线/在线双轨接缝与快照 `int` 门禁）
- **位置**：[`scratch/b_domain_soft_completion_spec.md`](file:///F:/000_dev/Python/workplace/paint-dss-w5-3/scratch/b_domain_soft_completion_spec.md#L66-L106)（§4.1 运行时改动）与 [`§4.5 (Lines 158-177)`](file:///F:/000_dev/Python/workplace/paint-dss-w5-3/scratch/b_domain_soft_completion_spec.md#L158-L177)
- **问题**：
  1. `VehicleState` 无 `.eff` 字段（只有裸 `v.flag`），直接传 `v.flag` 会破坏 C3 同源状态机纪律；
  2. 在线主循环 `dashboard.build_frame_ctx` 与 `AlertEngine._split_pool` 不走 `predictor.predict()`，且 `dashboard.validate_snapshot` 强制未绑 Cap 时 `pred` 必为 `int`、`pool.inproc_n` 必为 `int`；
  3. 可选 PG 表名 `dss.dim_b_soft_completion_param` 仍带 `_b_` 域前缀，与全车间通用机制定位不符。
- **建议**：
  - 在 §4.1 伪代码中显式加入 `eff = eta_v2.resolve_effective_flag(v.station, v.flag_137, v.flag, v.passed_oven, v.loop_exited)`；
  - 明确 Stage 1/2 仅在离线 `predictor.predict()` 实验，不建 PG 表（删去或延后 §4.5，表名去 `_b_` 改为 `dim_soft_completion_param`）；并写明若进入 Stage 3 生产接线，须在汇总层对 `hit` 做 `int(round(hit))`（或同步改造 `AlertEngine._split_pool`、`dashboard.build_frame_ctx` 与 `validate_snapshot`），且將 `DSS_SOFT_COMPLETION_ENABLED=0` 登记至 `.env.example`。

#### 建议 3：收紧 Stage 1/2 验证门（加入“零自由度全局折减基线”对打 + 稳态 9 班 Paired CI 主判据）
- **位置**：[`scratch/b_domain_soft_completion_spec.md`](file:///F:/000_dev/Python/workplace/paint-dss-w5-3/scratch/b_domain_soft_completion_spec.md#L179-L193)（§4.6 A/B 与验证门）与 [`§5 (Lines 225-235)`](file:///F:/000_dev/Python/workplace/paint-dss-w5-3/scratch/b_domain_soft_completion_spec.md#L225-L235)
- **问题**：
  1. 11 计门班为 8 高估 / 3 低估，且含 2 个极端低产/停产异常班（`10-12_day`、`10-17_mid`），任何单边下压 `pred` 的机制都会天然改善 8 个高估班并被两异常班拉大 11 班均值改善（旧 B 域 84% 均值改善来自两异常班）；
  2. 直接上 2–4 周的高维 `(station, eff, body_type, code)` 矩阵周期过长，缺乏低复杂度对照基线。
- **建议**：
  - 将 Stage 1 压缩为 1–2 天的 **Stage 1-Lite 消融对打**：要求复杂状态表 $F_s$ 不仅要击败硬阈值 Arm A，还必须在车级 Brier Score 和班次级误差上击败 **Arm A0（全局常数折减 $\bar{p}$）** 与 **Arm B0（仅按相对裕度 $r$ 折减、不拆工位/车型的 2 参数平滑）**——若高维状态表不能击败 2 参数裕度平滑，直接砍掉 5 级状态回退表；
  - 在 §4.6 kill 判据中明确：**5h CI 判据必须同时在“全 11 班”与“稳态 9 班（剔除 10-12_day / 10-17_mid）”上评估**，严禁靠两个停产异常班的误差缩减来宣称机制有效。

---

## 附：关键代码与文档证据索引

- **硬阈值计数与单消费点**：[`spike_w3/predictor.py:201-233`](file:///F:/000_dev/Python/workplace/paint-dss-w5-3/spike_w3/predictor.py#L201-L233)
- **`rem_of` 与 `resolve_effective_flag` 状态机**：[`spike_w3/predictor.py:30-72`](file:///F:/000_dev/Python/workplace/paint-dss-w5-3/spike_w3/predictor.py#L30-L72)、[`spike_w2/eta_v2.py:293-334`](file:///F:/000_dev/Python/workplace/paint-dss-w5-3/spike_w2/eta_v2.py#L293-L334)
- **`VehicleState` 结构（含 `flag` 原值与 `skiddest`，无 `eff`）**：[`spike_w3/stream_pipeline.py:64-83`](file:///F:/000_dev/Python/workplace/paint-dss-w5-3/spike_w3/stream_pipeline.py#L64-L83)
- **在线主循环双轨计数与快照 `int` 校验**：[`spike_w3/dashboard.py:174-205`](file:///F:/000_dev/Python/workplace/paint-dss-w5-3/spike_w3/dashboard.py#L174-L205)、[`spike_w3/dashboard.py:883-936`](file:///F:/000_dev/Python/workplace/paint-dss-w5-3/spike_w3/dashboard.py#L883-L936)、[`spike_w3/alert_engine.py:160-177`](file:///F:/000_dev/Python/workplace/paint-dss-w5-3/spike_w3/alert_engine.py#L160-L177)、[`spike_w3/03_alert_backtest.py:146-152`](file:///F:/000_dev/Python/workplace/paint-dss-w5-3/spike_w3/03_alert_backtest.py#L146-L152)
- **M6 在线验收读取快照契约**：[`spike_w3/04_m5_acceptance.py:64-89`](file:///F:/000_dev/Python/workplace/paint-dss-w5-3/spike_w3/04_m5_acceptance.py#L64-L89)
- **法定 G2 协议与 M10 纪律**：[`docs/27-W5第三层开发阶段与执行计划蓝图.md:35-46`](file:///F:/000_dev/Python/workplace/paint-dss-w5-3/docs/27-W5第三层开发阶段与执行计划蓝图.md#L35-L46)、[`docs/27:135-146`](file:///F:/000_dev/Python/workplace/paint-dss-w5-3/docs/27-W5第三层开发阶段与执行计划蓝图.md#L135-L146)
- **学表版本与 2026-10-22 分环窗重训事实**：[`docs/learn_version_log.md:38-54`](file:///F:/000_dev/Python/workplace/paint-dss-w5-3/docs/learn_version_log.md#L38-L54)
- **多锚点误差分布与异常班/低估班事实**：[`output/多锚点回放分析-法定_20261023.md:33-90`](file:///F:/000_dev/Python/workplace/paint-dss-w5-3/output/多锚点回放分析-法定_20261023.md#L33-L90)
- **B 域前瞻优化独立审计（中位槽、单边折扣结构性后果）**：[`output/B域前瞻优化-独立审计_claude_20261024.md:221-261`](file:///F:/000_dev/Python/workplace/paint-dss-w5-3/output/B域前瞻优化-独立审计_claude_20261024.md#L221-L261)

---

# v0.5 复验（softcount_agy，2026-10-25）

> **复验对象**：[`scratch/b_domain_soft_completion_spec.md`](file:///F:/000_dev/Python/workplace/paint-dss-w5-3/scratch/b_domain_soft_completion_spec.md) v0.5（2026-10-25）  
> **复验性质**：独立只读复验。全程未修改代码、文档、学表、BM 笔记或被审 spec；未执行 `git commit`/`merge`；仅更新本评审报告。

## 0. v0.5 复验结论速览

| 复验维度 | 判定 | 核心结论（一句话） |
|:--|:--:|:--|
| **A. 双侧裕度带 `r=α·budget/rem`** | **PASS（完全闭合）** | 用双侧过渡带 $r \in (r_{\text{lo}}, r_{\text{hi}})$ 替代单侧 `counted-only` 折减，彻底打破 $\text{pred}_{\text{soft}} \le \text{pred}_{\text{hard}}$ 的单边锁死；$\alpha$ 纳入横坐标、带外硬 $0/1$、显式派生 `eff` 均严密成立。 |
| **B. 二元校准 `P(exit\|r,group)`** | **PASS（完全闭合）** | 放弃 3 分位连续耗时 CDF，直接对 PRE 窗全池 `rem is not None` 车的二元 `exit_by_end` 拟合保序/Logistic，彻底消除自然时间 vs 有效工时量纲冲突、右删失及 `counted` 截断选择偏差。 |
| **C. A0/B0/B1 对打与验证门** | **PASS（带 1 处微瑕）** | A0（全局常数）、B0（纯裕度 2 参数）、B1（裕度+`eff`/段）阶梯消融 + 稳态 9 班 paired CI + Brier/AUC 足以排除“8:3 偏态迎合假阳性”（微瑕：v0.5 误删了 v0.4 的 $\alpha=\text{off}$ 消融行，建议顺手补回）。 |
| **D. 代码契约与 Stage 切分** | **PASS（完全闭合）** | 明确 Stage 1/2 仅在离线 `predict()` 验证、不建 PG 表、不碰高维状态表與 `skiddest`，Stage 3 另立任务解决 `dashboard`/`AlertEngine`/`validate_snapshot`/`gate_g5` 双轨契约，工程边界极其干净。 |
| **E. 范围与 ROI 优先级** | **PASS（合理）** | 将原 2–4 周重型工程压缩为 1–2 天 Stage 1-Lite 探底实验，与 A-lite（预警）、异常班/M1/第四层、$\alpha$ 阻尼并行推进，ROI 极高且无沉没成本风险。 |
| **F. 总体判定** | **可启动 Stage 1-Lite（PASS TO STAGE 1-LITE）** | v0.4 的 4 项阻断问题已 100% 闭合，无任何阻断 Stage 1-Lite 的缺陷；附 3 条非阻断实现细节防护建议。 |

---

## 1. 逐项复验（A – E）

### A. 双侧裕度带 `r = α·budget/rem` 是否真正解决单侧折减？口径是否成立？

- **判定**：**PASS（完全闭合）**
- **核验事实**：
  1. **打破单边下调锁死**：[`scratch/b_domain_soft_completion_spec.md:33-37,79-95`](file:///F:/000_dev/Python/workplace/paint-dss-w5-3/scratch/b_domain_soft_completion_spec.md#L33-L37) 将判定变量定义为无量纲相对裕度 $r = \frac{\alpha \cdot \text{budget\_seconds}}{\text{rem\_sec}}$（原硬阈值等价于 $r \ge 1.0$）。在过渡带 $(r_{\text{lo}}, r_{\text{hi}})$（初值 $0.8 \sim 1.3$）内：
     - $r \in [1.0, r_{\text{hi}})$ 的压线车获得 $w(r) < 1.0$（折减过乐观）；
     - $r \in (r_{\text{lo}}, 1.0)$ 的边界外近端车获得 $w(r) > 0.0$（救回提前完工车，使低估班有可能向上修正）；
     - $r \le r_{\text{lo}}$ 硬截断为 $0.0$（彻底阻断远端几百辆在制车的尾部噪声累加），$r \ge r_{\text{hi}}$ 硬截断为 $1.0$。
  2. **修复 $\alpha$ 横坐标漏乘**：$r$ 将 $\alpha$、有效工时预算 `budget_seconds`（含 M1 `stop_cut` 与 Phase 4 作息掩码）及 `rem_sec` 统一到同一无量纲标尺，完全对齐 `predictor.py:208` 的物理语义。
  3. **显式 `eff` 派生**：[`spec:61,84-85,110`](file:///F:/000_dev/Python/workplace/paint-dss-w5-3/scratch/b_domain_soft_completion_spec.md#L84-L85) 明文规定调用 `eta_v2.resolve_effective_flag(car.station, car.flag_137, car.flag, car.passed_oven, car.loop_exited)`，严禁裸读 `car.flag`，守住 C3 同源状态机铁律。

### B. 二元校准 `P(exit | r, group)` 是否可执行？表 vintage、右删失與选择偏差是否处理？

- **判定**：**PASS（完全闭合）**
- **核验事实**：
  1. **消除量纲冲突与右删失**：[`spec:112-121`](file:///F:/000_dev/Python/workplace/paint-dss-w5-3/scratch/b_domain_soft_completion_spec.md#L112-L121) 废除了 v0.4 的 `p25/p50/p75/p95` 绝对耗时分位数，改为直接对二元观测 `exit_by_end ∈ {0, 1}` 拟合单调函数 $w(r, \text{group}) = P(\text{exit\_by\_end}=1 \mid r, \text{group})$（10 桶保序回归或 2 参数 Logistic）。因自变量 $r$ 在锚点当刻完全已知、因变量 `exit_by_end` 在班末完全已知（0 或 1），**不再需要计算跨班自然流逝时间 `exit_ts - anchor_ts`，从根源上消除了有效工时积分换算与 `never_exit` 右删失难题**。
  2. **消除 `counted` 截断选择偏差**：[`spec:114,127`](file:///F:/000_dev/Python/workplace/paint-dss-w5-3/scratch/b_domain_soft_completion_spec.md#L114) 明确规定校准样本取 PRE 窗**所有 `rem is not None` 的在制产品车**（而非仅 `counted` 车），完整覆盖 $r < 1$ 与 $r \ge 1$ 两侧人群，采样分母与应用人群 100% 咬合。
  3. **表 vintage 与样本外对比完备**：[`spec:128-133`](file:///F:/000_dev/Python/workplace/paint-dss-w5-3/scratch/b_domain_soft_completion_spec.md#L128-L133) 准确标注了 `dim_remaining_time`（`04-14~08-15`）与 `dim_loop_remaining`（`eff=1` `08-22~09-30`、`eff=2` `04-14~08-15`）的 in-sample 区间，并要求对比 PRE 全窗（`04-21~10-09`）与样本外子窗（`08-16~10-09`）的 $w(r)$ 曲线陡度。

### C. A0/B0/B1/M2 对打、Brier/AUC、稳态 9 班 paired CI 与 kill 判据是否充分？

- **判定**：**PASS（带 1 处非阻断微瑕）**
- **核验事实**：
  1. **阶梯对打彻底堵死过拟合与假阳性**：[`spec:153-177`](file:///F:/000_dev/Python/workplace/paint-dss-w5-3/scratch/b_domain_soft_completion_spec.md#L153-L177) 设立了 `A`（硬阈值）、`A0`（全局常数折减）、`B0`（2 参数纯裕度 $w(r)$）、`B1`（裕度 + `eff`/工段，3–6 参数）四臂同场对打，并规定若 `B0 ≈ A0` 则停止、若 `B1 ≈ B0` 则砍掉分组只留 2 参数 `B0`。
  2. **稳态 9 班作为 Primary Paired Metric**：明确以稳态 9 班（剔除 `10-12_day` 低产与 `10-17_mid` 提前停产两异常班）的配对均值差与 bootstrap 95% CI 为核心判据，辅以车级 Brier Score / Log-Loss / AUC 与高估班修复 vs 低估班反噬比，彻底防止机制靠“两异常班大基数缩减”或“8:3 高估偏态盲砍”混过关。
  3. **【非阻断微瑕】$\alpha=\text{off}$ 敏感性消融在 v0.5 正文中遗落**：v0.4 §4.6 原有按 `docs/27 M10` 要求输出 $\alpha=\text{off}$ 敏感性诊断（在 $\alpha=1.0$ 下检验 $r = \text{budget}/\text{rem}$ 是否仍有独立正收益），v0.5 精简重写 §4.6 时未保留该句（见下方修改点 2）。

### D. Stage 1/2 只离线、Stage 3 另立任务及延后 PG 表/状态表是否合理？

- **判定**：**PASS（完全闭合）**
- **核验事实**：
  [`spec:135-150,185`](file:///F:/000_dev/Python/workplace/paint-dss-w5-3/scratch/b_domain_soft_completion_spec.md#L135-L150) 完整吸纳了代码契约审查结论：明确承认在线 `dashboard.build_frame_ctx` / `AlertEngine._split_pool` / `validate_snapshot` / `gate_g5` 与 `predictor.predict` 的双轨事实；将 Stage 1-Lite 严格限定在离线 `predict()`，不建任何 PG 表、不引入 `_b_` 错误前缀、不展开 5 级状态回退与 160 个 `skiddest` 码。这把试错成本从数周降到了 1–2 天。

### E. 5h 已 PASS 前提下，Stage 1-Lite（1–2 天）是否值得先做？并列优先级是否合理？

- **判定**：**PASS（高度合理）**
- **核验事实**：
  1–2 天的 Stage 1-Lite 只需在已有 PRE 窗快照管线上跑一次带 `rem_sec` 的特征落盘与 1D 保序/Logistic 拟合，工程成本极低，却能直接给出“软化硬阈值到底能不能解决 1,167 辆主线尾车过乐观 & 6h $\alpha$ 跳变放大”的定量终局答案。同时 [`spec:188-196`](file:///F:/000_dev/Python/workplace/paint-dss-w5-3/scratch/b_domain_soft_completion_spec.md#L188-L196) 明确不靠软计数掩盖两异常班，保持与 A-lite（缺口预警）、M1/M3/第四层 Pace-to-Plan 并行，定位清醒。

---

## 2. 总体判定与 Top 3 剩余非阻断修改点（实现防护）

### 总体判定：【可启动 Stage 1-Lite（PASS TO STAGE 1-LITE）】

> **结论说明**：`scratch/b_domain_soft_completion_spec.md` v0.5 已全面、准确地闭合了 v0.4 评审指出的全部 4 项阻断问题（单侧折减锁死 $\to$ 双侧裕度带、3 分位量纲/右删失错配 $\to$ 二元直接校准、漏乘 $\alpha$ 与缺 `eff` $\to$ 显式 `resolve_effective_flag` 与 $r=\alpha\cdot\text{budget}/\text{rem}$、生产双轨冲突与缺乏零自由度基线 $\to$ 离线 Stage 1-Lite + A0/B0/B1 阶梯对打）。**当前无任何阻断项，准予直接启动 Stage 1-Lite 离线校准与对打实验。**

---

### Top 3 剩余修改点（Non-blocking，在 Stage 1-Lite 脚本实现时顺手落实即可）

#### 1. 除零与零预算边界防护（`rem <= 0` 与 `budget_seconds == 0`）
- **位置**：[`scratch/b_domain_soft_completion_spec.md:79-92`](file:///F:/000_dev/Python/workplace/paint-dss-w5-3/scratch/b_domain_soft_completion_spec.md#L79-L92)（§4.1 伪代码 `r = alpha * budget_seconds / rem`）
- **问题**：
  1. 当 `rem <= 0`（理论上学表正数，但防御性编程需防 `0.0`）时会触发 `ZeroDivisionError`；
  2. 当 `budget_seconds <= 0`（如 $t \ge \text{stop\_cut}$ 无剩余有效工时）且 `rem == 0` 时，$0/0$ 未定义；而在原硬阈值 `(rem / alpha) <= budget_seconds` 下，当 `budget_seconds == 0` 且 `rem > 0` 时条件为 `False`（不计入 `hit`）。
- **建议**：在实现 `r` 计算前加一行守卫：若 `budget_seconds <= 0` 直接 `hit += 0.0`（与 [`predictor.py:150`](file:///F:/000_dev/Python/workplace/paint-dss-w5-3/spike_w3/predictor.py#L150)「$t \ge \text{stop\_cut}$ 无剩余工时 $\to$ 预算 0 $\to \text{pred} = a$」契约严格一致）；若 `rem <= 0` 则视作 `r = +inf`（即 `hit += 1.0`）。

#### 2. 补回 $\alpha=\text{off}$ 稳健性消融诊断（对齐 `docs/27 M10`）
- **位置**：[`scratch/b_domain_soft_completion_spec.md:151-178`](file:///F:/000_dev/Python/workplace/paint-dss-w5-3/scratch/b_domain_soft_completion_spec.md#L151-L178)（§4.6 A/B 与验证门）
- **问题**：v0.4 §4.6 第 190 行包含按 `docs/27 M10` 要求的 $\alpha=\text{off}$ 敏感性消融，v0.5 重写 §4.6 时将该条漏掉了。因为 $r = \alpha \cdot \text{budget}/\text{rem}$ 强耦合了动态 $\alpha$，需要在报告中确认当 $\alpha \equiv 1.0$（即 $\alpha=\text{off}$）时，$r = \text{budget}/\text{rem}$ 的校准是否依然穩健、不产生反向退化。
- **建议**：在 Stage 1-Lite 报告中顺手输出一组 $\alpha=\text{off}$ 下的 A vs B0/B1 对照行（仅作稳健性诊断，不作 kill 门）。

#### 3. 明确 Arm A0 的 `p_const` 估计口径与双侧边界单调拼接规则
- **位置**：[`scratch/b_domain_soft_completion_spec.md:63,115-118,158`](file:///F:/000_dev/Python/workplace/paint-dss-w5-3/scratch/b_domain_soft_completion_spec.md#L115-L118)（§3 `A0` 定义与 §4.3 保序/Logistic 带外拼接）
- **问题**：
  1. `A0` 定义为 `hit_A0 = hit_hard * p_const`（`p_const` 在 PRE 估计），需明确 `p_const` 是 PRE 窗 5h 锚点所有 `counted` 车（$r \ge 1$）的总体经验完工率 $\frac{\sum \mathbf{1}\{r \ge 1, \text{exit}=1\}}{\sum \mathbf{1}\{r \ge 1\}}$（這樣 `A0` 在 PRE 窗对 `counted` 车是总体无偏的）；
  2. 在 §4.3 中，带内 $r \in (r_{\text{lo}}, r_{\text{hi}})$ 用保序回归或 Logistic 拟合 $w(r) \in [0, 1]$，而带外硬设为 $0.0$（$r \le r_{\text{lo}}$）与 $1.0$（$r \ge r_{\text{hi}}$）。需注意：在 $r = 1.3$ 处，主线车经验完工率可能只有 $\approx 0.88 \sim 0.92$（因为即便裕度充足，仍有少量车在途中突发进环或滞留），若 $r = 1.29$ 处 $w(1.29) = 0.88$、而 $r = 1.30$ 处硬跳变到 $1.0$，会产生一个小阶跃（虽然仍是单调递增的）。
- **建议**：在 Stage 1-Lite 校准报告的可靠性曲线（Reliability Diagram）中，同时绘出 $r \in [0.5, 2.5]$ 全区间的分桶经验完工率，观察经验曲线在 $r = 1.3$ 处是否已趋近 $1.0$（或平台值 $p_{\text{max}}$），据此检验硬截断 $1.0$ vs 平台值 $p_{\text{max}}$ 的差异。

