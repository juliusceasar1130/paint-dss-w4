# 工单B — 新老方法学表清单与重训机制正确性审核（codebuddy）

> **任务书**：`scratch/herdr_brief_newold_table_audit.md`
> **被审文档**：`docs/retrain_protocol.md`（§0~§8）
> **审核角色**：codebuddy（只读审核）｜**日期**：2026-11-09
> **审核范围**：A（两方法各自消费哪些学表，4 项）/ B（重训机制，4 项）/ C（其他相关，4 项）/ D（是否需补充，2 项）
> **红线遵守**：未修改任何被审文件与项目源码；结论均自行读代码 + 查 `.env`/`.env.example` + PG 只读 `SELECT`（均 `SET TIME ZONE 'Asia/Shanghai'`）核实，未抄文档/任务书结论。本轮为静态审核，未跑 pytest（范围不含回归测试、且未改动代码）。

---

## 一、审核结论

**部分正确，存在 1 处任务书假设错误 + 4 处高危不符 + 6 处中危不符 + 4 处低危/口径问题，需补充。** 文档对「新方法零学表」与「入口三步顺序/窗长/治理」的描述与代码一致，但**表格清单与消费/重训实况脱节**：`dim_loop_remaining` 分类错误且漏重训、W2 周度 p 表不随滚动窗滚动、`dim_seg_survival` 开了开关也不接线、2D 表在当前配置下装载但零消费、静态表清单与代码不符、p8 未定义、`dim_future_flag` 漏列、缺部署表处理对照。

| 编号 | 级别 | 摘要 |
|:--|:--|:--|
| **N-01** | **高** | `dim_loop_remaining` **不是**「特性专属表（仅开关开时消费）」——统一引擎 eff∈{1,2} 环内车**恒消费、无开关**；且不在入口脚本重训范围（切 =0 缺口） |
| **N-02** | **高** | W2 周度 p 表（`v2_future_flag` week≠ALL / `v2_line_prob` 周键）**不随 7 周滚动窗滚动**：入口脚本不传 `--replay-start/--replay-end`，默认写死 W33~W38 |
| **N-03** | **高** | `dim_seg_survival` 即使 `DSS_SEG_SURVIVAL_ENABLED=1` 也**不生效**：生产 `tables` 从不注入 `seg_survival` 键 |
| **N-04** | **高** | 2D 六表+稳定性表在当前生产（`DSS_2D_GATE_ENABLED` 缺省 0）**装载但完全不被消费**；文档列为首要重训对象却未交代消费依赖灰度开关 |
| **N-05** | **高** | 「静态表不重训」清单与代码不符：`purple_whitelist`/`active_set_id` 是 `dim_2d_meta` 的键且每次 2D 重训被重写；`gateway_station` 是硬编码常量；`seg_map` 已 DROP；真正静态的 `dim_weekly_plan` 完全没提 |
| N-06 | 中 | **p8 未被文档定义**（动态/静态参数段只有 p5/day_share/gate_thr+floor） |
| N-07 | 中 | 文档 §1 主线原表清单**漏 `dss.dim_future_flag`**（W1 全量 4 表之一，入口实际重训，DB 实测 4485 行） |
| N-08 | 中 | 缺「部署表处理对照」（按开关状态）；§7 五步线性流程无开关分支 |
| N-09 | 中 | 三张入口外表只给脚本名，**无命令/窗长/何时需要/开关条件** |
| N-10 | 中 | §0 一句话仍写「重训 2D 六表+稳定性（走 `run_2d_learn_pipeline.py`）」，与 F4 后入口 `run_mainline_retrain.py` 不一致 |
| N-11 | 中 | `dim_weekly_plan`（新方法唯一静态输入）文档完全没提，也没说月度同步要一起导入 |
| N-12 | 中 | 在线 dashboard 即使 =1 仍 `load_tables` 全装载 + `_pool_view` 逐车 `rem_of` 消费主线原表（帧显示）；「不消费学表」应限定为 *pred 计算* |
| N-13 | 低 | `dim_remaining_time_by_path` 归在「主线车原表」表内，实为 W5 第三层路径先验（开关专属），易误导 |
| N-14 | 低 | 若干 meta/静态表（dim_learner_meta / v2_learner_meta / dim_2d_meta / dim_2d_set_registry / dim_2d_gate_stats / dim_station_section）未在文档任何清单出现 |
| N-15 | 低 | 文档 §1:38 `dim_expected_delay`/`_shift` 缩写，建议写全名 |
| N-16 | 低 | 老方法「全套主线原表恒消费」略宽：`load_tables` 装载 ≠ 引擎消费（comp_excl/takt/quality/周度 p 生产路径不消费） |

---

## 二、逐项核实

### A. 两种方法各自消费哪些学表

#### A1 新方法（=1）读哪些表/数据源 ✓ 与文档一致

