# 工单B — F3 vlock 治理修订后复验 — 复验报告（codebuddy，二轮）

> **复验任务书**：`scratch/herdr_brief_f3_reverify.md`
> **前序**：`output/工单B-F3-vlock治理实现复审_codebuddy_20261109.md`（F-01~F-09）
> **被审修订**：工作区未提交改动（HEAD `85e443b` 之后）
> **复审角色**：codebuddy（只读复验）｜**日期**：2026-11-09
> **复验范围**：任务书 7 项（F-01/F-02 清单与时机、F-03 reason、F-04 测试敏感性、F-05 提醒、F-06 审批门行为、回归）
> **红线遵守**：未修改任何被审文件与项目源码；结论均自行读代码 + 跑只读测试/内存实验核实，未复制主 agent 结论。

---

## 一、复验结论

**通过（F-01~F-05、F-07、F-09 修订到位，F-08 按任务书不修；可进入关账）。** 另登记 **8 项低危残留/观察**（R-01~R-08），其中 **R-02 为本次修订新引入的行为弱化**（`check_approved` 对非 str 输入放行），建议关账前顺手修；其余为测试/文档自我描述未同步，均不阻断。

**9 项修订判定**

| 修订 | 判定 | 依据 |
|:--|:--|:--|
| F-01 W1 动态 governed 清单 | **到位** | 默认 4 表 / `--include-loop` += 2 表 = 6 表；before/after 同遍历 `governed`；独立复算 DDL DROP 集合全等 |
| F-02 W2 补 `v2_learner_meta` | **到位** | before/after 均 8 表；独立复算 `DDL` DROP 8 表 == 治理 8 表 |
| F-03 reason 污染 | **到位** | `--reason` 默认改中性、`--approved-by` help 改「覆盖学表前」；`--only-loop` 仍用 `a.reason`、可 `--reason` 覆盖（任务书明示接受） |
| F-04 清单完整性测试 | **到位** | 3 个集合相等断言（解析 DDL DROP 集合，非字符串包含）；独立反证证明漏表必触发 FAIL；三测试 PASSED |
| F-05 基线失效范围提醒 | **到位** | W1/W2 均在 after 循环后打印 `[V3] 请补登记…文末『基线失效记录』` |
| F-06 `.strip()` 加固 | **部分到位** | None/`""`/空白/`"user"` 全拒 ✓；大小写未归一（R-01）、`str()` 引入非 str 放行（R-02） |
| F-07 文档同步 | **到位** | `AGENTS.md:81`、`README.md:90-92` 补 `--approved-by <批准人>` + F3 说明 |
| F-08 `--only-loop` 审批闸 | **按任务书不修** | 路径在 F3 块之前 return、仅打印批准人；本次不扩大 ✓（登记落点待确认，R-08） |
| F-09 关账同步 | **到位** | `retrain_protocol.md:31/32/48` 翻「vlock 已接线（F3，2026-11-09）」 |

**7 项复验范围判定**：1 ✓ / 2 ✓ / 3 ✓ / 4 ✓ / 5 ✓ / 6 ✓（4 类必需行为）/ 7 ✓（842 passed，唯一失败为既有 db_smoke）。

---

## 二、逐项复验

### 1. F-01 复验（W1 `--include-loop` 6 表 / before 在 DDL 前 / 默认仍 4 表）

**到位。** `01_learn_takt.py:1016` `governed = ["dim_remaining_time", "dim_station_takt", "dim_future_flag", "dim_loop_duration"]`（默认 4 表，不多不少）；`:1017-1018` `if a.include_loop: governed += ["dim_loop_remaining", "dim_learner_meta"]` → include-loop 6 表。before 循环 `for tname in governed`(`:1020-1027`) 在 `cur.execute(DDL)` + `cur.execute(DDL_LOOP)`(`:1031-1032`) **之前** ✓。after 循环 `for tname in governed`(`:1100-1103`) 与 before 同一批 ✓。

