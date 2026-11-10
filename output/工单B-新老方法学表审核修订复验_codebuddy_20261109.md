# 工单B 新老方法学表与重训机制审核 · 修订复验（codebuddy）

- 复验对象：`scratch/herdr_brief_newold_reverify.md` 任务书指向的修订（前一轮审核 `output/工单B-新老方法学表与重训机制审核_codebuddy_20261109.md` 的 N-01~N-16 及 F-08、F4 复验 R-01）
- 复验性质：**只读复验**（对照 AGENTS.md「审核/复核类 agent 只读原则」）—— 未改任何被审源码 / 测试 / 文档；本报告为唯一新增产物
- 日期：2026-11-09（工单日）
- 时点说明：本次复验期间多次网络中断，凡因中断未取胜的观测均已用当前磁盘最终状态重新 `Read` / `Grep` 复核；结论一律以**复审结束时的最终磁盘状态**为准。本轮**未观察到**被审文件在复验中途被并发改动（与 F4 复审不同）。

---

## 一、复验结论

**通过（核心修订全部到位，可进入关账）**，另登记 **2 项文档残留需修订**（V-01 中 / V-02 低）与 **2 项只读边界风险**（B-01/B-02，非缺陷，属上线前须在 staging 实跑验证的事项）。

上一轮审核的高危项（N-01 环内表漏训、N-02 周度 p 表不随窗滚动、N-03 seg_survival 未接线、N-04 2D 门控、N-05 静态表口径）与本任务书点名的 3 类修订（代码 4 步 / 文档 / 回归）逐一核实如下；V-01/V-02 是扩「4 步」后全文同步未做干净的文字残留，不阻断功能，但属任务书明确要求查的「自相矛盾 / 漏改」，建议随关账一次改齐。

---

## 二、逐项核实

### 任务书 ① 代码修订（build_steps 4 步 / W2 滚动窗 / 第 4 步 / F-08 审批闸）—— 全部到位

以 `run_mainline_retrain.py:60-97` 当前磁盘内容为准：

| 项 | 判定 | 证据 |
|:--|:--|:--|
| 编排从 3 步扩为 **4 步** | ✓ | `build_steps` 返回 4 个命令（`:76-97`），`labels` 4 个（`:120`），docstring「四步命令清单」（`:61`） |
| 步骤 1 W1 主线原表 | ✓ | `:78-79` `--win-start/--win-end` + `--approved-by/--reason` |
| 步骤 2 **W2 补滚动窗（N-02）** | ✓ | `:82-84` 新增 `--replay-start w1 --replay-end w2e`（=7 周滚动窗），注释 `:66-67`、`:81` 明写「周度 p 表随窗滚动，不写死 W33~W38」；与 `--learn-start/--learn-end` 并存 |
| 步骤 3 2D 派生表 | ✓ | `:87-89` 显式 `--stab-start`（`we−STAB_WINDOW_DAYS`，12 周）/`--stab-end`，避免回退硬编码 2026-07-20 |
| 步骤 4 **环内表 --only-loop（N-01）** | ✓ | `:94-96` `--only-loop` + eff1 `--win-start/--win-end`（7 周滚动）+ eff2 `--eff2-win-start`（`we−EFF2_WINDOW_DAYS`，16 周宽窗）/`--eff2-win-end`；注释 `:68-70`、`:90-93` 与「用户 2026-11-09 拍板 eff2 保持宽窗」一致 |
| 顺序依据（先原表后 2D 再环内表） | ✓ | 2D 注释「由原表派生 → 须在原表后」（`:85`）；第 4 步注释「读 dim_remaining_time 指纹作 S8 零漂移基线，须在第 1 步之后」（`:93`） |
| P01 / P29 包装 | ✓ | 四步统一 `py = ["conda","run","--no-capture-output","-n","paint-dss","python","-u"]`（`:72`）—— 连库脚本走 conda run（P01）、`-u` 不空日志（P29） |
| 入口审批硬闸 | ✓ | `:110` `if not a.dry_run and not vlock.check_approved(a.approved_by)`，`--dry-run` 跳过、实跑必填真实批准人 |
| rc≠0 中止 + 跨代告警（F4-06） | ✓ | `:132-134` `subprocess.run(cmd, cwd=str(ROOT))` 后判 rc，附告警 |
| **F-08：`--only-loop` 审批闸** | ✓ | `01_learn_takt.py:843-845` 在 `run_loop_only` 内、连库 / DDL 之前调 `vlock.check_approved(a.approved_by)`，非法批准人 `return 1`；此前「仅打印批准人、无闸」已消除 |
| F4 复验 R-01（占位符全量替换） | ✓ | `:125-128` 改为按 `--approved-by` 索引定点替换（`disp[disp.index("--approved-by")+1] = "<批准人>"`），不再误遮 conda wrapper 的 `python` token |

