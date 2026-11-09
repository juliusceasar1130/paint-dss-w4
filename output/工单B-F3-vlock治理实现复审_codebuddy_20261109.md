# 工单B — F3 W1/W2 全量路径补 vlock 治理 — 实现复审（codebuddy）

> **任务书**：`scratch/herdr_brief_f3_vlock_review.md`
> **被审改动**：工作区未提交改动（HEAD `85e443b` 之后）— `spike_w3/version_lock.py`、`spike_w1/01_learn_takt.py`、`spike_w2/01_learn_v2.py`、3 个测试文件
> **复审角色**：codebuddy（只读审核）｜**日期**：2026-11-09
> **审核范围**：任务书 6 项（审批门正确性 / 快照时机 / 表清单完整性 / before-after 配对 / 回归 / 基线失效范围边界）
> **红线遵守**：未修改任何被审文件与项目源码；结论均自行读代码 + 跑只读测试核实，未复制任务书结论。

---

## 一、复审结论

**有条件通过（核心目标达成，主路径正确；但需修订 3 项后复验、补强 2 项）。**

F3 的核心目标——「给 W1/W2 全量路径补 vlock 三件套 + 审批硬闸」——**已达成**：`check_approved` 逻辑正确且与 2D 编排器硬闸等价；硬闸与快照都在任何 DDL 之前；默认全量路径的表清单、before/after 配对、LOG_PATH 一致性、回归项、测试均通过。

但任务书审核范围 3 明确要求「清单与 DDL 实际 DROP+CREATE 表一致」，此处有 **2 个条件性漏表**（F-01 W1 `--include-loop` 漏主线环内学表 `dim_loop_remaining`，最实质；F-02 W2 漏 `v2_learner_meta` 且「upsert」描述与代码相反），另有日志语义错误（F-03）、测试强度不足（F-04）、基线失效范围缺引导（F-05）。另登记 4 项低危（加固/文档同步/既有缺口）。

| 项 | 核实问题 | 判定 |
|:--|:--|:--|
| 1 | 审批门正确性（`check_approved` + 硬闸在覆盖前） | **通过**（F-06 为边界加固提示） |
| 2 | 快照时机（DDL 前、行数=0 跳过不报错） | **通过** |
| 3 | 表清单完整性（W1 4 表 / W2 7 表 vs DDL 实际） | **默认路径通过；条件性漏表**（F-01 / F-02） |
| 4 | before/after 配对（同批表、同 LOG_PATH、fp 正确） | **通过**（F-03 为 reason 语义，非配对） |
| 5 | 回归（`--only-loop` / W2 sanity / 测试全过） | **通过**（33 passed；全量 839 passed / 1 既有 db_smoke 失败） |
| 6 | 基线失效范围（人工判断 vs 进代码） | **边界合理，但实现缺引导**（F-05） |

---

## 二、逐项核实

### 1. 审批门正确性

**`check_approved` 逻辑正确，与 `run_2d_learn_pipeline.py:257-259` 硬闸逻辑等价。**
`version_lock.py:36-42`：`return bool(approved_by) and approved_by != "user"`。逐一对照参照闸 `if not approved_by or approved_by == "user": 拒`：

| 输入 | `check_approved` | 参照闸 | 一致 |
|:--|:--|:--|:--|
| `None` | `bool(None)=False` → 拒 | `not None=True` → 拒 | ✓ |
| `""` | `bool("")=False` → 拒 | `not ""=True` → 拒 | ✓ |
| `"user"` | `!= "user"` False → 拒 | `== "user"` → 拒 | ✓ |
| `"julius(20261201)"` | True 且 != → 放行 | `not ... =False` 且 `!=` → 不拒 | ✓ |
| `0` | `bool(0)=False` → 拒 | `not 0=True` → 拒 | ✓ |

`tests/test_w3_version_lock.py:14-25` 3 例覆盖 `"user"`/`""`/`None`/真实批准人，全过。

