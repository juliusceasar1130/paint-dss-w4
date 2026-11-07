# 工单 B 第 1 步（CDF 概率命中）落地 — 复审报告（codebuddy）

> 2026-11-05。复审方 codebuddy，审核只读。任务书 `scratch/herdr_brief_cdf_review.md`（全文已读）。
> 复审对象：`spike_w3/predictor.py`（`cdf_hit_prob`/`resolve_rem_row`/命中缝）、`spike_w3/common.py`（`DSS_CDF_HIT_ENABLED`）、`.env.example`、`tests/test_w3_cdf_hit.py`、`scratch/prod_cdf_validate.py` 与 `scratch/prod_cdf_validate_out.json`。
> **本报告所有数字均从 `*_out.json` / DB 重新读取计算，未照抄任务书；机制判断由本复审独立推演，并另写了独立第三种实现交叉验证。** 与 pi 复审（`output/工单B-CDF落地-复审_pi_20261105.md`）多处结论一致，但均为我独立取证后再对照，非转录。

---

## 〇、结论速览

| 项 | 裁定 |
|---|---|
| **落地代码正确性** | **正确**：公式转录、7 条回退、开关默认 0、接线、零漂移，全部独立复现通过 |
| **预注册门（合议步 1：6 高产 ≥5/6 且 15 班 ≤9.90，Arm5 表）** | **达标**（P3 = 6/6 + 9.35%；默认协议 D1 = 6/6 + 7.76%，亦达标） |
| **四臂交叉验证可复现性** | **完全复现**（重跑 4m09s，产物 md5 逐字节相同，全臂逐班 Δ=0） |
| **证据/治理** | **有重大缺口**：协议错配无指纹、P1 整臂漏报、机制归因错、代价漏报、P3=Arm50 非独立、σ 无上界、在线帧未接线 |
| **总裁定** | **PASS with Minor（有条件通过）— 可进第 2 步（限 `predict()` 侧离线实验），但须先补齐 §四 的 4 项前置；不得据此开启生产开关** |

**一句话**：代码没写错，但"落地证明了什么"被高估了——所有臂都在**强制 SEG=1/U3=1** 的非默认协议下跑，且真正可部署的那条臂（P1）被略去；机制归因（低产日）和代价范围（2 班 vs 4 班）都不准；在线看板压根没接这个开关。

---

## 一、逐条裁定（任务书第三节 8 点）

### 1. 数学正确性 — 裁定：**公式自洽成立；统计建模正确性仅部分成立**

**（a）σ 推导与量纲：自洽，任务书的"量纲失配"担忧是伪命题。**
- `sigma = (ln p90 − ln p50)/z90` 正确：log-normal 下 `p90 = median·e^{σ·z90}`，故 `ln p90 − ln p50 = σ·z90`。我的独立数值积分（`scratch/codebuddy_cdf_independent_20261105.py` §B）验证 `Φ((ln p90−ln p50)/σ) = 0.900000000` 对 3 组 p50/p90 成立。
- **σ 是无量纲量**（`ln(p90/p50)` 是两个时间的比值取对数，与 α/路径/cohort 缩放无关——缩放同时乘到 p50、p90 上会被 log 相减消掉）。`(ln thr − ln rem)` 同样无量纲，`z` 无量纲，`Φ(z)` 是概率。因此 **σ 与位置参数不存在量纲失配**。`thr=budget·α`（秒）、`rem`（秒）、`p50/p90`（秒）单位一致。`predictor.py:56-60`、`common.py` 无单位转换，核对无误。
- 闭式 `erf` 与独立数值积分（Simpson 积分标准正态 PDF，**不用 erf**）在 140 组 `(row×rem×thr)` 网格上 `max|Δ| = 6.37e-14`（§A）。公式转录无误。

**（b）但用"点值 rem 当位置参数"确有 2 处实质偏差，均属 as-designed 工程近似，非实现 bug：**

| # | 偏差 | 证据 | 后果 |
|---|---|---|---|
| B1 | **位置参数是 mean 而非 median** | `rem_of` 的 shift 模式消费 **mean 列**（`predictor.py:82-84` 明注「rem 消费 mean 列」；`eta_v2.py:326-334` `resolve_hierarchical(mode='shift') → row[1]`）。而 log-normal 的位置参数 μ = ln(median)，`mean = median·e^{σ²/2}` | 把 mean 当中位 → 中心偏高 → **P 系统性偏低估**。我的 §C 实算：`thr=rem` 时代码 P=0.5000，正确 P（含 `+σ²/2` 项）= **0.6659**（σ=0.857，偏 16.6pp）/ **0.7197**（σ=1.164，偏 22.0pp） |
| B2 | **σ 的条件层级与位置参数不一致** | σ 取自学表**无条件总体**的 p50/p90 离散度；`rem` 是已按 α/路径/cohort/flag 条件化的点估计 | 把总体总离散度套到已条件化点上，倾向**高估不确定度**（把概率往 0.5 压），是异质性/条件层级错配，不是量纲错配 |

契约（BM 任务卡 + 合议）**明确拍板**"位置参数用点值 rem"，故实现忠实；但应像 `U3`（`.env.example:173-174` 自述「工程近似、非严格概率推导」）一样在文档标注，或评估改用 `rem·e^{−σ²/2}` 作中位。**裁定：数学自洽成立，建模正确性部分成立。**

### 2. 回退完备性 — 裁定：**7 条本身完备正确；但护栏不完备（漏 σ 上界）+ 2 处口径不一致 → 整体不成立**

