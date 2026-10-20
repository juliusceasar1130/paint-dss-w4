# W5 第三层 Phase 1（skiddest 全链路底座）复审报告

> **审核方**：cc（独立只读复审）｜**日期**：2026-10-20
> **被审树**：`w5-3` worktree @ 分支 `w5-3`，HEAD=`9d8d09b`，全部改动**未提交**（`git diff HEAD`）
> **被审文件**：`spike_w3/stream_pipeline.py`（+35/−8）、新增 `tests/test_w5_pipeline_skiddest.py`（263 行 / 20 测）、`tests/test_w3_stream.py`、`tests/test_w3_bootstrap.py`、`tests/test_w3_mainloop.py`（行形状 7→8 元组迁移）、`PITFALLS.md`（P01 变体登记）。连带流程文档：`AGENTS.md` / `.claude/CLAUDE.md` 各 +1 行「阶段完成审核门」规则（镜像一致，非代码面）。
> **依据**：任务书 9 条设计需求对齐清单 + 红线自检；`docs/27` v1.3 §P1（任务 1.1~1.8 + 退出门）；`docs/26` v1.4（架构契约 / 纯分支规则 / 收录铁律）；BM spec 卡 `paint-dss W5 第3层 Phase 1 打通 VehicleState.skiddest 全链路`（21 US + 8 实现决策）。
> **审核方式**：只读。未修改任何被审文件与主 agent（pi）产物；复核用的 scratch 副本与产物均落在审核方自己的 `scratch/`、`.scratch/`（gitignore 内）。

---

## 结论

**PASS with Minor** —— 无 Major。9 条设计需求全部对齐（其中 2 条为纯文档/注释字面偏差，零行为影响）；红线自检全过；关键证据独立复核成立（单测 592 passed、P1 前后回放产物逐字节一致、微基准独立复跑 PASS；端到端回放复跑因环境瞬断未完成，见 §五，不改变结论）。Minor 共 5 项，均为文档/呈报层，不阻断 Phase 1 关账。

---

## 一、设计需求对齐（逐条结论 + 证据）

### 1. 纯观测零扰动 —— **对齐**
- `git diff HEAD` 全量审读：改动仅为字段追加、4 条 SQL 末列、行映射、赋值与注释；**未改动任何既有逻辑行**（`flag` / `flag_137` / `passed_oven` / `loop_exited` / `loop_count` / `entry_ts` / `exits_seen` 与状态机规则体零触碰）。
- 零扰动单测 `tests/test_w5_pipeline_skiddest.py:221-243`：同一 8 事件轨迹双跑（skiddest 全值 vs 全 `""`），剔除 `skiddest` 后 `asdict` 全字段逐位相等，三类审计计数（exits / same_station_dups / invalid_flags）相等。
- **非假绿验证**：轨迹显式覆盖 `passed_oven` 置位（17IS305）、`loop_exited` 出环后 R3 重置（25IS110→入口）、R1 同站、无效 flag（'-'）、普通过站；并对具体结果断言（`passed_oven=True` / `loop_exited=False` / `dups=1` / `invalid=1` / `station=S1`），排除「双跑都空转」的假绿。证伪边界：只覆盖给定轨迹与码值集合；当前实现无任何 skiddest 分支，故足以捕获字段串扰/控制流扰动类回归。

### 2. 切片铁律 —— **对齐**
- 4 条装载 SQL 均在 SELECT 末列（`DATE_EVT` 之后）加 `SUBSTRING("MDS_DATA" FROM 209 FOR 5) AS skiddest`：`stream_pipeline.py:172`（_CONSUME_SQL）、`:182`（_CAR_LOG_SQL）、`:210`（_RECONCILE_SQL）、`:759`（_BOOTSTRAP_SQL）；实际拼装 SQL 已打印核验（`"DATE_EVT", SUBSTRING(...) AS skiddest FROM ...`，无空格缺失）。
- `DATE_EVT` 仍为 index 6：`_row_to_event` 中 `ts=row[6]`、`skiddest=row[7]`（`:193-194`）；`consume()` 轮内分发排序键 `(r[6], r[0])` 零改动（`:133`）。
- 单测钉死：`test_4_sqls_carry_skiddest_after_date_evt`（`:76-82`）、`test_row_to_event_maps_skiddest_from_index_7`（`:87-95`）。