**硬闸在覆盖任何表之前执行，不产生部分覆盖。**
- W1：`conn=common.connect()`(`:1002`) → `if a.only_loop: return ...`(`:1003-1004`) → `cur=conn.cursor()`(`:1005`) → **F3 闸** `if not vlock.check_approved(a.approved_by): ... conn.close(); return 1`(`:1010-1013`) → before 快照(`:1015-1022`) → DDL(`:1026`/`:1031`)。拒跑时只开连接/游标，未执行任何 DDL 或 INSERT。
- W2：`conn=common.connect()`(`:532`) → `cur=conn.cursor()`(`:533`) → **F3 闸**(`:536-539`) → before(`:541-549`) → `cur.execute(DDL)`(`:551`)。同上。

→ 顺序正确，✓。默认值 `W1:996 / W2:523` 均为 `"user"` → 裸跑必被拒，符合 AGENTS.md「覆盖学表前须用户显式批准」。

### 2. 快照时机

**snapshot 在 DDL 之前、行数=0 跳过不报错 — 通过。**
- W1 `for ... in 4 表`(`:1015-1022`) 位于 DDL(`:1026/1031`) 之前；W2 `for ... in 7 表`(`:541-549`) 位于 DDL(`:551`) 之前。
- `fp = vlock.fingerprint(conn, tname)`；`if fp[1] > 0: vlock.snapshot(...)`，否则打印「无既有表（首跑），跳过快照」。`fingerprint`（`version_lock.py:45-67`）对不存在/无列的表返回 `("", 0)`（`:55-56`），对有列但 0 行的表返回 `(md5空, 0)` —— 两种情况都跳过 `CREATE TABLE ... AS SELECT`，避免对不存在的表报错 ✓。
- `vlock.append_log(..., fp, "before_retrain", ...)` 无条件执行 → 首跑也留痕（哈希列空、行数 0），合理 ✓。
- `snapshot`（`:70-79`）`CREATE TABLE IF NOT EXISTS dss."<table>_bak_<tag>" AS SELECT *`，tag = `fp[0][:10]`（内容 hash 前 10 位）→ 同内容同 tag → 已存在跳过，不重复备份 ✓（与 W1 `run_loop_only:872` 同纪律）。`conn.commit()`(`:76`) 在 `common.connect()` 的 `autocommit=True`（`spike_w1/common.py:43`；W2 经 `spike_w2/common.py:12` 再导出）下为 no-op，无副作用。

### 3. 表清单完整性（发现 F-01 / F-02）

**默认全量路径 W1 通过**：`DDL`(`:60-63`) 实际 `DROP TABLE IF EXISTS` + `CREATE TABLE` 恰好 4 张 = `dim_remaining_time`/`dim_station_takt`/`dim_future_flag`/`dim_loop_duration`，与 before/after tuple(`:1015`/`:1095`) 完全一致 ✓。`dim_learner_meta` 在默认路径确为 `CREATE TABLE IF NOT EXISTS`(`:81`, 不 DROP) + `ON CONFLICT (key) DO UPDATE` upsert(`:1089-1092`) → 任务书「upsert 不快照」对 W1 默认路径**成立** ✓。

**但两个条件分支/文件与 DDL 实际不一致（见 F-01、F-02）**，均属「DDL 实际 DROP+CREATE 的表 > 治理清单」的漏表。

### 4. before/after 配对

**通过。** W1 before tuple(`:1015`) == after tuple(`:1095`)；W2 before(`:541-542`) == after(`:603-604`)。`LOG_PATH` 三处同一本：W1 `:47`、W2 `:18`、`run_2d_learn_pipeline.py:48` 均为 `ROOT / "docs" / "learn_version_log.md"` ✓。fp 均由 `vlock.fingerprint(conn, tname)` 现算（before 取旧值、after 取新值）✓；`phase` 参数 `before_retrain`/`after_retrain` 正确 ✓；`approved_by` 透传 `a.approved_by`（已过闸的真实批准人）✓。

> 注：W1 `--reason` 默认值语义错误（F-03），影响「理由」列内容，不影响配对结构。