7 条逐一核对（`predictor.py:36-60` 与命中缝 `:330-334`）：

| 契约回退 | 代码 | 核对 |
|---|---|---|
| `thr ≤ 0` | `:47-48` → `0.0` | ✓（注意：这是特判返回 0，**不是**"回退点值"；`thr=0` 时点值语义也是 0，一致） |
| 表行缺失 | `:50` `row is None` → point | ✓（且 `resolve_rem_row` 缺失返 None，`:74`） |
| `p50 ≤ 0` | `:54` | ✓ |
| `p90 ≤ p50` | `:54` | ✓（此关已保证 `sigma>0`，`math.log` 无域错） |
| `sigma ≤ 0.05` | `:57-58` | ✓（`_CDF_MIN_SIGMA`，单向护栏） |
| `rem ≤ 0` | `:50` | ✓（含 `rem is None`） |
| `flag ∈ {1,2}` | `:330` 排除，落到点值 `:335-336` | ✓（与 pi Arm50 同口径） |

- **`mean` 列未用**：合理（与位置参数冲突，避免第三个中心）；但它引出 B1（见点 1）。
- **`n` 门与 `rem_of` 一致**：`resolve_rem_row` 用 `row[-1] >= eta_v2.MIN_N(30)`（`predictor.py:72`），`rem_of` 走 `resolve_hierarchical(min_n=MIN_N)`（`eta_v2.py:332`），**一致** ✓。我的 §E 合成验证 `n=5` 时整行被弃、落回点值。
- **遗漏 1（有真实工程后果）：无 σ 上界**。只有 `_CDF_MIN_SIGMA=0.05` 下界。我对生产表 `dss.dim_remaining_time` 只读查询（`scratch/codebuddy_cdf_sigma_db_20261105.py`，`SET TIME ZONE 'Asia/Shanghai'`）：1772 有效行（`p50>0, p90>p50, n≥30`），σ p50=0.871 / p90=1.289 / p99=2.771 / **max=3.8325**，**σ>1.5 有 109 行**、>1.2 有 246 行。σ=3.83 时 `rem=5×thr`（阈外 5 倍）的车**仍记 P=33.72%**；σ=1.5 → 14.16%。即远阈外车被大量灌水，正是点 5 退化的放大器。建议加 `_CDF_MAX_SIGMA`（1.0~1.2）超界回退点值。
- **遗漏 2：层级链另抄一份**。`resolve_rem_row`（`:70-73`）复制了 `_model_tiers`+`MIN_N` 逻辑而非复用 `eta_v2.resolve_hierarchical` 的整行版本；一旦表键约定变化，两处漂移。
- **口径不一致 1**：`flag` 排除用**原始 139 位** `v.flag`（`:330`），而 `rem_of` 的引擎用 `resolve_effective_flag`（`eta_v2.py:627-628`，含 137 位/出炉/出环守卫）。raw `'2'` 但 effective `'0'` 的车：rem 用干净基线算，却被 CDF 排除。属 as-designed（对齐 Arm50），但内部不自洽。

**裁定：7 条回退无误，但"覆盖全部退化情形"不成立（漏 σ 上界，且 2 处口径不一致）。**

### 3. 零漂移可信度 — 裁定：**成立（代码级 + 实证），但任务书论据错位、证据面不足**

- **结构性证明（最强）**：`git diff spike_w3/predictor.py` 在 `predict()` 内只**新增**一个受开关门控的 `elif`（`:330-334`），谓词首项即 `cfg.cdf_hit_enabled`；`cdf_hit_enabled=0` 时该分支不执行，控制流落到**未改动**的 `elif (rem/alpha) <= budget_seconds: hit += 1`（`:335-336`）。`hit` 初始为 `int 0`（`:312`），关闭时全为 int，`pred` 类型/值逐位不变。`common.py` 只加一个默认 0 的字段 + `_env_strict01` 解析（`:202`、`:282`）。→ **构造性零漂移**。
- **实证**：`P0 ≡ Arm0` 我复核 **26/26 逐班 float 精确相等（maxabs=0）**，且跨 `prod_cdf_validate_out.json` 与 `pi_rev_19_cdf_out.json` 两个文件都成立；我的 §E 直接驱动 `predict(CDF=0)` 得 `pred=2.0`（独立期望 1+0+1+0）精确一致。
- **论据错位**：`Arm0` 是 pi 的 `run_pred()` **重实现**，不是改动前的 HEAD 版 `predict()`。`P0≡Arm0` 证明的是「生产 `predict()` 与 pi 工装同值」（接线正确），**不覆盖**「vs 改动前生产代码」。任务书把它当"零漂移 vs 生产基线"是论据错位（结论对）。
- **还缺的证据**：① **pred MD5 级 / 全量事件流消融**——验证脚本只在 **5h 锚点 26 班**取值（`prod_cdf_validate.py:823` `if anch_h == 5`），未覆盖全锚点/全时刻；② 一条冻结回归单测断言「CDF 关 == 改动前基线」；③ `P0=5.74%` **不是法定基线**（冻结 `.scratch/replay_m5_w5.json` = 5.59%，合议 §一.10 把 5.74 列为 "both_stop"），且 `P0≡Arm0` 只在 **SEG=1/U3=1** 配置下验证（生产默认 SEG=0/U3=0，`.env.example:157/175`）。

**裁定：零漂移结论成立，但需补 ① 全量 MD5 消融 ② 冻结回归单测 ③ 协议指纹标注。**

### 4. P3 = Arm50 是否证明实现正确 — 裁定：**不成立（非独立验证）；本次复审已补独立第三种实现**