### 3. 无锁存 —— **对齐**（1 处字面偏差见 M2）
- 在池分支**单点赋值** `st.skiddest = ev.skiddest`（`:438`），位于 R1 同站幂等（`:450`）、R3 入口新周期（`:454`）、普通过站（`:462`）三个早退/落点之前，单点覆盖三路径。
- 出站站移除分支（`:424-429`）在赋值之前，不写；出站延续站移除分支（`:445-449`）在赋值之后，写入对象随即 `del`，**不可观测**（与 `flag_137` 刷新同位，符合「与 137 位同位」的契约；见 M2）。
- 三路径各一条单测：`test_in_pool_r1_same_station_refreshes` / `test_in_pool_r3_entry_new_cycle_refreshes` / `test_in_pool_normal_transit_refreshes`（`:114-141`）。

### 4. replay_car 两分支 —— **对齐**
- 新收养写 `skiddest=last.skiddest`（`:585`）；在池更新写 `st.skiddest = last.skiddest`（`:600`）。
- 出站/出站延续移除分支（`:568-572`）与防御性移除分支（`:590-593`）均不写；`last` 在进入写入分支前已排除出站/延续站。
- 四分支单测：`:163-206`（新收养 / 在池更新 / 出站移除 / 防御性移除）。

### 5. 零归一化 —— **对齐**
- `_row_to_event` 原值透传（`:194`，未套 `_norm137` 类处理）；收养（`:414`）、在池（`:438`）、replay（`:585`/`:600`）三处均直接取事件值。
- 单测断言 `'-----'` / `'00000'` 原样透传（`:44-47`、`:94-95`）；代码层**无任何哨兵/空值判定**（留 Phase 3 消费点）。

### 6. 不触碰清单 —— **对齐**
- 代码面：`git diff HEAD` 无 `dashboard` 展示 SQL、`predictor` 预测路径、`.env` / `.env.example` 任何改动。
- 数据面（只读核查 DB）：`dss.dim_learner_meta` 仍为 `win_start=2026-08-22 / win_end=2026-09-30 / learned_at=2026-10-17 10:40`；`dss.v2_learner_meta` 学习窗仍 08-22~09-30；`dss.dim_remaining_time_by_path` **不存在**（`to_regclass` 返回 NULL，Phase 2 未越界）。
- 回放驱动只读（`SELECT` / 读表），票 1/3 未触碰基线表。

### 7. dataclass 字段追加在末尾 —— **对齐**
- 运行时打印核验字段序：`Event=[body_id, body_type, station, flag, ts, row_id, flag_137, skiddest]`；`VehicleState=[..., passed_oven, flag_137, loop_exited, skiddest]`。
- 单测钉死：Event 6/7/8 位置参数（`:58-64`）、VehicleState 10/11 位置参数（`:67-71`）。

### 8. 行形状迁移范围 —— **对齐**
- 4 个真库行消费点全部经 `_row_to_event`：`consume`（`:134`）、按车日志 `_replay_late`（`:163`）、`reconcile`（`:227`）、`bootstrap`（`:807`）。
- 测试侧迁移点：`test_w3_stream.py` 4 批 FakeCursor 行（`:61-66` / `:103-107` / `:136-146` / `:248-253`）、`test_w3_bootstrap.py` `make_stream_rows` + 报告行（`:84-91` / `:163-168`）、`test_w3_mainloop.py` `_build_rows` 重投影 `(r[1..7])` + `_poison_rows`（`:52` / `:177-181`）；`test_w3_dashboard.py` 经共享 `_build_rows` 连带覆盖。
- 全套件 **592 passed**（572 基线 + 20 新增；基线 572 与 commit `896d2d7` 吻合，`896d2d7..HEAD` 无测试变更）；新文件单跑 **20 passed**。若有漏网的 7 元组行，`row[7]` 必 IndexError——全绿即无漏网点。`spike_w3/01_boot_online.py` 等生产脚本走真实 DB 8 列行，无 Fake 行。