**独立复算**（不依赖测试断言，内存只读实验）：
```
W1 default DDL DROP   = {dim_future_flag, dim_loop_duration, dim_remaining_time, dim_station_takt}        == governed default   ✓
W1 include DDL+LOOP    = 上述 4 + {dim_learner_meta, dim_loop_remaining}  (6)                              == governed include  ✓
```
`DDL`(`:60-63`) 4 条 DROP + `DDL_LOOP`(`:88-89`) 2 条 DROP，与 `governed` 完全一致。

### 2. F-02 复验（W2 8 表 / before 在 DDL 前）

**到位。** `01_learn_v2.py:542-543` before 元组 8 张（末位 `v2_learner_meta`），`:604-605` after 同一批 8 张；before 在 `cur.execute(DDL)`(`:552`) 之前 ✓。`:540-541` 注释订正为「8 张…非 upsert」。

**独立复算**：
```
W2 DDL DROP = {dim_expected_delay, dim_expected_delay_shift, v2_cohort_remaining, v2_comp_excl,
               v2_future_flag, v2_learner_meta, v2_line_prob, v2_station_quality}  (8) == governed  ✓
```
`DDL`(`:27-68`) 8 条 DROP 与治理清单一致。

### 3. F-03 复验（reason 不再污染 / `--only-loop` 不受影响）

**到位。** `--reason` 默认(`:994`) 改 `"W1 学习器重训（默认；须含/事后补记 基线失效范围 + 受影响比较清单）"`，help(`:995`) 含「须含基线失效范围 + 受影响比较清单」；`--approved-by` help(`:997`) 改中性「覆盖学表前须用户显式批准」→ 全量路径日志「理由」列不再写环内表专用 reason ✓。

`--only-loop` 路径 `run_loop_only`(`:828`) 在 F3 块之前 return(`:1003-1004`)，仍用 `a.reason`(`:876,920`) 与 `a.approved_by`(`:851`)，可用 `--reason` 覆盖 ✓ —— 符合任务书 §3「默认值变了但可传 --reason 覆盖」的明示接受（语义退化见 R-06）。

### 4. F-04 复验（3 个清单完整性测试真能抓 F-01/F-02）

**到位，且我独立反证了敏感性。**
- 测试形态：`tests/test_w4_learn_takt.py:259-261` `_drop_tables()` 用正则 `DROP TABLE IF EXISTS dss\.(\w+)` 解析 DDL DROP 集合；`:264-273` `test_w1_default_governed_set_equals_ddl_drop_set`（`governed = [...]` vs `lt.DDL`）、`:276-287` `test_w1_includef_loop_governed_set_equals_ddl_plus_loop_drop_set`（默认 + `governed += [...]` vs `lt.DDL + lt.DDL_LOOP`）；`tests/test_w4_learn_v2.py:119-128` `test_w2_governed_set_equals_ddl_drop_set`（before `for tname in (...)` 元组 vs `lv2.DDL`）。均为**集合相等断言**，非上一轮的静态字符串包含 ✓。
- **独立反证**（内存复算，证明漏表必 FAIL）：模拟 F-01 漏表状态（governed 仍 4 表）与 DDL+DDL_LOOP 差集 = `['dim_learner_meta', 'dim_loop_remaining']`；模拟 F-02 漏表状态（治理 7 表）与 DDL 差集 = `['v2_learner_meta']` → 差集非空 ⇒ 集合相等断言必失败 ✓。
- 实测：`pytest -v` 三测试全 `PASSED`；三文件合计 `36 passed`；全量测试数由上一轮 839 → **842**（+3 恰为新增三测试）✓。
- 残留盲点见 R-05（不验证 after 循环同批 / before 执行顺序）。

### 5. F-05 复验（基线失效范围提醒）

**到位。** W1 `:1105`、W2 `:610` 均在 after 循环之后打印 `[V3] 请补登记：{LOG_PATH} 文末『基线失效记录』——本次重训哪张冻结基线/比较臂 stale、哪些结论要重放`。`LOG_PATH` 两处均为 `docs/learn_version_log.md` ✓。

### 6. F-06 复验（check_approved 4 类行为）