`plan_anchor_predict()`（`spike_w3/predictor.py:238-379`）只读 `tables` 的 `A`/`plan`/`p5`/`p8`/`share`/`day_act`/`anchor_A`/`anchor8_A`（`:277-283,310,318,327,354,360,368`），**不读** `rem`/`cohort`/`takt`/`*_2d` 任何学表键。`predict()` 在 `_pa is not None` 时于 `:523-546` 直接返回（`inproc=0`、`by_vehicle={}`），不进逐车循环。

`build_plan_anchor_tables()`（`predictor.py:382-459`）各数据源：
- `plan` ← `SELECT plan_date::text, day_hours, mid_hours, total_plan FROM dss.dim_weekly_plan`（`:397`）→ **业务周计划表（静态业务输入，非学表）**；
- `day_act`/`share`/`p5`/`p8` ← 全部由 `cnt()` 对 `ods.carbody_history` 现算（`:401-405,414-458`）：`day_act` 当班 [04:45,16:30) 出口计数；`share` 因果 **28d** 滚动中位 `day_act/whole_act`（`:416-424`）；`p5` 因果 **56d**（`cfg.p5_window_days`，`.env:167 =56`）滚动中位 A(5h)/act（`:425-441`）；`p8` 同 56d 滚动中位 A(8h)/act（`:442-458`）。
- `A(t)` ← `a_of()`（`predictor.py:138-152`）对 `ods.carbody_history` 的出口站 `COUNT(DISTINCT "BODY_ID")` SQL，**实时、非表**。

→ **p5/p8/day_share/day_act 全是实时 ODS 事件的因果滚动统计，天天重算，非持久化「学表」**（A2 ✓）。文档 §1:51/57-58 对 p5/day_share 的描述准确。

**无计划/不可靠日回退 `pred=A` 读什么**：`_fallback(reason)`（`predictor.py:287-292`）返回 `{"pred": float(A), ...}`，A 由 `a_of()` 实时算（`:278`）；`no_plan`(`:295`)/`nonpositive_h_plan`(`:301`)/`day_act_missing`(`:342`)/`stale`(`:339,379`) 均不读任何学表。文档「回退臂未接线、不消费 rem」正确 ✓。

#### A3 老方法（=0）核心表 / 特性专属表 —— 含 1 处任务书假设错误

`predict()` 开关关路径（`:547-631`）→ `rem_of(v,t,tables,comp_excl)`（`:577`）→ `eta_v2.estimate_event_unified()`（`spike_w2/eta_v2.py:617-730`，`DUAL_RING=1` 生产默认）。`tables` 由 `spike_w2/02_replay_shift.py::load_tables()`（`:99-304`）装载。

**恒消费（统一引擎，eff='0' direct 分支，当前开关全 OFF 下）**：
| 键 | 表 | 消费点 |
|:--|:--|:--|
| `cohort` | `v2_cohort_remaining` | `eta_v2.py:696` `resolve_cohort_p50` |
| `lineprob` | `v2_line_prob` | `eta_v2.py:697` w08 加权 |
| `rem` | `dim_remaining_time` | `eta_v2.py:701` `resolve_hierarchical` |
| `loop_rem` | **`dim_loop_remaining`** | `eta_v2.py:672` **eff∈{1,2} 环内车** |
| `loop_dur` | `dim_loop_duration` | `eta_v2.py:674` 环内兜底 |
| `expected_delay` | `dim_expected_delay` | `eta_v2.py:719` |

`load_tables()` 另装载但不被上述生产分支消费：`takt`(dim_station_takt，仅 W1 `eta.py:63-64` 回放 Σ 诊断器消费)、`quality`(v2_station_quality，仅 `02_replay_shift.py:497` `quality_mark` 诊断)、`comp_excl`(v2_comp_excl，统一引擎注释明说「仅旧路径消费，本函数不消费」`eta_v2.py:657`)、`fut_week/fut_all`(v2_future_flag 周度 p，仅 `DSS_U3_PL_WEIGHTED_DELAY=1` 时 `eta_v2.py:726` 消费；.env=0)、`expected_delay_shift`(仅 `DSS_SHIFT_TIER_DELAY=1`；.env=0)、`path_rem`、`*_2d`、`model_stability`、`purple_whitelist`。

**特性专属表核实（逐一）**：
- `dim_remaining_time_by_path`(`path_rem`)：`eta_v2.py:664` `if path_prior_enabled()` → `DSS_PATH_PRIOR_ENABLED`，`.env:146 =0`，运行时实测 `False` → **当前不消费** ✓ 与任务书一致。由 `spike_w3/05_learn_path.py` 学。
- `dim_seg_survival`：`predictor.py:582` `if (cfg.seg_survival_enabled and tables.get("seg_survival") ...)` → `DSS_SEG_SURVIVAL_ENABLED` 缺省 0 → 当前不消费 ✓；**但见 N-03（开关开了也不生效）**。
- `dim_loop_remaining`：**任务书 A3 把它列为「特性专属表（仅开关开时消费）」是错的**。`eta_v2.py:671-677`：
  ```python
  if eff in ('1', '2'):
      rem = resolve_hierarchical(tables['loop_rem'], (station, eff), model, mode)   # :672
      if rem is None:
          rem = resolve_hierarchical(tables['loop_dur'], (eff,), model, mode)       # :674
  ```
  **无任何开关守卫**——只要池中有返修/黑顶环内车（eff=1/2）就恒消费；W1 `spike_w1/eta.py:85` 同样无开关消费。它不是特性专属表，而是**老方法环内车分支的核心表**。DB 实测 `dim_loop_remaining` 2540 行、`dim_learner_meta.key_semantics=eff`。详见 **N-01**。

