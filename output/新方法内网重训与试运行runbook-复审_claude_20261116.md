# 复审报告：docs/25《新方法内网重训与试运行 runbook》

- **被审对象**：`docs/25-新方法内网重训与试运行runbook.md`（v1.0，2026-11-15，326 行）
- **审核方**：claude（只读复审；未修改被审文档与任何仓库文档/PITFALLS/BM）
- **日期**：2026-11-16
- **取证方式**：独立读码 + 文档交叉核对 + 本机只读 SELECT 探针（`scratch/_claude_docs25_probe.py`，`SET TIME ZONE 'Asia/Shanghai'`，`conda run --no-capture-output -n paint-dss python`，无任何写库）
- **对照基线**：`docs/24`（M6）、`docs/retrain_protocol.md`、`docs/learn_version_log.md`、`docs/试运行治理与收账SOP.md`、`docs/param/计划量锚参数与机制备忘.md`、`.env.example`、`spike_w1/01_learn_takt.py`、`spike_w2/01_learn_v2.py`、`spike_w3/run_mainline_retrain.py`、`spike_w3/version_lock.py`、`spike_w3/plan_loader.py`、`spike_w3/01_boot_online.py`、`spike_w3/01_boot_daemon.py`、`spike_w3/predictor.py`、`spike_w3/dashboard.py`、`spike_w3/04_m5_acceptance.py`、`spike_w3/replay_m5_w5.py`、`deploy/*.ps1`

---

## 一、裁定

**阻断（P0 = 1，P1 = 8，P2 = 10，P3 = 4）**

理由：**方向成立、口径可辩，但按本手册在自述的部署形态（conda-pack 便携环境、内网免装 conda）下照跑会在 D0 三处硬失败**：
① §3.3 重训入口的子步骤硬编码 `conda run`（目标机无 conda）→ 核心步骤跑不起来（P0-1）；
② §3.5 计划摄取命令引用了不存在（且不入包）的脚本，行数校验式也错（P1-2/P1-3）；
③ §1 声称计划 CSV 覆盖到 KW46/47、实际包内只到 KW45、盘内只到 KW46 → 试运行周（KW47 起）无计划，全班回退 F1（P1-4）。
此外 §2.1/§3.3 的环内表窗口口径与现行代码/生产基线不符（P1-1）、§7 的"回退班排除 G2"在收账脚本中未实现（P1-5），均须修后重验。

> 说明：P0 只判"阻断执行"，不判"重训方向错"。方向（内网重训、不拷冻结表）经核对**成立**，见 §二 第 1 条。

---

## 二、逐条对齐结论（任务书 A1–A10）

| # | 条目 | 结论 | 对应发现 |
|---|---|---|---|
| A1 | 重训方向正确性 | **成立**（理由需补强/订正措辞） | P2-6 |
| A2 | 学表清单 + 学习窗 | **不通过**（W1 窗来源错、漏 shift/2D 表） | P1-6、P2-5 |
| A3 | 环内表分环窗 | **不通过**（dim_loop_duration 机制错、eff2 旧窗错） | P1-1 |
| A4 | F3/F4 治理 | **通过**（审批闸/快照/日志一致；仅首跑快照检查项需修） | P2-4 |
| A5 | 新方法 .env 参数 | **部分通过**（1 个参数名错、learn_win 无具体值） | P1-8、P1-6 |
| A6 | 计划摄取强依赖 | **依赖论述准确**，命令与校验错 | P1-2、P1-3、P1-4 |
| A7 | 部署步骤 | 任务名/S4U/Start 对；**执行路径被 conda 阻断** | P0-1 |
| A8 | 收账 / 退出标准 | 门判口径与 SOP 一致；**回退班排除未实现**、时长表述歧义 | P1-5、P2-7 |
| A9 | 与 docs/24 引用一致性 | §2.2/§2.3 引用准确；**旧窗值照抄导致与现行生产失真** | P1-1、P2-6 |
| A10 | 红线表述 | **通过**（与 AGENTS/SOP 一致；试运行中重训的"重新起算"漏写） | P3-4 |

