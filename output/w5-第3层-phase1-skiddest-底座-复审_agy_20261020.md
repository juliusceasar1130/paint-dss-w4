# 代码审核报告 · W5 第三层 Phase 1（skiddest 全链路底座）

> **报告编号**：output/w5-第3层-phase1-skiddest-底座-复审_agy_20261020.md  
> **审核方**：agy（独立只读复审方）  
> **被审对象**：主 agent（pi）Phase 1 产物（分支 `w5-3`，commit `9d8d09b` 上的工作区改动）  
> **审核日期**：2026-10-20  
> **审核依据**：
> 1. `AGENTS.md`（项目全局开发指令与阶段审核门铁律）
> 2. `docs/27` v1.3 §P1（Phase 1 任务清单 1.1~1.8 + 退出门）
> 3. `docs/26` v1.4（W5 第三层架构契约、纯分支规则与收录铁律）
> 4. Basic Memory 任务卡：`paint-dss W5 第3层 Phase 1 打通 VehicleState.skiddest 全链路` 及票 1/2/3 子任务卡  

---

## 一、审核结论

**综合裁定：PASS（通过）**

Phase 1（`skiddest` 全链路底座）实现完全忠实于 `docs/27 §P1`、`docs/26 v1.4` 与 Basic Memory 任务卡契约：
- **纯观测零扰动**：`skiddest` 仅作为观测数据随车刷新，未触及任何状态机布尔标志与转移逻辑，固定回放窗 15 班次预测值与 P1 前基线逐位完全一致（`PRED_DIFF_COUNT=0`）；
- **切片与列序铁律**：4 处装载 SQL 均严格落实 `SUBSTRING("MDS_DATA" FROM 209 FOR 5) AS skiddest`，`DATE_EVT` 维持 index 6，排序键零漂移；
- **刷新无锁存**：在池更新于所有早退分支之前单点赋值，覆盖 R1 同站幂等、R3 入口新周期及普通过站三路径，出站移除分支按契约不写；
- **全套件回归零破坏**：单元测试 592 passed 全绿（含新增 20 条 S8 矩阵测试），性能双门（Wall-clock 511s vs 599s 基线无退化、单事件增量开销 +0.239µs $\ll$ 50µs）全面达标。

---

## 二、设计需求逐条对齐核查（9 项全部核对）