#### A4 当前生产组合下预测路径到底消费哪几张表

`.env` 实测（`load_dotenv` 后）：`DSS_PLAN_ANCHOR_ENABLED=1`、`DSS_PATH_PRIOR_ENABLED=0`、`DSS_DUAL_RING=1`、`DSS_USE_NET_DELAY=1`（DUAL_RING=1 时忽略）、`DSS_P5_WINDOW_DAYS=56`、`DSS_SHIFT_TIER_DELAY=0`、`DSS_U3_PL_WEIGHTED_DELAY=0`、`DSS_GATE_THR_DAY=0.12`；`DSS_SEG_SURVIVAL_ENABLED`/`DSS_2D_GATE_ENABLED`/`DSS_CDF_HIT_ENABLED` 在 `.env` **缺省**（`.env.example` 分别 =0/0/0），运行时实测 `path_prior_enabled()=False`、`dss_2d_gate_enabled()=False`、`dual_ring_enabled()=True`。

- **pred 计算路径**：`predict()` `:523-546` 早退 → **零主线原表**，只读 `A(t)`（ODS）+ `plan`（`dim_weekly_plan`）+ 动态 p5/p8/share/day_act（ODS 现算）→ **符合任务书预期「零主线原表 + 动态 p5/p8」** ✓。
- **但进程层面（N-12）**：`dashboard.build_t6_components()` 无条件 `tables = w2m.load_tables(conn)`（`:772`），`make_t6_hook` 每帧无条件 `pv = _w3_03()._pool_view(pool, t, tables, comp_excl, cfg_)`（`:652`）→ `03_alert_backtest.py:172` `rem_of()` → 统一引擎消费主线原表，**用于 merged 帧的 `by_vehicle` 明细显示**（`:664`）；告警引擎 shift-scope 采信 `plan_source` 分支的 `pred`/`h_plan`（`alert_engine.py:222-236`），不用 `by_vehicle`。即文档「不消费 rem/cohort/takt 等学表」**仅在 pred 计算意义上成立**，在线进程仍装载全部表并算 by_vehicle。
- 另：`DSS_2D_GATE_ENABLED=0` → `eta_v2.py:683-684` `quad='direct'` 恒成立 → `resolve_2d_base`/2D delay 链/`model_stability` 全不执行 → **2D 六表+稳定性表装载但零消费**（N-04）。

### B. 重训机制正确性

#### B5 入口脚本三步 / 顺序 / 窗长 ✓（但含 N-02 缺口）

`spike_w3/run_mainline_retrain.py:64-79`：
- 三步 = W1 `01_learn_takt.py --win-start/--win-end` → W2 `01_learn_v2.py --learn-start/--learn-end` → 2D `run_2d_learn_pipeline.py --win-start/--win-end --stab-start/--stab-end`；各步 `conda run --no-capture-output -n paint-dss python -u` 包装 + `--approved-by`/`--reason` 透传。
- `WINDOW_DAYS=49`（`:35`）= 7 周，`STAB_WINDOW_DAYS=84`（`:36`）= 12 周；`compute_window` = `最新数据 − 49 天 → 最新数据`（`:51-55`），`latest_data_date` 先 `SET TIME ZONE 'Asia/Shanghai'` 再 `max("DATE_EVT")`（`:39-47`）✓；`--stab-start = we − 84d`、`--stab-end = we`（`:73`）正确透传 ✓。
- 顺序「先原表后 2D」有代码依据：`01_learn_2d.py:489` `_ORIG_REM = "dss.dim_remaining_time"`，2D base 回退链 `LEFT JOIN` 原表（`:692-694,739-741`）；W2 `01_learn_v2.py:565` 注释「读 W1 dim_remaining_time → W1 学习器须先跑」✓。
- **N-02**：W2 的 `--replay-start`/`--replay-end` 默认写死 `2026-08-16`/`2026-09-19`（`01_learn_v2.py:519-520`），`weeks = replay_weeks(rs, re_)`（`:530`），周循环 `for w in weeks`（`:575-583`）重建 `tmp_ev_base` 并按 `w` 写 `SQL_FUTURE_FLAG`/`SQL_LINE_PROB` 周键行。**入口脚本不传这两个参数**（`run_mainline_retrain.py:72` 只有 `--learn-start/--learn-end`）→ 每次月度重训都把周度 p 表重新学成固定 W33~W38，与 7 周滚动窗无关。DB 只读实测：`v2_learner_meta.replay_weeks = 2026-W33,...,2026-W38`；`v2_future_flag` 周键 = W33~W38 + ALL（3592/3584/3356/3534/3699/3759 行）；`v2_line_prob` 周键同。`resolve_p`（`eta_v2.py:224-238`）按 `(station, model, week)` 查周度行、缺则回退 `fut_all`；若预测周超出 W33~W38 则周度 p 永不命中。

