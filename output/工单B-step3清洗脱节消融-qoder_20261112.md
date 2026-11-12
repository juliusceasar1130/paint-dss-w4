# 工单B P0-5 step3 清洗脱节消融 — 控窗三臂实验报告（qoder）

> 任务书：`scratch/herdr_brief_qoder_p05_ablation.md`｜角色：qoder（独立实验）｜日期：2026-11-12
> 问题：11-10 主线重训后 hit1 精度旧 71%→新 52%，是「丢 step3 清洗」还是「16 周窗纳慢 regime」？
> 方法：控窗三臂 A/B/C（只变 rem 点值表一个因子）+ 定位探针 D/E/F（逐组换旧表找退化 locus）。
> 产物：臂B 表 `dss.dim_remaining_time_16w_cleaned`；探针 `scratch/qoder_p05_*`；本报告。

---

## 0.  headline 结论（先读这段）

**是窗 regime / 多表内容变化，不是丢清洗——而且退化 locus 根本不在 step3 所清洗的 rem 表上。**

- 控窗三臂：**B（16周+清洗）≈ A（16周无清洗）≈ C（7周旧表），hit1 精度全在 52% 附近**（52.0 / 52.1 / 52.0%）。清洗只把 hit1 精度抬 **+0.1pp**、残上游低估只收 **+0.45 台/班**——远救不回 71%→52% 的 19.4pp 缺口。
- 定位探针：把旧表逐组换回，**cohort 单独 +2.7pp、其余非 rem 表（loop/delay/lineprob）+11.2pp、rem 表覆盖度 +5.5pp**；全旧表 F 复现第一轮 71.4% / G2 6.70% / −46.09（精确对齐）。**退化主质量在 cohort/loop/delay 等非 rem 表，rem 清洗贡献 ≈0.5%。**
- 代码机理：上游 eff=0 车的 rem 点值**先走 cohort p50 线别混合，rem 表只是缺省回退**（`spike_w2/eta_v2.py:247/263`）→ step3 清洗 rem 表 mean 列，**够不到 hit1 主体消费的那张表**。
- 建议：**主线重训不必为「修 upstream hit1」携带 step3 口径**（无效）；要修退化须查 11-10 重训的 cohort/loop_rem/delay/lineprob 窗/regime。step3 真正作用域是 SEG38 收尾段高 ratio 双峰对 + rem 回退车（且对段内二值反而加重高估）。

---

## 1. 实验设置（控窗，只变一个因子）

| 臂 | 窗 | 清洗 | rem 表 | 指纹 / 行数 |
|:--|:--|:--|:--|:--|
| **A** | 16 周 | 无 | 现行 `dim_remaining_time` | `7f84a3dfe3f6` / 5403 |
| **B** | 16 周 | **有** | `dim_remaining_time_16w_cleaned`（本轮建） | `1f04fb3b54e2` / 5403 |
| **C** | 7 周 | 有（旧） | 旧快照 `dim_remaining_time_bak_2e9df007aa` | `2e9df007aa08` / 3767 |

- **其余口径三臂恒同**：KW42 11 计门班、5h 锚点、冻结 α（`.scratch/replay_m5_w5.json`）、ODS_ACTUAL 冻结、`plan_anchor=0 / seg=0 / calib=0 / cdf=0 / 2D / path / U3 / shift-tier 全关`、`DUAL_RING=1`。**只换 `tables["rem"]`，其余 27 张表不动**（load_tables 键数 28）。
- 清洗逻辑（`scratch/step3_retrain_cleaned.py` 同源）：`(body_type,station)` 满足 `mean/p50>2 且 n≥30` → `mean:=p50`；非双峰原样。
- 度量：hit1 精度 = 上游 eff=0 且二值 hit 车的真实完工占比；残上游低估 = mean(上游二值 hit − 真实完工)（台/班，SEG38 补集）；A0 G2 = median|pred−ODS|/ODS + PASS（≤10%）。
- 事件流 541,911 条（10-04~10-18，78202 产品车，ORDER BY DATE_EVT,ID，增量 ingest 无未来泄漏）。

