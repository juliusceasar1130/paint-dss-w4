# 工单B — retrain_protocol.md 扩围复审 — 复审报告（codebuddy）

> **任务书**：`scratch/herdr_brief_retrain_scope_review.md`
> **被审文档**：`docs/retrain_protocol.md`（2026-11-09 扩围：2D 表 → 2D 表 + 主线车原表；工作区未提交改动）
> **复审角色**：codebuddy（只读审核）｜**日期**：2026-11-09
> **审核范围**：任务书 5 项（表格消费 / 开关切换 / 窗口周期 / N9 红线 / 无计划回退臂）
> **红线遵守**：未修改任何被审文件与项目源码；除本报告外无任何写入。结论均自行读代码 / 只读查询核实，未复制任务书结论。

---

## 一、复审结论

**不通过（需修订后再审）。** 扩围方向（把主线车原表纳入定期检查）本身合理，但被审文档存在 **1 个阻断级事实错误**、**3 个高危错误**、**4 个中危错误**，其中多项是「文档写了流程、代码里没有对应实现」，运维照此手册执行会落空或产生误判。

| 项 | 核实问题 | 判定 |
|:--|:--|:--|
| 1 | 表格消费（老/新方法、p5/p8 非学表） | **通过**（新方法不消费学表、p5/p8 动态现算均属实）；但主线原表**表名与清单**有误（F6/F7） |
| 2 | 开关切换（两条路径） | **机制通过**；「重训优先级随开关变」的 =1 侧理由基于错误前提（F5） |
| 3 | 窗口/周期（7 周窗） | **不通过**：主线原表「7 周窗」无实现、无入口（F4） |
| 4 | N9 红线修订 / 版本锁定治理 | **不通过**：「旧 N9 作废」与代码矛盾且文档内部自相矛盾（F2）；主线原表治理未接线（F3） |
| 5 | 无计划回退臂 | **不通过（阻断）**：回退臂未接线、不消费 rem，是 `pred=A` 的 gap（F1） |

**核心一句话**：文档把「=1 时学表降为回退臂」当成既成事实来论证重训优先级，但 `predict()` 在开关开时**任何情况都不会**落到逐车 ETA；无计划日返回的是 `pred=A`（代码自注「不可靠」），告警层直接跳过该 scope，根本不消费 rem 表。文档 §1、§5 的 N9 修订又与仍生效的 N9 硬门、与文档 §6 自身打架。

---

## 二、逐项核实

### 1. 表格消费（老方法逐车 ETA / 新方法计划量锚 / p5/p8）

**老方法（=0）确实消费 `load_tables` 装载的全套学表。**
`predict()`（`spike_w3/predictor.py:462`）在 `plan_anchor_predict` 返回 `None` 后落到 `:547-631` 的逐车投影：`rem = rem_of(v, t, tables, comp_excl)`（`:577`）→ `rem_of`（`:87-128`）→ `eta_v2.estimate_event_unified(..., tables, ...)`（`:103`）/`estimate_event_net_delay`/`estimate_event`；CDF 命中分支另读 `tables["rem"]`（`:594`、`resolve_rem_row` `:66-72`），段内分支读 `tables["seg_survival"]`（`:582-588`）。`tables` 由 `spike_w2/02_replay_shift.py:381` 的 `load_tables(conn)` 装载（`:99-304`）。→ 老方法消费整包学表，结论成立。

**新方法（=1）确实不消费 rem/cohort/takt 等学表。**
`plan_anchor_predict`（`predictor.py:238-379`）只读 `tables` 的 `A`/`plan`/`p5`/`share`/`day_act`/`p8`/`anchor_A`/`anchor8_A`（`:277-283,310,318,327,354,360,368`），**不读** `rem`/`cohort`/`takt`/`expected_delay`/`*_2d` 等任何学表键；`predict()` 在 `_pa is not None` 时于 `:523-546` 立即返回（`inproc=0`、`by_vehicle={}`），不进入逐车循环。→ 文档 §1 L41「用 A(t)+plan+p5/p8（动态、非学表），不消费 rem/cohort/takt」**准确**。

