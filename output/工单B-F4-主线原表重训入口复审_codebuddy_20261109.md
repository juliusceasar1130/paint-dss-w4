# 工单B — F4 主线车原表月度重训入口 — 实现复审（codebuddy）

> **任务书**：`scratch/herdr_brief_f4_review.md`
> **被审改动**：新增 `spike_w3/run_mainline_retrain.py`、`tests/test_w3_mainline_retrain.py`；`docs/retrain_protocol.md` §1/§2/§7 同步（均为工作区未提交改动，HEAD `85e443b`）
> **复审角色**：codebuddy（只读审核）｜**日期**：2026-11-09
> **审核范围**：任务书 7 项（窗口正确性 / 步骤顺序 / 参数名 / 治理透传 / dry-run 安全 / subprocess 调用 / 文档同步）
> **红线遵守**：未修改任何被审文件与项目源码；结论均自行读代码 + 跑只读测试/内存实验核实，未复制任务书结论。

> **复核时点说明**：本次复核期间被审文件发生**并发修改**（主 agent 在会话内继续编辑）——入口脚本中途补上 `STAB_WINDOW_DAYS=84` 与 `--stab-start/--stab-end`、§4 示例算术由 `2026-11-03/2026-09-14` 订正为 `2026-10-27/2026-09-22`、`version_lock.check_approved` 加固并补 2 个测试。本报告**以最终时点状态为准**；中途观测到的中间态问题（曾一度漏传 stab 窗、§4 示例算术错）已由主 agent 自行修正，**不计入发现清单**。全量测试数 842→850 的 +8 = 6 个 F4 新测试 + 2 个并发补入的 `check_approved` 测试。

---

## 一、复审结论

**有条件通过（核心实现正确；3 项必修后复验）。**

F4 的核心目标——「补主线原表月度重训入口（7 周滚动窗 + W1→W2→2D 顺序）+ 定窗长 + 同步文档」——**已达成且核实无误**：窗口计算、时区、参数名、三步顺序与失败中止、审批双重保护、dry-run 不覆盖、cwd、文档 §1/§2/§4 一致性均通过。

但有 **3 项必修**（2 个中危条件性风险 + 1 个中危文档矛盾）与 **5 项低危观察**：

| 编号 | 级别 | 摘要 |
|:--|:--|:--|
| **F4-01** | **中（条件性）** | 子步骤用 `sys.executable`（裸 `envs\paint-dss\python.exe`）直调连库脚本，未遵循 PITFALLS P01「连库脚本一律 conda run」硬约定 |
| **F4-02** | **中（条件性）** | 子步骤命令无 `-u`/`PYTHONUNBUFFERED`，后台重定向时命中 PITFALLS P29（日志全空） |
| **F4-03** | **中** | `retrain_protocol.md` §7 步骤 3–4 仍要求人工「算 2D 窗 + 跑 run_2d_learn_pipeline.py」，与步骤 2 入口脚本已含 2D 重复且矛盾 |
| F4-04 | 低 | 2D 下游审批闸是内联 `== "user"`（大小写/空格敏感），非加固后的 `check_approved` |
| F4-05 | 低 | 日期粒度截断：计算出的 49 天窗按 `%Y-%m-%d` 传给下游，下游补 00:00:00~23:59:59，名义窗止非「最新数据时刻」 |
| F4-06 | 低 | 任一步失败中止但**无回滚**，跨脚本非原子 → 可能留「W1 新 + W2/2D 旧」混合代状态 |
| F4-07 | 低 | `--dry-run` 非离线：仍 `common.connect()` 查库（只读 SELECT，不覆盖表） |
| F4-08 | 低 | dry-run 打印的命令含 `--approved-by user`（已知被拒值），复制实跑会命中下游闸 |

**7 项范围判定**：1 ✓ / 2 ✓ / 3 ✓ / 4 ✓（附注 F4-04）/ 5 ✓（附注 F4-07/F4-08）/ 6 △（F4-01/F4-02 条件性）/ 7 △（§7 矛盾，F4-03）。

---

## 二、逐项核实

### 1. 窗口计算正确性 ✓