---

## 2. 三臂结果（任务书要求）

| 臂 | G2 中位 | PASS | hit1 精度 | hit1 (act/n) | 残上游低估(台/班) | 段内二值偏置 |
|:--|--:|--:|--:|--:|--:|--:|
| **A_16w_noclean** | 7.83% | 7/11 | 52.0% | 209/402 | **−68.27** | +87.45 |
| **B_16w_clean** | 7.38% | 7/11 | 52.1% | 212/407 | **−67.82** | +88.09 |
| **C_7w_clean** | 8.04% | 7/11 | 52.0% | 209/402 | **−68.27** | +87.45 |

**六分类分解（11 班聚合，上游）：**

| 类别 | A n/act/bin | B n/act/bin | C n/act/bin |
|:--|:--|:--|:--|
| hit1 | 402 / 209 / 402 | 407 / 212 / 407 | 402 / 209 / 402 |
| near0 | 234 / 139 / 0 | 234 / 138 / 0 | 235 / 140 / 0 |
| mid0 | 965 / 289 / 0 | 965 / 287 / 0 | 971 / 286 / 0 |
| far0 | 4830 / 253 / 0 | 4825 / 253 / 0 | 4737 / 254 / 0 |
| noeta | 40 / 4 / 0 | 40 / 4 / 0 | **126** / 5 / 0 |
| flag12 | 3159 / 277 / 18 | 3159 / 277 / 18 | 3159 / 277 / 18 |

**逐班 pred（误差%）A / B / C：**

| sid | ODS | A | B | C |
|:--|--:|:--|:--|:--|
| 10-12_day | 201 | 269.00 (33.83%) | 269.00 (33.83%) | 269.00 (33.83%) |
| 10-13_day | 637 | 582.00 (8.63%) | 590.00 (7.38%) | 583.00 (8.48%) |
| 10-13_mid | 361 | 337.00 (6.65%) | 337.00 (6.65%) | 337.00 (6.65%) |
| 10-14_day | 559 | 567.00 (1.43%) | 570.00 (1.97%) | 568.00 (1.61%) |
| 10-14_mid | 398 | 419.00 (5.28%) | 419.00 (5.28%) | 419.00 (5.28%) |
| 10-15_day | 460 | 424.00 (7.83%) | 424.00 (7.83%) | 423.00 (8.04%) |
| 10-15_mid | 357 | 400.00 (12.04%) | 400.00 (12.04%) | 400.00 (12.04%) |
| 10-16_day | 492 | 508.00 (3.25%) | 508.00 (3.25%) | 508.00 (3.25%) |
| 10-16_mid | 358 | 410.00 (14.53%) | 411.00 (14.80%) | 410.00 (14.53%) |
| 10-17_day | 495 | 480.00 (3.03%) | 480.00 (3.03%) | 479.00 (3.23%) |
| 10-17_mid | 260 | 393.00 (51.15%) | 393.00 (51.15%) | 393.00 (51.15%) |

**A→B 翻正归因（清洗使二值 hit 0→1 的车）：**
- 双峰对：新增 hit **1**（真实完工 1，精度 100%）；丢失 0。
- 非双峰对：新增 hit **4**（真实完工 2，精度 50%）；丢失 0。
- 合计：清洗在 11 班里只新增 **5 个二值 hit**（3 个正确），无丢失。→ **清洗对 upstream hit1 的边际效应近乎零。**

**清洗双峰对分布（725 对）：** SEG38 收尾段 **282** 对（ratio 最高 49.65，如 XV38W- 35IS025 mean 84953→p50 1711）；上游 **443** 对（ratio 中位 2.38、max 11.95）。**高 ratio 双峰对集中在 SEG38**，上游双峰对 ratio 温和、且其 p50 多仍 > 预算 → 清洗后仍 far0，故翻正极少。

---

## 3. 定位探针：退化到底在哪张表（D/E/F）