**A1 补充论证（为何方向成立）**：M6 §2.6 的三条理由（混合窗口态、F1 护栏、学习器不读 .env）针对的是"**复现 W5 冻结验收基线**"这一目标；本手册的试运行不与该冻结基线逐值对齐（G2 只对当期 actual 判分），且现行月度重训入口已用 CLI 显式传窗解决"不读 .env"，故"内网重训"在方向上成立。但必须重训的**硬约束**是：包内无 dump → `01_boot_online.py` 启动时 13 张 dss 表存在性硬检（`DSS_DIM_TABLES`）会失败；且新方法虽 pred 计算不消费学表（N-12），在线 `by_vehicle` 明细与 F1 回退臂（`fallback_rem`）仍消费 `dim_remaining_time` 等表。手册应把这两句写清（现只写"公网表陈旧"）。

---

## 三、发现清单

### P0（阻断）

#### P0-1 内网 conda-pack 环境没有 conda，但重训 / 部署 / 手动兜底三条主路径全部调 `conda run`

- **位置**：docs/25 §3.3（L134）、§3.7（L210、L217）、§4（L233）
- **问题**：
  - `run_mainline_retrain.py` 的四个子步骤命令硬编码 `["conda", "run", "--no-capture-output", "-n", "paint-dss", "python", "-u", ...]`（L74）。在 conda-pack 环境里以 `D:\dss\env\python.exe` 启动编排器时，子进程 `conda` 不在 PATH → `FileNotFoundError`，**重训第一步即失败**。
  - `setup_task_scheduler.ps1` 的 Task Action = `$CondaExe run ...`，`$CondaExe` 缺省 `D:\000_software_install\miniconda3\Scripts\conda.exe`（L40、L89-92），且非干跑路径 `Test-Path` 失败会直接 `throw`（L61-79）。`deploy_drill.ps1` 调 setup 时**只传 `-RepoRoot`/`-TrialMode`**（L19），不传 `-CondaExe` → 演练必然 throw。
  - `run_forever.ps1` 同样以 `D:\000_software_install\...conda.exe run ...` 为默认（L13、L22）→ 手动兜底同样跑不起来。
- **正确值 / 处理建议（供主 agent 定夺）**：三选一并同步全文档——(a) 重训编排器改 `sys.executable`；(b) 包内带 conda.exe 并在内网建同名 env；(c) Task/兜底 Action 改直调 `D:\dss\env\python.exe`（docs/24 内网实测路径即此，P01 的 psycopg2 风险需现场验证）。同时 docs/25 §3.7 若要保留 setup 的 conda 路径，必须显式传 `-CondaExe`。
- **证据**：`spike_w3/run_mainline_retrain.py:74`；`deploy/setup_task_scheduler.ps1:40,61-79,89-92`；`deploy/deploy_drill.ps1:19`；`deploy/run_forever.ps1:13,22`；**M6 包 env zip 实测 17,721 条目，仅 `Scripts/conda-unpack.exe`，无 `conda.exe`**（`zipfile` 列目录，`F:\...\paint-dss-m6-deploy\env\paint-dss-env.zip`，与 §1 同款 conda-pack 打包）；`docs/24 §3.3/§3.5` 内网实测命令一律 `D:\dss\env\python.exe`。

### P1（须修：参数 / 步骤错）

#### P1-1 环内表（dim_loop_duration / dim_loop_remaining）窗口与机制写错

- **位置**：§2.1 表（L56-57）+ §2.1 引注（L64）+ §3.3（L139）
- **问题**：
  1. `dim_loop_duration` 被写成"W1 `--only-loop` / **旧窗 04-14~08-15（有意保留）**"。现行代码：它由 W1 **全量步骤 1** 学习（16 周滚动窗 = `max(DATE_EVT) − 112d` → `max(DATE_EVT)`），`--only-loop` **只**重学 `dim_loop_remaining`。
  2. `dim_loop_remaining` 的 eff=2 被写成"旧窗 04-14~08-15"。现行口径：eff1 = 7 周滚动（max−49d → max）、eff2 = **16 周**滚动（max−112d → max），两窗都止于最新数据，不是 M6 的静态旧窗。
  3. "环内表（dim_loop_duration/dim_loop_remaining）走 `--only-loop` 分环窗（复现现行生产口径）"——两表机制不同，且"复现现行生产口径"应指现行月度重训入口的口径（16/7/分环），不是 M6 冻结基线。