### 9. 证据可信度 —— **对齐**（1 处可追溯性 Minor，见 M5）
- **pred 逐位一致（比 PRED_DIFF_COUNT=0 更强）**：`.scratch/replay_m5_w5_p1pre.json` 与 `.scratch/replay_m5_w5.json` **MD5 完全相同**（`0e9844477727bad79b9925f250658427`，均 5,152 B，含 15 班次 × 5 套 pred + α 浮点 + actuals）；两份运行日志亦逐字节一致（`f306203a9cdd46cacb53096fe95f6144`）。时间序自洽：pre 日志 10-19 22:44 → 代码落盘 22:51/22:53 → 基线备份 22:55 → post 重跑 10-20 08:38。
- **证据确走改动代码（非空转）**：`spike_w3/02_shadow_replay.py:49` 导入 `stream_pipeline`；`:491` 调 `bootstrap()`（`_BOOTSTRAP_SQL`）、`:493` 建 `EventStream`、`:545` `run_one_round` → `stream.consume`（`01_boot_online.py:196`，`_CONSUME_SQL`）。若 8 列 SQL/映射有误，回放会直接崩溃。
- **性能门**：微基准独立复跑 PASS——pre 1.956 / post 2.130 µs/event，Δ=**+0.174 µs ≤ 50 µs**（与票 3 记录的 +0.044µs 属同量级机器噪声，阈值余量 >280 倍）；基准对照模块 `scratch/bench_sp_pre.py` 与 `git show HEAD:spike_w3/stream_pipeline.py` MD5 相同（`622b39a8705c671dbe33e163948897c8`），对照组未失真。
- **wall-clock**：票 3 记录 511s < 599s×1.05=629s；留存日志未嵌入时间戳，无法仅凭产物独立复算（M5）。审核方独立复跑**未取得完整数据点**：运行 625s 时 PG 服务端瞬断（`server closed the connection unexpectedly`，Arm A 阶段 `_CONSUME_SQL` 执行处），属 PITFALLS P01 变体记录的环境坑而非代码错误（详见 §五）。

---

## 二、Major findings

**无。**

---

## 三、Minor findings（均不阻断）

### M1. `PITFALLS.md:16` —— 0x40010004 的象征名与根因标注错误
- **位置**：`PITFALLS.md:16`（P01 变体条目）
- **现状**：写为「1073807364（0x40010004 = STATUS_STACK_BUFFER_OVERRUN，/GS 安全 cookie 检查失败）」
- **正确值**：`0x40010004` = **`DBG_TERMINATE_PROCESS`**（"Debugger terminated the process"，warning 级 NTSTATUS）；`STATUS_STACK_BUFFER_OVERRUN` = **`0xC0000409`**。十进制换算本身无误（1073807364 = 0x40010004）。
- **证据**：Microsoft [MS-ERREF] NTSTATUS Values（0x40010004 → DBG_TERMINATE_PROCESS；0xC0000409 → STATUS_STACK_BUFFER_OVERRUN）；与 P01 原条目 0xC0000005（access violation）亦非同码。本次审核独立复跑又遇到同一 PG 瞬断（`server closed the connection unexpectedly`，见 §五），佐证原条目的「环境不稳定」叙事成立——仅象征名与根因标注需纠正，处置建议（重试/重启）可保留。
- **建议**：改为「0x40010004 = DBG_TERMINATE_PROCESS（调试器终止进程；进程早期被强制终止路径）」，保留现有「环境 DLL/状态不稳定」处置与重启经验；症状索引按错误名检索时不会误导。

### M2. 规格「出站延续站移除分支不写」与实现顺序的字面偏差（零行为影响）
- **位置**：`spike_w3/stream_pipeline.py:438`（赋值）与 `:445-449`（POST_EXIT 移除）；规格原文见 BM spec 卡「出站站 / 出站延续站移除车辆的分支不写」
- **事实**：赋值发生在出站延续站（POST_EXIT）移除判断**之前**，即先写入 `st.skiddest` 随即 `del` 该状态对象——写操作不可观测、无功能影响，且与既有 `flag_137` 刷新（`:435`）同位，满足「与 137 位同位」的另一条契约；出站站（EXIT）分支在赋值前，确不写。
- **测试**：`test_post_exit_removal_branch_needs_no_write`（`:152-158`）只断言移除，无法观测写，测试名略强于断言。
- **建议（二选一，均零行为变化）**：① 将规格/注释措辞改为「出站站分支不写；出站延续站分支写入后对象即删、不可观测」；② 或把赋值下移至 POST_EXIT 检查之后（仍在 R1/R3 之前）。无需改测试。

### M3. 「5 位十进制」注释措辞不准确
- **位置**：`spike_w3/stream_pipeline.py:23`（模块 docstring）、`:61`（Event 字段注释）
- **事实**：209..213 位真实取值含**非数字哨兵 `'-----'`**（77,072 行 / 1.09%，2026-04-14~10-09 实测）；设计 spec 亦明确哨兵含 `'-----'`。
- **证据**：`output/skiddest_code_crosstab_20261009.md:12`（哨兵 2 个：`00000`/`-----`，合计 2,750,461 行）、`:23`（`-----` 77,072 行，「5 横杠哨兵，非数字」）。
- **建议**：改为「定长 5 字符（含非数字哨兵 `'-----'`）」。代码行为（原值透传）正确，仅注释措辞。