#### B6 W1/W2/2D 各自重训表 ✓（但文档漏列，见 N-07）

- W1 全量 DDL（`01_learn_takt.py:60-83`）DROP+CREATE **4 表**：`dim_remaining_time`、`dim_station_takt`、`dim_future_flag`、`dim_loop_duration`；`dim_learner_meta` 为 `CREATE IF NOT EXISTS` + upsert（`:81,1094-1097`）。**不含 `dim_loop_remaining`**——F1 护栏（`:1034-1035`），仅 `--only-loop`/`--include-loop` 碰（`:1017-1018,1051`）✓ 符合任务书预期。
- W2 DDL（`01_learn_v2.py:27-68`）DROP+CREATE **8 表**：`v2_future_flag`/`v2_cohort_remaining`/`v2_line_prob`/`v2_station_quality`/`v2_comp_excl`/`v2_learner_meta`/`dim_expected_delay`/`dim_expected_delay_shift` ✓。
- 2D（`01_learn_2d.py:51-59` `table_names()`）**6 表** `*_2d` + `dim_model_stability`（编排器 `:191-246,403`）✓。

#### B7 治理三件套 ✓

W1（`:1010-1013` 审批硬闸 → `:1019-1027` before 快照/日志 → `:1031/1036` DDL → `:1099-1103` after 日志）、W2（`:536-550` → `:552` DDL → `:603-608`）、2D（`run_2d_learn_pipeline.py:257-259` `vlock.check_approved` → `:326-346` 快照/before → `:387-417` 原子交换 → `:425-438` after）：顺序 = **审批 → 快照 → 覆盖 → 日志** ✓。入口脚本自身另有审批门（`:92`）+ 三步各透传批准人 → 双重保护 ✓。

#### B8 覆盖缺口 ✓ 确认，但文档未写清（N-09）

`run_mainline_retrain.py` 全文无 `only-loop`/`include-loop`/`05_learn_path.py`/`06_learn_seg_survival.py`/`dim_loop_remaining`/`path_rem`/`seg_survival` → **三张表确实不在入口脚本内** ✓。文档 §1:34/39/42 只给了学习器脚本名（W3 `05_learn_path.py` / W1 仅 `--only-loop` / W3 `06_learn_seg_survival.py`）与「vlock 自带」「默认全量不重训」，**§2/§7/§8 均无具体命令、窗长、何时需要、按开关状态的触发条件** → 运维无法据此执行。

### C. 其他相关

#### C9 开关优先级 ✓ 自洽（附 N-04 前提）

文档 §1:50-54 已按 codebuddy F1 订正：=1 pred 不参与学表、回退臂未接线如实；=0 学表是主预测器；「无论开关都月度重训」属策略。代码一致（`predict()` `:523` 早退 / `:547` 逐车）。**但 N-04**：当前 =1 + `DSS_2D_GATE_ENABLED=0` 时 2D 表装载但零消费，文档把 2D 表列为首要重训对象却没交代「消费需 `DSS_2D_GATE_ENABLED=1` 灰度」（README:11 提到「待 Step 4 开关灰度」，但被审文档没有），易让人以为月度重训立刻改善 G2。

#### C10 p8 文档定义 ✗（N-06）

文档 §1:51 仅在「用 A(t)+业务计划量+p5/p8（动态、非学表）」一句中带过 p8；**「计划量锚参数动态/静态」段（§1:56-59）只定义了 p5（56d）、day_share（28d）、gate_thr/floor（静态），无 p8 条目**。代码 `_p8(kind)`（`predictor.py:444-458`）：因果 **56d**（复用 `cfg.p5_window_days`）滚动中位 A(8h)/act；日班 8h 锚 `13:00`、中班 `次日00:30`（`:449,452`）；样本 `ac≥50 且 a8>0`，样本<5 → **None（跳过 8h 门，不用 p5 兑）**（`:456`、`:443` 注释）；`p8` 可为 None，`plan_anchor_predict` `:326` 判 `p8.get("day") is not None` 才评估 8h 联合门。文档应补齐 p8 的窗长/锚点/样本规则/None 语义。

#### C11 静态表清单 ✗ 与代码不符（N-05）