- **正确值**：`dim_loop_duration` = W1 步骤 1，16 周滚动窗；`dim_loop_remaining` = 步骤 4 `--only-loop`，eff1 7 周 / eff2 16 周，均止于最新数据。现行生产实测：`win_start=2026-07-13 / win_end=2026-11-02`、`win_start_eff1=2026-09-14 / win_start_eff2=2026-07-13`；`dim_loop_duration` 62 行、`dim_loop_remaining` 2,782 行。
- **证据**：`run_mainline_retrain.py:36-40,77-101`；`spike_w1/01_learn_takt.py:16,1010,1060,875-881`；DB 探针 `dss.dim_learner_meta`（win_* 键值如上）、行数 62/2,782；`docs/learn_version_log.md:170-206,237-240`；`docs/retrain_protocol.md` §0/§1（"W1 步骤 1 = 16 周…dim_loop_duration 共用单窗"）。
- **影响**：按手册验收"复现现行生产口径"会拿错基线；"旧窗有意保留、新窗会 FAIL 门禁"的理由已被 2026-11-10 的 16 周窗实证取代（协议记载 16 周窗过 S3/S4/S6）。

#### P1-2 `spike_w3/sync_plan_db.py` 不存在，§3.5 命令必失败

- **位置**：§3.5（L180）；文首配套工具（L5）
- **问题**：仓库无 `spike_w3/sync_plan_db.py`；同名脚本只在 **gitignore 的 `scratch/`** 下（`.gitignore:19`），不会进 `git archive HEAD` → 内网执行报"文件不存在"。真正的计划摄取在 `01_boot_online.py` 启动时自动完成（`ensure_weekly_plan_tables` + `persist_plan`，L131-134）。
- **正确值**：删除 §3.5 该命令；改为"冒烟（§3.6）即自动摄取"，并把 §3.5 改为**只读校验 SQL**（见 P1-3）。若确需独立入口，应把脚本正式移入 `spike_w3/` 并入库（写者职责不在本次复审范围）。
- **证据**：`ls spike_w3/sync_plan_db.py` → No such file；`git ls-files --error-unmatch scratch/sync_plan_db.py` → 不跟踪；`spike_w3/plan_loader.py` 无 `__main__`/argparse；`01_boot_online.py:131-134`。

#### P1-3 `dim_weekly_plan` 行数校验式错（1 行/日期，不是"天数 × 班数"）

- **位置**：§3.5（L184）
- **问题**："`dim_weekly_plan` 行数 = 覆盖天数 × 班数"错误：表以 `plan_date` 为主键，**每日期 1 行**，日/中班时数与计划量在同一行（`day_hours`/`mid_hours`/`total_plan`）。
- **正确值**：行数 = 覆盖日期数。本机实测 317 行 = 317 天（2025-12-20 ~ 2026-11-15），每个 `plan_date` 恰 1 行。校验式建议：`SELECT count(*), min(plan_date), max(plan_date) FROM dss.dim_weekly_plan;`
- **证据**：`spike_w3/plan_loader.py:329-330`（`plan_date DATE PRIMARY KEY`）；DB 探针 `plan_per_date`（近 5 日各 1 行）、`plan_range`（317 行）。

#### P1-4 计划 CSV 覆盖声明错 + 试运行周（KW47/KW48）计划缺口

- **位置**：§1（L35）、§2.3（L83）、§3.5（L183）
- **问题**：① "`git archive HEAD @ 8be60aa`，含 `plan_inbox/` 全部周计划 CSV（**截至 KW46/47**）"——实际 HEAD 只跟踪到 **KW45**；盘内也只到 **KW46**（11-09~11-15），**KW47/KW48 不存在**。② 手册版本日期 11-15，若次日（11-16，KW47）起跑，当前 ISO 周计划文件缺失 → `01_boot_daemon.py` 启动即 `[ALARM] plan_gap`，**全班回退**（`plan_anchor_fallback`/`fallback_rem`），按 §7 的排除口径试运行第一周**没有任何有效 G2 样本**。
- **正确值**：打包前把 KW47/KW48 周计划 CSV 放进 `plan_inbox` 并纳入 zip（至少覆盖试运行第 2 周末）；§1 改为"打包时核实 plan_inbox 覆盖到试运行结束周"；§3.5/D0 清单加"`max(plan_date) ≥ 试运行结束日`"。
- **证据**：`git ls-tree HEAD plan_inbox/` = KW36…KW45（KW46 未跟踪，`git ls-files --error-unmatch` 失败）；`ls plan_inbox/` = KW36…KW46；DB `max(plan_date)=2026-11-15`；`01_boot_daemon.py:107-124,168-172,243-252`（当前周缺文件 → plan_gap）；`predictor.py:367-368`（no_plan → fallback）。