### 5. 回归

- **`--only-loop` 不受影响**：`if a.only_loop: return run_loop_only(conn, a, ...)`(`:1003-1004`) 在 F3 块之前；`run_loop_only`(`:828-927`) 自带 vlock 三件套（`:870-920`）→ 符合任务书范围 5 预期 ✓（附带提示见 F-08：该路径无审批硬闸，属既有缺口）。
- **W2 `sanity_checks`/`write_report` 正常**：`:609-610` `checks = sanity_checks(conn, weeks)` + `write_report(conn, checks, a, weeks, comp_report)` 在 after 循环之后照常调用；`a` 新增 `--reason`/`--approved-by` 属性不影响既有 `a.learn_start` 等访问 ✓。
- **autocommit**：`common.connect()` autocommit=True（见上）→ DDL/INSERT 即时持久化，after fingerprint 读到已提交新值，`conn.close()` 不回滚，`append_log`（文件写）与实表一致 ✓。
- **测试**：三文件 `33 passed in 8.25s`；全量 `839 passed, 1 failed in 24.59s`。唯一失败 `tests/test_db_smoke.py:48` `test_flag_distribution_product_vehicles` —— 断言硬编码 2026-10-18 存量快照 `{"0": 5764124, ...}`，实际数据已续更（`{'0': 6266432, '1': 552701, '2': 296458, '-': 5290}`）→ **数据快照过期，与 F3 改动无关**，符合任务书「除既有 db_smoke 失败」✓。

### 6. 基线失效范围边界

**边界合理（人工判断，不进代码），但实现缺引导（F-05）。**
- AGENTS.md「学表基线联动约定」要求重训登记「基线失效范围 + 受影响比较清单」（哪张冻结基线/比较臂 stale、哪些结论重放）并「重放消费变动表的现行比较」。这类内容依赖**当前在途比较集合**，代码无从枚举 → 应留在 `docs/learn_version_log.md` 由批准人/主 agent 人工登记，不宜硬编码进 `append_log`。既有惯例印证：`learn_version_log.md:39`（reason 内塞【基线失效范围】）、`:43-54`（文末「基线失效记录」散文段落）、`docs/retrain_protocol.md:114`（明确要求登记这两项）。`version_lock.py` 定位「精简版」(`:1-17`)、`_LOG_HEADER` 固定 7 列(`:24-33`)，保持精简是对的。
- 但 F3 自动追加的行**没有任何触发点/提醒**指向该必填项（详见 F-05），跑完 W1/W2 全量重训后日志只有指纹，容易漏登记 —— `learn_version_log.md:43` 已有先例（「该执行在约定立前完成，原行只有表指纹」需事后补记）。

---

## 三、发现清单（位置 + 正确值 + 证据）