**p5/p8 确为非学表、不进重训清单。**
`build_plan_anchor_tables`（`predictor.py:382-459`）：`plan` 读静态 `dss.dim_weekly_plan`（`:397`）；`day_act`/`share`/`p5`/`p8` 全部由 `cnt()` 对 `ods.carbody_history` 现算的因果滚动中位（`share` 28d `:416-424`、`p5` 56d `:425-441`、`p8` 56d `:442-458`），**不读写任何 dss 学表**。→ 文档 §1 L47「p5 不做学表、不进重训清单」**准确**。

> 小注：`load_tables` 仍会全量 `SELECT` 全部学表（不论开关），属装载侧冗余，不构成「预测消费」，与文档口径不冲突。

**但文档列的主线车原表表名 / 清单存在错误与漏列（详见 F6、F7）。**

### 2. 开关切换（DSS_PLAN_ANCHOR_ENABLED）

**机制属实。** `spike_w3/common.py:204,293`：`plan_anchor_enabled=_env_strict01("DSS_PLAN_ANCHOR_ENABLED", 0)`（默认 0）；`plan_anchor_predict` `:272` `if not cfg.plan_anchor_enabled: return None`；`predict()` `:522-546` 据此二选一（非 None→计划量锚立即返回，None→逐车 ETA）。本地 `.env:158` 为 `DSS_PLAN_ANCHOR_ENABLED=1`、`.env.example:197` 为 `0`，文档「=1（现行生产）」与本机一致。

**但「重训优先级随开关变」的论证不可靠（F5）**：=1 侧「学表是回退臂、重训保回退质量」的前提「回退臂消费 rem」被 F1 证伪。开关本身只切换「是否用计划量锚」，并不存在「开关开→学表成为已接线的回退臂」这层语义。

### 3. 窗口 / 周期（主线车原表「7 周窗」）

**「7 周（对齐 2D）」对主线原表没有任何实现依据（F4）。**
- W1 学习器 `spike_w1/01_learn_takt.py:980-981` 默认窗 `--win-start 2026-04-14 / --win-end 2026-08-15`（≈4 个月），W2 `spike_w2/01_learn_v2.py:516-517` 同窗（`:468` 自注「与 W1 同窗」），均为显式日期参数、**非 7 周硬编码、非滚动**。
- 文档 §4 的「7 周 / 12 周」滚动窗公式（L84-93）与 §2「唯一入口」`run_2d_learn_pipeline.py`（L53、命令模板 L57-61）只服务 2D 表；文档自己在 L110 / L120 声明该编排器「不碰主线车原表」。全仓无 `*retrain*/*monthly*/*mainline*/*.py` 编排器，无主线原表重训命令。
- §7「部署时重训」6 步（L127-133）只列 2D 重训，未含主线原表；§1 表格「重训方式 = W1/W2 学习器」也未给命令。即：**扩围把主线原表列入范围，却没有落地入口 / 窗口 / 周期**。文档 L7 自己承认「W1/W2 侧无等价定期机制 → 原表成无周期孤儿」，扩围后仍未补机制。
- 旁证：`docs/learn_version_log.md:166` 记录的主线原表最近一次重训是 **2026-11-06 工单B step3 一次性「混合清洗重训」（学习窗 08-22~09-30）**，是人工一次性动作，不是 W1/W2 默认窗、也不是可复现的 7 周滚动月任务。

### 4. N9 红线修订 / 版本锁定治理