#### P1-5 "回退班排除 G2 统计"未在收账脚本实现

- **位置**：§7（L292）、§9（L325）
- **问题**：`04_m5_acceptance.py` 全文无 `plan_source` 引用（四桶：gated/actual_zero/stale/anchor_missing），结果行也不含 `plan_source` 字段。按 §7 照跑：回退班照常计入终判（可能假 FAIL），且**事后无法从 04 产出的 JSON 过滤**（字段缺失）。排除逻辑目前只在法定回放 `replay_m5_w5.py` 实现（`plan_source in {plan_anchor_fallback, fallback_rem}`）。
- **正确值**：给 04 增加同样的排除（并把 `plan_source` 写进结果行），或明确"收账前用快照原文独立过滤"的步骤；否则 §7 的退出标准不可计算。
- **证据**：`grep plan_source spike_w3/04_m5_acceptance.py` = 0 命中；`04_m5_acceptance.py:302-346`（结果组装无 plan_source）；`replay_m5_w5.py:273-278`；`predictor.py:350-368`。

#### P1-6 学习窗来源与取值错：`.env` 不驱动学习器，且一个 pair 无法对齐 W1 16 周 / W2 7 周

- **位置**：§2.1 表（L53-55）、§3.3（L148）、§3.4（L167）
- **问题**：
  1. W1 表学习窗写"现行生产窗（见 §3.4 `.env`）"——**错**。学习器窗由 `run_mainline_retrain.py` 查 `max(DATE_EVT)` 计算并显式传 CLI（W1 = 16 周，W2/2D = 7 周），两个学习器**不读 `.env`**（docs/24 §2.6 第 3 条）。
  2. §3.4 的 `DSS_LEARN_WIN_START/END` 只喂**运行期 4 组基线**（takt/stop/cap），不可能同时等于 W1 的 16 周窗与 W2 的 7 周窗，"与重训一致"没有可执行的取值。
  3. `.env.example` 现值 `2026-08-22 / 2026-09-30`（M6 旧窗）；若 trial 模板照抄，冒烟报告的 `learn_win` 会是旧窗且**当前 §3.6 清单不检查该项**（docs/24 §3.5 原是检查的）。
- **正确值**：D0 重训日志打印 `[window] 7 周滚动窗 X → Y（最新数据 …）` 后，把 `DSS_LEARN_WIN_START/END` **显式设为该 7 周窗**（或明确选 16 周并说明理由）；§3.3 校验项改为"`dim_learner_meta` 窗 = 重训日志打印窗"；§3.6 冒烟清单补"生效配置 `learn_win=…` / `profile=…`"。
- **证据**：`run_mainline_retrain.py:43-58,77-88`；`dashboard.py:944-956`（三基线读 `cfg.learn_win_*`）；`common.py:318`（`load_config` 仅 boot 用）；`.env.example:80-81`；`docs/24 §2.6`；`01_boot_online.py:824`（`config_echo=asdict(cfg)`，boot 报告含 learn_win）。

#### P1-7 步骤顺序：重训（§3.3）在 `.env` 配置（§3.4）之前

- **位置**：§3.3（L130-150）vs §3.4（L152-158）
- **问题**：`run_mainline_retrain.py` 的 `main()` 先 `common.connect()` 连库（L119-120）；`.env` 在 §3.4 才创建。若目标机的默认 `127.0.0.1/root/root` 不适用，则重训与前置 SQL 检查第一步即连接失败。docs/24 §3.3(B) 明确"先完成 §3.4 的 `.env` 配置，再执行"，本手册丢了这条顺序约束。
- **正确值**：把 `.env` 配置 + DB 连通性验证提前到重训之前（§3.3 前置）。
- **证据**：`run_mainline_retrain.py:119-120`；`spike_w1/common.py:11-28,39-43`（dotenv + 默认 DSN）；`docs/24 §3.3`。

#### P1-8 `.env` 参数名错：`DSS_HPLAN_FLOOR_K` → `DSS_PLAN_ANCHOR_HPLAN_FLOOR_K`