### M4. `docs/27` §P1 任务 1.4 括注与最终契约矛盾
- **位置**：`docs/27-W5第三层开发阶段与执行计划蓝图.md:63`（任务 1.4：「注意 `DATE_EVT` 索引后移」）
- **事实**：最终契约（BM spec 卡 + 实现 + 单测）为 **skiddest 作为第 8 列追加在 `DATE_EVT` 之后，DATE_EVT 仍为 index 6**，`consume` 排序键零改动；任务 1.3 的「末列追加」也与 1.4 括注冲突。
- **证据**：`stream_pipeline.py:133`（`(r[6], r[0])`）、`:194`（`ts=row[6]`）；BM spec 卡「行映射：行第 8 列（index 7）→ Event.skiddest；DATE_EVT 留在 index 6」。
- **建议**：pi 将 docs/27 该括注改为「DATE_EVT 留 index 6，skiddest 取 index 7」，或在 §9b 补一条勘误（属文档修正，不影响执行；执行事实源 BM 卡已正确）。

### M5. 呈报证据的可追溯性/数字精度
- **wall-clock**：票 3「511s vs 599s×1.05」为会话内实测，但 `scratch/p1_*_run.log` 未含起止时间戳，事后无法从留存产物复算；建议后续门禁脚本在日志头部/尾部打印 `start/end/duration`（一行即可）。审核方独立复跑结果见 §五，用于补证。
- **LOC 数字**：票 2/3 呈报「`stream_pipeline.py +43/−11`」，实际 `git diff HEAD --numstat` = **+35/−8**（43 是 `--stat` 的总变更行数，非新增数）。建议修正呈报口径，避免审计对账偏差。
- **影响**：不影响代码与门判结论，属呈报精度。

---

## 四、红线自检（代查结果）

| 红线 | 结果 | 证据 |
|---|---|---|
| git diff 是否只碰清单文件 | **通过（含 2 个流程文档）** | 代码面仅 `spike_w3/stream_pipeline.py` + 4 个测试文件（含新增）+ `PITFALLS.md`；另有 `AGENTS.md` / `.claude/CLAUDE.md` 各 +1 行「阶段完成审核门」规则（2026-10-20 用户拍板，两文件 diff 哈希一致 `c0670ce→b1883f1`，镜像同步成立），无其他改动 |
| `DSS_LEARN_WIN_*` 未动 | **通过** | `.env` / `.env.example` 零 diff；值仍为 `2026-08-22` / `2026-09-30`（`.env:68-69`、`.env.example:75-76`） |
| 无 git commit 发生 | **通过** | HEAD 仍为 `9d8d09b`；全部改动处于未提交状态；新增测试文件 `tests/test_w5_pipeline_skiddest.py` 为 untracked（预期） |
| 基线表防篡改 | **通过** | DB 只读核查：`dss.dim_learner_meta.learned_at=2026-10-17 10:40`、窗 08-22~09-30；`dss.v2_learner_meta` 窗未变；`dss.dim_remaining_time_by_path` 不存在（Phase 2 才建） |
| 不碰 dashboard / predictor / `.env` | **通过** | `git diff HEAD` 无相关文件；dashboard 自身 SQL（`dashboard.py:417`）未动 |
| 时区纪律 | **通过** | 本次新增代码无 SQL 时间参数改动；既有 `_require_aware` 未动 |

> **审核期间并发改动披露（非本报告被审范围）**：审核过程中（2026-10-20 09:14）工作树新增一笔 `pytest.ini` 改动（`+pythonpath = .  # 裸 pytest ...（agy 复审 Minor，2026-10-20）`），非 Phase 1 代码面、非审核方所为，未纳入本次对齐/正确性审查。提示：pytest 的 ini 解析不会剥离行内 `#` 注释，实际值为 `.` 起头的一组空白分隔 token（`iniconfig` 实测 `'.  # 裸 pytest ...'`）；因 `.` 是首 token，裸 `pytest tests/test_w5_pipeline_skiddest.py -q` 实测 20 passed（额外 token 为不存在的路径条目，无害）。建议改为行首注释或另起一行，避免多余 sys.path 条目（由该改动作者/pi 处置）。

---

## 五、证据复核明细（可复验）