| # | 检查项 | 审核结论 | 证据位置与验证结果 |
|---|---|:---:|---|
| 1 | **纯观测零扰动**：不碰任何布尔标志与状态机规则；零扰动单测真能证伪 | **对齐** | `spike_w3/stream_pipeline.py:438` 仅赋值 `st.skiddest = ev.skiddest`，不修改 `flag`/`flag_137`/`passed_oven`/`loop_exited`/`loop_count`/`entry_ts`/`exits_seen`。<br>`tests/test_w5_pipeline_skiddest.py:221-244`（`test_zero_state_machine_perturbation`）构造包含烘房、出环网关、同站重复、R3 新周期、无效 flag 的完整复杂轨迹，双跑比对 `asdict(st)` 排除 `skiddest` 外逐字段完全相等，且显式断言了 `passed_oven is True`、`loop_exited is False`、`same_station_dups == 1`、`invalid_flags == 1`，证实该测试充分激活各分支，非假绿。 |
| 2 | **切片铁律**：SQL 侧 `FROM 209 FOR 5`、`DATE_EVT` 留 index 6、排序键零改动（全部 4 条 SQL） | **对齐** | 4 条 SQL 均在末列添加 `SUBSTRING("MDS_DATA" FROM 209 FOR 5) AS skiddest`：<br>• `_CONSUME_SQL` (`stream_pipeline.py:168-175`)<br>• `_CAR_LOG_SQL` (`stream_pipeline.py:178-185`)<br>• `_RECONCILE_SQL` (`stream_pipeline.py:206-213`)<br>• `_BOOTSTRAP_SQL` (`stream_pipeline.py:755-762`)<br>4 处 SQL 中 `"DATE_EVT"` 均紧随 `flag137` 保持在 index 6，`skiddest` 位于 index 7。<br>`stream_pipeline.py:133` 消费排序键保持 `key=lambda r: (r[6], r[0])` 即 `(ts, ID)` 升序不变。<br>`tests/test_w5_pipeline_skiddest.py:76-83` 单测自动化断言 4 条 SQL 均含 209 FOR 5 且 index("DATE_EVT") < index("FROM 209 FOR 5")。 |
| 3 | **无锁存**：在池单点刷新位于早退分支之前，覆盖三路径；移除分支不写 | **对齐** | `spike_w3/stream_pipeline.py:438` 单点赋值 `st.skiddest = ev.skiddest`，位于：<br>• R1 同站幂等分支 (`stream_pipeline.py:450-453`) 之前；<br>• R3 入口新周期分支 (`stream_pipeline.py:454-461`) 之前；<br>• 普通过站更新 (`stream_pipeline.py:463-466`) 之前。<br>出站移除分支 (`stream_pipeline.py:424-429`) 与出站延续站移除分支 (`stream_pipeline.py:445-449`) 均直接 `del self._vehicles[body]`，不写状态，完全符合契约。<br>`tests/test_w5_pipeline_skiddest.py:114-159` 单测逐一覆盖 R1、R3、普通过站、出站移除、出站延续站移除 5 个测试用例。 |
| 4 | **replay_car 两分支**：新收养 `last.skiddest` / 在池更新 `st.skiddest = last.skiddest`；防御性移除分支不写 | **对齐** | `spike_w3/stream_pipeline.py`：<br>• 不在池新收养分支 (`stream_pipeline.py:585`)：`VehicleState(..., skiddest=last.skiddest)`；<br>• 在池更新分支 (`stream_pipeline.py:600`)：`st.skiddest = last.skiddest`；<br>• 出站及延续站移除分支 (`stream_pipeline.py:568-572`) 及防御性移除分支 (`stream_pipeline.py:590-593`) 均直接 `del self._vehicles[body_id]`，不写状态。<br>`tests/test_w5_pipeline_skiddest.py:163-207` 覆盖新收养、在池更新、出站移除及防御性移除全部 4 种情形。 |
| 5 | **零归一化**：原始 5 字符透传（含 `-----`/`00000` 等哨兵），判定归 Phase 3 消费点 | **对齐** | `stream_pipeline.py:194` `_row_to_event` 直接取 `skiddest=row[7]`；池层和重放层直接原值赋值，未调用任何诸如 `_norm137` 的清洗函数。<br>`tests/test_w5_pipeline_skiddest.py:39-48` 及 `87-96` 专门针对 `""`、`"13025"`、`"-----"`、`"00000"` 验证原值透传。 |
| 6 | **不触碰清单**：dashboard 展示 SQL / predictor / .env / 基线物理表 / 路径表未建 | **对齐** | `git diff --stat HEAD` 显示修改严格局限于：<br>`spike_w3/stream_pipeline.py`、`tests/test_w3_stream.py`、`tests/test_w3_bootstrap.py`、`tests/test_w3_mainloop.py`、`tests/test_w5_pipeline_skiddest.py`、`PITFALLS.md`（及全局规范更新）。<br>`dashboard.py`、`predictor.py` 均未修改；`.env` 中 `DSS_LEARN_WIN_START=2026-08-22` / `DSS_LEARN_WIN_END=2026-09-30` 原样冻结；数据库中未提前创建 `dss.dim_remaining_time_by_path`，基线表未触碰。 |
| 7 | **dataclass 字段追加在末尾**：Event 与 VehicleState 既有位置参数构造不错位 | **对齐** | `spike_w3/stream_pipeline.py`：<br>• `Event.skiddest: str = ""` 位于第 8 位（末尾，line 61）；<br>• `VehicleState.skiddest: str = ""` 位于第 10 位（末尾，line 82）。<br>`tests/test_w5_pipeline_skiddest.py:58-72` 显式测试了 6 参数/7 参数/8 参数构造 `Event` 及 10 参数/11 参数构造 `VehicleState`，位置参数无偏移。 |
| 8 | **行形状迁移范围**：所有 7 元组行构造点全部迁移到 8 元组，无漏网点 | **对齐** | `git diff` 显示以下测试套件 mock 行全部显式补全第 8 列 `""`：<br>• `tests/test_w3_bootstrap.py:89, 163-168`<br>• `tests/test_w3_mainloop.py:38, 48, 52, 180`<br>• `tests/test_w3_stream.py:61-63, 103-105, 136-143, 248-253`<br>全套件执行 `conda run -n paint-dss python -m pytest tests/`，**592 passed**，无任何因 tuple 长度不匹配引起的 `IndexError`。 |
| 9 | **证据可信度**：P1 前后 pred 逐位一致；性能双门达标可复验 | **对齐** | 1. **预测值逐位一致（PRED_DIFF_COUNT=0）**：<br>复验 `.scratch/replay_m5_w5_p1pre.json` 与 `.scratch/replay_m5_w5.json`，经 Python 比对 `f1 == f2` 为 `True`，差异键列表为空，证明穿透组单车预测 100% 零漂移。<br>2. **性能双门**：<br>• Wall-clock 回放：P1 前基线 599s，P1 后实测 511s（`scratch/p1_post_run.log`），远优于退化 $\le 5\%$ 门槛（$< 628.95s$）；<br>• 单事件微基准：实测执行 `conda run -n paint-dss python scratch/bench_p1_skiddest_overhead.py`（200,000 事件），pre 1.919 µs vs post 2.157 µs，单事件增量开销 $+0.239\mu s \ll 50\mu s$（余量达 200 倍以上，Pi 报告值为 $+0.044\mu s$），门判均通过。 |