- 数字一致**属实**：`P3_Arm5tbl_CDFon` vs `Arm50_A5_CDF`（跨两个 JSON）**26/26 逐位一致，maxabs=0**；`P0≡Arm0`、`P2≡Arm5` 同样 0 diff。我全部重算确认。
- **但这不是独立交叉验证**：`predictor.cdf_hit_prob`（`:36-60`）/`resolve_rem_row`（`:63-74`）与 pi `scratch/pi_rev_19_cdf.py:604-620` 是**同一公式的两次抄写**，共用同一回放驱动、同一张 `wfull_*` 表、同一 `build_window_tables_3level`。一致只能覆盖"转录/接线错误"，覆盖不了"公式/建模错误"（同一个错误抄两遍照样相等）。
- **且两份代码有 3 处结构差异，等价是数据依赖（休眠）而非结构等价**：

| 差异 | 生产落地 | pi Arm50 |
|---|---|---|
| 前缀层级链 | `_model_tiers` → `[bt, bt[:2], ALL]`（2 字符，`eta_v2.py:281-290`） | `[bt, bt[:3], ALL]`（3 字符，`pi_rev_19_cdf.py:607`） |
| 样本门 | `row[-1] >= MIN_N(30)`（有） | 无 |
| thr 下界 | `thr<=0 → 0` | `math.log(max(thr,1.0))` |

  我的 §D 合成反例：同一辆车、精确层缺失时，生产链取到 `(st,'2N')`（σ≈0 → 回退点值 **P=1.0000**），Arm50 链取到 `(st,'2N5')`（σ=0.4 → **P=0.8446**），**单车差 15.54pp**。本次 26 班相等只因**都命中 exact 层**。
- **是否需要独立第三种实现：需要，且我已做**（`scratch/codebuddy_cdf_independent_20261105.py`）：
  - §A 数值积分 CDF（不用 erf）vs `cdf_hit_prob`：140 组 max|Δ|=6.4e-14；
  - §B σ 自洽性；§D 两条链分歧反例；
  - §E **直接驱动 `predict()`**（monkeypatch `rem_of` + stub conn/池）独立重算 Σ hit：`predict(CDF=1) pred = 2.141401940` vs 独立期望 `2.141401940`（Δ=-3.2e-14）；CDF 关 `=2.0`；`n=5` 回退点值 `=2.0`；`flag∈{3,'-'}` 也走 CDF 复现。
  - **结论：公式与接线确实正确——但这是本次复审补的证据，不是主 agent 的 `P3=Arm50`。**

**裁定：数字一致属实，但"证明实现正确"不成立；须独立第三实现（已补），主 agent 不应把该等式表述为独立验证。**

### 5. KW42 10-12_day 退化（+19.6pp）— 裁定：**方向对、归因错、代价漏报、护栏方案不成立**

**逐班独立复核**（`scratch/prod_cdf_validate_out.json` 的 `arms`/`diag`/`act`）：

| 项 | 值 |
|---|---|
| act | **201** |
| `A` / `hit`(P2) / `pred`(P2) | 83 / 132.35 / **215.35**（`+7.14%`） |
| `alpha` | **0.40**（钳底，低产日下探） |
| `budget_h` / `thr=budget·α` | 5.77h / **2.31h** |
| pool / `le_budget`（点值命中数） | **1112 / 152**（即 **86% 的车在阈外**） |
| `pred`(P3) / 误差 | **254.7**（`+26.71%`，**+19.57pp**） |

**归因**：不是"低产日 CDF 放大过估"。精确机制是 **α=0.40 把 thr 压到 rem 分布的远左尾 → 池整体远在阈外 → CDF 对这些点值判 0 的阈外车逐台给正概率 = 单侧灌水，净效应恒为上抬 pred**。判据：11 个 KW42 班中 **9 班 pred UP**（`CDF_pred_move`），仅 10-14_day DOWN、10-13_day 不变。**决定符号的是"既有误差的正负"，不是产量档**：
- **10-16_day：act=492（正常/高产日）、α=1.11、P2 已 +1.23% 贴真值 → P3 +9.99%（+8.76pp）**；
- 10-17_day（act=495）`+4.66pp`、10-17_mid（act=260）`+5.02pp`、10-12_day（act=201）`+19.57pp`。
- 反例：10-14_day（act=559、P2 +25.80% 已过估）CDF 反而 DOWN 略改善（−1.53pp）。

→ **任务书"欠估场景修正 / 过估场景（低产日）放大过估"是表象**；"低产日"作为条件既不充分也不必要。

**代价漏报**：任务书只列 `10-12_day +19.6pp`、`10-17_day 5.7→10.4`（2 班）；实际 **4 班退化**：`10-12_day +19.57`、`10-16_day +8.76`、`10-17_day +4.66`、`10-17_mid +5.02`（P2→P3）。另 **Arm50 的 KW42 在任务书写成「—」，但 `pi_rev_19_cdf_out.json` 里实为 `10.56%(4/11)`，与 P3 完全相同**（见 §三 M4）。