**N9 硬门仍在、仍生效，「旧 N9 作废」与代码矛盾且文档内部自相矛盾（F2）。**
- `spike_w3/run_2d_learn_pipeline.py:318-324`：「N9 原表指纹强制比对」`if not n9_ok: print("[N9] FAIL：原表指纹变化 → 判 stale、拒发布"); return 1`，打印 `[N9] PASS：原表指纹不变（零改动）`；`spike_w3/01_learn_2d.py:939,957-958` 在 `learn_2d` 内同样做前后断言。`original_fingerprints`（`01_learn_2d.py:923-926`）覆盖 `dim_remaining_time` + `v2_cohort_remaining`（正是文档点名的两张表）。编排器 docstring `:6,11,19` 仍写「N9 原表指纹基线 / 强制比对 / 绝不 DROP 原表」。
- 旧版文档（git `881c393` 父版）红线原文：「原表指纹前后必须不变（N9 红线）」；§5 L109 现称「旧 N9（原表指纹前后不变）作废」，但 **§6 L120**（本次修订后的同版）仍写「若本次只重训 2D 表，原表指纹应不变（`run_2d_learn_pipeline.py` 不碰原表）」——这正是旧 N9，与 L109 直接打架。代码也从未改动。
- 实质：N9 =「**2D 重训过程不得改动原表**」的一致性门（within-run 前后比对），从来不是「原表永不重训」。新增「原表单独月度重训」是**另一次运行**，与 N9 门并不冲突（fp_before/fp_after 都取新值仍相等）。文档把「新增一个独立重训任务」误写成「修订/作废 N9」，若照字面去删 N9 门反而会破坏 2D 发布安全。应改为「N9 适用范围澄清」而非「作废」。

**version_lock.py 治理流程本身与「登记 before/after」一致，但主线原表重训根本没接该治理（F3）。**
- `spike_w3/version_lock.py` 是通用 helper：`fingerprint`（`:36-58`）、`snapshot`（`:61-70`）、`append_log`（`:73-83`），设计上正是记录 before/after（`:8-13`「指纹变 = 发生重训/漂移」），不强制「不变」。文档 §5 L109「快照 + 指纹 before/after 登记 + 基线失效范围 + learn_version_log」的**意图**与之一致（也合 AGENTS.md「学表基线联动约定」）。
- 但 **`01_learn_takt.py` 全量主线重训路径（`:1005-1079`）无任何 vlock**：直接 `cur.execute(DDL)`（`:1014`，DDL 在 `:60-83` 是 `DROP TABLE IF EXISTS` + `CREATE` 覆盖 4 张主线表）、`learn_jobs`（`:1025-1039`）重写 `dim_remaining_time`/`dim_station_takt`/`dim_future_flag`/`dim_loop_duration`，无 `snapshot`/`append_log`/`fingerprint`、无批准闸门（`--approved-by` 默认 `"user"` 且仅在 `--only-loop` 分支被消费 `:996-997`）。`version_lock` 只接在 `run_loop_only`（`:828-927`），而该函数 `:831` 明写「主线表/takt/future/meta 主线键一律不动」。
- **`spike_w2/01_learn_v2.py` 全文不引 `version_lock`**（grep 无命中），其 DDL（`:28-62`）直接 DROP+CREATE 覆盖 `v2_future_flag`/`v2_cohort_remaining`/`v2_line_prob`/`v2_station_quality`/`dim_expected_delay`/`dim_expected_delay_shift`。
- 即：文档 §1 表格「重训方式 = W1/W2 学习器 **+ 学表版本锁定治理**」与 §5 L109「必须走学表版本锁定治理」**当前对主线原表不成立**。`dim_remaining_time_by_path`（F7，文档写 `dim_path_rem`）反而是 `spike_w3/05_learn_path.py:34,551-568` 自带 vlock，`dim_seg_survival` 由 `06_learn_seg_survival.py:333-344` 自带 vlock——治理是零散接在个别表上，不是「W1/W2 学习器」统一具备。

**「run_2d_learn_pipeline.py 只学 2D、不碰原表」部分属实但表述不完整（F8）。**
写侧属实：编排器 DDL/原子交换只碰 `*_2d`/`*_2d_stage`/`dim_2d_meta`/`dim_model_stability`/set_registry（`:387-417`），治理三件套也只快照 2D 表 + stability（`:326-346`）。但**读侧**：`01_learn_2d.py:489` `_ORIG_REM = "dss.dim_remaining_time"`，2D 的 base 回退链 `LEFT JOIN _ORIG_REM`（`:692-694,739-741`）与 Σ 守恒复算（`run_2d_learn_pipeline.py:139-141`）都**依赖** `dim_remaining_time`。因此 2D 表是从原表派生，月度重训顺序应为「**先重训主线原表 → 再重训 2D**」，否则 2D 用落后 33 天的原表当底座。文档 §7「先重训 2D 表再上线」未提此依赖与主线原表这一步。