| 编号 | 级别 | 位置 | 现述 / 现状 | 正确值 / 事实 | 证据 |
|:--|:--|:--|:--|:--|:--|
| **F-01** | **中高（条件性）** | `spike_w1/01_learn_takt.py:1015`(before tuple)、`:1095`(after tuple)；任务书 §6 第 2 条「4 张 DROP+CREATE 表」 | 全量路径治理覆盖 4 表；`dim_learner_meta` 是 upsert 不快照 | `--include-loop` 时 `main()` 执行 `DDL` + `DDL_LOOP`(`:1026-1027`)，`DDL_LOOP`(`:87-96`) 额外 `DROP TABLE IF EXISTS dss.dim_loop_remaining` + `DROP TABLE IF EXISTS dss.dim_learner_meta` 并重建二者，`learn_jobs`(`:1045-1046`) 也重学 `dim_loop_remaining`。即该分支实际 DROP+CREATE **6 张**，`dim_loop_remaining` 是被 `load_tables` 装载、老方法消费的**主线环内学表**。before/after 清单仍 4 张 → 该学表被覆盖**无快照、无指纹日志，旧版本永久丢失**；且 `dim_learner_meta` 在此分支也非 upsert（是 DROP+CREATE），「upsert 不快照」依据不成立 | `01_learn_takt.py:87-96,1015,1023-1027,1045-1046,1095`；`spike_w2/02_replay_shift.py:241-243`（loop_rem 装载） |
| **F-02** | **中** | `spike_w2/01_learn_v2.py:540`(注释)、`:541-542`(before)、`:603-604`(after)；任务书 §6 第 3 条「7 张 DROP+CREATE 表…v2_learner_meta 是 upsert」 | 清单 7 张；`v2_learner_meta` 是 upsert 不快照 | `DDL`(`:27-68`) 实际 `DROP` + `CREATE` 共 **8 张**：7 张清单表 + `dss.v2_learner_meta`(`:34` DROP / `:54-55` CREATE)；meta 写入是 `INSERT INTO dss.v2_learner_meta (key,value) VALUES (%s,%s)`(`:600`)，**无 `ON CONFLICT`，不是 upsert**。→ 清单少 1 张，「upsert」描述与代码相反；`v2_learner_meta` 被覆盖无快照/无日志，旧学习元信息（窗口/行数）丢失。（影响较 F-01 轻：meta 非预测消费表） | `01_learn_v2.py:27-68,540,541-542,600,603-604` |
| **F-03** | **中** | `spike_w1/01_learn_takt.py:994`（`--reason` 默认值） | `default="specloop：环内表按 eff 键重学 + 分环窗重训（A 并入 B）"` | 该 reason 是 `--only-loop`（specloop 环内表重学）专用；F3 把 `a.reason` 复用到**全量路径** before/after(`:1022,1097`)，默认值未改 → 全量重训 4 张主线表时，`learn_version_log.md`「理由」列写成「环内表按 eff 键重学 + 分环窗重训」，与实际动作不符，**污染版本日志、误导审计**。`--approved-by` 的 help(`:997`「覆盖环内表前须用户显式批准」)同样是环内表专用措辞。W2 默认值(`:521`「w2 全量重训（v2 六表 + expected_delay）」)基本准确，但与 8 张 DROP+CREATE 事实略有出入 | `01_learn_takt.py:994-997,1022,1097`；`01_learn_v2.py:521`；`version_lock.py:86-87`；`docs/learn_version_log.md:31` |
| **F-04** | **中** | `tests/test_w4_learn_takt.py:245-254`、`tests/test_w4_learn_v2.py:102-116` | 「治理接线契约」测试：`inspect.getsource(main)` 后断言 `"check_approved"/"before_retrain"/"after_retrain"/"snapshot"` 及表名字符串在源码中出现 | 均为**静态源码字符串包含**断言，**不验证**本次审核的关键属性：① 闸/snapshot 在 DDL **之前**（执行顺序）；② 拒跑时零 DDL；③ before/after 表清单一致且 == DDL 实际 DROP 集合（F-01/F-02 恰好测不出——测试只断言「清单内表名在源码中」，不断言「DDL 内所有表名都在清单中」）；④ LOG_PATH 一致；⑤ `check_approved` 返回值真的接入拒跑分支。→ `33 passed` / `839 passed` **不能作为 F3 治理正确性的验收依据** | `test_w4_learn_takt.py:247-254`；`test_w4_learn_v2.py:104-116`；对照 `01_learn_takt.py:1010-1031`、`01_learn_v2.py:536-551` |
| **F-05** | **中（流程缺口）** | `version_lock.py:24-33,82-92`；`01_learn_takt.py:994,1022,1097`；`01_learn_v2.py:521,549,606` | 当前实现只记 before/after 指纹 | 边界**合理**（基线失效范围/受影响比较清单依赖在途比较集合，应人工登记于 `learn_version_log.md`，不进代码）；但**缺引导**：① `append_log` 固定 7 列表头无这两列；② W1/W2 `--reason` 默认值不含这两项、无「补登记」提示；③ 重训完成不打印任何「请补登记基线失效范围 + 受影响比较清单 + 重放现行比较」提醒；④ AGENTS.md 还要求「重放 + 冻结历史标注漂移」，F3 无提醒。→ 跑完只剩指纹，AGENTS.md 必填项无落点/无触发，容易漏登记 | `version_lock.py:24-33,82-92`；`docs/learn_version_log.md:39,43-54`；`docs/retrain_protocol.md:114`；`01_learn_takt.py:994,1022,1097`；`01_learn_v2.py:521,549,606` |
| **F-06** | 低（加固） | `spike_w3/version_lock.py:36-42` | `check_approved(approved_by: str) -> bool` | 与 `run_2d_learn_pipeline.py:257` 逻辑等价 ✓（见 §二.1 对照表），非新缺陷。但纯空白 `"  "`、`"USER"/"User"` 大小写变体会被放行（参照闸同样弱），与「真实批准人」语义有差距；注解 `str` 却接受 `None`（`tests/test_w3_version_lock.py:20` 传 None）。建议 `.strip()` + 大小写归一（同步参照闸以免分叉）、注解改 `Optional[str]` | `version_lock.py:36-42`；`run_2d_learn_pipeline.py:257-259`；`test_w3_version_lock.py:20` |
| **F-07** | 低（文档同步） | `01_learn_takt.py:996`、`01_learn_v2.py:523`；`AGENTS.md:81`；`docs/retrain_protocol.md:46` | 新硬闸使 `--approved-by` 默认 `"user"` 拒跑 | 裸跑 `python spike_w1\01_learn_takt.py`（AGENTS.md:81 运行示例）现在必 `[gate] FAIL`。这是**符合 AGENTS.md 规范**的设计（显式批准），非代码错误；但① AGENTS.md:81 运行示例未同步；② `docs/retrain_protocol.md:46` 明示「补重训入口脚本 + 定窗长走后续工单，本次不拍死」→ 主线原表重训**仍无命令模板**（上一轮 F4 未修），运维无从得知必须传 `--approved-by` | `01_learn_takt.py:996,1010-1013`；`01_learn_v2.py:523,536-539`；`AGENTS.md:81`；`docs/retrain_protocol.md:46` |
| **F-08** | 低（既有缺口登记） | `01_learn_takt.py:1003-1004,828-927` | 范围 5「`--only-loop` 不受影响（它已有自己的 vlock）」 | 实现**符合预期**：`--only-loop` 在 F3 闸之前 return，且 `run_loop_only` 自带 vlock 三件套(`:870-920`) ✓。但该路径**只打印批准人**(`:851`)、无 `check_approved` 硬闸 → 仍可用默认 `"user"` 覆盖 `dss.dim_loop_remaining`(`:879` DROP+CREATE)，与 `run_2d_learn_pipeline.py` P1-3 硬闸不对齐。属既有缺口、本次未扩大 → 登记提示，不算本次回归失败 | `01_learn_takt.py:851,870-920,879,1003-1004`；`run_2d_learn_pipeline.py:257-259` |
| **F-09** | 低（关账同步） | `docs/retrain_protocol.md:31-32`（HEAD `85e443b` 已提交） | 主线原表重训方式列写「**vlock 待接线**」 | 本次 F3 已把 vlock 接到 W1/W2 全量路径 → 该状态句随 F3 落地即**过时**。HEAD 提交信息自述「立 F1/F3/F4 三个后续工单」，即「待接线」是 F3 前的占位；按 AGENTS.md「重训协议同步约定 / 波次关账流程」与「docs 状态句只作指针」，F3 关账时应翻转该列并指向治理实现。属后续同步，非本次代码错误 | `docs/retrain_protocol.md:31-32,46`；`git log -1 --oneline`（`85e443b`） |