**4 类必需行为全部正确**（内存实测，`version_lock.py:36-45`）：
```
None → False | "" → False | "  " → False | "user" → False | " user " → False | "julius(20261109)" → True
```
`.strip()`(`:44`) + None 短路(`:42-43`) 生效，空白/`" user "` 变体也被拒 ✓。但大小写未归一、`str()` 引入非 str 放行（R-01/R-02，实测 `"USER"→True`、`0→True`）。

### 7. 回归复验

- **全量**：`842 passed, 1 failed in 22.94s`。唯一失败 `tests/test_db_smoke.py:48` —— 断言硬编码 2026-10-18 存量快照 `{"0": 5764124, "1": 510801, "2": 239187, "-": 4927, "3": 2}`，实际续更后 `{'0': 6266432, '1': 552701, '2': 296458, '-': 5290}` → **数据快照过期，与 F3 修订无关** ✓ 符合任务书「除既有 db_smoke」。
- **三文件**：`36 passed in 1.89s`（含 3 个新增清单测试 + 3 个 check_approved + 2 个旧接线契约测试）✓。
- **`--only-loop`**：`if a.only_loop: return run_loop_only(...)`(`:1003-1004`) 在 F3 闸/清单之前，不受影响 ✓；`run_loop_only` 自带 vlock(`:870-920`) 保留。
- **W2 sanity/report**：`:612-613` `checks = sanity_checks(conn, weeks)` + `write_report(conn, checks, a, weeks, comp_report)` 照常 ✓。
- **`common.connect()` autocommit=True**（`spike_w1/common.py:43`；W2 经 `spike_w2/common.py:12` 再导出）→ DDL/INSERT 即时提交、after 指纹读新值、`conn.close()` 不回滚 ✓（上一轮已核实，本次未改动）。

### 8. 文档同步（F-07 / F-09）

- `AGENTS.md:81`：运行示例补 `--approved-by <批准人>` + 「F3（2026-11-09）：学习器全量路径接版本锁定治理——审批硬闸（默认 `--approved-by user` 拒跑）…快照 + 指纹 before/after + learn_version_log 登记」 ✓
- `README.md:90`、`:92`：W1/W2 命令均补 `--approved-by <批准人>` + F3 审批硬闸说明 ✓
- `docs/retrain_protocol.md:31/32`：「vlock 已接线（F3，2026-11-09）」；`:48`：「**vlock 已接线**，F3 2026-11-09——W1/W2 全量路径已接快照/指纹 before-after/learn_version_log 登记/`--approved-by` 审批硬闸」 ✓；另 `:30-42` 表格已顺带把上一轮 F6/F7 的表名/学习器/loop_dur/补录项订正落地 ✓
- **格式核查**：`:42` 表格行与 `:44` 段落之间有 `:43` 空行，Markdown 正常（首次 `sed` 输出粘连系终端折行视觉假象，非文件缺陷）✓

---

## 三、残留 / 新引入发现清单（位置 + 正确值 + 证据）