- `WINDOW_DAYS = 49`（`:35`），`compute_window`（`:51-55`）：`we = latest_data_date(conn)`（= `max("DATE_EVT")`）、`ws = we - timedelta(days=49)` → **止于最新数据、向前推 49 天** ✓。测试 `test_compute_window_7week_rolling`（`tests/test_w3_mainline_retrain.py:39-45`）实测通过。
- **时区**：`latest_data_date`（`:39-47`）显式 `cur.execute("SET TIME ZONE 'Asia/Shanghai'")`（`:43`）；`common.connect()`（`spike_w1/common.py:39-47`）本身也已 `SET TIME ZONE 'Asia/Shanghai'` → **双保险**。这很关键：`%Y-%m-%d` 取自返回 datetime，若会话为 UTC，凌晨事件会整体错 1 天；实测 `--dry-run` 输出「最新数据 2026-11-02 16:35」与 AGENTS.md「DATE_EVT 截止 2026-11-02 16:35」一致，证明 8h 错位未发生 ✓。
- **防前视 / 因果性**：窗止 = `max(DATE_EVT)`，不含未来数据 ✓；下游三个学习器均把 `--win-end` 解析为当日 `23:59:59`（见 F4-05），该扩展时段内无数据（数据止于 16:35），**无实际前视泄漏**。因果性（学完的表用于之后的预测）由运维时序保证，重训入口不承载回放窗，属协议约定而非代码校验 —— 对重训脚本可接受。
- **12 周稳定性窗**：`STAB_WINDOW_DAYS = 84`（`:36`），2D 步骤显式传 `--stab-start = we − 84d` / `--stab-end = 最新数据日期`（`:73`），避免 2D 编排器回退硬编码 `2026-07-20`（`run_2d_learn_pipeline.py:253-256`）✓；实测 dry-run 输出 `--stab-start 2026-08-10 --stab-end 2026-11-02` ✓。

### 2. 步骤顺序 ✓

`build_steps`（`:58-75`）返回 3 步：`01_learn_takt.py` → `01_learn_v2.py` → `run_2d_learn_pipeline.py`。
- **W1 先于 W2**：W2 读 W1 `dim_remaining_time` 同源基线（`01_learn_v2.py:565` 注释「读 W1 dim_remaining_time → W1 学习器须先跑」；`:586` build_quality 只读）✓。
- **原表先于 2D**：`01_learn_2d.py:489` `_ORIG_REM = "dss.dim_remaining_time"`，2D base 回退链 `LEFT JOIN`（`:692-694,739-741`）与 Σ 守恒复算（`run_2d_learn_pipeline.py:139-141`）依赖原表 → 2D 由原表派生，须最后 ✓（`retrain_protocol.md:145` 亦已写明 F8）。
- **失败中止**：`main()`（`:104-107`）`rc = subprocess.run(...).returncode`；`if rc != 0: ...; return rc` → 不继续后续步骤 ✓。测试 `test_build_steps_order_w1_w2_2d`（`:55-61`）通过。

### 3. 参数名正确性 ✓

| 步骤 | 入口脚本传参 | 下游 argparse | 一致 |
|:--|:--|:--|:--|
| W1 | `--win-start` / `--win-end`（`:65`） | `01_learn_takt.py:980-981` `--win-start`/`--win-end` | ✓ |
| W2 | `--learn-start` / `--learn-end`（`:68`） | `01_learn_v2.py:517-518` `--learn-start`/`--learn-end` | ✓ |
| 2D | `--win-start`/`--win-end` + `--stab-start`/`--stab-end`（`:72-73`） | `run_2d_learn_pipeline.py:454-459` | ✓ |

**未传错参数名**（W2 若误用 `--win-start` 会 argparse 报错/静默用默认 4 月窗）——测试 `test_build_steps_arg_names_and_passthrough`（`:64-78`）含 `assert "--win-start" not in steps[1]` 与 stab 断言，实测通过 ✓。`--approved-by`/`--reason` 三步全透传（`:65,68,74`；测试 `:75-78`）✓。

### 4. 治理透传 ✓（附注 F4-04）