补充：`dim_future_flag` 已纳入 W1 全量 governed 清单（`01_learn_takt.py:1021` 四表之一）、在线 boot 装载（`01_boot_online.py:36`）、W1 回放消费（`02_replay_eta.py:74`），上一轮 N-07「漏列」在部署对照语境下已由 §1 表格覆盖。

### 任务书 ② 文档修订（§0/§1/§7 及 N-04~N-16）—— 主体到位，2 项残留

核实到的到位项：
- §0 L11 已改**新入口** `run_mainline_retrain.py` + 4 步顺序 + 覆盖范围（W1 4 表 + W2 8 表含周度 p + 2D 六表 + 稳定性表 + `dim_loop_remaining` eff1 7 周 / eff2 16 周）—— N-10「§0 旧入口」已消除。
- §1 L43 `dim_loop_remaining` 已入表，标注「✓ 恒（eff=1/2 恒消费、无开关）」「W1 `--only-loop`（**入口步骤 4，N-01 已补**）」—— N-01 口径修正到位。
- §7 L164/L166 部署说明为 4 步（先原表后 2D、再环内表、再上线）、L181 部署表处理对照含环内表步骤 4、L187 部署表对照问答（`dim_weekly_plan` 须一起导入、`by_path`/`seg_survival` 特性开关开前须单独跑、N-12 在线 `by_vehicle` 显示依赖学表）、L188「切 =0 无需手动加 `--only-loop`」—— N-08 / N-09 / N-11 / N-12 落点俱在。

**但全文同步未做干净，发现 2 项残留（详见 §三）：**
- **V-01（中）**：§2 L61、§2 L63、§3 L81 三处 + `run_mainline_retrain.py:5` docstring 仍写 **3 步**「W1→W2→2D 顺序」/「W1 学习器 → W2 学习器 → 2D 编排器」，与 §0 L11、§7 L164/L166 的 4 步和代码 `build_steps` 矛盾。
- **V-02（低）**：§0 L11 以 `**` 起始加粗，段末「不留人工漏点。」无闭合 `**`，整段粗体未闭合（markdown 渲染缺陷）。

### 任务书 ③ 回归验证 —— 通过

| 项 | 结果 |
|:--|:--|
| 全量 pytest | **857 passed / 1 failed**（复验会话内实测）。唯一失败 `test_db_smoke.py:48` 为数据续更致硬编码快照过期，历轮（F3 842 / F4 851 / 本轮 857）均存在、与本次修订无关。较 F4 复验 +6，恰为本轮新增测试数 |
| `test_w3_mainline_retrain.py` | 4 步命令清单、`--replay-*`、`--stab-*`、eff2 宽窗等断言全 PASSED（会话内 `-v` 实测） |
| `test_w4_learn_takt.py` | F-08 `--only-loop` 审批闸测试 `test_only_loop_has_approval_gate` 已补，PASSED |
| 真实 `--dry-run`（只读） | 打印 4 步命令，均为 `conda run --no-capture-output -n paint-dss python -u` + `<批准人>` 占位符；步骤 2 含 `--replay-start/--replay-end`、步骤 4 含 `--only-loop` + `--eff2-win-*` |
| `check_approved` / `run_loop_only` 闸 | 会话内以 `patch`/DummyConn 阻断连库，实测 `None/""/"  "/"user"/" user "/0` 等在连库前 `[gate] FAIL` 返回 1、真实批准人放行（与 F3/F4 复验一致） |
| 只读 DB 探针 | `pg_tables` live 表清单、三张 meta 学习窗、`v2_future_flag`/`v2_line_prob` 周键分布、`dim_loop_remaining` ALL 层计数、`dim_weekly_plan` 覆盖，均 `SET TIME ZONE 'Asia/Shanghai'` |

---

## 三、复验发现（位置 + 正确值 + 证据）

### V-01（中，建议关账前修订）：3 步 / 4 步自相矛盾残留