| 复核项 | 审核方独立结果 |
|---|---|
| 全量单测 | `conda run --no-capture-output -n paint-dss python -m pytest -q` → **592 passed in 19.28s** |
| 新增单测 | `pytest tests/test_w5_pipeline_skiddest.py -q` → **20 passed in 0.16s** |
| P1 前后 pred 产物 | 两 JSON **MD5 全同**（`0e9844477727bad79b9925f250658427`）；两日志 **MD5 全同**（`f306203a9cdd46cacb53096fe95f6144`） |
| 性能微基准 | 复跑 `scratch/bench_p1_skiddest_overhead.py` → pre 1.956 / post 2.130 µs/event，**Δ+0.174 µs，PASS（≤50µs）**；pre 模块 = HEAD 原样（MD5 `622b39a…`） |
| 回放独立复跑 | 审核方副本 `scratch/cc_review_replay_m5_w5_20261020.py`（作者驱动原样，仅改输出路径为 `.scratch/replay_m5_w5_cc_review_20261020.json`，不覆盖作者证据）：**未完成** —— Arm B 全 2352 轮正常跑通、Arm A bootstrap 正常（池=984，水位 120493690）并完成 10-11~10-18 周期重建后，在 Arm A 一次 `stream_pipeline.py:130`（`_CONSUME_SQL`）执行时 PG 服务端瞬断（`psycopg2.OperationalError: server closed the connection unexpectedly`），RC=1，WALL=625s，未产出复核 JSON。**属 PITFALLS P01 变体同签名的环境瞬断，非代码错误**（同一 SQL 在同一轮运行内已成功执行数千次；若 SQL/映射有错会在首次执行即失败）。 |
| NTSTATUS 常量 | 一手来源核验：`0x40010004` = `DBG_TERMINATE_PROCESS`；`0xC0000409` = `STATUS_STACK_BUFFER_OVERRUN`（见 M1） |
| 基线表只读核查 | `dim_learner_meta` / `v2_learner_meta` 窗与 learned_at 不变；`dim_remaining_time_by_path` 不存在 |

**回放独立复跑补记**：审核方于 2026-10-20 09:06~09:16 用驱动副本独立重跑（不改任何被审文件），Arm B（W5 完整修复栈）**全程 2352 轮成功**——这本身证明当前树 8 列 `_BOOTSTRAP_SQL` / `_CONSUME_SQL` 在真库高轮次下可正常执行；失败发生在 Arm A 后段的一次连接瞬断（PG 服务端断开，与 PITFALLS P01 变体记录的 10-19 现象同签名），故**未获得完整双臂产物**，也无法给出可对比的完成时长。按 PITFALLS 处置（重试/重启机器后复跑），建议用户或 pi 择机补一次端到端复跑；该缺口不改变本报告结论——pred 产物真实性由「两 JSON 逐字节相同（MD5 `0e9844…`）+ 08:38 产物由当前树生成（代码 mtime 22:51/22:53，此后无改动）+ 驱动确走 bootstrap/consume 路径 + Arm B 全轮通过」共同支撑。

---

## 六、非阻断建议

1. **Phase 2 首跑补真库抽样提取核验**：docs/27 §P1 任务 1.8 的「全量快照提取正确率 100%」在 P1 证据面由「SQL 文本断言 + 设计期 DB 统计（7,608,982 行 `length(substring(...))=5`）」承载，未直接对真实行做值级抽样。建议 `05_learn_path.py` 首跑时顺带做一次抽样断言（如随机 1,000 行：PG `SUBSTRING` vs Python `[208:213]` 一致），把该句变成可复现证据。
2. **测试命名**：`test_post_exit_removal_branch_needs_no_write` 与其断言强度不完全匹配（见 M2），可选改名或调整赋值位置。
3. **门禁日志**：性能门/回放门脚本在日志首尾打印起止时间与耗时，避免 wall-clock 证据只能依赖会话口头记录（M5）。

---

## 七、报告路径

`output/w5-第3层-phase1-skiddest-底座-复审_cc_20261020.md`（本文件）

---

### 附：审核依据与命令清单

- git：`git status --short`、`git diff HEAD --stat/--numstat/--check`、`git log 896d2d7..HEAD -- tests/`、`git show HEAD:spike_w3/stream_pipeline.py | md5sum`
- 测试：`conda run --no-capture-output -n paint-dss python -m pytest -q`；`pytest tests/test_w5_pipeline_skiddest.py -q`
- 证据哈希：`md5sum .scratch/replay_m5_w5*.json scratch/p1_*_run.log`
- 微基准：`conda run --no-capture-output -n paint-dss python scratch/bench_p1_skiddest_overhead.py`
- 独立回放：`conda run --no-capture-output -n paint-dss python scratch/cc_review_replay_m5_w5_20261020.py`（审核方副本）
- DB 只读：`spike_w3.common.connect()` + `information_schema` / `to_regclass` / `dss.*_learner_meta` 查询（`SET TIME ZONE 'Asia/Shanghai'`）
- 外部断言：Microsoft Learn [MS-ERREF] NTSTATUS Values（0x40010004 / 0xC0000409）
