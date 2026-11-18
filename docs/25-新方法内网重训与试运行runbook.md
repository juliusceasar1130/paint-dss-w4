# 新方法（计划量锚）内网重训与试运行 runbook（v1.0，2026-11-15）

> **用途**：计划量锚新方法（`DSS_PLAN_ANCHOR_ENABLED=1`）上线内网的**重训 + 试运行**操作手册。与 `docs/24`（M6，W5 修复栈 5 天验收，**拷冻结基线**）方向相反——本 runbook 是**内网重训**（学表从内网实时 ODS 新鲜学出，不拷公网冻结表）。
> **关键约束**：内网**无 agent**，全部手动照本手册执行；代码基线 = 本仓库 `w5-3` 分支 HEAD `8be60aa`（生产就绪四件套 + 一键部署闭合；P2-9：非 main 分支）。
> **配套工具**：`spike_w3/run_mainline_retrain.py`（F4 主线重训入口）、`spike_w3/01_boot_online.py`（守护，启动自动计划摄取）、`deploy/setup_task_scheduler.ps1` + `deploy/deploy_drill.ps1`（部署）、`spike_w3/04_m5_acceptance.py`（收账）。
> **口径唯一事实源**：Basic Memory 线程笔记（`basic-memory/projects/paint-dss/涂装车间-dss-方案设计与开发路线`）+ `docs/param/计划量锚参数与机制备忘.md`；本 runbook 是其操作层 SOP。

---

## 0. 总览

| 阶段 | 在哪 | 时长 | 你做什么 |
|---|---|---|---|
| 阶段 0 打包 | 开发机（公网） | ~半天 | 部署包 `paint-dss-trial-deploy/`（见 §1） |
| D0 部署+重训 | 内网 | 1 天 | 解压、conda-unpack、**配 .env + 验 DB 连通**、确认 ODS 学习窗数据、**内网重训学表（F3/F4）**、冒烟（自动计划摄取） |
| 试运行在线跑 | 内网 | **连续 2 周** | 启动守护（Task Scheduler 开机任务）；每天巡检 ~10 分钟 |
| 收账判分 | 内网或公网 | 1 小时 | 跑收账命令 + 核对 2 周退出标准 |