| 编号 | 级别 | 位置 | 现状 | 正确值 / 事实 | 证据 |
|:--|:--|:--|:--|:--|:--|
| **R-01** | 低（F-06 残留） | `spike_w3/version_lock.py:44-45` | `s = str(approved_by).strip(); return bool(s) and s != "user"` | 大小写未归一：`"USER"`/`"User"` 实测 **True（放行）**。上一轮 F-06 建议「.strip() + 大小写归一」，本次只做 strip；任务书 §12 也只承诺 strip，故**符合本次范围**（复验范围 6 的 4 类均正确），登记为残留。建议 `s.lower() != "user"` | 实测 `[('USER', True), ("user", False)]`；`version_lock.py:44-45`；`tests/test_w3_version_lock.py:14-25`（无大小写用例） |
| **R-02** | 低（**本次新引入**） | `spike_w3/version_lock.py:44` | `str(approved_by)` 对任意非 None 对象转字符串 | 相比上一版 `bool(approved_by) and approved_by != "user"`，**非 str 输入被放宽**：实测 `check_approved(0) → True`（`str(0)="0"` 非空且 ≠ "user"），而旧版 `bool(0)=False` 拒。函数签名也去掉了 `: str` 注解。argparse 实际只传 str/None，生产路径不受影响，但属类型防护回归。建议 `if not isinstance(approved_by, str): return False` | 实测 `[(0, True)]`；`version_lock.py:36,44`；对照上一轮报告所记旧实现 `bool(approved_by) and approved_by != "user"` |
| **R-03** | 低（测试未同步） | `tests/test_w3_version_lock.py:14-25` | 仍 3 个测试（`user`/空/None/真实批准人） | F-06 新增的 `.strip()` 分支（`""`/`"  "`/`" user "`/None 短路）**无任何测试覆盖**；测试文件未随实现修订。建议补 2 例空白/带空格 `"user"` 用例 | `test_w3_version_lock.py:1-25`（完整文件，25 行）；`version_lock.py:42-45` |
| **R-04** | 低（测试自我描述过期） | `tests/test_w4_learn_v2.py:103,110-111` | docstring「覆盖 **7 张** DROP+CREATE v2 表」、`for t in (...)` 断言集 7 张 | 治理清单已改 **8 张**（含 `v2_learner_meta`），该旧接线契约测试仍描述并断言 7 张。虽不失败（7 张表名仍在源码中），但自我描述与事实不符，且未把 `v2_learner_meta` 纳入断言集。建议同步为 8 张 | `test_w4_learn_v2.py:103,110-111`；`01_learn_v2.py:542-543,604-605`（8 表） |
| **R-05** | 低（测试强度残留） | `tests/test_w4_learn_takt.py:264-287`、`tests/test_w4_learn_v2.py:119-128` | 集合相等测试只比「`governed` 定义 / before 元组」vs DDL DROP 集合 | **不验证** ① before 循环真在 DDL 之前（执行顺序）；② **after 循环也遍历同一批表**（当前 W1 `:1100`、W2 `:604` 确实同批 ✓，但若有人把 after 改回硬编码旧清单，测试仍通过）；③ 拒跑时零 DDL。相比上一轮纯字符串断言已实质改进，登记为残留 | `test_w4_learn_takt.py:270-287`；`test_w4_learn_v2.py:123-128`；对照 `01_learn_takt.py:1020,1100`、`01_learn_v2.py:542,604` |
| **R-06** | 低（F-03 次生，任务书明示接受） | `spike_w1/01_learn_takt.py:994` + `:876,920` | `--reason` 默认值改中性后，`--only-loop` 不传 `--reason` 时日志「理由」列 = 「W1 学习器重训（默认；须含/事后补记…）」 | 该路径 `run_loop_only` 仍用 `a.reason`(`:876,920`)，默认 reason **不再说明环内表按 eff 键重学动作**，语义退化。任务书 §3 明示「默认值变了但可传 --reason 覆盖」→ 可接受，但建议 `--only-loop` 用独立默认 reason 或 help 注明 | `01_learn_takt.py:994,876,920`；`run_loop_only:828-927` |
| **R-07** | 低（W2 reason 未同步） | `spike_w2/01_learn_v2.py:521` | `--reason` 默认 `"w2 全量重训（v2 六表 + expected_delay）"` | 与实际 **8 张** DROP+CREATE（含 `v2_learner_meta`）略有出入；且未像 W1 那样加入基线失效范围字样。不过 F-05 的 `[V3]` 打印(`:610`)已覆盖引导，影响很小 | `01_learn_v2.py:521,542-543,610`；对照 `01_learn_takt.py:994-995` |
| **R-08** | 说明（非失败） | 任务书 §15 / 本仓库 `docs/`、`scratch/` | F-08「登记为单独后续工单，本次不修」 | 本仓库 `docs/`、`scratch/` **未见 F-08 登记条目**（仅任务书 §15 提及）；BM Task Board（前缀 `paint-dss:`）属外部系统，本次只读复验**未核实**该登记是否存在。代码侧「本次不修」符合任务书（`:1003-1004` 早于 F3 闸、`run_loop_only` 仅打印批准人 `:851`、无 `check_approved`）✓。建议关账时确认 BM 登记 | `scratch/herdr_brief_f3_reverify.md:15`；`01_learn_takt.py:851,1003-1004`；grep `docs/`+`scratch/` 无 F-08 条目 |