**护栏评估**：
- **"按产量档 / 预算比例收缩"不成立**：10-16_day（高产 492）退化幅度（+8.76pp）与 10-12_day（低产 201）同向，Δpred 与产量档无单调关系。
- **"只在欠估场景启用 CDF"不可实现**：`act` 是班末真值，5h 锚点预测时未知 → **数据泄漏**；任何按误差符号的门控都犯此忌。
- 可行的 **leakage-free 护栏**（按"池-阈值结构"而非产量）：① **σ 上界**（见点 2，直接掐掉远阈外灌水）；② **概率收缩因子** `P' = λ·P + (1−λ)·point`，λ 作新 `DSS_*` 参数，连续插值点值↔CDF；③ **软带**：仅 `|ln(rem/thr)| ≤ kσ` 的车软化，远阈外/远阈内保持 0/1；④ 单侧化（阈外不计，但会把中班"收益"清零——恰恰证明中班收益来自灌水，见点 6）。

**裁定：方向（CDF 双刃）对；机制归因错；代价漏报 2 班；所提护栏方案需重设计。**

### 6. 中班仍 13.96%（2/6）／第 2 步顺序 — 裁定：**顺序大体正确，但不应先做"低产日护栏"，且须补 3 项前置**

- 中班是最大盲区（合议 §二.6，27 臂无一改善），step 2 判据明确（6 中班 ≥4/6 且 KW43/44 不回退），且是 `predict()` 侧**离线实验**，无上线风险 → **可进第 2 步**。起点 P3 中班 `13.96%(2/6)`，逐班 `14.66/7.38/5.16/13.26/33.36/34.06`，要 4/6 须修掉 2 个（33.36/34.06 两班最硬），难度须如实预估。
- **但"先做低产日护栏"不成立**：① 基于产量档（点 5 已证伪）；② "只在欠估启用"需 act（泄漏）；③ step 2 会改 budget/判据 → 池相对阈值的结构会变 → 现在调好的护栏到时失效，等于在同一不等式上叠加两个机制却未隔离（合议已冻结 α 作受控基线，同理）。
- **更关键的顺序风险（我独立复核后采纳并强化）**：CDF 的净效应是**近乎恒定的正向 hit 抬升**，当前"中班改善"很大程度是**碰巧补上点值法的系统性低估**（P2 中班误差 −9.5%~−43%，偏置抵消）。若先落 CDF 再做 step 2（预算重学/判据解耦把低估修掉），**CDF 的正偏置不会跟着退 → 叠加成系统性高估**——正是 `.env.example:162` 自己点名禁止的「偏置抵消伪象」（U3/seg 已踩过）。→ **step 2 完成后必须重测 CDF，不得把 CDF 收益先冻结进基线。**
- **另 2 项前置**：① 协议/证据先对齐（否则 step 2 的"KW43/44 不回退"比较基准含混）；② **合议 step 0（KW42 门口径三选一拍板 + `docs/replay_registry.md` 协议指纹登记）未见完成记录**，而 step 1 已使 KW42 回退（Arm5 表 PASS 5→4；生产表/默认协议 7→4），KW42 被合议声明为"非回退约束"。

**裁定：中班优先顺序正确；低产日护栏不前置；须并行补齐「证据对齐 + step 0 拍板 + step 2 后重测 CDF」三项。**

### 7. 设计需求对齐 — 裁定：**成立（忠实契约），2 处 Minor 文档瑕疵**

逐条对照 BM 任务卡 + `output/工单B开发方向-三方合议_20261105.md` §四步 1：

| 契约 | 落地 | ✓ |
|---|---|---|
| 零新表零新键（只用表内 p50/p90） | 仅改 `predictor.py`/`common.py`/`.env.example`/tests/scratch，无新 `dss` 表、无新键 | ✓ |
| 开关默认 0、严格 1/0 | `common.py:202` 默认 0、`:282` `_env_strict01`；`.env.example:170` `=0`；单测 `:135-152` | ✓ |
| 禁与 α / Cap 叠加 | CDF 只在命中缝替换 `hit`，**不动** `alpha` 状态机、不动 `cap_map` 解包/钳制逻辑；α 仅经 `thr=budget·α` 复用（与点值 `rem/α≤B` 同一不等式） | ✓ |
| log-normal，σ 由 p50/p90 定 | `predictor.py:56` `z90=1.2815515655446004` | ✓ |
| 位置参数用点值 rem | `:59` | ✓ |
| 7 条回退、`flag∈{1,2}` 排除 | 见点 2 | ✓ |
| 以 Arm5 表形态回放 KW42 + KW43/44 | `prod_cdf_validate.py:843-850` P2/P3 用 `wfull_peak/wfull_base` | ✓ |

**Minor 瑕疵**：
1. `.env.example` 出现**两个「第 10 节」**：`:165` CDF 与 `:177` 工单 A 二维门控，新节插入后未重排编号。
2. 未像 `U3`（`:173-174`）那样标注 CDF 为「工程近似、非严格概率推导」（点 1 B1/B2）。
3. 任务书 §一「改动文件」表**漏列 `GLOSSARY.md` / `PITFALLS.md`**（`git status` 显示二者有修改，属同日二轮合议术语/踩坑录入，非本步代码改动，但清单应对账）。

**裁定：忠实执行契约，成立（Minor）。**

### 8. 有无完全漏掉的风险 — 裁定：**有 4 项（2 项重大）**