**红线（全程）**：
- 只读 `ods/dim/fct/mart/meta`；产物只写 `dss` 层
- 重训**必须走 F3 审批闸**（`--approved-by <真实批准人>`，默认 `user` 拒跑）+ version_lock 快照 + learn_version_log 登记
- 试运行 2 周内**不改任何 `DSS_*` 参数**（改 = 观察作废，须重新起算）；**重训学表 / 改代码**同属需登记并重新起算的情形（SOP §4，P3-4）
- **勿删** `output\snapshots\trial-w6\`；断流不杀进程（等 RTO≤1h 恢复，记时段）
- 计划停产日的 STALE 属预期，**不等于故障**
- 重训覆盖学表 = **比较基线变动**：须登记基线失效范围 + 受影响比较清单（学表基线联动约定）

---

## 1. 部署包清单（开发机备好，拷到内网）

`F:\000_dev\Python\workplace\paint-dss-trial-deploy\`（整个文件夹拷到内网）

| 文件 | 说明 |
|---|---|
| `code/paint-dss-trial-code.zip` | 代码包（git archive HEAD @ `8be60aa`，`w5-3` 分支），含 `plan_inbox/` 周计划 CSV（**打包前核实覆盖到试运行结束周；盘内现只到 KW45，KW46/47 须先补齐**） |
| `env/paint-dss-env.zip` | conda-pack 便携 Python 环境（解压后**必跑 `conda-unpack.exe`**） |
| `config/.env.trial` | 内网 `.env` 模板（填 `DSS_DB_*` 五项 + 确认 `DSS_RUN_TAG=trial-w6`） |
| `deploy/` | `setup_task_scheduler.ps1` + `deploy_drill.ps1` + `run_forever.ps1`（一键部署 + 演练 + 手动兜底） |
| `README-trial-部署.md` / `SHA256SUMS.txt` | 速查版部署须知 / 校验清单 |

> **与 M6 的关键差异**：M6 包里有 `db/dss_baseline_dump.sql`（14 张冻结基线表，拷贝用）。**本包没有**——学表在内网重训（§3.3），不从开发机拷。

---

## 2. 数据来源分工（核心：**内网重训**，不拷公网表）

### 2.1 内网从 ODS **重训**的学表（F3/F4 治理，本次核心）

> 设计原则：**新方法 = 计划量锚是全新部署**，不需要对齐 W5 冻结基线（那是 M6 的约束）。学表从**内网实时 ODS 新鲜学出**，跟内网数据同步、不陈旧。

| 表 | 学习器 | 学习窗 | 说明 |
|---|---|---|---|
| `dim_station_takt` | W1 `spike_w1/01_learn_takt.py` | W1 Step 1 = 16 周滚动（重训入口算 max(DATE_EVT) 传 CLI，学习器不读 .env） | 站间节拍 |
| `dim_remaining_time` | W1 | 同上 | 站剩余时间分布（新方法 by-vehicle + F1 回退臂消费） |
| `dim_future_flag` | W1 | 同上 | 未来事件概率 |
| `dim_loop_duration` | W1 Step 1（与主线表共用单窗） | 16 周滚动 | 返工/黑顶环路时长（P1-1：非独立 `--only-loop` 表） |
| `dim_loop_remaining` | W1 `--only-loop` eff 键 | **eff1 = 7 周滚动 / eff2 = 16 周宽窗**（均止于最新数据） | 环内表（键语义=eff） |
| `dim_learner_meta` | W1 | — | 学习元数据 |
| `v2_line_prob` / `v2_cohort_remaining` / `v2_future_flag` / `v2_comp_excl` / `v2_station_quality` / `v2_learner_meta` | W2 `spike_w2/01_learn_v2.py` | **7 周滚动** | 周度线概率 / cohort 剩余 / 未来事件 / 补偿豁免 / 站质量 |
| `dim_expected_delay` | W2 学习器（W4.2c 设计） | 随 W1/W2 | 期望净延误 |
| `dim_expected_delay_shift` + 2D 7 表（`*_2d` + `dim_model_stability`） | W2 / 2D 步骤（同一入口） | 随入口 | 当前开关关，只做存在性/日志核对（P2-5） |

**重训入口**：`run_mainline_retrain.py`（F4，编排 W1/W2 + 环内表），**F3 审批闸 + version_lock 快照 + learn_version_log 登记**（§3.3）。

> **与 M6 §2.6 的区别**：M6 说"不能在内网重跑学习器"，因为 W5 验收基线是**混合窗口**状态（环内表分环窗），单窗重训无法复现、要保证零漂移。本 runbook 是**新方法全新部署**，不追求对齐 W5 冻结基线——学表从内网 ODS 新鲜学。环内表 `dim_loop_remaining` 走 `--only-loop` 分环窗（eff1 = 7 周 / eff2 = 16 周宽窗，复现现行月度重训口径），`dim_loop_duration` 与 W1 Step 1 共用 16 周。所以**这次要重训**。

### 2.2 内网每次启动从 ODS 现学的 4 组运行期基线（不落库，同 M6 §2.2）

| 基线 | 代码位置 | 窗口（来自 `.env`） | 用途 |
|---|---|---|---|
| 节拍基线 takt | `build_takt_baseline` | `DSS_LEARN_WIN_START/END` | α 分母基准 |
| 停工时刻 P99 | `build_stop_baseline` | 同上 | M1 停工钳制 |
| Cap 下线能力 | `build_cap_baseline` | 同上 | M2 容量钳制 |
| 作息工时剖面 | `build_hourly_profile` | `DSS_PROFILE_START/END` | 有效工时积分 |

**时机**：每次 `01_boot_online.py` 启动都会学（冒烟、正式启动、每次崩溃重启）；只在内存，不写 dss 表。

### 2.3 内网启动时读入并写库的（同 M6 §2.3）

| 数据 | 来源 | 行为 |
|---|---|---|
| `dim_weekly_plan` + `work_plan_file_meta` | `DSS_PLAN_FOLDER`（默认 `plan_inbox\*.csv`） | 按文件哈希幂等 upsert；未变文件跳过 |

> 新方法**强依赖** `dim_weekly_plan`（计划量锚基线 H_plan）。周计划 CSV 必须覆盖试运行周（缺日 → F1 回退臂触发，预测不可靠）。**打包前核实 plan_inbox 覆盖到试运行结束周**（P1-4：盘内现只到 KW45，KW46/47 须先补齐）。

### 2.4 运行期才产生的（不落库 / 追加写）

- **α 自适应**：滑动 3h 出站速率实时调节（不落库）
- **p5 新鲜度**：因果 56d 滚动活算（`p5_day`/`p5_mid`，不落库）；`08_p5_freshness_check.py` 月度/试运行期日跑漂移监控
- **8h 门影子指标**：追加写 `dss.work_8h_gate_log`（新方法 8h 联合门，攒样本用）
- **死车审计**：追加写 `work_alert_log`
- **快照**：每 5 分钟写 `output\snapshots\trial-w6\`（`DSS_SNAPSHOT_DIR` 走默认 `output/snapshots`，实际目录 = `<snapshot_dir>/<run_tag>/`，P2-10）
- **在线日志**：`logs/dss_online.log`（每帧状态 + 3 类帧级 `[ALARM]`：8h门/F1/STALE）；另有守护级 `[ALARM] plan_gap` 在 `logs/dss_daemon.log`（01_boot_daemon.py，当前周计划缺失即触发）+ `p5_drift` 在 08 日志（P2-1）

### 2.5 为什么不拷公网表（方向说明）

公网的 `dss.*` 表是从**冻结快照**（11-13 16:57）学的。内网 ODS 是**实时源**（真值，持续更新）。拷公网表 = 内网用陈旧学表 + 跟内网实时数据对不上。重训 = 学表跟内网 ODS 同步、新鲜。新方法试运行要观察**真实**行为，必须用新鲜学表。

> **口径说明（P2-6）**：新方法 **pred 计算本身不消费学表**（N-12；参数备忘 §7/§8 明确"新方法不进月度重训清单"）。必须重训的**硬约束**是：① 包内无 dump → `01_boot_online.py` 启动时 13 张 dss 表存在性硬检（`DSS_DIM_TABLES`）会失败；② 在线 `by_vehicle` 明细与 **F1 回退臂**（`fallback_rem`）仍消费 `dim_remaining_time` 等表。即：pred 不消费 ≠ 不维护表；重训保 fallback/显示 + 过启动硬检。

---

## 3. D0 部署 + 重训（1 天，逐项打勾）

### 3.1 介质拷入

整个 `paint-dss-trial-deploy` 文件夹拷到内网机（如 `D:\trial-pkg`）。可选校验：
```powershell
certutil -hashfile D:\trial-pkg\code\paint-dss-trial-code.zip SHA256
```
与 `SHA256SUMS.txt` 对照。

### 3.2 解压代码与环境

```powershell
mkdir D:\dss
tar -xf D:\trial-pkg\code\paint-dss-trial-code.zip -C D:\dss
mkdir D:\dss\env
tar -xf D:\trial-pkg\env\paint-dss-env.zip -C D:\dss\env
D:\dss\env\Scripts\conda-unpack.exe
```
> `conda-unpack` 静默无输出即成功；**跳过会导致解释器找不到自身库**。

### 3.3 配置 .env + 验 DB 连通（重训前置，P1-7）

```powershell
copy D:\trial-pkg\config\.env.trial D:\dss\.env
notepad D:\dss\.env
```
只改 `[必改 1]` 的 `DSS_DB_HOST/PORT/NAME/USER/PASSWORD` 五项（账号需 `dss` schema CREATE + `ods` SELECT 权限）。
`[必改 2]` 已填 `DSS_RUN_TAG=trial-w6`（确认行首无 `#`）。