- **位置**：§3.4（L175）
- **问题**：代码只读 `DSS_PLAN_ANCHOR_HPLAN_FLOOR_K`；`DSS_HPLAN_FLOOR_K` 是无效名。当前两者值同为 0.8，故**暂无行为差**，但作为"定案参数表"必须正确——将来调 k 时写错名会静默失效。
- **正确值**：`DSS_PLAN_ANCHOR_HPLAN_FLOOR_K=0.8`。
- **证据**：`common.py:217,318`；`.env.example:243`；`docs/param/计划量锚参数与机制备忘.md §2.2/§6`。

### P2（应修：表述 / 遗漏）

#### P2-1 告警类别与日志文件指引不完整（漏 plan_gap / p5_drift / dss_daemon.log）

- **位置**：§2.4（L92）、§4（L234）、§5（L246）、§9（L326）
- **问题**：只列 3 类 `[ALARM]`（8h门/F1/STALE）。实际还有 `[ALARM] plan_gap`（守护进程日志 `logs/dss_daemon.log`，**当前 KW47 缺失就会触发**）与 `p5_drift`（08 日志）。SOP §3 的报警联动表是 5 类。§5 只让看 `dss_online.log`，但"==== DSS 启动报告 ===="与 plan_gap 都在 `dss_daemon.log`（子进程 stdout 重定向到该文件）。
- **正确值**：巡检清单同时看 `logs/dss_online.log`（[FRAME]/3 类告警）与 `logs/dss_daemon.log`（启动报告/plan_gap/重启）；告警总表对齐 SOP 5 类。
- **证据**：`01_boot_daemon.py:156,164-172,243-252`；`dashboard.py:41-56`；`docs/试运行治理与收账SOP.md §3`。

#### P2-2 `plan_source` 枚举漏 `plan_anchor_gated`

- **位置**：§5（L244）、§9（L325）
- **问题**：门控触发时来源是 `plan_anchor_gated`（5h/8h 门下调帧），手册只写了 `plan_anchor` / `plan_anchor_fallback`（§9 补了 `fallback_rem`，仍缺 gated）。现场看到 gated 可能误判为异常。
- **正确值**：四值：`plan_anchor` / `plan_anchor_gated` / `plan_anchor_fallback` / `fallback_rem`。
- **证据**：`predictor.py:410-412`；`dashboard.py:1084`；`replay_m5_w5.py:273-278`。

#### P2-3 §3.3 前置 SQL 不可执行且检查不充分

- **位置**：§3.3（L123-128）
- **问题**：① 内网无 psql（docs/24 §3.3(B) 实证，用 `load_dump.py` 替代），手册只给裸 SQL，无执行载体；② 只检查 `min(DATE_EVT)`，未检查 `max(DATE_EVT)` 的新鲜度（窗止于 max，max 陈旧 → 重训出陈旧表）与 `max − min ≥ 112 天`。
- **正确值**：给可执行命令（如 `D:\dss\env\python.exe -c "import ...; print(...)"` 单行，或随包探针脚本）；检查项补 `max(DATE_EVT)` 距今天数（如 ≤1 天）与 `max−min ≥ 112d`。
- **证据**：`docs/24 §3.3(B)`；`run_mainline_retrain.py:43-58`。

#### P2-4 "version_lock 快照表 `<table>_bak_<tag>` 在库"在全新库首跑不成立

- **位置**：§3.3 检查清单（L149）
- **问题**：首跑时表不存在 → `fingerprint` 0 行 → 学习器打印"首跑，跳过快照"，不会产生 `_bak_*`。该检查项会误报失败。
- **正确值**：改"库内已有学表时应有 `_bak_<hash>`；首跑跳过属预期"，或改查 `docs/learn_version_log.md` 有 before/after 两行。
- **证据**：`spike_w1/01_learn_takt.py:876-881,1026-1033`；`spike_w2/01_learn_v2.py:543-549`；`version_lock.py:82-92`。

#### P2-5 学表清单不完整（漏 `dim_expected_delay_shift` 与 2D 步骤）

- **位置**：§2.1 表（L59-60）、§3.6 清单（L195）
- **问题**：W2 学习器的 governed 表是 **8 张**（6 张 v2 + `dim_expected_delay` + `dim_expected_delay_shift` + `v2_learner_meta`），手册漏 `dim_expected_delay_shift`（当前 `DSS_SHIFT_TIER_DELAY=0` 不消费，但属重训产物）；重训入口还有第 3 步 **2D 派生**（6 张 `*_2d` + `dim_model_stability`，当前 2D 门关不消费），手册完全未提，检查清单也核不到。
- **正确值**：补列，并注明"2D/shift 档同入口产出，当前开关关，只做存在性/日志核对"。
- **证据**：`spike_w2/01_learn_v2.py:541-549,62-63`；`run_mainline_retrain.py:90-94`；`docs/retrain_protocol.md §1`。