- 入口自身审批门：`main()`（`:88`）`if not a.dry_run and not vlock.check_approved(a.approved_by): return 1` → 默认 `"user"` 拒跑（`test_main_gate_rejects_default_user:81-89` 通过，且断言拒跑时**不连 DB**）✓。
- 下游三步各**自带**审批硬闸，构成双重保护：
  - W1 `01_learn_takt.py:1010` `check_approved(a.approved_by)` → 拒跑；
  - W2 `01_learn_v2.py:536` `check_approved(a.approved_by)` → 拒跑；
  - 2D `run_2d_learn_pipeline.py:257-259` `if not approved_by or approved_by == "user": return 1`（**内联闸，非 `check_approved`**，见 F4-04）。
- 三步透传的批准人都会被消费 ✓，不存在「透传了但下游没闸」。

### 5. --dry-run 安全性 ✓（附注 F4-07/F4-08）

- `main()`（`:100-102`）dry-run 分支只 `print` 命令清单并 `continue`，**不调用 `subprocess.run`** → 不覆盖任何表 ✓（`test_main_dry_run_no_execution:92-103` 通过）。
- 审批门在 dry-run 时跳过（`:88` 的 `not a.dry_run` 短路）→ 合理：不实际覆盖，不需批准人 ✓。
- 但 dry-run **仍连库**：`:92-93` `conn = common.connect(); compute_window(conn)` 是只读 `SELECT max("DATE_EVT")`，不写表，但需 DB 可用（F4-07）。实测真实 `--dry-run` 输出正常、无写操作 ✓。

### 6. subprocess 调用 △（F4-01 / F4-02）

- **cwd 正确**：`ROOT = Path(__file__).resolve().parent.parent`（`:28`）= 仓库根；`subprocess.run(cmd, cwd=str(ROOT))`（`:104`）→ 相对路径 `spike_w1/01_learn_takt.py` 等可解析（三个脚本均实际存在于该根下）✓。
- **解释器**：实测 dry-run 打印 `sys.executable = D:\000_software_install\miniconda3\envs\paint-dss\python.exe` → **确为 paint-dss 环境解释器，不是 base/错误解释器** ✓。但 W1/W2/2D 都是**连库脚本**（各自 `common.connect()` → `psycopg2.connect`），以裸 `python.exe` 启动正是 PITFALLS P01 的崩溃形状 → F4-01。
- **缓冲**：子命令列表无 `-u`、无 `PYTHONUNBUFFERED` → F4-02。

### 7. retrain_protocol.md 同步 △（§7 矛盾，F4-03）

- **§1** `:46`「窗长：**7 周滚动**（F4 拍板 2026-11-09）」、`:48` 重训方式指向入口脚本 ✓；全文 grep 无残留「待定」「4 月」✓。
- **§2** `:63` 月度入口指向 `run_mainline_retrain.py`、`:65-67` 命令模板、`:68`「窗自动算…无需手动传 --win-start」、`:69` dry-run 说明、`:72-78` 保留 2D 单独入口（含 `--stab-start/--stab-end`）✓ 与脚本一致。
- **§4** `:104`「7 周（**49 天**）| 2026-10-27」、`:105`「12 周（**84 天**）| 2026-09-22」——独立算术复核 `date(2026,12,15)-49d = 2026-10-27`、`-84d = 2026-09-22` ✓ 正确（中途的 `2026-11-03`/`2026-09-14` 已订正）。
- **§7** `:147-149` 仍列「3. 算 2D 滚动窗 / 4. 跑 `run_2d_learn_pipeline.py`」，与步骤 2 入口脚本已含 2D 冲突 → F4-03。

---

## 三、发现清单（位置 + 正确值 + 证据）