- **位置**：`docs/retrain_protocol.md:61`、`:63`、`:81`；`spike_w3/run_mainline_retrain.py:5`
- **现状**：
  - `:61`「重训入口脚本 `...run_mainline_retrain.py`（算 7 周滚动窗 + 按 **W1→W2→2D 顺序**调，每步自带 vlock 治理）」
  - `:63`「（F4 2026-11-09——算 7 周滚动窗 + **W1→W2→2D 顺序**，每步自带 vlock 治理…）」
  - `:81`「（F4 2026-11-09——自动算 7 周滚动窗 + 按 **W1→W2→2D 顺序**调，每步自带 vlock 治理）」
  - `run_mainline_retrain.py:5`「**W1 学习器 → W2 学习器 → 2D 编排器**（2D 由原表派生…）」
- **正确值**：应为 **W1→W2→2D→环内表（dim_loop_remaining）4 步**，与 §0 L11、§7 L164/L166、代码 `build_steps`（`:76-97`）、`labels`（`:120`）一致。
- **影响**：运维手册 §2/§3 与脚本头部仍描述 3 步，会让操作员误以为环内表不重训 / 无第 4 步；功能不受影响（代码是 4 步），但正是任务书要求查的「全文自相矛盾 / 漏改」。
- **证据**：`docs/retrain_protocol.md:11,164,166`（已写 4 步）对照 `:61,63,81`；`spike_w3/run_mainline_retrain.py:5,61,120`。

### V-02（低）：§0 粗体未闭合

- **位置**：`docs/retrain_protocol.md:11`
- **现状**：段落以 `**每月数据同步后，…` 开头，末尾「…全部覆盖，不留人工漏点。」**无闭合 `**`**。
- **正确值**：句末补 `**`（或去掉句首 `**`，改为整段不加粗）。
- **证据**：`docs/retrain_protocol.md:11`（`Read` 逐行确认，非终端折行假象）。

---

## 四、只读边界 / 上线前验证项（非缺陷，不阻断关账）

本次为只读复验，凡「会写表 / 需批准人」的运行时效果无法实跑，据实登记为上线前须在 staging 验证的事项，不计入修订是否到位的判定：

- **B-01（第 4 步新窗 vs sanity 硬编码前值）**：`--only-loop` 新窗 eff1 7 周 / eff2 16 周会改变 `dim_loop_remaining` 样本量；`01_learn_takt.py` 的 `sanity_checks` 含历史硬编码计数下限（历轮已见）。本次只读复验未实跑重训，无法确认新窗下 sanity 是否 FAIL。命令参数正确（§二），但**效果需在 staging 用真实批准人跑一次第 4 步验证**。
- **B-02（W2 周度 p 表随窗滚动的实际产出）**：`--replay-start/--replay-end` 已传（`:82-84`），但 `v2_future_flag`/`v2_line_prob` 周键是否真的从写死 W33~W38 变为滚动窗，需运行时查 `v2_learner_meta.replay_weeks` 与周键分布确认；本次只读仅能确认命令入参。
- **已知回归失败**：`test_db_smoke.py:48`（数据续更致硬编码快照过期），历轮一致，与工单B 无关，建议另立数据快照维护工单。

---

## 五、核实手段与只读声明

- 读代码：`run_mainline_retrain.py`（build_steps / main / 占位符）、`01_learn_takt.py`（run_loop_only 闸 / governed 清单 / sanity）、`01_learn_v2.py`（argparse / replay 窗）、`retrain_protocol.md` 全文、`tests/test_w3_mainline_retrain.py`、F-08 审批闸测试。
- 专用工具 `Grep` 全文扫「W1→W2→2D 顺序」「环内表 / 4 步」「dim_future_flag 消费者」定位残留与覆盖。
- 会话内实跑：全量 `pytest -q`、`run_mainline_retrain.py --dry-run`（只读）、`check_approved`/`run_loop_only` 闸内存实测、`python-dotenv` 运行时开关值、PG 只读 SELECT（均 `SET TIME ZONE 'Asia/Shanghai'`）。
- 本轮多次命中 Windows P01（bash 层 `exit -1073741819`），已改用 `Read`/`Grep` 专用工具取最终磁盘状态，结论不受影响。
- **只读红线**：未改任何被审源码 / 测试 / 文档；被审文件保持主 agent 修订后状态，唯一新增即本报告。发现以「位置 + 正确值 + 证据（文件:行号）」列于 §三，供主 agent 就 V-01/V-02 定点修订后复验（V-01 涉及 3 处文档行 + 1 处 docstring，建议一次改齐引用）。