#### P2-6 重训理由不完整 / 与参数备忘"免月度重训"的表面冲突未交代

- **位置**：§2.1（L49）、§2.5（L94-96）、§2.1 引注（L64）
- **问题**：只讲"公网表陈旧、与内网实时数据对不上"。未交代：新方法 **pred 计算本身不消费学表**（N-12；参数备忘 §7/§8 明确"新方法不进月度重训清单"）；必须重训的硬约束是"包内无 dump + boot 13 表存在性硬检 + 在线 by_vehicle 明细 + F1 回退臂消费 rem"。读者对照备忘会产生"到底要不要重训"的困惑。另：§2.1 用 M6 旧窗术语写"复现现行生产口径"，与 §2.5"不对齐 W5 冻结基线"字面拉扯。
- **正确值**：补一段口径说明（pred 不消费 ≠ 不维护表；重训保 fallback/显示 + 过启动硬检），并把"复现现行生产口径"改指现行月度重训入口的窗口组合。
- **证据**：`docs/param/计划量锚参数与机制备忘.md §7（L129-137）、§8（L148）`；`docs/retrain_protocol.md §1（N-12/开关段）`；`predictor.py:350-365,731`；`dashboard.py:710-714`。

#### P2-7 退出标准的时长表述与 SOP 不一致

- **位置**：§0（L16）、§7（L293）
- **问题**：§7"2 周每班 |Δ|≤10% 全 PASS **+ 2 周延展观察**"可读成 2+2=4 周；SOP L1 是"**5 天法定收账 + 观察延展至 2 周后转正式**"（总窗 2 周）。且未写 SOP L7 的边界："试运行 G2 证据只走 04 收账，不等于法定对外结论；法定 G2 唯一来源仍是 `replay_m5_w5.py`"。
- **正确值**：明确总窗 = 连续 2 周（前 5 天即 M6 法定 5 天收账 D1–D5，随后观察延展至 2 周）；退出 = 全窗逐班 PASS + 按生产日无持续 STALE；补 04≠法定结论的说明。
- **证据**：`docs/试运行治理与收账SOP.md §1/§2`。

#### P2-8 冒烟清单未校验 `learn_win` / `profile` 生效值

- **位置**：§3.6（L194-204）
- **问题**：`config_echo=asdict(cfg)` 会把 `learn_win_start/end`、`profile_start/end` 全打出来，docs/24 §3.5 原检查"learn_win 08-22~09-30、profile 04-15~10-15"，本手册删了该项。结合 P1-6，旧窗会静默通过冒烟。
- **正确值**：清单补"生效配置 `learn_win=…`、`profile=…`"（值见 P1-6 的正确做法）。
- **证据**：`01_boot_online.py:184,824`；`docs/24 §3.5`。

#### P2-9 代码基线分支名错：8be60aa 不在 main 分支

- **位置**：文首（L4）
- **问题**："本仓库 `main` 分支最新 commit（`8be60aa`）"——`git branch --contains 8be60aa` 只有 `w5-3`；从 `main` 打包会得到不同代码。
- **正确值**：`w5-3` 分支 HEAD `8be60aa`（并说明打包用当前 checkout 的 HEAD）。
- **证据**：`git rev-parse --short HEAD` = 8be60aa、`git branch --show-current` = w5-3、`git branch --contains 8be60aa` 仅 w5-3。

#### P2-10 `DSS_SNAPSHOT_DIR` 未列，收账路径可能与 SOP 建议不一致