| 编号 | 级别 | 位置 | 现状 | 正确值 / 事实 | 证据 |
|:--|:--|:--|:--|:--|:--|
| **F4-01** | **中（条件性）** | `spike_w3/run_mainline_retrain.py:60`（`py = sys.executable`）、`:104`（`subprocess.run(cmd, ...)`） | 三个子步骤以裸 `python.exe` 直调 W1/W2/2D 连库脚本 | 任务书范围 6 所问「是否用对环境解释器」：**解释器本身用对了**（实测为 `...\envs\paint-dss\python.exe`，非 base）。但 PITFALLS P01 明确：直调环境解释器跑**连库脚本**会在 `psycopg2.connect` 处 access violation（0xC0000005，非必现），根因「依赖 shell 的 DLL/PATH 状态」，方案「连库脚本**一律** `conda run --no-capture-output -n paint-dss python <脚本>`」；AGENTS.md 运行坑①同规则。子步骤依赖**父进程继承的** conda 环境：按 §2 模板（`conda run … python -u run_mainline_retrain.py`）启动时子进程继承 DLL/PATH，风险被缓解；但若以裸 `python.exe`/IDE/计划任务启动编排器，子进程即命中 P01。**建议**：子命令改为 `["conda","run","--no-capture-output","-n","paint-dss","python","-u", <脚本>, …]`，或至少在 §2 明示「编排器必须经 conda run 启动」 | `run_mainline_retrain.py:60,104`；实测 dry-run 输出中的 `D:\000_software_install\miniconda3\envs\paint-dss\python.exe`；`PITFALLS.md:11-16`（P01 根因/方案）；`AGENTS.md` 运行坑①；`retrain_protocol.md:65` |
| **F4-02** | **中（条件性）** | `spike_w3/run_mainline_retrain.py:65,68,72`（命令列表）、`:104`（`subprocess.run` 未传 env） | 子命令无 `-u`、无 `PYTHONUNBUFFERED=1` | 文档 §2 `:70` 明确「后台长任务用 `python -u`（unbuffered，日志随写随刷，PITFALLS P29）」且父命令模板 `:65` 已带 `-u`，**但 `-u` 不传递给子进程**。W1 全量学习是分钟~小时级长任务，若整体输出重定向到日志，子进程 Python stdout 块缓冲 → 日志全程空，分不清在跑/崩溃/完成（P29 原症状）。**建议**：子命令加 `"-u"`，或 `subprocess.run(..., env={**os.environ, "PYTHONUNBUFFERED": "1"})` | `run_mainline_retrain.py:65,68,72,104`；`retrain_protocol.md:65,70,79`；`PITFALLS.md:50`（P29）；下游 `01_learn_takt.py:978` 仅 `reconfigure(encoding=...)` 非 unbuffered |
| **F4-03** | **中** | `docs/retrain_protocol.md:147-149`（§7 步骤 2/3/4） | 步骤 2「重训主线车原表（入口 `run_mainline_retrain.py`，7 周滚动窗 + **W1→W2→2D 顺序**）」之后，仍列 3「算 2D 滚动窗」、4「跑 `run_2d_learn_pipeline.py`」 | 步骤 2 的入口脚本**内部第 3 步已跑 2D**（`build_steps` 步骤3）→ 照 §7 执行会**重复重训 2D 一次**（重复快照/指纹日志/原子交换/set_id 发布），且步骤 3「算 2D 滚动窗」与 §2 `:68`「窗自动算、无需手动传」矛盾。§7 应收敛为：1 查数据 → 2 跑入口（含 W1→W2→2D）→ 3 验证(§6) → 4 登记 → 5 上线；「2D 单独入口」仅保留在 §2 作 2D-only 场景 | `retrain_protocol.md:63,68,72,147,148,149`；`run_mainline_retrain.py:70-74`；`build_steps` 三步结构 |
| **F4-04** | 低 | `spike_w3/run_2d_learn_pipeline.py:257-259` vs `spike_w3/version_lock.py:43-46` | 任务书范围 4 表述「W1/W2/2D 的 **check_approved 硬闸**」；实际 2D 用内联 `if not approved_by or approved_by == "user"` | 2D **未调用** `check_approved`，而是自带等价但**较弱**的闸：加固后的 `check_approved` 会拒 `"USER"`/`" user "`/非 str（`version_lock.py:43-46`），而 2D 内联闸对 `"USER"`、`" user "` **放行**。经编排器路径时入口闸先拦下，无实际风险；但**单独跑 2D 入口**（§2 `:72` 明列的合法场景）时该差异生效。建议 2D 改用 `vlock.check_approved(approved_by)` 统一 | `run_2d_learn_pipeline.py:36,257-259`；`version_lock.py:36-46`；`01_learn_takt.py:1010`、`01_learn_v2.py:536`（确用 check_approved） |
| **F4-05** | 低（口径澄清） | `spike_w3/run_mainline_retrain.py:61-62`（`f"{ws:%Y-%m-%d}"`）、下游 `01_learn_takt.py:999-1000`、`01_learn_v2.py:526-527`、`run_2d_learn_pipeline.py:469-470` | `compute_window` 返回保留时刻的 datetime（如 `2026-09-14 16:35`），但只把**日期**传给下游 | 下游把日期解析为 `win_start=当日00:00:00`、`win_end=当日23:59:59` → 有效窗起比计算值早约 16.6h、窗止名义上延到当日 23:59:59（超出最新数据 16:35 约 7.4h）。因该时段**无数据**，不构成实际前视泄漏；但 §4 `:109`「窗止必须 = 最新数据」是**日期粒度**口径，测试 `test_compute_window_7week_rolling` 断言的「49 天」是 datetime 精度。属既有下游惯例（日期参数），非 F4 新错；建议 §4 补一句「窗按日期粒度，下游补 00:00:00~23:59:59」以免误读 | `run_mainline_retrain.py:53-54,61-62`；`01_learn_takt.py:999-1000`；`01_learn_v2.py:526-527`；`run_2d_learn_pipeline.py:469-470`；`retrain_protocol.md:103-109` |
| **F4-06** | 低 | `spike_w3/run_mainline_retrain.py:104-107` | 任一步 rc≠0 即 `return rc` 中止 | 中止 ✓ 但**无跨脚本回滚**：W1/W2/2D 各自 `autocommit=True` 独立提交（`spike_w1/common.py:43`），三步非同一事务。若 W2 失败，原表已被 W1 覆盖而 v2/2D 表仍是旧代 → **混合代不一致状态**，且 2D 的 N9 门只比单次运行内原表指纹，不会察觉「2D 表派生自旧原表」。恢复依赖 F3 的 `_bak_<tag>` 快照（人工）。建议失败时打印显式告警「现网处于跨代不一致、须重跑或回滚快照」 | `run_mainline_retrain.py:104-107`；`spike_w1/common.py:39-47`；`version_lock.py:70-79`；`run_2d_learn_pipeline.py:318-324`（N9 单次运行内比对） |
| **F4-07** | 低 | `spike_w3/run_mainline_retrain.py:92-93` | `--dry-run` 仍 `common.connect()` + `compute_window()` | 只读 `SELECT max("DATE_EVT")`（`latest_data_date:43-44`），**不覆盖任何表** ✓；但 dry-run **非离线**，需要 DB 可用，且自身也是连库脚本（F4-01 的 P01 同样适用于 dry-run）。任务书「只算窗 + 打印」易被理解为纯离线核对。建议文档注明「dry-run 需只读连库」 | `run_mainline_retrain.py:39-47,92-93`；实测 `--dry-run` 需连库成功才输出 |
| **F4-08** | 低 | `spike_w3/run_mainline_retrain.py:88`（dry-run 跳过闸）+ `:94`（仍透传 `a.approved_by`） | dry-run 打印的命令含 `--approved-by user`（默认被拒值） | 实测 dry-run 输出三步均带 `--approved-by user --reason …`。复制该命令实跑会命中 W1/W2/2D 下游闸而拒跑（**安全**，不会误覆盖），但会误导「照打印命令直接执行」。建议 dry-run 时把批准人显示为占位符 `<批准人>` 或附一行提示 | 实测 dry-run 输出；`run_mainline_retrain.py:88,94,101`；`tests/test_w3_mainline_retrain.py:94-96`（测试用真实批准人，未覆盖此场景） |