**关键参数（新方法定案，勿改）**：
| 参数 | 值 | 说明 |
|---|---|---|
| `DSS_PLAN_ANCHOR_ENABLED` | `1` | **新方法主开关**（计划量锚） |
| `DSS_CLOCK_MODE` | `wall_clock` | 在线生产 |
| `DSS_RUN_TAG` | `trial-w6` | 试运行隔离（快照/日志分目录） |
| `DSS_LEARN_WIN_START/END` | 重训日志打印的 7 周窗（P1-6） | 4 组运行期基线窗（学习器窗由重训入口 CLI 传，不读 .env） |
| `DSS_PROFILE_START/END` | 现行生产长窗 | 作息工时剖面 |
| `DSS_ALPHA_MODE` / `DSS_ALPHA_CLAMP_MIN` | `on` / `0.4` | α 自适应 |
| `DSS_DUAL_RING` / `DSS_USE_NET_DELAY` | `1` / `1` | 双环统一引擎 |
| `DSS_CONSOLE` | `1` | 必须有快照 + 在线日志才能收账 |
| `DSS_CDF_HIT_ENABLED` / `DSS_SEG_SURVIVAL_ENABLED` / `DSS_UPSTREAM_SURVIVAL_ENABLED` | `0` / `0` / `0` | 生存/CDF 开关全关（NO-GO，勿开） |
| `DSS_GATE_THR_DAY` / `DSS_GATE_THR_MID` | `0.12` / `0.1` | 5h 门控阈值 |
| `DSS_GATE_FLOOR_DAY` / `DSS_GATE_FLOOR_MID` | `0.7` / `0.5` | 门控下调地板 |
| `DSS_PLAN_ANCHOR_HPLAN_FLOOR_K` | `0.8` | H_plan 托底系数（P1-8：参数名须带 `PLAN_ANCHOR_` 前缀） |
| `DSS_SNAPSHOT_DIR` | 走默认 `output/snapshots` | 快照落 `<snapshot_dir>/<run_tag>/` = `output/snapshots/trial-w6/`（P2-10：勿改，否则 §7 收账 `--snap-dir` 路径对不上） |