| # | 风险 | 证据 | 影响 |
|---|---|---|---|
| **X1（重大）** | **在线看板/帧未接这个开关** | `alert_engine.py:99-100` 明示「`pred_fn` 返回值的 `A`/`pred` 字段不采信，仅用 `by_vehicle`」；`_split_pool` 自算点值 `hit += 1`（`:174`）；`dashboard.py:175` 用之；`02_shadow_replay.py:573` 与 `04_m5_acceptance.py:334-341` 则消费 `predict()` 的 `pred` | 开关打开后**在线帧 pred 不变、法定回放/验收 pred 变** → 验收口径撕裂。开关只落在 `predict()`，M6 在线验收收的是帧。**上线前必须接线或显式声明 step 1 仅 predict() 侧** |
| **X2（重大）** | **σ 无上界** | 见点 2：生产表 109 行 σ>1.5、max 3.83，5×thr 仍记 33.72% | 远阈外灌水放大 KW42/中班退化 |
| X3 | **flag 口径不一致** | `:330` 用 raw 139 位 `v.flag`；`rem_of` 经 `eta_v2.py:627-628` 用 `resolve_effective_flag`（137/出炉/出环守卫） | raw `'2'` 但 effective `'0'` 的车：rem 用干净基线，却被排除 CDF |
| X4 | **`hit` int→float 外溢面** | `predictor.py:312` `hit=0`；CDF 开 → float → `pred` float。`04_m5_acceptance.py:183-184` `_fmt_n = str(x)` → 报告出现 `254.6789…`；`03_alert_backtest` pred 变 float；`calc_g2`（`replay_m5_w5.py:93`）/ `cap_bound`（`hit>cap_budget`）/ `min(hit, cap_budget)` 对 float **数值正确** | 仅**格式/观感**，无数值错误。注意 `DSS_SEG_SURVIVAL_ENABLED=1` 时 `seg_survival_p` 已使 hit 为 float（`predictor.py:205`），**非新类型类**；另 `DSSConfig` 新字段会进 `bootstrap` 的 `config_echo=asdict(cfg)` 快照多一键。建议展示层格式化或 `round(hit,3)` |

补充：**测试面缺口**——15 条单测只测 `cdf_hit_prob`/`resolve_rem_row`/`load_config`（`tests/test_w3_cdf_hit.py`），**无一条走 `predict()` 新分支**：「开关开时 hit 变化」「`flag∈{1,2}` 落点值」「seg 分支优先于 CDF」「MIN_N 门」零覆盖；模块文档串（`:9-11`）只列 4 条回退，漏 `rem≤0` 与 `flag∈{1,2}`。我的 §E 覆盖了这些，但应进仓库单测。另有 **产物可静默重写**：`prod_cdf_validate.py:1038` 输出路径硬编码，复跑即覆盖 `prod_cdf_validate_out.json`（我复跑前已备份，内容未变，但属治理缺口）。

**裁定：有漏判；X1/X2 须在 M6 在线验收前处理。**

---

## 二、独立抽样复现（实测记录，非照抄）

| 项目 | 命令 | 结果 |
|---|---|---|
| 单测 | `conda run --no-capture-output -n paint-dss python -m pytest tests/test_w3_cdf_hit.py -q` | **15 passed in 0.60s** |
| 全套件 | `... python -m pytest tests/ -q` | **791 passed, 1 failed in 39.87s** |
| 唯一失败 | `tests/test_db_smoke.py::test_flag_distribution_product_vehicles` | **预存失败、与本改动无关**：硬编码 2026-10-18 存量快照 `{0:5764124,1:510801,2:239187,-:4927,3:2}`，DB 已续同步，实得 `{0:6266432,1:552701,2:296458,-:5290,3:2}`；该测试是纯 `SELECT … GROUP BY` flag 分布，不触 CDF 任何路径。独立判定：**无关** |
| 四臂交叉验证 | `conda run --no-capture-output -n paint-dss python -u scratch/prod_cdf_validate.py > scratch/codebuddy_cdf.log 2>&1` | **EXIT=0，4m09s**；`SET TIME ZONE 'Asia/Shanghai'` 在脚本 `:501`；产物 md5 `b417dabb…` 与复跑前**逐字节相同**，全臂逐班 `max Δ = 0` → 完全可复现 |
| 独立第三种实现 | `python -u scratch/codebuddy_cdf_independent_20261105.py` | §A 140 组 max\|Δ\|=6.4e-14；§B σ 自洽 0.900000000；§C mean/median 偏差量化；§D 两链反例 15.54pp；§E 直接 `predict()` 接线复算 Δ=-3.2e-14。**全通过** |
| 生产表 σ 只读查询 | `scratch/codebuddy_cdf_sigma_db_20261105.py` | `SET TIME ZONE 'Asia/Shanghai'`；1772 有效行，σ max 3.8325、>1.5 共 109 行 |
| 逐位一致复核 | 跨 `prod_cdf_validate_out.json` × `pi_rev_19_cdf_out.json` | `P0≡Arm0` / `P2≡Arm5` / `P3≡Arm50` 各 **26/26，maxabs=0** |
| 默认配置臂复核 | `scratch/pi_cdf_review_out.json`（pi 产物，我独立重算） | D0 `5.49(7/11)/15.34(6/15)/11.02(6/12)/5.89(5/6)/21.54(1/6)` → D1 `13.19(4/11)/7.76(9/15)/6.30(9/12)/3.79(6/6)/16.81(3/6)` |

**DB 只读核验**：`prod_cdf_validate.py` 全文无 INSERT/UPDATE/DELETE/CREATE/DROP；`_rebuild`（`01_boot_online.py:221-233`）与 `dead_sweep`（`stream_pipeline.py:476-501`）只做内存状态 + `bootstrap` 的 SELECT，脚本未调用 `record_dead_audit`（唯一写 `dss.work_alert_log` 的入口）。→ 本次复跑 DB 仅 SELECT。

---

## 三、主 agent 错判 / 漏判清单（正确值 + 证据）

> 按重要性排序。**M1/M2/M3 是本次复审最重要的三项**，均影响"落地后生产会怎样"的结论。