---

## 四、核实通过项（留痕）

1. **窗口**：49 天滚动、止于 `max(DATE_EVT)`；`SET TIME ZONE 'Asia/Shanghai'` 双保险（`latest_data_date:43` + `common.connect`），实测最新数据 16:35 与 AGENTS.md 一致，无 8h 错位 ✓
2. **12 周稳定性窗**：`STAB_WINDOW_DAYS=84` + 显式 `--stab-start/--stab-end`，避免 2D 回退硬编码 `2026-07-20` ✓（中途补入，最终态正确）
3. **顺序**：W1→W2→2D；W2 读 W1 原表、2D 由原表派生，顺序有代码依据 ✓；rc≠0 中止不续跑 ✓
4. **参数名**：W1/2D `--win-start/--win-end`、W2 `--learn-start/--learn-end`、2D `--stab-*` 与各 argparse 一致，无误传 ✓
5. **治理透传**：入口闸(`:88`) + W1(`:1010`)/W2(`:536`)/2D(`:257`) 下游闸双重保护，`--approved-by`/`--reason` 三步全透传 ✓
6. **dry-run**：不调用 `subprocess.run`、不覆盖表；跳过审批门合理 ✓
7. **cwd**：`ROOT` = 仓库根，相对脚本路径可解析 ✓；`sys.executable` 确为 paint-dss 环境解释器 ✓
8. **文档 §1/§2/§4**：「7 周滚动」全文一致、无残留「待定/4 月」；§4 示例算术独立复核正确（49d→10-27、84d→09-22）✓
9. **测试**：F4 6 例全 PASSED（`pytest -v`）；全量 `850 passed / 1 failed`，唯一失败 `tests/test_db_smoke.py:48` 硬编码 2026-10-18 存量快照与续更后数据不符，与 F4 无关 ✓
10. **真实 dry-run 实测**：`[window] 7 周滚动窗：2026-09-14 → 2026-11-02（最新数据 2026-11-02 16:35）`，三步命令参数/顺序/ stab 窗均符合预期，未执行任何覆盖 ✓