文档 §1:44「静态表不重训：`purple_whitelist`/`active_set_id`/`gateway_station`/`seg_map`（配置/白名单，不漂）」逐项核实：
- `purple_whitelist`/`active_set_id` **不是表**，是 `dss.dim_2d_meta` 的 key-value 键，且 **2D 编排器每次重训都会重写**：`01_learn_2d.py:1096` `"purple_whitelist": ",".join(whitelist)`、`:1115` `meta["active_set_id"] = set_id`（`_meta_rows` `cur.executemany(... ON CONFLICT DO UPDATE)`，`:1117`）→ 「不漂」错误。DB 实测 `active_set_id = 20260822-20261009-20261104161101`、`purple_whitelist` 为学习派生车型串。
- `gateway_station` **不是表**，是 `load_tables` 内硬编码常量 `'25IS110'`（`02_replay_shift.py:127,212`）。
- `seg_map`（`dim_2d_seg_map`）是 P2 分段表，**已 DROP**（DB 只读 27 张 live 表中无此表；文档 §1:25 自己也写「2026-11-05 已 DROP」），且属学表非静态配置 → 自相矛盾。
- `loop_dur`=`dim_loop_duration` 是学表（W1 全量每跑 DROP+重建 `01_learn_takt.py:63`）✓ 文档已按 F7 订正。
- **真正静态的 `dss.dim_weekly_plan`（业务周计划）完全没列**（N-11）：`build_plan_anchor_tables` `:397` 读它；`plan_loader.py:305-337` `DDL_PLAN` + `_UPSERT_PLAN` 幂等 upsert（业务侧文件导入，非重训）；`01_boot_online.py:46` 把它列进 `DSS_DIM_TABLES` 必填清单、`:131` `plan_loader.ensure_weekly_plan_tables`。DB 实测 65 行、覆盖 2026-09-05~2026-11-08。文档 §1/§2/§7 无一字提及，也没说月度数据同步时要一起导入周计划（否则 `plan_row is None` → 全班回退 `pred=A`，`predictor.py:294-295`）。

#### C12 窗长/周期 ✓

7 周（49 天）/12 周（84 天）+ 月度：代码 `WINDOW_DAYS=49`/`STAB_WINDOW_DAYS=84`/`main()` 月度触发（文档 §3/§4），§4 示例 `2026-12-15 − 49d = 2026-10-27`、`− 84d = 2026-09-22` 独立算术复核正确 ✓。**但 N-02**：该滚动窗只覆盖 W1/W2 全窗部分与 2D，不覆盖 W2 周度 p 表。

### D. 是否需要补充

#### D13 部署表处理对照 ✗ 缺（N-08）

文档 §7 收敛为 5 步线性流程（查数据 → 跑入口 → 验证 → 登记 → 上线），`:153` 一句「2D-only 用 §2 单独入口」，**没有按开关状态的对照表**。依据代码应回答任务书三问：
1. **当前 =1 部署跑入口够不够？** 入口覆盖 W1 核心 4 表 + W2 8 表 + 2D 7 表；但 `dim_loop_remaining`（老方法环内车核心/在线 by_vehicle 明细消费）、`dim_remaining_time_by_path`、`dim_seg_survival`、`dim_weekly_plan` 均不覆盖。=1 的 pred 不依赖学表，但**在线帧 by_vehicle 显示依赖**（N-12），且切 =0 或开特性前必须补齐 → 不能简单说「够」。
2. **切 =0 要不要加 `--only-loop`？** 要：`dim_loop_remaining` 恒被 eff=1/2 分支消费（N-01），且现网学习窗停在 2026-08-22~09-30（`dim_learner_meta`，实测），W1 全量默认不重训它 → 必须单独跑 `01_learn_takt.py --only-loop`（含 eff1/eff2 分环窗参数）。文档无此指引。
3. **开特性要不要单独跑 W3？** 要：`DSS_PATH_PRIOR_ENABLED=1` 前需 `05_learn_path.py`，`DSS_SEG_SURVIVAL_ENABLED=1` 前需 `06_learn_seg_survival.py` **且需先补 `seg_survival` 装载接线**（N-03）；`DSS_2D_GATE_ENABLED=1` 前需入口第 3 步的 2D 表已发布一致 set_id。文档无此指引。

#### D14 其他遗漏表 / 错误表名 / 缺失重训方式

见 N-07（`dim_future_flag` 漏列）、N-14（meta 表）、N-15（缩写）、N-16（装载≠消费）、N-10（§0 过时）、N-13（归类误导）。

---

## 三、发现清单（位置 + 正确值 + 证据）