**验 DB 连通**（重训先连库，.env 须先配——P1-7）：
```powershell
D:\dss\env\python.exe -c "from spike_w3 import common; c=common.connect(); cur=c.cursor(); cur.execute('SELECT 1'); print('DB OK', cur.fetchone()); c.close()"
```
- [ ] 打印 `DB OK (1,)`（连通、凭据正确）

### 3.4 内网重训学表（F3/F4 治理，本次核心）

**先确认内网 ODS 有学习窗历史数据**（重训前置，P2-3：可执行 + 查 max 新鲜度 + span≥112d）：
```powershell
D:\dss\env\python.exe -c "from spike_w3 import common; c=common.connect(); cur=c.cursor(); cur.execute('SELECT min(\"DATE_EVT\"), max(\"DATE_EVT\"), count(*) FROM ods.carbody_history'); mn,mx,n=cur.fetchone(); print(f'min={mn} max={mx} rows={n} span={(mx-mn).days}d'); c.close()"
```
- [ ] `max("DATE_EVT")` 距今 ≤1 天（内网实时源须新鲜；max 陈旧 → 重训出陈旧表）
- [ ] `max - min ≥ 112 天`（16 周窗）。不满足则重训窗不足，须先补历史数据。

**重训（F3 审批闸 + version_lock + learn_version_log）**：
```powershell
cd /d D:\dss
$env:PYTHONIOENCODING = 'utf-8'
D:\dss\env\python.exe -u spike_w3\run_mainline_retrain.py --approved-by <真实批准人>
```
- `--approved-by` **必须传真实批准人**（默认 `user` 拒跑，F3 硬闸）。
- **学习窗（P1-6）**：重训入口由 `max(DATE_EVT)` 算窗并显式传 CLI——W1 Step 1 = 16 周、W2/2D = 7 周、`dim_loop_remaining` eff1 = 7 周 / eff2 = 16 周；两个学习器**不读 `.env`**。重训日志打印 `[window] 7 周滚动窗 X → Y` 后，把 `.env` 的 `DSS_LEARN_WIN_START/END` 设为**该 7 周窗**（只喂 4 组运行期基线）。
- **环内表（P1-1）**：`dim_loop_remaining` 走第 4 步 `--only-loop` 分环窗（eff1 = 7 周 / eff2 = 16 周宽窗，均止于最新数据）；`dim_loop_duration` 与 W1 Step 1 共用 16 周单窗（非独立 `--only-loop` 表）。
- 覆盖前**自动 version_lock 快照**当前表（fingerprint + snapshot，留回滚基线 `<table>_bak_<tag>`）；**全新库首跑无旧表 → 跳过快照，属预期**（P2-4）。
- 跑完**登记 `docs/learn_version_log.md`**：批准人 + 理由 + **基线失效范围**（哪张冻结基线/哪个比较臂现在 stale、哪些结论要重放）+ 受影响比较清单。