- **位置**：§3.4（缺项）、§2.4（L91）、§5（L245）、§7（L289）
- **问题**：SOP L7 建议 `DSS_SNAPSHOT_DIR=output/snapshots-trial-w6`；`write_snapshot` 路径 = `<snapshot_dir>/<run_tag>/snap_*.json`，若模板照 SOP 设置，实际目录是 `output\snapshots-trial-w6\trial-w6\`，§7 的 `--snap-dir output\snapshots\trial-w6` 不存在。手册未明确该参数取值，却把收账路径写死。
- **正确值**：§3.4 明确 `DSS_SNAPSHOT_DIR`（走默认 `output/snapshots` 则快照在 `output\snapshots\trial-w6\`），§7 路径随之；或统一按 SOP 建议并改 §2.4/§5/§7 的路径。
- **证据**：`dashboard.py:1052-1067`；`docs/试运行治理与收账SOP.md §1`；`.env.example:132`。

### P3（观察）

#### P3-1 `fallback_rem` 不在快照 schema 的 `_PLAN_SOURCES` 枚举

`dashboard._PLAN_SOURCES = {plan_anchor, plan_anchor_gated, plan_anchor_fallback}`，`validate_snapshot` 会对 `plan_source="fallback_rem"` 的帧报枚举错误（L1084、L1163）。当前 `validate_snapshot` 无调用者，属潜在问题；若试运行期间启用快照 schema 门（G1），所有回退帧会被误判。证据：`dashboard.py:1084,1163`；`grep validate_snapshot` 仅定义处。

#### P3-2 "`plan_source` 恒 `none`"描述不精确

代码在非 plan-anchor 路径写 `None`（JSON `null`），日志显示 `plan_source=None`，不存在字符串 `"none"`。§6.2/§8 的话术照此排查可以，但严格写法应为 `null`。

#### P3-3 `dim_expected_delay` 的"W4.2c"标签易混

§2.1 把 `dim_expected_delay` 的学习器标成"W4.2c"，实际由 `spike_w2/01_learn_v2.py`（W2 入口步骤 2）产出；W4.2c 是设计来源，不是执行者。建议写"W2 学习器（W4.2c 设计）"。

#### P3-4 试运行期间"重训学表"的处置未写

§0 只写"改 `DSS_*` 参数 = 观察作废、重新起算"；SOP §4 还把"改代码 / 重训学表"并列为需登记并重新起算的情形。建议补一句。

---

## 四、独立取证明细（可复现）

1. **只读 DB 探针**（`scratch/_claude_docs25_probe.py`，`conda run --no-capture-output -n paint-dss python -u`，SELECT only）：
   - `ods.carbody_history`：min `2026-04-14 16:36:51.21+08` / max `2026-11-13 16:57:20.56+08` / 9,075,151 行。
   - 学表行数：`dim_station_takt` 11,870 / `dim_remaining_time` 5,403 / `dim_future_flag` 6,302 / `dim_loop_duration` **62** / `dim_loop_remaining` **2,782** / `v2_cohort_remaining` 4,121 / `dim_expected_delay` 1,350 / `dim_expected_delay_shift` 2,043 / `dim_weekly_plan` **317** / `work_8h_gate_log` 2。
   - `dim_learner_meta`：`win_start=2026-07-13`、`win_end=2026-11-02`、`win_start_eff1=2026-09-14`、`win_start_eff2=2026-07-13`、`key_semantics=eff`、`loop_table=dim_loop_remaining`。
   - `dim_weekly_plan`：每 `plan_date` 1 行；`2025-12-20 ~ 2026-11-15` 共 317 行。
   - `v2_learner_meta`：`learn_start=2026-09-14`、`learn_end=2026-11-02`。
2. **conda-pack 取证**：`paint-dss-m6-deploy/env/paint-dss-env.zip` 共 17,721 条目，`Scripts/` 下只有 `conda-unpack.exe` / `conda-unpack-script.py` / `conda_unpack_progress.py`，无 `conda.exe`。
3. **git 取证**：`HEAD=8be60aa` 于 `w5-3`；`git ls-tree HEAD plan_inbox/` = KW36~KW45；KW46 未跟踪；`plan_inbox/` 盘内无 KW47/KW48。
4. **代码取证**：本报告各条已给行号；`04_m5_acceptance.py` 无 `plan_source`（grep 0 命中）；`replay_m5_w5.py:273-278` 有排除实现；`run_mainline_retrain.py:74` 硬编码 `conda`。

> 注：DB 探针跑在公网开发快照（数据止于 2026-11-13 16:57），内网为实时源；文中所有"正确值"均指**代码机制**与现行生产表口径，内网执行时窗值会随 `max(DATE_EVT)` 前移，这正是 P1-6 要求"以重训日志打印窗为准"的原因。

---

## 五、复审签署

- 复审范围：任务书 A1–A10 + B（正确性/可操作性）。
- 未做：未修改 docs/25、未改仓库文档/PITFALLS/BM、未派单第三方、未写库（仅 SELECT）。
- 产物：本报告 + `scratch/_claude_docs25_probe.py`（探针脚本）。