| # | 错判/漏判 | 任务书原文 | 正确值 / 事实 | 证据 |
|---|---|---|---|---|
| **M1（最重要）** | **协议错配 + 无指纹**：四臂全在强制 `SEG=1/U3=1` 下跑，却用「生产 predict / 生产基线」措辞 | 「P0 生产 predict + CDF关（生产原表）」「+19.6pp 是 CDF 的代价」 | 交付默认 `SEG=0/U3=0`（`.env.example:157/175`），法定回放同样默认（`replay_m5_w5.py`）；`prod_cdf_validate.py:832-834` 强制 `DSS_SEG_SURVIVAL_ENABLED=1`/`DSS_U3_PL_WEIGHTED_DELAY=1`/`BUDGET=stop`，`:836/:844` `seg_survival_enabled=1`。**P0/Arm0=5.74% 是合议 §一.10 的 "both_stop" 基线，非冻结法定 5.59%**。默认配置下（D0→D1，我独立重算）KW42 **5.49→13.19（+7.70pp，PASS 7→4）**、11 班 **10 班变差**；15 班 **15.34→7.76**、中班 **21.54→16.81（1→3/6）**。同一张 Arm5 表仅协议不同差 5.07pp（5.49 vs 10.56）→ 表中"收益/代价"混入协议效应 | `prod_cdf_validate.py:830-850`、`.env.example:157/170/175`、合议 §一.10、`pi_cdf_review_out.json` D0/D1、`docs/replay_registry.md:11`、PITFALLS P31 |
| **M2** | **P1 整臂漏报** | 「四项交叉验证」表只列 P0/Arm0/P2/Arm5/P3/Arm50 | `prod_cdf_validate_out.json` 有 **`P1_Prod_CDFon`（生产原表 + CDF 开）** 完整逐班数据，任务书表/净效应/代价三节**完全未提**：KW42 **14.16%(4/11)**（vs P0 5.74%(7/11)，**+8.42pp**）、15 班 15.41%(7/15)、12 正常 6.82%(7/12)、6 高产 4.97%(5/6)、6 中班 **23.46%(2/6)**（vs P0 14.44%，中位反而恶化 +9.02pp）。这是**唯一**反映"当前生产表打开开关会怎样"的臂，报告收益却全部挂在未部署的 Arm5 表上 | `scratch/prod_cdf_validate_out.json` `arms/g2.P1_Prod_CDFon`、`prod_cdf_validate.py:835-841` |
| **M3** | **机制归因错 + 代价漏报** | 「CDF 双刃——欠估场景修正；过估场景（低产日）放大过估」「代价：PASS 5→4；10-12_day +19.6pp、10-17_day 5.7→10.4」 | 真因是「**池整体远在阈外 → 阈外灌水、pred 单向上抬**」，与产量档无关：9/11 KW42 班 pred UP；**正常/高产日 10-16_day（act=492，P2 已 +1.23% 贴真值）→ +9.99%（+8.76pp）**、10-17_day +4.66pp、10-17_mid +5.02pp 同样退化。**退化共 4 班（+19.57/+8.76/+4.66/+5.02），任务书只列 2 班**。10-12_day 细节：α=0.40、thr=2.31h、le_budget 152/1112（86% 阈外）、hit 132.35→pred 254.7（+39.35） | `prod_cdf_validate_out.json` `diag`/`arms`；本复审 §一.5 逐班表 |
| **M4** | **Arm50 的 KW42 写成「—」** | 「Arm50 \| — \| 9.35% \| …」 | `pi_rev_19_cdf_out.json` 里 `Arm50_A5_CDF.KW42 = 10.56%(4/11)`，**有值且与 P3 完全相同**。数据存在、恰好把 "P3=Arm50 逐位一致" 补到 KW42 列（对齐更强），但被漏填 | `scratch/pi_rev_19_cdf_out.json` `g2.Arm50_A5_CDF` |
| **M5** | **零漂移论据错位** | 「P0 ≡ Arm0 逐位一致（零漂移）」 | Arm0 是 pi 的 `run_pred()` 重实现，非 HEAD 版 `predict()`；等式证明「接线正确」不证明「vs 改动前」。真正证明是 `git diff` 只加一个受控 `elif`（`predictor.py:330-334`）。另 P0=5.74% ≠ 法定 5.59%；仅在 5h 锚点 26 班、SEG=1/U3=1 下验证 | `prod_cdf_validate.py:823`、`.scratch/replay_m5_w5.json`、本复审 §一.3 |
| **M6** | **把 P3=Arm50 当独立交叉验证** | 「P3 = Arm50 逐位一致（落地与 scratch 对齐）」 | 等价属实（26/26 maxabs=0，我复核），但**同公式、同驱动、同表**，两份代码 3 处差异（2/3 字符前缀、MIN_N 门、`max(thr,1)`）本次只是休眠；我的合成反例同车 **P=1.0000 vs 0.8446（15.54pp）** → 只证明转录/接线。已补独立第三实现 | `predictor.py:36-74` vs `pi_rev_19_cdf.py:604-620`；`codebuddy_cdf_independent_20261105.py` §D/§E |
| **M7** | **漏 σ 上界（单向护栏）** | 点 2「7 条回退是否覆盖全部退化情形」 | 只有 `sigma≤0.05` 下界，无上界。生产表实测 **σ>1.5 共 109 行、max 3.8325**；σ=3.83 时 5×thr 阈外车仍记 **33.72%** | `scratch/codebuddy_cdf_sigma_db_20261105.py`（DB 只读） |
| **M8** | **在线帧/看板未接线** | 点 8 问「快照/看板消费」 | 开关只落在 `predictor.predict()`；`AlertEngine._split_pool` 明确「不采信 pred_fn 的 A/pred」并自算点值 hit → 开关打开后在线帧 pred 不变、法定回放 pred 变，**验收口径撕裂** | `alert_engine.py:99-100/174`、`dashboard.py:175`、`02_shadow_replay.py:573`、`04_m5_acceptance.py:334-341` |
| **M9** | **flag 口径不一致** | 「flag=1/2（返修/黑顶环）走点值」 | 用的是**原始 139 位** `v.flag`，而 rem 用 `resolve_effective_flag`（含 137/出炉/出环守卫）；raw `'2'` 但 effective `'0'` 的车被误排除 | `predictor.py:330` vs `eta_v2.py:627-628`、`resolve_effective_flag:293-323` |
| **M10** | **mean/median 口径未标注**（建模，as-designed） | 「位置参数用点值 rem」 | rem 消费 mean 列，log-normal 位置参数应是 median；`mean=median·e^{σ²/2}`，代码漏 `+σ²/2` → thr=rem 时 P 偏低 **16.6pp（σ=0.857）/ 22.0pp（σ=1.164）**。契约明确拍板，属工程近似，但应如 U3 标注 | `predictor.py:82-84`、`eta_v2.py:332`、本复审 §C |
| **M11** | **测试面缺口** | 「15 条单测」 | 15 条无一走 `predict()` 新分支；文档串只列 4 条回退（漏 `rem≤0`、`flag∈{1,2}`）。flag 排除/seg 优先/MIN_N 门零覆盖 | `tests/test_w3_cdf_hit.py`、本复审 §E |
| **M12** | **治理：step 0 未完成即落地，步 1 门未含"KW42 不回退"** | 合议 §四 步 0「需拍板」 | KW42 门口径三选一 + 协议指纹登记未见完成记录；step 1 已使 KW42 回退（Arm5 表 PASS 5→4、生产表/默认协议 7→4），而合议声明 KW42 是「非回退约束」；步 1 预注册判据只写「6 高产 ≥5/6 且 15 班 ≤9.90」，未含 KW42 约束 | `output/工单B开发方向-三方合议_20261105.md` §四/§五、`docs/replay_registry.md` |
| **M13** | **hit int→float 外溢（Minor）** | 点 8 | `_fmt_n=str(x)`（`:183-184`）→ 报告长小数；数值计算无误；SEG=1 时 hit 本就 float，非新类型类；新 `DSSConfig` 字段进 `config_echo` 快照 | `04_m5_acceptance.py:183-184`、`predictor.py:205/312` |
| **M14** | **文档编号 / 改动清单（Minor）** | — | `.env.example` 出现两个「第 10 节」（`:165` CDF / `:177` 工单A）；任务书改动文件表漏列实际已改的 `GLOSSARY.md`/`PITFALLS.md`；`prod_cdf_validate.py:1038` 输出路径硬编码、复跑静默覆盖产物 | `.env.example`、`git status`、`prod_cdf_validate.py:1038` |