**校验重训结果**：
```sql
SELECT count(*) FROM dss.dim_remaining_time;   -- 应有数千行（非 0）
SELECT count(*) FROM dss.v2_cohort_remaining;  -- 应有数千行
SELECT * FROM dss.dim_learner_meta;            -- 学习元数据（窗/指纹）
```
- [ ] W1 6 表 + W2 6 表 + `dim_expected_delay`（+ `dim_expected_delay_shift` + 2D 7 表）全有数据（行数非 0，P2-5）
- [ ] `dim_learner_meta` 窗 = **重训日志打印窗**（W1 16 周 / W2 7 周 / eff1 7 周 / eff2 16 周，P1-6）
- [ ] version_lock 快照表 `<table>_bak_<tag>` 在库（回滚基线；全新库首跑跳过属预期——P2-4）
- [ ] `learn_version_log.md` 已登记（基线失效范围 + 受影响比较）

### 3.5 计划摄取（新方法强依赖，启动自动）

计划摄取在 `01_boot_online.py` 启动时**自动完成**（`ensure_weekly_plan_tables` + `persist_plan`，幂等 upsert），**无独立入口脚本**（P1-2：`sync_plan_db.py` 只在 gitignore 的 `scratch/` 下，不入包）。所以 §3.6 冒烟即自动摄取，无需单独跑摄取命令。

**只读校验**（冒烟后核对）：
```sql
SELECT count(*), min(plan_date), max(plan_date) FROM dss.dim_weekly_plan;
```
- [ ] 周计划覆盖**试运行结束周**：`max(plan_date) ≥ 试运行结束日`（P1-4；缺日 → F1 回退臂触发，预测不可靠）
- [ ] `dim_weekly_plan` 行数 = **覆盖日期数**（每 `plan_date` 恰 1 行，日/中班时数与计划量在同一行，P1-3；**不是**"天数 × 班数"）

### 3.6 冒烟自检

```powershell
cd /d D:\dss
$env:PYTHONIOENCODING = 'utf-8'
D:\dss\env\python.exe -u spike_w3\01_boot_online.py
```

