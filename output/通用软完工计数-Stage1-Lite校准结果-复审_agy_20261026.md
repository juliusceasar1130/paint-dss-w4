# 通用软完工计数 Stage 1-Lite 校准结果 — 独立复审报告（agy）

> **复审对象**：Stage 1-Lite 软完工计数校准结果（任务书 [`scratch/review_brief_softcount_stage1.md`](file:///F:/000_dev/Python/workplace/paint-dss-softcount/scratch/review_brief_softcount_stage1.md)、校准脚本 [`scratch/softcount_calibrate_v3.py`](file:///F:/000_dev/Python/workplace/paint-dss-softcount/scratch/softcount_calibrate_v3.py)、日志 [`scratch/softcount_calibrate_v3.log`](file:///F:/000_dev/Python/workplace/paint-dss-softcount/scratch/softcount_calibrate_v3.log) 及 6 个分月样本 JSON）  
> **设计基准**：[`docs/29-通用软完工计数相对裕度校准-Stage1-Lite提案.md`](file:///F:/000_dev/Python/workplace/paint-dss-w5-3/docs/29-通用软完工计数相对裕度校准-Stage1-Lite提案.md)（v0.6 / v0.7）  
> **复审人**：`agy`（独立复审，只读）  
> **日期**：2026-10-26  
> **红线遵守**：全程只读复审；未修改任何代码、文档、学表或 Basic Memory 笔记；未执行 `git commit`/`merge`。

---

## 0. 总体复审结论速览

| 审核维度 | 判定 | 核心结论（一句话） |
|:--|:--:|:--|
| **① 方法正确性（对齐 `docs/29`）** | **FAIL（5 处严重偏离 spec）** | `eff` 派生与 ODS 4 出口标签正确（PASS），但存在 5 处阻断级偏离：(1) 排班加载异常被静默吞掉导致全窗 172 天 100% 强制设为 `("8","8")`（日班错配 89.5%、中班错配 95.9%，且把 71 个停产休班当正常班采样）；(2) `anchor_ts = end_epoch - 5h` 算术恒等导致全部 226,590 条样本 `budget` 恒为 `18000.0s`（未接入 M1 `stop_cut` 与 Phase 4 作息掩码 `effective_work_seconds`）；(3) 保序回归未在过渡带 `(0.8, 1.3)` 内独立分桶，而是对全集取累积上尾 `r >= 0.95*b`；(4) `B0` 在 `r >= 1.3` 硬设 `P_MAX = 1.0` 而 `A0` 设 `p_const = 0.4259`，未按 §4.4 评估经验平台值 `p_max`；(5) 未输出全集 `B1` 及稳态 9 班 / 11 班 G2 配对指标。 |
| **② Kill 判据触发与结果解读** | **结论方向正确（应 Kill），但归因需纠偏** | `v3` 中 `B0 (0.1164)` 劣于 `A0 (0.0799)` **100% 源于 `r >= 1.3` 区间（30,404 样本）`B0` 硬设 `P_MAX=1.0` 而 `A0` 设 `0.4259` 的不对称惩罚**；在过渡带 `(0.8, 1.3)` 内 `B0` 实际上优于 `A0`，对齐经验平台 `p_max=0.4571` 后 `B0 (0.0762)` 亦优于 `A0 (0.0799)`。此外，`B1_eff1` 的低 Brier（`0.0465`）与高 Acc（`0.9517`）**不是因为样本量不足（`n=29,797` 很大）或模型优秀**，而是**基率混淆（Simpson 悖论）**——`eff=1` 子集阳性基率仅 `4.94%`（全 0 预测也能得 `Brier=0.0494, Acc=0.9506`）。但即便修复全部脚本缺陷，在 KW42 稳态 9 班上 `B0` 的配对均值改善 CI 仍跨越 0（`[-2.95pp, +0.18pp]`），且样本外 `B1 ≈ B0`，**最终触发 Kill 停止的裁定完全成立**。 |
| **③ 校准脚本可复现性** | **部分可复现（存盘 JSON 可精准复现，但分月切块有边界漏班）** | 读取存盘 JSON 可 bit 级复现日志数字；但重跑回放时，`CHUNKS` 边界设为 `d1 04:00` 且下一段从 `d1+1 00:00` 开始，导致每月 20 日（`05-20`/`06-20`/`07-20`/`08-20`/`09-20`）的日班与中班共 **11 个班次（6,683 条样本）在分段接缝处永久丢失**（`v1` 全窗为 342 班 233,273 样本，`v3` 仅 331 班 226,590 样本），且每月冷启动重置了池与 `AlphaTracker`。 |
| **④ 结论合理性（「`w(r)` 无额外价值，A0 更优」）** | **前半句成立，后半句（A0 更优）不成立且有致命风险** | **「`w(r)` 曲线无额外工程价值」成立**：双侧过渡带 `(0.8, 1.3)` 内下侧救回（`+14.9` 台/班）与上侧折减（`-12.6 ~ -19.7` 台/班）在班次汇总层近似正负相消，净效不足 `1%~1.5%`；**但「A0 全局常数更优」绝不成立**：`p_const=0.4259` 是由 120h 池内滞留死车（`stale=True`，占 `r>=1` 的 37%、完工率仅 2.5%）与排班/预算错配共同拉低的车级假象；在班次层原系统靠“`r>=1` 滞留死车假阳性”与“`r<=0.8` 快速车假阴性 + 锚点后新进车”宏观对冲才维持 G2=6.70%，若只乘 `A0 (0.4259)` 会打破对冲，使 KW42 11 班 G2 中位误差从 **6.70%（PASS）暴增至 27.39%（灾难性 FAIL）**。 |
| **⑤ 下一步建议** | **建议：① 立即封存软完工计数（Stage 1-Lite 归档为负结果）** | **严禁启用 `A0`（全局常数折减）**，**亦无需继续细化 `w(r)` 曲线或进入 Stage 2/3**；保持 `DSS_SOFT_COMPLETION_ENABLED=0`（默认关，G1 零 diff），将研发资源转向真正高 ROI 的方向（A-lite 进环码喂缺口预警、突发停产异常班实时早停感知/第四层 Pace-to-Plan、6h $\alpha$ 边界杠杆阻尼）。 |

---

## 1. 逐项审核详情（位置 + 正确值 + 证据）

### ① 方法正确性审核（对照 `docs/29` v0.6 / v0.7）

| 子项 | `docs/29` 规范要求 | `softcount_calibrate_v3.py` 实际实现 | 判定 |
|:--|:--|:--|:--:|
| **1.1 排班与窗口（§4.1）** | PRE `04-21~10-09`；`09-05~10-09` 用 `plan_inbox`，`04-21~09-04` 用 `detect_day_type`/`detect_mid_type` 自学 | `sr.load_schedule(plan_files, 04-21, 10-09)` 在首日 `04-21` 抛 `KeyError` 被 `except: pass` 吞掉，`schedule` 变空字典，随后全窗 172 天 **100% 强制设为 `("8", "8")`** | **FAIL** |
| **1.2 五件套与 `budget`（§3.1）** | 用与运行时相同的 `predict` 取 `budget_seconds`（含 M1 `stop_cut` 与作息掩码 `effective_work_seconds`），$r = \alpha \cdot \text{budget\_seconds} / \text{rem\_sec}$ | `run_rolling` 传了 `hourly_profile=None`（未开作息掩码），且采样未读 `stop_cut`，而是写死 `anchor_ts = end_epoch - 5h; budget = end_epoch - anchor_ts = 18000.0`，全集 226,590 样本 `budget` 恒为 `18000.0` | **FAIL** |
| **1.3 `eff` 状态机派生（§3.1）** | 显式调用 `eta_v2.resolve_effective_flag(station, flag_137, flag, passed_oven, loop_exited)`，严禁裸读 `v.flag` | [`predictor.py:243-245`](file:///F:/000_dev/Python/workplace/paint-dss-softcount/spike_w3/predictor.py#L243-L245) 透传 `flag_137`/`passed_oven`/`loop_exited`，[`softcount_calibrate_v3.py:86-90`](file:///F:/000_dev/Python/workplace/paint-dss-softcount/scratch/softcount_calibrate_v3.py#L86-L90) 显式调用 `resolve_effective_flag` | **PASS** |
| **1.4 ODS 真完工标签（§4.1）** | `exit_by_end` = `(anchor, shift_end]` 内从 ODS 4 出口（`K3IS140`/`1J440RB`/`K2IS075`/`K1IS135`）下线 | [`softcount_calibrate_v3.py:32,44-56,92-95`](file:///F:/000_dev/Python/workplace/paint-dss-softcount/scratch/softcount_calibrate_v3.py#L44-L56) 正确修复了 `v1` 的反标签错误，查 ODS 4 出口（但因 1.1/1.2 的 `8h` 排班与 `anchor_ts` 错位，时间窗起止时刻发生了偏移） | **部分 PASS（SQL 口径对，时间窗偏）** |
| **1.5 保序回归 `fit_isotonic`（§4.2）** | 对过渡带 $r \in (r_{\text{lo}}, r_{\text{hi}})$ 分 10 桶计桶内独立频率并做 PAV 单调化，检查 $w(r_{\text{hi}}) \le p_{\text{max}}$ | [`softcount_calibrate_v3.py:196-205`](file:///F:/000_dev/Python/workplace/paint-dss-softcount/scratch/softcount_calibrate_v3.py#L196-L205) 对全集 $r \in (0, +\infty)$ 分位数定界（8~10 个桶落在 $r \le 0.8$ 被丢弃），且桶频率写成累积上尾 `s["r"] >= b * 0.95` 而非互斥区间 `[b_i, b_{i+1})` | **FAIL** |
| **1.6 A/A0/B0/B1 定义与指标（§5.1-5.2）** | 报告全集 Brier/LogLoss/AUC、样本外对比（`08-16~10-09`）、`p_max` 平台对比，以及 KW42 11 班 / 稳态 9 班 paired CI | 缺 AUC、缺样本外切分、缺 `p_max` 平台对比、缺全集 `B1` 汇总（仅拆成 3 个不同基率的子集 `B1_eff0/1/2`）、缺 KW42 班次级 G2 验证 | **FAIL** |

#### 关键错误证据链（位置 + 正确值 + 实测证据）

1. **【错误 1】排班加载 `KeyError` 静默吞没，导致全窗 172 天 100% 被强制设为 `("8", "8")`（含 71 个休班被误当生产班采样）**
   - **位置**：[`scratch/softcount_calibrate_v3.py:115-126`](file:///F:/000_dev/Python/workplace/paint-dss-softcount/scratch/softcount_calibrate_v3.py#L115-L126)
   - **问题代码**：
     ```python
     plan_files = sorted(ROOT.glob("plan_inbox/week_plan_*.csv"))
     schedule = {}
     if plan_files:
         try:
             schedule = sr.load_schedule(plan_files, CHUNKS[0][1], CHUNKS[-1][2])
         except (KeyError, FileNotFoundError):
             pass
     d = CHUNKS[0][1]
     while d <= CHUNKS[-1][2]:
         if d not in schedule:
             schedule[d] = ("8", "8")
         d += timedelta(days=1)
     ```
   - **证据与后果**：
     - [`02_shadow_replay.py:188-190`](file:///F:/000_dev/Python/workplace/paint-dss-softcount/spike_w3/02_shadow_replay.py#L188-L190) 的 `load_schedule` 在循环检查 `d0..d1` 时，遇到第一个不在 `plan_inbox`（仅覆盖 `09-05~10-25`）中的日期 `2026-04-21` 即抛出 `KeyError`，**未返回任何字典**；`except` 捕获后 `schedule` 为 `{}`，导致不仅 `04-21~09-04` 未按 `docs/29 §4.1` 调用 `detect_day_type`/`detect_mid_type`，连 `09-05~10-09` 已有的周计划也被全部丢弃，172 天全部变成 `("8h", "8h")`！
     - 对数据库 `2026-04-21 ~ 2026-10-09`（172 天）执行真实排班还原（`04-21~09-04` 自学 + `09-05~10-09` `plan_inbox`），真实分布为：
       - **日班真实分布**：`11h`: **81 天**，`10h`: **41 天**，`None`（停产休班）: **32 天**，`8h`: **仅 18 天（10.5%）**——`v3` 错配 **154 / 172 天（89.5%）**；
       - **中班真实分布**：`11h`: **107 天**，`10h`: **19 天**，`None`（停产休班）: **39 天**，`8h`: **仅 7 天（4.1%）**——`v3` 错配 **165 / 172 天（95.9%）**。
     - **致命污染**：① 全窗 **71 个停产休班（`None`）**被当成正常 `8h` 班次采集了约 4.5 万条样本（休班期间无车下线，`exit_by_end` 全为 0，直接把 `p_const` 和 `w(r)` 往下拉低约 20%）；② 126 个 `10h`/`11h` 中班的班末 `end_epoch` 被错误截断在 `01:00`（`8h` 中班结束时刻）而非 `03:00`/`04:00`，导致 `01:00~04:00` 之间正常下线的所有车辆被错误贴上 `exit_by_end = 0` 标签！

2. **【错误 2】`anchor_ts` 逆向倒推导致 `budget` 恒等于 `18000.0` 秒，且完全漏接 M1 `stop_cut` 与 Phase 4 作息掩码**
   - **位置**：[`scratch/softcount_calibrate_v3.py:62-65,78-79`](file:///F:/000_dev/Python/workplace/paint-dss-softcount/scratch/softcount_calibrate_v3.py#L62-L80)
   - **问题代码**：
     ```python
     anchor_ts = datetime.fromtimestamp(end_epoch, tz=CST) - timedelta(hours=5)
     budget = max(0.0, (end_epoch - anchor_ts.timestamp()))
     ```
   - **证据与后果**：
     - 数学上 `end_epoch - (end_epoch - 5h)` 恒等于 **`18000.0` 秒（5 小时）**！实测检查 `scratch/softcount_samples_2026-{04..09}.json` 全部 226,590 条样本：`set(x['budget'] for x in samples) == {18000.0}`。
     - 事实上，[`shifts.py:115-116`](file:///F:/000_dev/Python/workplace/paint-dss-softcount/spike_w2/shifts.py#L115-L116) 定义的 5h 锚点是 **`shift.work_start + 5h`（开班后第 5 小时）**，而非班末前 5 小时！在 `v3` 强制 `8h` 班次下，`run_rolling` 抓拍 `by_v` 的时刻是日班 `13:00`（距 `16:30` 仅剩 **3.5h = 12,600s**）和中班 `21:30`（距 `8h` 班末 `01:00` 仅剩 **3.5h = 12,600s**）。
     - 结果：快照只剩 **3.5 小时（12,600s）** 时间窗口，公式却按 **5.0 小时（18,000s）** 计算 $r = \alpha \cdot 18000 / \text{rem}$，使所有车辆的 $r$ 被虚增了 $18000 / 12600 = \mathbf{1.4286}$ **倍**！大量實際需要 $3.5\text{h} \sim 5.0\text{h}$ 才能完工（必然在 `end_epoch` 后才出站）的车辆被算成 $r \in [1.0, 1.43]$，人为制造了 `[1.0, 1.43]` 区间完工率仅 `30.0%` 的假象。
     - 同时，`run_chunk` 传入了 `hourly_profile=None` 且未使用 `data["stop"]["cut"]`，违反了 `docs/29 §3.1`「`budget_seconds` 已含 M1 `stop_cut` 与作息掩码（`effective_work_seconds`）」的同源要求。

3. **【错误 3】`fit_isotonic` 分桶区间错位（全集分位定界 + `r >= 0.95*b` 累积尾均值）**
   - **位置**：[`scratch/softcount_calibrate_v3.py:188-206`](file:///F:/000_dev/Python/workplace/paint-dss-softcount/scratch/softcount_calibrate_v3.py#L188-L206)
   - **问题代码**：
     ```python
     rs = sorted(s["r"] for s in g_s)
     step = max(1, len(rs)//n_buckets)
     buckets = [rs[i] for i in range(0,len(rs),step)][:n_buckets]
     for b in buckets:
         in_b = [s for s in g_s if s["r"] >= b*0.95]
         freqs.append(sum(s["exit_by_end"] for s in in_b)/len(in_b) if in_b else 0.5)
     ```
   - **证据与后果**：
     - 因池内 79.8% 的样本 $r \le 0.8$，对全集 `g_s` 取 10 等分位后：
       - `eff=ALL` 的 10 个分位点为 `[0.02, 0.10, 0.13, 0.18, 0.24, 0.30, 0.36, 0.48, 0.81, 1.80]`，在过渡带 $(0.8, 1.3)$ 内**只有 `0.81` 这 1 个切点**！导致 `_apply_curve` 对 $(0.81, 1.3)$ 内所有车辆赋予同一个常数 `0.398`，完全退化为阶跃常数；
       - `eff=1` 的 10 个分位点为 `[0.03, ..., 0.28]`、[`eff=2` 为 `[0.03, ..., 0.73]`](file:///F:/000_dev/Python/workplace/paint-dss-softcount/scratch/softcount_calibrate_v3.log#L149-L170)，**10 个切点 100% 落在 $R_{\text{LO}} = 0.8$ 以下**！导致 `eff=1` 和 `eff=2` 在过渡带 $(0.8, 1.3)$ 内无任何分桶分辨率，全部命中最后一个桶（常值 `0.232` 与 `0.349`）。
     - 且 `in_b = [s for s in g_s if s["r"] >= b*0.95]` 计算的是 $[0.95b, +\infty)$ 的**累积上尾平均**，而非桶 $[b_i, b_{i+1})$ 内的条件概率 $P(\text{exit} \mid r \in [b_i, b_{i+1}))$。
   - **正确写法**：只对过渡带 `band = [s for s in g_s if R_LO < s["r"] < R_HI]` 切分互斥桶 `[b_i, b_{i+1})`，并对桶均值与桶样本量运行标准 PAV（Pool Adjacent Violators）加权保序回归。

---

### ② Kill 判据触发与结果解读审核（含 `B1_eff1` 解读纠偏）

#### 2.1 为什么 `v3` 中 `B0 (0.1164)` 会输给 `A0 (0.0799)`？—— `r >= 1.3` 区间的不对称惩罚

对存盘的 226,590 条样本按 $r$ 的 4 个物理区间拆解 Brier Score（见下表）：

| $r$ 区间 | 样本数 $n$ | 占比 | 实际完工率 | Arm A (`r>=1` 設 `1.0`) | Arm A0 (`r>=1` 设 `0.4259`) | Arm B0_v3 (原脚本 `P_MAX=1.0`) | Arm B0_proper_pm (带内 PAV + 经验平台 `p_max=0.4571`) |
|:--|:--:|--:|--:|--:|--:|--:|--:|
| $r \le 0.8$（带外下侧） | 180,765 | 79.8% | 0.0358 | 0.0358 | 0.0358 | 0.0358 | 0.0358 |
| $0.8 < r < 1.0$（带内下侧） | 7,573 | 3.3% | 0.3008 | 0.3008 | 0.3008 | **0.2181** | **0.2085** |
| $1.0 \le r < 1.3$（带内上侧） | 7,848 | 3.5% | 0.3048 | 0.6952 | 0.2266 | **0.2206** | **0.2120** |
| $r \ge 1.3$（带外上侧） | 30,404 | 13.4% | 0.4571 | 0.5429 | **0.2491** | 0.5429（硬设 `1.0`） | **0.2482** |
| **全集汇总 / AUC** | **226,590** | **100%** | **0.1105** | **0.1356** (AUC `0.7707`) | **0.0799** (AUC `0.7707`) | **0.1164** (AUC `0.8103`) | **0.0762** (AUC `0.8105`) |

- **真相揭示**：
  1. 在过渡带 $(0.8, 1.0)$ 和 $[1.0, 1.3)$ 内，**即便用 `v3` 有缺陷的曲线，`B0_v3` 的 Brier（`0.2181` / `0.2206`）也全面优于 `A0`（`0.3008` / `0.2266`）**，且全集 AUC 从 `A0` 的 `0.7707`（与 `A` 完全相同，零排序增益）提升至 `0.8103`（`+0.0396`）！
  2. `B0_v3` 之所以总 Brier（`0.1164`）劣于 `A0`（`0.0799`），**100% 是因为在带外上侧 $r \ge 1.3$（30,404 条样本）上：`A0` 将预测概率压到了经验均值 `0.4259`（Brier `0.2491`），而 `B0_v3` 被 `_apply_curve` 强制设为 `P_MAX = 1.0`（从 `w(1.29)=0.398` 阶跃跳到 `1.0`，Brier 高达 `0.5429`）**！这恰恰违反了 [`docs/29 §3.2 & §4.4`](file:///F:/000_dev/Python/workplace/paint-dss-w5-3/docs/29-通用软完工计数相对裕度校准-Stage1-Lite提案.md#L78-L83)「同时评估经验平台 `p_max = P(exit | r >= r_hi)`，检查 `w(r_hi) <= p_max`，避免过置信阶跃」的规定。
  3. 当按 `docs/29 §4.4` 将 `r >= 1.3` 锚定到经验平台 `p_max = 0.4571` 并修复带内 PAV 分桶后，`B0_proper_pm` 的全集 Brier 降至 **`0.0762`（优于 `A0` 的 `0.0799`）**；按 `docs/29 §4.1` 切分 `04-21~08-15` 训练（`n=145,597`）→ `08-16~10-09` 样本外测试（`n=80,993`），样本外 `B0_proper_pm` Brier 为 **`0.0785`（亦优于 `A0` 的 `0.0835`）**。

#### 2.2 `B1_eff1` 好结果（`Brier=0.0465, Acc=0.9517`）的正确解读：基率混淆，而非样本量不足

任务书问：*“B1_eff1 的好结果是否被正确解读（样本量不足）？”*
- **审核结论：「样本量不足」的解读不正确；真实原因是「不同子集阳性基率不同导致的基率混淆（Base-rate Confounding / Simpson 悖论）」**。
- **定量证据**（在同一子集上横向对齐各臂）：

| 评估子集 | 样本数 $n$ | 阳性基率 $P(\text{exit}=1)$ | 全 0 预测 ($p\equiv 0$) | Arm A (硬阈值) | Arm A0 (`p=0.4259`) | Arm B0 (纯裕度) | Arm B1 (裕度+`eff`) |
|:--|:--:|--:|--:|--:|--:|--:|--:|
| **`ALL`（全集）** | 226,590 | **11.05%** | 0.1105 (Acc 0.8895) | 0.1356 (Acc 0.8644) | 0.0799 (Acc 0.8895) | **0.1164** (Acc 0.8780) | **0.1164** (Acc 0.8780) |
| **`eff=0`（主线）** | 191,976 | **11.98%** | 0.1198 (Acc 0.8802) | 0.1496 (Acc 0.8504) | 0.0842 (Acc 0.8802) | **0.1275** (Acc 0.8664) | **0.1275** (Acc 0.8664) |
| **`eff=1`（单环）** | 29,797 | **4.94%** | **0.0494 (Acc 0.9506)** | **0.0489 (Acc 0.9511)** | **0.0474 (Acc 0.9506)** | **0.0461 (Acc 0.9517)** | **0.0465 (Acc 0.9517)** |
| **`eff=2`（双环）** | 4,817 | **12.10%** | 0.1210 (Acc 0.8790) | 0.1121 (Acc 0.8879) | 0.1103 (Acc 0.8790) | **0.1071** (Acc 0.8819) | **0.1073** (Acc 0.8819) |

  1. `eff=1` 共有 **29,797 条样本**，总样本量并不小（占全池 13.1%）；但因单环返修车剩余时间 `rem` 很长，其中 **29,338 条（98.46%）满足 $r \le 0.8$**，全子集阳性完工率仅 **4.94%**（1,472 / 29,797）。
  2. 在阳性率仅 4.94% 的子集上，**哪怕什么都不做、盲猜全 0（$p \equiv 0$），Brier 也只有 `0.0494`、Accuracy 高达 `0.9506`**！而在同一 `eff=1` 子集上，`B0` 的 Brier 为 `0.0461`，比 `B1_eff1`（`0.0465`）还要略好一点；`B1_eff1` 的 AUC 更是只有 `0.5685`（接近随机猜测）。
  3. 将 `B1_eff0/1/2` 合并回全集 226,590 条样本后，**`B1` 全集 Brier 为 `0.1164`，与 `B0`（`0.1164`）精确相等到小数点后第 4 位**（修复 `p_max` 后在 `08-16~10-09` 样本外：`B0 = 0.0785` vs `B1 = 0.0787`）。这证明按 `eff` 分组并未提供任何超越纯裕度 `B0` 的样本外增益，触发 [`docs/29 §5.3`](file:///F:/000_dev/Python/workplace/paint-dss-w5-3/docs/29-通用软完工计数相对裕度校准-Stage1-Lite提案.md#L198-L199) 判据 3/4（`B1 ≈ B0`）。

---

### ③ 校准脚本可复现性审核（`scratch/softcount_calibrate_v3.py`）

1. **离线 JSON 复现性（PASS）**：当 `scratch/softcount_samples_2026-{04..09}.json` 存在时，运行 `fit_isotonic` 与 `run_aa0_b0_b1` 为纯确定性计算，可 100% 精确复现 `softcount_calibrate_v3.log` 中的全部数值。
2. **分月重跑复现性缺陷（FAIL — 块边界漏班与冷启动漂移）**：
   - **位置**：[`scratch/softcount_calibrate_v3.py:35-42,60-61`](file:///F:/000_dev/Python/workplace/paint-dss-softcount/scratch/softcount_calibrate_v3.py#L35-L61)
   - **问题**：`CHUNKS` 将每段设为 `(d0, d1)`（如 `2026-04-21` 至 `2026-05-20`），而 `run_chunk` 设 `re_ = datetime(d1, 04:00)`，下一段设 `rs = datetime(d1 + 1 day, 00:00)`（如 `2026-05-21 00:00`）。由于 `shifts.is_complete` 要求班次 `[attr_start, end] ⊆ [rs, re_]`：
     - `d1` 当日日班（`04:45~16:30`）因 `16:30 > 04:00` 不属于上一段，又因 `04:45 < 次日 00:00` 不属于下一段；
     - `d1` 当日中班（`16:30~次日 01:00`）因 `16:30 < 次日 00:00` 同样不属于任何一段！
   - **实测证据**：核查 JSON 中的 `shift_id` 集合，`2026-05-20`、`2026-06-20`、`2026-07-20`、`2026-08-20`、`2026-09-20` 五天的日班与中班（及 `06-05_mid`）共 **11 个班次、6,683 条样本完全丢失**（`v1` 连续回放为 `342` 班 `233,273` 样本，`v3` 分段回放仅剩 `331` 班 `226,590` 样本）。此外，每段重新调用 `run_rolling` 会重置 `AlphaTracker`（段首首班 `alpha` 丢失跨班记忆）并重跑 `bootstrap(168h)`。
   - **修复方法（备考）**：若需分段，`chunk[i+1]` 的 `rs` 必须设为 `d1 04:00`（与上一段 `re_` 无缝拼接），或直接在单次连续 `run_rolling` 内按月落盘。

---

### ④ 结论合理性审核（「`w(r)` 曲线无额外价值，A0 全局常数更优」是否成立？）

**审核裁定：前半句「`w(r)` 曲线无额外工程价值」成立；后半句「A0 全局常数更优」绝不成立（属于将车级有偏样本指标误推到班次级总量预测的严重陷阱）。**

为了验证各臂在真实生产五件套下的表现，我们在 **KW42 法定 11 计门班次（`2026-10-12 ~ 2026-10-17`）** 上接入完整 W5 五件套（M1 `stop_map` + M2 `cap_map` + M3 `α=on` + Phase 4 `hourly_profile` 有效工时预算 `budget_seconds`），实测各臂的 5h G2 表现如下：

| 对打臂 | 机制说明 | KW42 全 11 班 5h 中位 \|err%\|（法定门 ≤10%） | KW42 全 11 班均值 \|err%\| | 稳态 9 班中位 \|err%\| | 稳态 9 班均值 \|err%\| | 稳态 9 班 vs Arm A 配对均值差 $\Delta$ 及 Bootstrap 95% CI |
|:--|:--|--:|--:|--:|--:|:--:|
| **Arm A（现网基线）** | 硬阈值 $r \ge 1 \to 1.0$ | **6.70% (PASS)** | 11.44% | **4.57%** | **6.48%** | 基线 (`0.00pp`) |
| **Arm A0_v3 (`p=0.4259`)** | `hit = hit_hard × 0.4259` | **27.39% (FAIL)** | 25.34% | **27.51%** | **28.32%** | **`+21.84pp`（灾难性劣化）** |
| **Arm B0_proper_pm** | 带内 PAV + 经验平台 `p_max=0.4571` | **24.30% (FAIL)** | 23.00% | **24.77%** | **25.31%** | **`+18.83pp`（灾难性劣化）** |
| **Arm B1_proper_pm** | 按 `eff` PAV + 经验平台 `p_max` | **24.43% (FAIL)** | 22.87% | **25.09%** | **25.15%** | **`+18.67pp`（灾难性劣化）** |
| **Arm B0_proper_p1** | 带内 PAV + 带外上侧保持 `P_MAX=1.0` | **5.28% (PASS)** | 9.08% | **4.36%** | **4.98%** | **`-1.50pp`，CI `[-2.95pp, +0.18pp]`（含 0，不显著）** |
| **Arm Linear_pilot** | `predictor.py` 现有线性插值 (`P_MAX=1.0`) | **7.81% (PASS)** | 10.31% | **2.83%** | **5.64%** | **`-0.84pp`，CI 含 0（不显著）** |

#### 为什么 `A0 (p=0.4259)` 在车级 Brier 上最好，放到班次级预测却引发 `27.39%` 的灾难性低估？

这是本次复审揭示的最关键物理机制洞见——**现网 `predictor.predict()` 之所以能达到 4.57%~6.70% 的高精度，依赖的是「池内僵尸车假阳性」与「远端快速车假阴性」的宏观总量对冲**：

1. **`r >= 1.0` 内部的僵尸车污染（拉低车级 `p_const` 的真凶）**：
   - 在 [`predictor.py:44-71`](file:///F:/000_dev/Python/workplace/paint-dss-softcount/spike_w3/predictor.py#L44-L71) 中，`rem_of(v, t)` 返回的是 `eta - v.last_event_ts`（与当前时刻 `t` 无关！注释明写 `L4: stale = (t - last_event_ts) > 6h 仍计 pred`）。
   - 当一辆车在后段工位（如 `rem = 2700s`）被抽检、下线返修或漏读卡住时，它会在 `VehiclePool` 中存留长达 **120 小时（连续 10 个班次）**，且每个班次 5h 锚点它的 `rem` 恒为 `2700s`（$r \approx 7.0 \ge 1.3$），而 `exit_by_end = 0`！
   - 实测证据：
     - 在 PRE 窗 38,252 条 $r \ge 1.0$ 样本中，有 **14,400 条（37.6%）是跨多班重复出现的滞留车**，其真实下线率仅 **5.66%**（单班正常车为 64.88%）；
     - 在 KW42 11 班（真实 W5 `budget_seconds`）的 2,435 条 $r \ge 1.0$ 样本中，有 **904 条（37.1%）是 `stale=True`（超 6h 未动）的僵尸车**，其当班下线率仅 **2.54%（23/904）**；而 `stale=False` 的 1,531 辆鲜活车当班下线率高达 **80.27%（1,229/1,531）**（在 $r \ge 1.3$ 上高达 **83.41%**）！
2. **为什么现网 `Arm A`（硬阈值 `1.0`）没有因为这 904 辆僵尸车而高估？**
   - 因为在 KW42 11 班的 $r < 1.0$ 区间内（共 9,432 辆车），有 **1,008 辆车（其中 $r \le 0.8$ 有 874 辆、$0.8 < r < 1.0$ 有 134 辆）实际上在当班提前下线了**（加上锚点后新入线并在当班下线的约 6 辆车）！
   - 统计 KW42 稳态 9 班的 5h 锚点后真实总下线量 $\sum (\text{Actual} - A(t)) = \mathbf{2,085}$ **台**，而现网硬阈值计数的 $\sum \text{hit}_A(r \ge 1.0) = \mathbf{2,091}$ **台**——**两者总量之差在 9 个班上合计仅 `+6` 台（每班仅差 `+0.67` 台，误差 `0.3%`）**！
   - 换言之：现网硬阈值下，**$r \ge 1.0$ 中的 ~1,016 台未完工车（含 ~740 台僵尸车假阳性）恰好1:1 替那 ~1,010 台被 $r < 1.0$ 硬截断丢弃的提前完工车（假阴性）补齐了班次总量名额**！
3. **为什么 `A0` 和 `w(r)` 软计数在班次层必然失效？**
   - 若采用 **`A0`（对 $r \ge 1.0$ 乘 `p_const`）** 或 **`B0_proper_pm`（将 $r \ge 1.3$ 压至经验完工率）**：你把 $r \ge 1.0$ 里的假阳性全部按真实车级概率砍掉了（每班砍掉 ~100 台），却因为 $r \le 0.8$ 硬截断为 `0.0` 而**没有把 $r \le 0.8$ 里提前完工的 ~80 台/班加回来**，直接导致预测值每班暴跌 100~160 台，G2 中位误差飙升至 **24%~27%**！
   - 若保持 $r \ge 1.3$ 为 **`P_MAX = 1.0`（如 `B0_proper_p1` 或 `Linear_pilot`）**，仅在窄过渡带 $r \in (0.8, 1.3)$ 内做软计数：在真实 W5 预算下，每班落入 $(0.8, 1.0)$ 的车仅 ~39 台（救回 $+39 \times 0.38 = +14.9$ 台），落入 $[1.0, 1.3)$ 的车仅 ~35 台（折减 $-35 \times 0.36 = -12.6$ 台），**两侧在班次汇总层几乎完全抵消（净变化仅 2~12 台/班）**，在稳态 9 班上的配对均值差 95% CI 为 `[-2.95pp, +0.18pp]`（跨越 0，统计不显著），且与简单常数微调 `hit × 0.94` 的差值 CI 为 `[-1.28pp, +0.30pp]`（完全无显著差异）。

---

### ⑤ 下一步建议（封存 vs 只用 A0 vs 细化曲线）

基于上述完整证据链，对三个选项逐一裁定：

1. **选项 A：【封存软完工计数机制，归档为 Stage 1-Lite 负结果】（✅ 唯一合理选项，强烈推荐）**
   - **理由**：
     - 现网法定 5h G2 已达 **6.70%（PASS）**、稳态 9 班 **4.57%**，在稳态班次上 $\sum \text{hit}_{\text{hard}} = 2,091$ 与真实剩余产出 $\sum (\text{Actual} - A(t)) = 2,085$ 已经达到 **99.7% 的宏观无偏平衡**；
     - 双侧软计数在过渡带 $(0.8, 1.3)$ 内受限于对称抵消，班次级净收益统计不显著（CI 含 0），无法通过 `docs/29 §5.3` 预注册 Kill 判据；
     - 及时在 Stage 1-Lite（1~2 天探索期）触发 Kill 并封存，完全符合 `docs/29` 设计初衷，避免了后续 Stage 2（状态表）与 Stage 3（改造在线 `dashboard`/`AlertEngine`/`validate_snapshot`/`gate_g5` 双轨契约）的数周沉没成本。
   - **封存操作建议**：
     - 保持 `DSS_SOFT_COMPLETION_ENABLED=0`（默认关，G1 零 diff），不合入主分支或仅保留关闭态实验开关，按 `docs/29 §9` 登记 Stage 1-Lite 负结果结论并关账。

2. **选项 B：【只用 A0（全局常数折减）】（❌ 严禁采用）**
   - **理由**：如第 ④ 节实测证明，`A0`（`p_const=0.4259`）是车级僵尸车污染与脚本预算错配的产物；一旦用于班次预测，会单边砍掉 $r \ge 1.0$ 却不补偿 $r \le 0.8$ 的提前完工车，导致 KW42 11 班 G2 从 **6.70% 崩盘至 27.39%**，且 100% 恶化所有低估班（如 `10-13_day` 误差从 `-11.1%` 恶化至 `-37.2%`）。

3. **选项 C：【继续细化 `w(r)` 曲线 / 进入 Stage 2 状态表】（❌ 不建议）**
   - **理由**：
     - 在修复了 PAV 分桶与 `p_max` 后，样本外 `B1`（`0.0787`）与 `B0`（`0.0785`）依然毫无差异，说明在计数层叠加状态维度没有增量信息；
     - 现网真正的误差大头（`10-12_day` 低产 +27.86%、`10-17_mid` 提前停产 +39.62%、6h $\alpha$ 跳变尖峰 10.06%）均发生在宏观流速/停产层，无法靠单车边界概率微调解决。
   - **高 ROI 替代方向**：將精力集中于 **① A-lite（进环码接入缺口预警，零 G2 风险）**、**② 突发异常班实时低流速/停产早停感知（M1 增强 / 第四层 Pace-to-Plan）**、**③ 6h 锚点 $\alpha$ 边界杠杆阻尼**。

---

## 附：复审汇总问题清单（位置 + 正确值 + 证据）

| 编号 | 严重度 | 位置 | 错误描述 | 正确值 / 修复方式 | 验证证据 |
|:--|:--:|:--|:--|:--|:--|
| **F-01** | **高（方法）** | [`scratch/softcount_calibrate_v3.py:115-126`](file:///F:/000_dev/Python/workplace/paint-dss-softcount/scratch/softcount_calibrate_v3.py#L115-L126) | `load_schedule(04-21, 10-09)` 抛 `KeyError` 被吞，全窗 172 天强制设为 `("8","8")`，含 71 个休班被误采样、126 个 `10h/11h` 中班结束时刻错设为 `01:00` | `04-21~09-04` 调 `detect_day_type`/`detect_mid_type` 自学，`09-05~10-09` 传 `load_schedule(plan_files, 09-05, 10-09)` | 真实排班日班 `8h` 仅占 10.5%（错配 89.5%），中班 `8h` 仅占 4.1%（错配 95.9%） |
| **F-02** | **高（方法）** | [`scratch/softcount_calibrate_v3.py:64,78-79`](file:///F:/000_dev/Python/workplace/paint-dss-softcount/scratch/softcount_calibrate_v3.py#L78-L79) | `anchor_ts = end_epoch - 5h; budget = end_epoch - anchor_ts` 使 `budget` 恒为 `18000.0s`，且 `hourly_profile=None` 未用 M1 `stop_cut` 与作息掩码 | `anchor_ts = shift.work_start + 5h`，`budget = effective_work_seconds(anchor_ts, stop_cut, sub_profile, nominal)` | 6 个 JSON 全部 226,590 条样本 `set(budget) == {18000.0}`，快照实际剩余时间仅 3.5h（12,600s） |
| **F-03** | **中（算法）** | [`scratch/softcount_calibrate_v3.py:196-205`](file:///F:/000_dev/Python/workplace/paint-dss-softcount/scratch/softcount_calibrate_v3.py#L196-L205) | `fit_isotonic` 对全集分位定界（`eff=1/2` 全部切点 `< 0.8`），且用 `r >= 0.95*b` 累积上尾替代互斥桶 `[b_i, b_{i+1})` | 仅对过渡带 `0.8 < r < 1.3` 分桶，算桶内独立均值并做加权 PAV | [`softcount_calibrate_v3.log:149-170`](file:///F:/000_dev/Python/workplace/paint-dss-softcount/scratch/softcount_calibrate_v3.log#L149-L170) 中 `eff=1` 最大切点 `0.28`、`eff=2` 最大切点 `0.73` |
| **F-04** | **高（解读）** | [`scratch/softcount_calibrate_v3.py:215,240-245`](file:///F:/000_dev/Python/workplace/paint-dss-softcount/scratch/softcount_calibrate_v3.py#L215-L245) | ① `B0` 在 `r>=1.3` 硬设 `1.0` 而 `A0` 设 `0.4259`；② `B1_eff1` 在低基率子集（阳性率 4.94%）单列对比全集（阳性率 11.05%） | ① 按 §4.4 评估经验平台 `p_max=0.4571` 时 `B0 (0.0762) < A0 (0.0799)`；② 同一 `eff=1` 子集上 `B0 (0.0461) < B1_eff1 (0.0465)`，全集 `B1 (0.1164) == B0 (0.1164)` | 分区间与分子集对齐评测表（本文 §2.1、§2.2） |
| **F-05** | **中（复现）** | [`scratch/softcount_calibrate_v3.py:35-42,60-61`](file:///F:/000_dev/Python/workplace/paint-dss-softcount/scratch/softcount_calibrate_v3.py#L35-L61) | 分月 `CHUNKS` 在每月 20 日 `04:00` 截断、21 日 `00:00` 重启，导致每月 20 日日班与中班跨段丢失 | 段间起止时刻无缝衔接（`d1 04:00` 接 `d1 04:00`）或单次连续回放按月存盘 | `v1` 342 班 233,273 样本 vs `v3` 331 班 226,590 样本（漏 11 班 6,683 样本） |
| **F-06** | **阻断（决策）** | 任务书 §4/§5（是否只用 `A0`） | 误以为 `A0 (p=0.4259)` 车级 Brier 低即可用于生产预测 | **严禁使用 `A0`**；`p_const=0.4259` 受 37% 池内滞留死车（`stale=True`）拉低，用于班次预测会打破正负误差宏观对冲 | KW42 11 班接入 `A0 (0.4259)` 后 G2 中位误差从 **6.70% 恶化至 27.39%（FAIL）** |