三臂发现 rem 表（窗/清洗）几乎不动 hit1，但第一轮**全旧表**跑是 71%。为定位 locus，逐组把旧快照换回（其余口径同上，calib=0）：

| 臂 | 换回的旧表 | G2 | PASS | hit1 精度 | hit1 (act/n) | 残上游低估 |
|:--|:--|--:|--:|--:|--:|--:|
| **D** | 仅 cohort | 8.26% | 6/11 | 54.7% | 261/477 | −61.45 |
| **E** | cohort+lineprob+loop_rem+loop_dur+delay×2（**不含 rem**） | 9.50% | 6/11 | 65.9% | 426/646 | −41.64 |
| **F** | 全 7 表（rem + 其余） | **6.70%** | 6/11 | **71.4%** | 426/597 | **−46.09** |

**F 验证**：G2 6.70% / 残上游低估 −46.09 与第一轮 old_mode A0 **精确对齐**（hit1 426/597 vs 第一轮 A3-calib1 分解 428/602，差 2~5 车为 calib 口径微差，精度同 ~71%）→ 探针配置正确、旧快照同源。

**hit1 精度缺口归因（52.0%→71.4%，共 19.4pp，按换回顺序累加）：**

| 因子 | 对比 | Δ精度 | 占缺口 | 性质 |
|:--|:--|--:|--:|:--|
| **rem 表 step3 清洗** | A→B | **+0.1pp** | **~0.5%** | 清洗（任务书假设的修法）→ 几乎无效 |
| cohort 窗/内容 | A→D | +2.7pp | ~14% | 线别 cohort p50 混合 |
| 其余非 rem 表（loop/delay/lineprob） | D→E | **+11.2pp** | **~58%** | 退化主质量 |
| rem 表窗/覆盖度 | E→F | +5.5pp | ~28% | 旧 rem 稀疏→noeta 379（剔假阳性），**非清洗** |

> 注：rem 表那 +5.5pp 是**覆盖度/稀疏效应**（旧表 3767 行 vs 新 5403 行，noeta 40→379，剔掉一批假 hit），**不是 step3 清洗**——清洗单独只 +0.1pp（A→B）。两者不可混淆。

---

## 4. 代码机理：为什么 rem 清洗够不到 hit1

`spike_w2/eta_v2.py`：
- :247「flag=0 → 主分布 P50：① **先试 cohort 混合**（缺 → W1 rem 表）」
- :263 `base = resolve_cohort_p50(tables.get("cohort"), station, model, ...)`；cohort 缺才回退 `resolve_rem_row`（rem 表）。
- :192 cohort 混合 = `w08·P50_08 + w09·P50_09`（**消费 p50，不消费 rem 表 mean**）。

→ **上游 eff=0 车（hit1 主体）的 rem 点值来自 cohort p50 混合 + delay，rem 表 mean 只是少数缺 cohort 车的回退。** step3 清洗改的是 rem 表 mean 列，对 hit1 主体消费链几乎无作用（实证：A→B 仅 5 车翻正）。这解释了 A≈B≈C，也解释了为何退化 locus 在 cohort/loop/delay（D/E 大幅恢复）。

---

## 5. 判读（任务书三分支）

- **「B≈C>>A → 丢清洗」？否。** B≈A≈C（52.1/52.0/52.0%），清洗未把 B 抬向 C 的 71%。
- **「B 仍差 → 窗 regime」？是，但须修正 locus。** 清洗救不回（+0.1pp）；退化确为窗/内容变化，**但主质量在非 rem 表（cohort/loop/delay/lineprob，合计 +13.9pp），不在 step3 所清洗的 rem 表**。rem 表自身贡献是覆盖度（+5.5pp），与清洗无关。
- **量化占比**：丢清洗 ≈ **0.5%**；窗 regime / 多表内容 ≈ **99.5%**（其中非 rem 表 ~72%、rem 覆盖度 ~28%）。