**检查清单（全过才进试运行）**：
- [ ] 学习表全 ✓（W1 6 + W2 6 + `dim_expected_delay` + `dim_weekly_plan`）
- [ ] 「周计划已加载: N 天 / X 文件」（含试运行周，无缺日标注）
- [ ] 120h bootstrap 完成；`cross_check ≤ 1%`
- [ ] 「出站延续站 derive 一致（5 站）」
- [ ] `guard=NORMAL/FRESH`（**须在开班生产时段执行**；停产窗口内必为 STALE，属预期）
- [ ] 首帧 `[DSS]` 输出，`plan_source=plan_anchor`（**新方法生效**，非 `none`/`fallback`）
- [ ] 快照落 `output\snapshots\trial-w6\`；`logs/dss_online.log` 有 `[FRAME]` 行
- [ ] 生效配置 `run_tag=trial-w6`、`plan_anchor_enabled=1`、`cdf/seg/upstream 全 0`
- [ ] 生效配置 `learn_win=…`、`profile=…`（P2-8：与 §3.3 `.env` 一致，防旧窗静默通过）

**预期**：`plan_source=plan_anchor`（有计划日）或 `plan_anchor_fallback`（无计划日，F1 回退臂）。`plan_anchor_pred` 列 = 计划锚 merged pred。

### 3.7 部署（Task Scheduler）

**先跑部署演练**（验注册机制 + 正常帧产出，自清理）：
```powershell
powershell -ExecutionPolicy Bypass -File deploy\deploy_drill.ps1 -RepoRoot "D:\dss"
```
- 预期：`DSS.Daemon State=Running LogonType=S4U`、`WorkingDirectory=D:\dss`、`残留任务数=0`。
- 内网数据新鲜 → 守护起来会出**正常帧**（非 STALE），验正常帧产出。

**正式注册**（不注销）：
```powershell
powershell -ExecutionPolicy Bypass -File deploy\setup_task_scheduler.ps1 -RepoRoot "D:\dss" -TrialMode
```
- 注册三任务：`DSS.Daemon`（开机 S4U）、`DSS.EightHourWeekly`（周一 08:00 8h 周报）、`DSS.P5Daily`（试运行期每日 07:00 p5）。
- 注册后自动 `Start-ScheduledTask DSS.Daemon`。
- [ ] `Get-ScheduledTask DSS.Daemon` State=Running、LogonType=S4U
- [ ] `logs/dss_online.log` 有帧、快照目录增长

### 3.8 收尾

冒烟的 `Ctrl+C` 停掉（正式守护由 Task Scheduler 跑）。**`.env` 改动需重启守护才生效**。

---

## 4. 试运行在线守护（2 周）

- 守护由 `DSS.Daemon` 开机任务跑（S4U，崩溃自动重启 3 次）。
- 手动兜底（任务挂时用）：`deploy\run_forever.ps1`（交互窗口，前台跑守护 + 退出 30s 拉起）。
- 看帧级日志：`Get-Content D:\dss\logs\dss_online.log -Wait -Tail 20 -Encoding UTF8`（`[FRAME]` + 3 类帧级告警）。
- 看守护级日志：`Get-Content D:\dss\logs\dss_daemon.log -Wait -Tail 20 -Encoding UTF8`（启动报告 / `plan_gap` / 重启记录，P2-1）。

---

## 5. 如何判断"运行正常"

| 信号 | 正常形态 |
|---|---|
| 状态行（每 5 分钟） | `[11-16 08:05] 池=412 max_ts=… guard=NORMAL(数据新鲜) 冻结=False 死车=0`；`max_ts` 滞后 <5 分钟 |
| 控制台帧 | `[DSS]` 开头，含 A / pred / plan_anchor_pred / 目标 / Δ / 灯色 |
| `plan_source` | `plan_anchor`（有计划日）/ `plan_anchor_fallback`（无计划日 F1 回退） |
| 快照 | `output\snapshots\trial-w6\snap_*.json`，**每天 ≈288 个** |
| 在线日志 | `logs/dss_online.log` 有 `[FRAME]` 行；帧级 `[ALARM]` 仅在状态转换时发（8h门/F1/STALE）；守护级 `plan_gap` 在 `dss_daemon.log`（P2-1） |
| 重启次数 | `Select-String "DSS 启动报告" \| Measure` = 1 次/天（>1 表示崩过） |

### 每日巡检（~10 分钟）

| 时间 | 动作 |
|---|---|
| 04:45 前 | 进程活着？（日志有新状态行） |
| **日班锚点（10:00/11:00/13:00）/ 中班 21:30** | 抄当帧 A / pred / plan_anchor_pred / 目标 / Δ / 灯色 |
| `[ALARM]` 事件行 | 记：时刻 + 类型（帧级 8h门/F1/STALE，dss_online.log；守护级 plan_gap，dss_daemon.log）+ 详情（下调量/回退原因/断流/缺计划周） |
| 状态行变 STALE | 记起止时刻；**先跟车间确认是停产还是数据断**（停产→记时段、剔 G2、不查 ETL）；不杀进程 |
| 次日 04:00 前 | 数当天快照 |

---

## 6. 预期内"异常" vs 真异常

### 6.1 预期内（不是故障，勿排查）

| 现象 | 原因 |
|---|---|
| 停产日/周末 STALE | 计划停产，guard 判断流冻结（预期） |
| 每晚 04:00~05:00 短暂 STALE | 交接空窗 |
| 无计划日 `plan_source=plan_anchor_fallback` + `[ALARM] F1` | F1 回退臂触发（周计划缺该日），预测不可靠但臂在跑 |
| 8h 门触发下调（`[ALARM] 8h门`） | 8h 联合门 downscale（影子指标攒样本，新方法预期行为） |
| 烘房 16IS/18IS 死车条目 | 已知假阳（通道存储车），不进收账门 |

### 6.2 真异常（要处理）

| 现象 | 第一反应 |
|---|---|
| **生产日** guard 持续 STALE | 查 `max_ts` 滞后 → 找内网数据负责人（RTO≤1h） |
| 池=0 / 骤降、状态行停更 | 看日志尾部异常栈；检查守护循环 |
| 启动报告学习表有 ✗ / 周计划缺日 / cross_check>1% | 先别开跑，按 §8 排障 |
| 进程反复重启（>1 次/天） | 查日志尾部；常见 = 库连接断（重启自愈，频繁则查网络/库） |
| `plan_source` 恒 `null`（非 fallback） | 新方法没生效——查 `DSS_PLAN_ANCHOR_ENABLED=1` 是否真加载 |

---

## 7. 试运行收账（2 周后）

```powershell
cd /d D:\dss
D:\dss\env\python.exe -u spike_w3\04_m5_acceptance.py --snap-dir output\snapshots\trial-w6 ^
    --dates <试运行全部日期，逗号分隔>