---

## 三、红线与合规自检

1. **修改范围合规**：
   `git status --short` 确认工作区变更仅包含任务书指定的 4 个核心测试文件、`spike_w3/stream_pipeline.py`、新增的 `tests/test_w5_pipeline_skiddest.py`、`PITFALLS.md`（及用户拍板的 `AGENTS.md` / `.claude/CLAUDE.md` 审核门规范）；无无关文件窜入。
2. **防篡改与基线保护**：
   `.env` 保持原状，基线窗 `08-22~09-30` 未动；只读层及 `dss.dim_remaining_time` / `dss.v2_*` 物理表未做任何覆盖。
3. **Git Commit 铁律**：
   主 agent 未执行任何 `git commit`（当前分支最新提交依然为 `9d8d09b`），保持等待用户自提状态。
4. **踩坑记录保鲜**：
   `PITFALLS.md` 准确增补了 P01 变体（`psycopg2 0x40010004` 退出码排查处置经验），符合踩坑当场登记的协作规范。

---

## 四、Findings 发现项

### Major Findings
**无**。各项实现均严丝合缝对齐设计文档与任务书要求。

### Minor Findings / 质量建议
1. **pytest 独立执行的 Python 模块导入路径**：
   - **位置**：`tests/test_w5_pipeline_skiddest.py:15`（`from spike_w3 import stream_pipeline as sp`）
   - **现象**：当直接以 `pytest tests/test_w5_pipeline_skiddest.py` 运行时，由于当前根目录未加入 `sys.path`，可能出现 `ModuleNotFoundError: No module named 'spike_w3'`；而通过 `python -m pytest` 或整体运行 `pytest tests/` 均正常。
   - **建议（非阻断）**：后续可在 `pytest.ini` 中配置 `pythonpath = .`（pytest $\ge 7.0$ 支持），以方便开发者随时单独针对该单测文件运行裸 `pytest` 命令。

---

## 五、复审签署

- **审核结论**：**PASS**
- **复审人**：agy
- **后续建议**：Phase 1 底座已具备充足确定性与防护网，阶段审核门通过，用户可执行 Git Commit 并推进 Phase 2 联合学表（`05_learn_path.py` 与 `dim_remaining_time_by_path`）的开发工作。