---

## 四、核实通过项（留痕）

1. **`check_approved` 正确且与参照闸等价**（`version_lock.py:36-42` vs `run_2d_learn_pipeline.py:257-259`）；3 例单测全过（`test_w3_version_lock.py:14-25`）。
2. **硬闸在覆盖任何表之前**，拒跑 `conn.close(); return 1` 不产生 DDL/INSERT（W1 `:1010-1013` < DDL `:1026/1031`；W2 `:536-539` < `:551`）✓。
3. **snapshot 在 DDL 之前**；`fp[1] > 0` 门使首跑/表不存在（`fingerprint` 返回 `("",0)`）跳过快照不报错，`append_log` 仍记 before 留痕 ✓（`version_lock.py:55-56,70-79`）。
4. **W1 默认全量 4 表清单 == DDL 实际**；`dim_learner_meta` 默认路径确为 `CREATE IF NOT EXISTS` + upsert →「不快照」成立 ✓（`:81,1089-1092`）。
5. **before/after 同批表、同 LOG_PATH（三处同一本 `docs/learn_version_log.md`）、fp 均 `vlock.fingerprint` 现算** ✓（W1 `:47,1015,1095` / W2 `:18,541,603` / pipeline `:48`）。
6. **回归**：`--only-loop` 不受影响且已有自身 vlock ✓；W2 `sanity_checks`/`write_report` 正常 ✓；`common.connect()` autocommit=True（`spike_w1/common.py:43`，W2 经 `spike_w2/common.py:12` 再导出）→ DDL/INSERT 即时持久化、after 指纹读新值、close 不回滚 ✓。
7. **测试**：三文件 `33 passed`；全量 `839 passed / 1 failed`，唯一失败 `tests/test_db_smoke.py:48` 为硬编码 2026-10-18 存量快照与续更后数据不符，与 F3 无关 ✓（符合任务书「除既有 db_smoke 失败」）。