```
- **判定口径：逐班次** |Δ实际| ≤ 10%，**任一班 FAIL 即终判 FAIL**。回退班 `plan_source in (plan_anchor_fallback, fallback_rem)` **应排除**在 G2 统计外——但 `04_m5_acceptance.py` **当前未实现**该排除（全文无 `plan_source`，P1-5），收账前须**用快照原文独立过滤**回退班（或给 04 补排除 + 把 `plan_source` 写进结果行）。
- **退出标准（试运行治理 SOP L1）**：总窗 = **连续 2 周**（前 5 天即 M6 法定 5 天收账 D1–D5，随后观察延展至 2 周），全窗**逐班 |Δ|≤10% 全 PASS** + 按生产日无持续 STALE；2 周后转正式（P2-7）。注：试运行 G2 证据只走 04 收账，**不等于法定对外结论**；法定 G2 唯一来源仍是 `replay_m5_w5.py`。
- **8h 影子指标**：`dss.work_8h_gate_log` 攒的触发样本 → `09_eight_hour_weekly_report.py` 出 8h 周报（每周一 08:00 自动跑）。
- **p5 漂移**：`08_p5_freshness_check.py`（试运行期每日 07:00 跑）→ `logs/p5_freshness_YYYYMM.log`。

**收账后人工核对**：告警台账逐行填「事后核实」；断流时段与数据负责人记录对照；快照数核对；8h 周报 + p5 漂移报告归档。

**转正式**（试运行通过后）：`setup_task_scheduler.ps1`（不带 `-TrialMode`，自动注销 `DSS.P5Daily` + 建月度 p5）+ 解除 `DSS_RUN_TAG` 隔离。

---

## 8. 排障速查

| 现象 | 第一反应 |
|---|---|
| 重训 `--approved-by user` 拒跑 | F3 硬闸，传真实批准人 |
| 重训报学习窗数据不足 | 内网 ODS `min("DATE_EVT")` 太新 → 补历史数据或调窗 |
| 启动报「缺表」 | 重训没成功 → 重跑 §3.3（幂等） |
| 启动报周计划缺日 | CSV 行不全/日期格式错 → 对照 plan_inbox/README.md 修文件，重跑 01（upsert 幂等） |
| `plan_source` 恒 `null` | `DSS_PLAN_ANCHOR_ENABLED=1` 没加载 → 查 .env + 重启守护 |
| 日志中文乱码 | PowerShell 读日志加 `-Encoding UTF8`；守护必须有 `PYTHONIOENCODING=utf-8` |
| 快照缺帧 | 对应时刻进程不在线（查日志）；缺帧在收账报告体现为锚点帧缺失 |
| `deploy_drill` 非管理员 throw | 管理员 PowerShell 跑（`IsInRole Administrator`） |

---

## 9. 与既有口径的一致性（收账/重训脚本已对齐，勿改）

- 4 下线点：`K3IS140 / 1J440RB / K2IS075 / K1IS135`（`spike_w3/common.EXIT_STATIONS`）
- 产品车：`BODY_ID LIKE '78202%'`
- 时区：连接层自动 `SET TIME ZONE 'Asia/Shanghai'`
- 中班 end 按型：11h→次日 04:00 / 10h→03:00 / 8h→01:00
- 5h 锚点 = work_start+5h（日班随型 10:00/11:00/13:00；中班恒 21:30）；锚点帧容差 ±3min
- 新方法：`plan_source` 四值 = `plan_anchor`（H_plan 基线）/ `plan_anchor_gated`（5h/8h 门下调帧，P2-2）/ `plan_anchor_fallback` / `fallback_rem`（F1 二值和回退班，**应排除** G2 统计，但 04 收账当前未实现该排除——P1-5）
- 告警语义：帧级 3 类（8h门/F1/STALE）on-change 仅状态转换才发（dss_online.log）；守护级 `plan_gap`（dss_daemon.log）+ `p5_drift`（08 日志）另计，报警联动总表对齐 SOP 5 类（P2-1）