---

## 四、明确结论

### 总裁定：**PASS with Minor（有条件通过）**

**判定依据**：
- ✅ 代码正确、忠实契约、零漂移（构造性 + 实证）、四臂验证完全可复现、预注册门达标；
- ✅ 我补的独立第三种实现（数值积分 + 直接 `predict()` 接线）全部通过，公式与接线确认无误；
- ⚠️ 但证据链存在 M1（协议错配）等 5 项重大缺口，且 X1（在线帧未接线）、X2（σ 无上界）两项风险完全漏掉；这些**不是代码 bug**，是「落地证明了什么」被高估 + 上线前完整性不足。

### 是否可以进第 2 步：**可以（限 `predict()` 侧离线实验），但须先/并行补齐 4 项前置；不得据此开启生产开关**

| # | 前置项 | 理由 |
|---|---|---|
| **P0-1** | **对齐证据链 + 协议指纹**：所有 G2 数字标注协议（法定 5.59 / both_stop 5.74 / 现网 6.70 / 双腿关 23.18）；把 P1、D0/D1 补进报告；按生产默认（SEG=0/U3=0）重述"收益/代价"，而非只看强制协议下的 Arm5 表 | M1/M2：否则 step 2 的「KW43/44 不回退」比较基准含混 |
| **P0-2** | **完成合议 step 0 拍板**（KW42 门口径三选一）+ `docs/replay_registry.md` 登记实验班集/协议指纹 | M12：KW42 已回退且是"非回退约束" |
| **P0-3** | **把「step 2 完成后重测 CDF」注册为硬前置**（偏置抵消风险，见点 6）；**不要**先做产量档/欠估场景护栏（点 5 证伪 + 数据泄漏）；护栏改为 leakage-free 形式（σ 上界 / 收缩因子 λ / 软带），与 step 2 并行评估 | M3、点 6；`.env.example:162` 自禁"偏置抵消伪象" |
| **P0-4** | **上线前补 X1/X2/X3/X4 + 测试面**：在线帧与 `predict()` 口径统一（或显式声明 step 1 仅 predict() 侧）；加 `_CDF_MAX_SIGMA`；flag 改用 effective_flag 口径；补 `predict()` 新分支单测；展示层格式化 float | X1~X4、M7/M9/M11/M13 |