| 编号 | 级别 | 位置（被审文档） | 现状/任务书假设 | 正确值 / 事实 | 证据（文件:行号 + SQL/代码） |
|:--|:--|:--|:--|:--|:--|
| **N-01** | **高** | §1:39（表清单）；任务书 A3 | `dim_loop_remaining` 归「特性专属表（仅开关开时消费）」；备注「默认全量不重训」 | **恒消费核心表、无开关**：eff∈{1,2}（返修/黑顶环车）时统一引擎必查 `loop_rem`；且**不在入口脚本重训范围**（W1 全量 F1 护栏跳过，仅 `--only-loop`/`--include-loop`）→ 切 =0 时是漏重训缺口 | `eta_v2.py:671-677`（`if eff in ('1','2'): rem = resolve_hierarchical(tables['loop_rem'],...)` 无守卫）；`spike_w1/eta.py:85`；`01_learn_takt.py:1034-1035,1051,1017-1018`；`run_mainline_retrain.py:64-79`（无 only-loop）；DB `dim_learner_meta.key_semantics=eff`、win 2026-08-22~09-30；`dim_loop_remaining` 2540 行 |
| **N-02** | **高** | §1:35-36,46（v2_future_flag / v2_line_prob「7 周滚动」） | 两表纳入 7 周滚动月度重训 | **周度 p 行不滚动**：入口不传 `--replay-start/--replay-end`，W2 默认写死 `2026-08-16~2026-09-19`(W33~W38)，每次重训把周键重新学成固定 6 周；只有 `ALL` 行/cohort/delay 随 `--learn-start/--learn-end` 滚动 | `01_learn_v2.py:519-520,530,574-583`；`run_mainline_retrain.py:72`；`shifts.py:133-137`（周学习窗 = 该周前 8 ISO 周）；DB 实测 `v2_learner_meta.replay_weeks=2026-W33..W38`、`v2_future_flag` 周键 W33~W38+ALL、`v2_line_prob` 周键同；`eta_v2.py:224-238` `resolve_p` 按 week 查、缺则回退 fut_all |
| **N-03** | **高** | §1:42（dim_seg_survival「W3 06_learn_seg_survival.py」） | 列为可重训、开关开即消费 | **开关开了也不生效**：`predict()` 分支要求 `cfg.seg_survival_enabled AND tables.get("seg_survival")`，但 `load_tables()` 从不装载该键，`load_seg_survival()` 只被 `scratch/` 探针调用，**生产 `tables` 无此键** → 分支恒不触发 | `predictor.py:582`（`cfg.seg_survival_enabled and tables.get("seg_survival")`）、`:177-195`（`load_seg_survival` 定义）；`02_replay_shift.py:235-304`（返回 dict 无 seg_survival）；`dashboard.py:772`；全仓 grep `load_seg_survival` 仅 `scratch/agy_*.py` 命中；`common.py:198-200,289-291`（开关默认 0） |
| **N-04** | **高** | §1:17-23（2D 六表+稳定性列首要）、§1:54（无论开关都重训保新鲜） | 2D 表是重训首要对象 | 当前 `.env` `DSS_2D_GATE_ENABLED` **缺省 0**（`.env.example:178 =0`），运行时 `dss_2d_gate_enabled()=False` → `eta_v2.py:683` `quad='direct'` 恒成立，`resolve_2d_base`/2D delay 链/`model_stability` 全不执行 → **2D 表被 `load_tables` 装载但零消费**，月度重训对当前预测无影响。文档未交代消费依赖灰度开关 | `eta_v2.py:415-423`（门定义/默认0）、`:683-693,709-714`；`.env`/`.env.example:176-178`；运行时实测 `False`；`02_replay_shift.py:123-163,288-295`（2D 装载）；README:11「待 Step 4 开关灰度」（被审文档无） |
| **N-05** | **高** | §1:44（静态表清单） | `purple_whitelist`/`active_set_id`/`gateway_station`/`seg_map` = 「配置/白名单，不漂」静态表 | ① `purple_whitelist`/`active_set_id` 是 `dim_2d_meta` 的 **key-value 键**，2D 编排器每次重训 `ON CONFLICT DO UPDATE` **重写** → 会漂；② `gateway_station` 是 `load_tables` 硬编码常量 `'25IS110'`，不是表；③ `seg_map`=P2 分段表已 DROP（DB 27 张 live 表无），且属学表；④ 真正静态的 `dim_weekly_plan` 未列 | `01_learn_2d.py:1096,1115-1117`；`02_replay_shift.py:127,212`；文档 §1:25 自述 DROP；DB `pg_tables` live 27 表清单；`plan_loader.py:305-337` |
| **N-06** | 中 | §1:56-59（计划量锚参数动态/静态） | 只定义 p5/day_share/gate_thr+floor | **缺 p8 定义**：因果 56d 滚动中位 A(8h)/act、日锚 13:00/中锚次日 00:30、ac≥50∧a8>0、样本<5 → None（跳过 8h 门、不用 p5 兑）、p8 可 None | `predictor.py:442-458,443,326`；`.env:167 DSS_P5_WINDOW_DAYS=56`（p8 复用）；文档 §1:51 仅提及 p8 名字 |
| **N-07** | 中 | §1:29-42（主线车原表清单） | 列 12 张表 | **漏 `dss.dim_future_flag`**：W1 全量 DDL 4 表之一、入口脚本 W1 步实际重训、W1 回放消费、启动必填清单成员 | `01_learn_takt.py:73,1027`（DDL/learn_jobs）；`run_mainline_retrain.py:68`（注释明列）；`01_boot_online.py:36` `DSS_DIM_TABLES`；`02_replay_eta.py:74`；DB 实测 4485 行；`tests/test_w4_learn_takt.py:253` |
| **N-08** | 中 | §7:146-151（部署 5 步）、§2 | 线性流程，无开关分支 | 缺「部署表处理对照」：每表 → 入口覆盖 / 单独跑 / 何时需要（按开关状态）。三问见 §二 D13（=1 跑入口不够完整 / 切 =0 须 `--only-loop` / 开特性须单独 W3 脚本 + 接线） | `run_mainline_retrain.py:64-79`（覆盖范围）；`01_learn_takt.py:983-985`（--only-loop 参数）；`05_learn_path.py`/`06_learn_seg_survival.py`（独立脚本）；文档 §7 全文 |
| **N-09** | 中 | §1:34,39,42；§2/§7/§8 | 三张入口外表只给学习器脚本名 | 无**命令、窗长、何时需要、按开关状态触发条件**；§8 只提 P2 `--segmented` | `run_mainline_retrain.py` 全文无 these 脚本；文档 §1 表格「学习器/备注」列、`§8:161` |
| **N-10** | 中 | §0:11（一句话） | 「每月…用滚动窗重训 2D 六表 + 稳定性表（走 `run_2d_learn_pipeline.py` + 学表版本锁定治理）」 | F4 后入口已改为 `run_mainline_retrain.py`（W1→W2→2D，含主线原表与 stab 窗）；§0 与 §2:63/§7:148 自相矛盾 | 文档 §0:11 vs §2:63-67、§7:146-148；`run_mainline_retrain.py:1-17,64-79` |
| **N-11** | 中 | §1（全表清单）/§2/§7 | 无 `dim_weekly_plan` | 新方法唯一静态输入表：`build_plan_anchor_tables` 读它，`plan_loader` 幂等 upsert 业务侧导入；月度同步须一起导入，否则 `plan_row=None` → 回退 `pred=A` | `predictor.py:294-295,397`；`plan_loader.py:305-337`；`01_boot_online.py:46,131`；DB 实测 65 行 2026-09-05~11-08 |
| **N-12** | 中 | §1:51（「不消费 rem/cohort/takt 等学表」「学表此时不参与预测」） | 绝对表述 | 仅 **pred 计算**成立；在线 dashboard 即使 =1 仍 `load_tables` 全装载 + `_pool_view`→`rem_of` 逐车消费主线原表（merged 帧 `by_vehicle` 显示），故「进程不消费」不成立 | `dashboard.py:772,652,664,723-725`；`03_alert_backtest.py:166-176`；`predictor.py:523-546`（predict 早退，by_vehicle={}）；`alert_engine.py:222-236`（shift-scope 采信 pred/h_plan 不用 by_vehicle） |
| **N-13** | 低 | §1:34 | `dim_remaining_time_by_path` 归「主线车原表」表 | 实为 W5 第三层**路径先验**（skiddest 准入码查表），受 `DSS_PATH_PRIOR_ENABLED` 开关，由 W3 `05_learn_path.py` 学、不在入口脚本 → 归类为主线原表易误导 | `eta_v2.py:664-669`；`predictor.py:111-114`；`01_boot_online.py:43-45`；文档 §1:34 |
| **N-14** | 低 | §1（清单） | 未列 meta/拓扑表 | `dim_learner_meta`/`v2_learner_meta`（upsert/重建）、`dim_2d_meta`/`dim_2d_set_registry`/`dim_2d_gate_stats`（2D 编排器写）、`dim_station_section`（拓扑）均随重训变化或被消费，文档无清单 | DB live 27 表清单；`01_learn_2d.py:1089-1117,414-415`；`dashboard.py:777` `build_station_section` |
| **N-15** | 低 | §1:38 | `dss.dim_expected_delay`/`_shift` 缩写 | 实为两张表 `dim_expected_delay`、`dim_expected_delay_shift`；建议写全名 | `01_learn_v2.py:56,62`；`02_replay_shift.py:264-275` |
| **N-16** | 低 | §1:52（「直接消费 rem/cohort/takt 等全套学表」） | 「全套恒消费」 | `load_tables` 装载 ≠ 引擎消费：`comp_excl`（统一引擎明说不消费）、`takt`（仅 W1 回放 Σ 诊断）、`quality`（仅回放诊断）、`fut_week/fut_all`（仅 U3=1）、`expected_delay_shift`（仅 SHIFT_TIER=1）、`path_rem`/`*_2d`（仅对应开关）生产路径不消费 | `eta_v2.py:657,672,696-701,717-719,726,664,683`；`spike_w1/eta.py:63-64`；`02_replay_shift.py:497`；`.env` 开关实测值 |