### 5. 无计划回退臂（阻断项）

**回退臂未接线、不消费 rem，是 `pred=A` 的 gap（F1）。**

- `plan_anchor_predict`（`predictor.py:238`）在无计划 / 负 H_plan / day_act 缺失 / stale 等分支走 `_fallback(reason)`（`:287-292`）：返回 `{"pred": float(A), "source": "plan_anchor_fallback", "plan_reliable": False, "gated": False, "h_plan": None, ...}`，触发点 `:294-295,300-301,341-342,345-346`。`_fallback` 注释 `:288` 自述「N1：回退 pred=A 不可靠（5h 锚点 A≈act 的 45~60%，系统性欠 40~55%）」。
- 另一路 `stale` 时 `:339/379` 返回 `"plan_reliable": not stale`（=False）但 `pred=h_plan`，同样不消费 rem。
- 关键：`predict()` `:523` `if _pa is not None: return {...}`——`_fallback` 返回的 dict 非 None，**直接返回**，逐车 ETA 路径（`:547-631`，含 `rem_of`/`cdf_hit_prob`）**永远到不了**。开关 =1 时不存在「fall-through 到逐车 ETA」。
- 告警层确认：`spike_w3/alert_engine.py:222-236`——`plan_reliable=False` 时「N-a：plan-anchor 不可靠帧 → **跳过该 scope**（落回原路径 pred=A+0 … 告警误报）」，`continue`；day_total 对称 `:260-271`。即不可靠帧被丢弃，不会改用逐车 ETA。
- 测试亦固化该语义：`tests/test_w3_plan_anchor.py:222-228,257-266` 断言无计划 / 负 H_plan → `source=plan_anchor_fallback, plan_reliable=False`，`:284-294` 断言 stale → `source=plan_anchor`（pred=H_plan）、`plan_reliable=False`。

→ 文档 §1 L41「学表降为『无计划/计划不可靠日的回退臂』——重训仍要做（**回退臂消费 rem**）」、L44「回退臂也不能用落后 33 天的表」**与代码相反**：回退臂当前不消费任何学表。注：该「回退臂仍消费 rem」句源自旧版 2026-11-06 架构注记（git diff 可见），属既有错误被本次扩围沿用并升级为优先级论证。

---

## 三、发现清单（位置 + 正确值 + 证据）