**明确不做的**：① 现在把 `DSS_CDF_HIT_ENABLED` 置 1 进生产（在线帧未接线 + 默认协议 KW42 回退 +7.70pp）；② 按产量档/预算比例收缩的护栏；③ "只在欠估场景启用 CDF"（需 act → 数据泄漏）；④ 把 `P3=Arm50` 继续表述为独立验证。

**与任务书预期不一致之处（明确列出）**：任务书第二节的「主 agent 主张 P0≡Arm0 / P2≡Arm5 / P3=Arm50 逐位一致」三条**数字全部属实、我复核通过**；但任务书把它们分别解读为「零漂移」「调用正确」「落地与 scratch 对齐（隐含独立验证）」——前两条结论对、论据错位，第三条**不成立**（非独立）。任务书「代价（KW42）：PASS 5→4」在 Arm5 表/强制协议下正确，但**漏报 2 个退化班**，且**未披露生产表/默认协议下 7→4、+8.42pp/~+7.70pp 的更大代价**。

---

## 五、红线自检

| 红线 | 状态 | 证据 |
|---|---|---|
| **DB 只读** | ✅ | 复跑脚本 `SET TIME ZONE 'Asia/Shanghai'`（`:501`）；全文无 INSERT/UPDATE/DELETE/CREATE/DROP；`_rebuild`/`bootstrap`/`dead_sweep` 仅 SELECT + 内存状态，未调 `record_dead_audit`；我的 σ 查询脚本仅 SELECT + `information_schema` |
| **受跟踪文件零修改** | ✅ | 复审后 `git status --short` 的 5 个 `M` 文件（`.env.example`/`GLOSSARY.md`/`PITFALLS.md`/`spike_w3/common.py`/`spike_w3/predictor.py`）**全部是主 agent 本轮改动**，我未动其一；我新增文件仅在 `scratch/`（gitignored）与本报告 `output/*.md`（按约定放行）。`tests/test_w3_cdf_hit.py` 为既有未跟踪文件，未修改 |
| **冻结基线 md5 未变** | ✅ | `.scratch/replay_m5_w5.json` md5 = **`0e9844477727bad79b9925f250658427`**（任务书要求值，复跑前后两次核验一致） |
| **未覆盖学表** | ✅ | 未执行任何学习脚本（`05_learn_path.py` 等）、未写 `dss` 任何表；`prod_cdf_validate.py` 只从缓存 `pi_b3_tables_cache.pkl` 读表并内存深拷贝 |
| **不碰 frozen baseline 内容** | ✅ | `.scratch/` 仅读 `replay_m5_w5.json`，无写入 |
| **产物可静默重写的处置** | ✅ 已披露 | `prod_cdf_validate.py:1038` 硬编码输出路径，复跑会覆盖 `prod_cdf_validate_out.json`。我**复跑前已备份**至 `scratch/codebuddy_cdf_out_baseline_20261105.json`（md5 `b417dabb…`），复跑后 md5 **完全相同**、全臂逐班 Δ=0 → 内容未变，但这是治理缺口（M14），如实登记 |
| **审核方只读（不改受审文档/主 agent 产物）** | ✅ | 全程只读；发现的错误以「位置 + 正确值 + 证据」写进本报告，未修改任何受跟踪/受审文件；我的独立脚本、备份、日志、报告均为自有产物 |

---

## 六、证据与产物清单

| 类别 | 路径 |
|---|---|
| 任务书 | `scratch/herdr_brief_cdf_review.md` |
| 受审代码 | `spike_w3/predictor.py`（`:26-28,36-74,312,330-336`）、`spike_w3/common.py`（`:142-150,202,282`）、`.env.example`（`:165-175`）、`tests/test_w3_cdf_hit.py` |
| 验证脚本/产物 | `scratch/prod_cdf_validate.py`（`:501,823,830-850,1038`）、`scratch/prod_cdf_validate_out.json` |
| pi 参照 | `scratch/pi_rev_19_cdf.py`（`:604-620,721-724`）、`scratch/pi_rev_19_cdf_out.json`、`output/工单B-CDF落地-复审_pi_20261105.md`（仅作对照，结论独立取证） |
| 默认配置臂 | `scratch/pi_cdf_review_arms.py`、`scratch/pi_cdf_review_out.json`（D0/D1，本复审独立重算） |
| 三方合议 / 冻结 | `output/工单B开发方向-三方合议_20261105.md`、`docs/replay_registry.md`、`.scratch/replay_m5_w5.json`（md5 `0e9844477727bad79b9925f250658427`） |
| 下游消费 | `spike_w3/alert_engine.py:99-100/160-177`、`spike_w3/dashboard.py:175`、`spike_w3/02_shadow_replay.py:573`、`spike_w3/04_m5_acceptance.py:183-184/334-341`、`spike_w3/replay_m5_w5.py:84-103` |
| 学表/常量 | `spike_w2/eta_v2.py:41,281-290,293-323,326-334,627-628`、`spike_w2/01_learn_v2.py:357` |
| **本复审自有产物** | `scratch/codebuddy_cdf_independent_20261105.py`（独立第三实现）、`scratch/codebuddy_cdf_sigma_db_20261105.py`（σ 只读查询）、`scratch/codebuddy_cdf.log`（复跑日志）、`scratch/codebuddy_cdf_out_baseline_20261105.json`（复跑前备份）、本报告 |

---

*复审完毕。结论：代码正确、门达标、可进第 2 步离线实验；但 M1（协议错配）/M2（P1 漏报）/M3（归因与代价）/X1（在线帧未接线）/X2（σ 无上界）须按 §四 P0-1~P0-4 处理，且 step 2 后必须重测 CDF。*