### 只读核实通过项（留痕）

1. **新方法数据源**：`A(t)` ODS SQL、`plan` ← `dss.dim_weekly_plan`、p5/p8 因果 56d、day_share 28d、day_act 当班，全是 ODS 现算动态滚动，**零持久化「学表」** ✓（`predictor.py:138-152,382-459`）
2. **无计划/不可靠回退 `pred=A`** 只读 `a_of()`（ODS），不读任何学表 ✓（`:287-295`）
3. **A4 pred 判定**：`PLAN_ANCHOR=1` + 两特性 OFF → `predict()` 早退，pred 计算零主线原表 + 动态 p5/p8 ✓；全部 8 个开关值经 `load_dotenv` 实测
4. **老方法恒消费核心表**：`dim_remaining_time`/`v2_cohort_remaining`/`v2_line_prob`/`dim_loop_remaining`/`dim_loop_duration`/`dim_expected_delay` ✓
5. **入口三步** W1→W2→2D、49 天窗止于 `max(DATE_EVT)`、`SET TIME ZONE 'Asia/Shanghai'`、84 天 stab 窗透传 ✓
6. **W1 全量 4 表不含 dim_loop_remaining**、W2 8 表含 v2_learner_meta、2D 六表+稳定性 ✓
7. **治理三件套** 审批→快照→覆盖→日志，W1/W2/2D 全接线 + 入口双重审批 ✓
8. **开关优先级** =1 pred 不参与 / 回退臂未接线如实 / =0 主预测器 ✓ 与代码自洽
9. **窗长/周期** 7 周/12 周 + 月度，§4 示例算术独立复核正确 ✓
10. **p5 56d / day_share 28d / gate_thr+floor 静态** ✓；**loop_dur 是学表非静态** ✓（文档已按 F7 订正）