---

## 五、建议（不代写，供修订后复验）

1. **F4-01（必修）**：子命令改为 `conda run --no-capture-output -n paint-dss python -u <脚本> ...`（同时解决 F4-02 的 `-u`）；若保留 `sys.executable`，须给 `subprocess.run` 传 `env={**os.environ, "PYTHONUNBUFFERED": "1"}` 并在 §2 硬性注明「编排器必须经 conda run 启动」。
2. **F4-02（必修）**：子命令加 `-u` 或 `PYTHONUNBUFFERED=1`，并补一条测试断言命令含 `-u`/env。
3. **F4-03（必修）**：§7 步骤收敛为 5 步，删除步骤 3/4 的重复 2D 重训；2D-only 场景仅指向 §2。
4. **F4-04**：`run_2d_learn_pipeline.py:257` 改用 `vlock.check_approved(approved_by)`，统一审批闸语义。
5. **F4-05/F4-06/F4-07/F4-08**：§4 补日期粒度说明；失败时打印跨代不一致告警；§2 注明 dry-run 需只读连库；dry-run 打印批准人占位符。
6. **测试补强（建议）**：现有 6 例均为纯函数/打印断言，**未验证** `subprocess.run` 调用形态（`cwd`、`-u`、`conda run` 包装）与 `rc≠0` 中止行为；建议 mock `subprocess.run` 补 2 例（断言 rc≠0 时不发起后续调用、断言子命令含 `-u`）。

> 3 项必修为条件性风险/文档矛盾，不改变「核心实现正确」的判定；若主 agent 选择不在本波处理，建议按 AGENTS.md 登记为后续工单而非静默略过。

---

## 六、只读声明

本复审为**只读审核**：未修改 `run_mainline_retrain.py`、测试、`retrain_protocol.md` 或任何源码/配置；仅 `Read`/`Grep`/只读 `git log|status` + `pytest`（测试为 SELECT / 纯内存 FakeConn，不写被审文件；pytest 缓存为工具副产物）+ 只读内存实验（`--dry-run` 实跑仅 `SELECT max(DATE_EVT)`、§4 日期算术复核）。本报告为本 agent 自身工作产物，按任务书指定路径写出。按 AGENTS.md「审核/复核类 agent 只读原则」，发现项由主 agent 修订后交复验。

*复审完毕。*