| 编号 | 级别 | 位置（被审文档） | 文档现述 | 正确值 / 事实 | 证据（文件:行号） |
|:--|:--|:--|:--|:--|:--|
| **F1** | **阻断** | §1 L41、L44 | =1 时学表是「无计划/计划不可靠日的回退臂」，「回退臂消费 rem」 | 回退臂**未接线**：无计划/负H_plan/day_act缺失/stale 返回 `pred=A`（`plan_anchor_fallback`）或 `pred=h_plan`（stale），`predict()` 立即返回，逐车 ETA 永不执行；告警层直接跳过该 scope。**不消费任何 rem 表** | `predictor.py:287-295,300-301,341-346,339,379,523-546,547-631`；`alert_engine.py:222-236,260-271`；`tests/test_w3_plan_anchor.py:222-228,257-266,284-294` |
| **F2** | 高 | §5 L109（并与 §6 L120 冲突） | 「旧 N9（原表指纹前后不变）**作废**」 | N9 硬门**仍在且必须保留**：`run_2d_learn_pipeline.py` / `01_learn_2d.py` 仍强制「原表指纹前后不变」FAIL→拒发布；§6 L120 自己也仍要求「只重训 2D 表，原表指纹应不变」。N9 是「2D 重训过程不得改动原表」的 within-run 门，与「原表单独重训」不冲突。应改为「适用范围澄清」，非「作废」 | `run_2d_learn_pipeline.py:6,11,19,264-267,318-324`；`01_learn_2d.py:923-926,939,957-958`；文档 §6 L120；git `881c393` 父版红线原文 |
| **F3** | 高 | §1 L31-36、§5 L109 | 主线原表「重训方式 = W1/W2 学习器 **+ 学表版本锁定治理**」、「必须走学表版本锁定治理」 | 主线原表全量重训**未接 vlock**：`01_learn_takt.py` 全量路径直接 DROP+CREATE 覆盖、无快照/指纹/日志/批准门；`01_learn_v2.py` 完全不引 version_lock。vlock 只接在 `--only-loop`（且该路径明写不碰主线表）及个别 W3 表 | `01_learn_takt.py:60-83,1005-1079,996-997,828-831`；`01_learn_v2.py:28-62`（grep 无 `version_lock`）；`05_learn_path.py:551-568`；`06_learn_seg_survival.py:333-344`；`version_lock.py:36-83` |
| **F4** | 高 | §1 L31-36（窗长列）、§2 L53、§4 L84-93、§7 L127-133 | 主线原表「7 周（对齐 2D）」、月度重训、由 W1/W2 学习器管 | W1/W2 学习器默认窗 ≈4 个月（`2026-04-14~2026-08-15`）、为显式日期参数非滚动；「唯一入口」`run_2d_learn_pipeline.py` 不碰原表；全仓无主线原表重训编排器/命令/7 周窗参数。扩围后仍「无周期孤儿」 | `01_learn_takt.py:4,980-981`；`01_learn_v2.py:4,468,516-517`；`run_2d_learn_pipeline.py:454-455`；文档 §2/§4/§7；`learn_version_log.md:166`（一次性 08-22~09-30 清洗重训）；全仓 glob 无 `*retrain*/*monthly*/*mainline*.py` |
| **F5** | 中 | §1 L40-44 | 「重训优先级随开关变」：=1 学表是回退臂（优先级中）、=0 是主预测器（最高） | 开关仅切换「是否用计划量锚」，机制属实；但 =1 侧「回退臂/优先级中」的理由建立在 F1 的错误前提（回退臂并不消费 rem）。=1 时学表在当前代码里**不参与预测**，谈不上「保回退质量」 | `common.py:204,293`；`predictor.py:272,522-546`；`alert_engine.py:233-236`；见 F1 |
| **F6** | 中 | §1 L34-36 | 主线原表名 `dim_takt` / `dim_path_rem` / `dim_future_*` / `dim_line_prob` / `dim_quality` | 与 `load_tables` 实际读取的表名不符（运维手册按名找表会落空）：`dim_takt`→`dss.dim_station_takt`；`dim_path_rem`→`dss.dim_remaining_time_by_path`；`dim_future_*`→`dss.v2_future_flag`；`dim_line_prob`→`dss.v2_line_prob`；`dim_quality`→`dss.v2_station_quality` | `02_replay_shift.py:246-248,251-253,258-262,281-285`；`01_learn_takt.py:69,73`；`01_learn_v2.py:35,39,43,46` |
| **F7** | 中 | §1 L33、L38 | `dim_loop_remaining` 列为月度重训表；`loop_dur` 列为「静态表不重训」 | ① `dim_loop_remaining` **默认全量模式不重训**（F1 护栏），仅 `--only-loop`/`--include-loop` 才碰；② `loop_dur`=`dim_loop_duration` 是 W1 全量跑每次 DROP+重建的**学表**（逐车 L 分布），非静态配置；③ 消费侧另有 `v2_comp_excl`、`dim_seg_survival` 两张学表未进任何重训清单；④ `dim_remaining_time_by_path`(文档 `dim_path_rem`) 实由 W3 `05_learn_path.py` 学，非 W1/W2 | `01_learn_takt.py:63,77,1011-1014,1038-1039,828-831`；`02_replay_shift.py:244-245,383-384`；`predictor.py:177-195,582-588`；`06_learn_seg_survival.py:2,17`；`05_learn_path.py:34,134` |
| **F8** | 中 | §1 L110、§7 L127-133 | 「2D 重训不碰原表」；部署「先重训 2D 表再上线」 | 写侧属实；但 2D 学习**读** `dim_remaining_time` 作 base 回退链，2D 由原表派生。月度顺序应为「先主线原表 → 后 2D」，且 §7 步骤缺主线原表重训这一步 | `01_learn_2d.py:489,692-694,739-741`；`run_2d_learn_pipeline.py:139-141,387-417` |