---

## 四、核实通过项（留痕）

1. **F-01**：`governed` 默认 4 表、`--include-loop` 6 表；before(`:1020`) 在 `DDL`+`DDL_LOOP`(`:1031-1032`) **之前**；after(`:1100`) 同批；独立复算 DDL DROP 集合 == governed 集合（4/6 全等）✓
2. **F-02**：W2 before(`:542`)/after(`:604`) 均 8 表含 `v2_learner_meta`；before 在 DDL(`:552`) 前；独立复算 W2 DDL DROP 8 表 == 治理 8 表 ✓
3. **F-03**：`--reason`(`:994`) 中性、`--approved-by` help(`:997`) 中性；`--only-loop` 仍用 `a.reason` 且可 `--reason` 覆盖 ✓
4. **F-04**：3 个集合相等测试（非字符串包含），独立反证漏表差集非空 ⇒ 必 FAIL；`pytest -v` 三测试 PASSED、三文件 `36 passed`、全量 +3 ✓
5. **F-05**：W1 `:1105` / W2 `:610` 均打印 `[V3] 请补登记 …『基线失效记录』` ✓
6. **F-06**：None/`""`/`"  "`/`"user"`/`" user "` 全拒，真实批准人放行（内存实测）✓ 满足复验范围 6 的 4 类
7. **F-07**：`AGENTS.md:81`、`README.md:90,92` 补 `--approved-by <批准人>` + F3 说明 ✓
8. **F-09**：`retrain_protocol.md:31,32,48` 翻「vlock 已接线（F3，2026-11-09）」；表格顺带落地 F6/F7 订正 ✓
9. **回归**：全量 `842 passed / 1 failed`（唯一 `test_db_smoke.py:48` 数据快照过期，与 F3 无关）；`--only-loop` 不受影响；W2 sanity/report 正常；autocommit=True 保证 after 指纹读新值、close 不回滚 ✓
10. **F-08**：按任务书本次不修，代码侧未扩大缺口 ✓（登记落点见 R-08）

---

## 五、建议（不代写，供关账前顺手处理）

1. **R-02（唯一新引入，建议修）**：`check_approved` 增加 `if not isinstance(approved_by, str): return False`，恢复对非 str 输入的拒绝。
2. **R-01**：`s.lower() != "user"` 归一大小写；同步 `run_2d_learn_pipeline.py:257` 参照闸以免分叉。
3. **R-03**：`tests/test_w3_version_lock.py` 补 `"  "`、`" user "`、非 str 三例。
4. **R-04**：`test_v2_full_path_vlock_governance_wired` docstring/断言集 7 → 8 张。
5. **R-05**：补一个行为测试（mock conn 记录调用序列）守护 before 顺序与 after 同批。
6. **R-06/R-07**：W1 `--only-loop` 独立默认 reason；W2 `--reason` 默认改 8 表口径 + 基线失效范围字样。
7. **R-08**：确认 F-08 已在 BM Task Board（`paint-dss:` 前缀）登记为后续工单。

> 以上均为低危，不改变「F3 修订到位、可关账」的判定；若主 agent 选择不在本波处理，建议按 AGENTS.md 登记为后续工单而非静默略过。

---

## 六、只读声明

本复验为**只读复验**：未修改任何被审源码、测试、文档或配置；仅 `Read`/`Grep`/只读 `git log|status` + `pytest`（测试为 SELECT / 纯内存 FakeConn，不写被审文件；pytest 缓存为工具副产物）+ 3 次内存只读 `python -c` 实验（集合复算、`check_approved` 行为、漏表反证，均不落盘）。本报告为本 agent 自身工作产物，按任务书指定路径写出。按 AGENTS.md「审核/复核类 agent 只读原则」，残留项由主 agent 处理后交复验。

*复验完毕。*