**对「主线重训是否携带 step3 口径」的建议：**
1. **不要为修 upstream hit1 而携带 step3**——实证无效（+0.1pp）。把 step3 当 hit1 修法会误投治理成本、掩盖真因。
2. **真因排查方向**：11-10 重训的 **cohort（W2 7周窗）/ loop_rem / expected_delay / lineprob** 的窗/regime——尤其 D→E 的 +11.2pp 主质量。建议下一步对 delay/lineprob/loop_rem 做单独换回消融，定位单表杠杆（本轮 E 为组合臂，未逐表拆）。
3. **step3 的正确作用域**：SEG38 收尾段高 ratio 双峰对（282 对，ratio≤49.65）+ rem 回退车的点值显示准确性。但注意：对**段内二值计数**清洗反而**加重高估**（段内偏置 +87.45→+88.09，因 rem 降→更多段内车计 hit）；对**段生存软计数（seg=1）**rem 表根本不消费（见 §6）。故 step3 不宜作为段内修法。

---

## 6. 分两问（F7：计数侧 vs 点值侧）

- **② 点值侧（二值 hit + by_vehicle 显示，本消融主测）**：清洗对 upstream hit1 近乎无效（+0.1pp）；退化是多表窗/regime。清洗对 rem 回退车（缺 cohort）的点值显示仍有意义，但非 hit1 杠杆。
- **① 计数侧（生存软计数臂 seg=1）**：seg 分支（`predictor.py:708-714`）消费 `seg_survival_p`（gap 条件化经验生存），**不消费 rem 表** → rem 清洗对计数侧**完全无关**；封存尾车由右删失（rem=∞→哨兵 10^18，进 n、p=0）天然吸收（`06_learn_seg_survival._censor` / `seg_survival_p:216`）。**计数侧无需 step3 清洗**（确证段生存开启方案审核 F7）。

---

## 7. 治理与红线复核

- **臂B 建表治理**（version_lock）：首建无既有表→跳过快照；`learn_version_log.md` 记 before（firstbuild）+ after 两行（hash `1f04fb3b54e2`/5403，reason `p05_step3_ablation_armB_16w_cleaned`，approved_by `qoder-p05-ablation(20261112)`，消融用非生产重训）。
- **生产表未覆盖**：`dim_remaining_time` 建表前后指纹均 `7f84a3dfe3f6`（脚本内 assert 通过）。
- **冻结基线 intact**：`.scratch/replay_m5_w5.json` md5 = `0e9844477727bad79b9925f250658427`（实验前后两次复核）。
- **DB 写范围**：仅 `dss.dim_remaining_time_16w_cleaned`（DROP+CREATE）；其余全 SELECT，`SET TIME ZONE 'Asia/Shanghai'`。
- **tracked 文件**：仅 `docs/learn_version_log.md`（任务书明确授权的治理追加）；`topology/*`、`.gitignore` 改动为他方既有产物，非本轮所为。探针/中间产物全在 `scratch/`（gitignore）。
- 运行：`conda run --no-capture-output -n paint-dss python -u`（P01/P29）。

## 8. 产物清单

- 报告：`output/工单B-step3清洗脱节消融-qoder_20261112.md`（本文件）
- 臂B 表：`dss.dim_remaining_time_16w_cleaned`（`1f04fb3b54e2`/5403，725 双峰对清洗）
- 建表脚本：`scratch/qoder_p05_build_armB.py`；双峰对清单 `scratch/qoder_p05_bimodal_pairs.json`
- 三臂探针：`scratch/qoder_p05_ablation_probe.py` / `.log` / `_summary.json`
- 定位探针：`scratch/qoder_p05_locus_probe.py` / `.log` / `_summary.json`
- 治理：`docs/learn_version_log.md`（before/after 两行）

> 一句话：**控窗三臂证明 step3 清洗对 upstream hit1 几乎无效（+0.1pp / 19.4pp 缺口）；定位探针证明退化主质量在 cohort/loop/delay 等非 rem 表（~72%），rem 表贡献是覆盖度而非清洗；代码机理（eff=0 先走 cohort p50、rem 仅回退）解释为何清洗够不到 hit1。主线重训不应为修 hit1 携带 step3，应排查非 rem 表的窗/regime。**