---

## 四、建议补充（不代写，供主 agent 修订后交复验）

1. **N-01（优先）**：§1 表与 A3 结论订正——`dim_loop_remaining` 改列为「老方法环内车核心表（eff=1/2 恒消费）」，并明确「不在 W1 全量/入口范围内，切 =0 或需环内表新鲜时须单独 `01_learn_takt.py --only-loop`」。
2. **N-02**：入口脚本 `build_steps` 第 2 步补 `--replay-start`/`--replay-end`（滚动推导，如 `we−49d`/`we` 或按回放周口径），使 W2 周度 p 表随窗滚动；或文档明示周度 p 不滚动及其对 `resolve_p` 的影响（周外回退 fut_all）。
3. **N-03**：登记「`dim_seg_survival` 消费侧未接线」为单独工单（补 `tables["seg_survival"]` 生产装载），或在文档注明「仅离线探针、开关暂勿置 1」。
4. **N-04 / C9**：§1 与 §0 交代 2D 表消费依赖 `DSS_2D_GATE_ENABLED=1` 灰度；「无论开关都重训」注明是前瞻性保新鲜，当前 =1+门控 OFF 下对 G2 无即时影响。
5. **N-05 / N-11**：重写「静态表」段——删 `purple_whitelist`/`active_set_id`/`gateway_station`/`seg_map` 的「静态表」定性，改为「`dim_2d_meta` 键（随 2D 重训重写）/ 代码常量 / 已 DROP」；补 `dim_weekly_plan` 及其业务侧导入要求。
6. **N-06**：§1 动态/静态参数段补 p8 条目（56d、8h 锚、样本规则、None→跳过门）。
7. **N-07**：§1 表清单补 `dss.dim_future_flag`（W1）。
8. **N-08 / D13（建议新增 §7 表）**：加「部署表处理对照」表，列每表 → 覆盖方式 / 何时需要 / 依赖开关：
   | 表 | 入口覆盖 | 需单独跑 | 触发条件 |
   |:--|:--|:--|:--|
   | W1 核心 4 表 + W2 8 表 + 2D 7 表 | ✓ | — | 每月 |
   | `dim_weekly_plan` | ✗ | 业务侧 `plan_loader` 导入 | 每次数据同步 |
   | `dim_loop_remaining` | ✗ | `01_learn_takt.py --only-loop` | 切 =0 / 环内表新鲜 |
   | `dim_remaining_time_by_path` | ✗ | `05_learn_path.py` | `PATH_PRIOR=1` 前 |
   | `dim_seg_survival` | ✗ | `06_learn_seg_survival.py` + 装载接线 | `SEG_SURVIVAL=1` 前（当前不可用） |
9. **N-09**：§2 或 §8 补三张外表的具体命令、窗长、开关条件。
10. **N-10**：§0 一句话同步为 F4 入口 `run_mainline_retrain.py`（W1→W2→2D）。
11. **N-12**：§1:51「不消费」限定为「pred 计算」，补一句在线帧 by_vehicle 明细仍消费学表。
12. **N-13~N-16**：归类/表名/装载≠消费的措辞订正。

> 以上 5 项高危建议优先处理；均为文档/机制口径问题，不改变「F3 治理 + F4 入口顺序窗长本身正确」的既有结论。

---

## 五、只读声明

本审核为**只读审核**：未修改 `docs/retrain_protocol.md`、任何源码、测试、配置或学表。核实手段：`Read`/`Grep`、只读 `grep` 查 `.env`/`.env.example`、PG 只读 `SELECT`（`pg_tables` 表清单、`dim_learner_meta`/`v2_learner_meta`/`dim_2d_meta` 学习窗、`v2_future_flag`/`v2_line_prob` 周键分布、`dim_weekly_plan` 覆盖范围、`dim_future_flag`/`dim_loop_remaining` 行数；连接均 `SET TIME ZONE 'Asia/Shanghai'`）、以及纯内存 `importlib`/`load_dotenv` 开关运行时值探针。无 INSERT/UPDATE/DDL，无 pytest（本轮未改动代码）。本报告为本 agent 自身工作产物，按任务书指定路径写出。按 AGENTS.md「审核/复核类 agent 只读原则」，发现项由主 agent 修订后交复验。

*审核完毕。*