---

## 四、核实通过项（留痕）

- 老方法（=0）消费 `load_tables` 全套学表；新方法（=1）`plan_anchor_predict` 只读 `A/plan/p5/p8/share/day_act/anchor_A`，不消费 rem/cohort/takt/`*_2d` 等学表 — **文档 §1 L41 准确**（`predictor.py:277-283,310-379,523-546,577`；`02_replay_shift.py:99-304,381`）。
- p5/p8 = 对 `ods.carbody_history` 的因果 56d 滚动中位现算，`plan` 来自静态 `dss.dim_weekly_plan`，均非 dss 学表、不进重训清单 — **文档 §1 L47 准确**（`predictor.py:382-459`）。
- `DSS_PLAN_ANCHOR_ENABLED` 确实控制 `predict()` 两条路径（=1 计划量锚 / =0 逐车 ETA）；本机 `.env=1` 与文档「=1 现行生产」一致（`common.py:204,293`；`predictor.py:272,522`；`.env:158`；`.env.example:197`）。
- `version_lock.py` 的 `fingerprint/snapshot/append_log` 设计与「登记 before/after 指纹」意图一致（`version_lock.py:8-13,36-83`）——问题不在 helper，在**未接线**（F3）。
- `run_2d_learn_pipeline.py` 写侧确不覆盖主线原表（只 `*_2d` + stability + meta），且 `--approved-by` 硬闸存在（`run_2d_learn_pipeline.py:257-259,326-346,387-417`）。

---

## 五、建议修订方向（仅建议，不代写）

1. **F1（阻断）**：把 §1 L41/L44 的「回退臂消费 rem」改为如实描述——当前 =1 时无计划/不可靠帧是 `pred=A` 的不可靠 gap 且告警层跳过；若要让学表真正成为回退臂，需先在 `predict()`/告警层接线 `plan_reliable=False → 逐车 ETA`（属代码改动，非文档能自圆）。优先级论述相应重写或降级为「待接线」。
2. **F2**：§5「旧 N9 作废」改为「N9 适用范围澄清」：N9 门（2D 重训过程不得改动原表）保留；新增的是「原表另起一次重训」，指纹跨重训会变、按版本锁定登记。消除与 §6 L120 的自相矛盾。
3. **F3**：要么给 `01_learn_takt.py`/`01_learn_v2.py` 全量路径补 vlock 三件套 + 批准闸 + `learn_version_log` 基线失效范围，要么把文档「+ 学表版本锁定治理」如实改为「治理待接线」。
4. **F4**：补主线原表月度重训的**入口脚本、窗口定义、与 2D 的先后顺序、命令模板**；明确「7 周」是否真要对齐 2D（若沿用 W1/W2 默认 4 月窗则改表）。§2「唯一入口」、§7 步骤同步扩围。
5. **F6/F7**：按 `load_tables`/学习器实际表名订正 §1 表格；补 `v2_comp_excl`/`dim_seg_survival` 的归属，订正 `dim_loop_remaining` 默认不重训与 `loop_dur` 非静态。
6. **F8**：§7 增加「先原表后 2D」依赖说明与顺序。

---

## 六、只读声明

本复审为**只读审核**：未修改 `docs/retrain_protocol.md`、任何 `spike_w*` 源码、配置或学表；仅通过 `Read`/`Grep`/只读 `git log|diff` 核实。本报告为本 agent 自身工作产物，按任务书指定路径写出。按 AGENTS.md「审核/复核类 agent 只读原则」，上述错误由主 agent 修订后再交复验。

*复审完毕。*