---

## 五、建议修订方向（仅建议，不代写）

1. **F-01（优先）**：W1 before/after 清单按 `a.include_loop` 动态加入 `dim_loop_remaining`（及该分支被 DROP 的 `dim_learner_meta`，若纳入治理）；或显式声明 `--include-loop` 为「不受治理的旧行为恢复」并在文档标注红线。当前状态下该分支覆盖主线学表却无快照，违背 AGENTS.md「覆盖前快照」。
2. **F-02**：W2 清单补 `v2_learner_meta`（或明确「meta 不纳入治理」并订正注释的「upsert」措辞为「DROP+CREATE + INSERT，非预测消费表，故不快照」）。
3. **F-03**：W1 全量路径用独立 `--reason` 默认值（如「W1 全量重训（主线 4 表）」），按 `a.only_loop` 分流；订正 `--approved-by` help 措辞。
4. **F-04**：补行为测试 —— mock `conn/cursor` 记录调用序列，断言 `check_approved=False` 时 `execute(DDL)` 零调用、snapshot 先于 DDL、`before/after` 表名集合 == DDL `DROP` 集合（含 `--include-loop` 与 W2 meta 分支）。
5. **F-05**：保持 `append_log` 精简，但加人工登记引导 —— `--reason` help 注明须含/事后补记「基线失效范围 + 受影响比较清单」；重训结束打印显式提醒指向 `learn_version_log.md` 文末「基线失效记录」；`_LOG_HEADER` 说明行可加一句提示。
6. **F-06/F-07/F-09**：`check_approved` 加 `.strip()` + 大小写归一（同步 2D 参照闸）；AGENTS.md:81 运行示例补 `--approved-by`；F3 关账时翻转 `docs/retrain_protocol.md:31-32`「vlock 待接线」。F-08 登记为既有缺口，单独工单处理。

---

## 六、只读声明

本复审为**只读审核**：未修改 `version_lock.py`、两个学习器、任何测试、文档或配置；仅 `Read`/`Grep`/只读 `git diff|log|status` + `pytest`（测试仅 SELECT / 纯内存 FakeConn，不写被审文件；pytest 缓存为工具副产物）。本报告为本 agent 自身工作产物，按任务书指定路径写出。按 AGENTS.md「审核/复核类 agent 只读原则」，上述发现由主 agent 修订后交复验。

*复审完毕。*
