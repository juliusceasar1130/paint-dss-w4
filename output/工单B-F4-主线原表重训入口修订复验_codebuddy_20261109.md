# 工单B — F4 主线原表重训入口修订后复验 — 复验报告（codebuddy，二轮）

> **复验任务书**：`scratch/herdr_brief_f4_reverify.md`
> **前序**：`output/工单B-F4-主线原表重训入口复审_codebuddy_20261109.md`（F4-01~F4-08）
> **被审修订**：工作区未提交改动（HEAD `85e443b` 之后）— `spike_w3/run_mainline_retrain.py`、`spike_w3/run_2d_learn_pipeline.py`、`spike_w3/version_lock.py`、`tests/test_w3_mainline_retrain.py`、`docs/retrain_protocol.md`
> **复审角色**：codebuddy（只读复验）｜**日期**：2026-11-09
> **复验范围**：任务书 5 项（F4-01/02 包装与 -u、F4-03 §7、F4-04 2D 闸、F4-05~08 四项小修、回归）
> **红线遵守**：未修改任何被审文件与项目源码；结论均自行读代码 + 跑只读测试/内存实验核实，未复制主 agent 结论。本轮**未观察到并发改动**（起点即终态）。

---

## 一、复验结论

**通过（8 项修订全部到位；可进入关账）。** 另登记 **1 项新引入低危缺陷**（R-01：F4-08 占位符全量替换）与 **2 项低危残留**（R-02 测试覆盖、R-03 docstring 示例），均不阻断。

| 修订 | 判定 | 独立核实要点 |
|:--|:--|:--|
| F4-01 子步骤 conda run 包装 | **到位** | 三步均 `["conda","run","--no-capture-output","-n","paint-dss","python","-u"]`；真实 dry-run 输出与嵌套 `conda run` 实测 rc=0 |
| F4-02 `-u` unbuffered | **到位** | 三步均带 `-u`，且 `--no-capture-output` 使输出直泄不缓冲；新增测试断言 |
| F4-03 §7 收敛 5 步 | **到位** | 5 步、删除重复 2D 重训、2D-only 指向 §2 |
| F4-04 2D 闸统一 check_approved | **到位** | `:257` 实改；7 种非法批准人全部在**连库前**拒跑；63 个 2D 测试全过 |
| F4-05 §4 日期粒度说明 | **到位** | `:110` 补「无实际前视」说明 |
| F4-06 跨代不一致告警 | **到位** | `:114-115` 打印 `[WARN]` + 恢复指引 |
| F4-07 §2 dry-run 需连库 | **到位** | `:69` 注明只读连库、不覆盖表 |
| F4-08 dry-run 占位符 | **到位（附带 R-01）** | 实测输出 `--approved-by <批准人>`；但替换逻辑全量匹配，见 R-01 |

**5 项复验范围判定**：1 ✓ / 2 ✓ / 3 ✓ / 4 ✓ / 5 ✓（851 passed，唯一失败为既有 db_smoke）。

---

## 二、逐项复验

### 1. F4-01 / F4-02 复验（conda run 包装 + -u）

**到位，且实测可执行。**
- `build_steps`（`run_mainline_retrain.py:64`）：`py = ["conda", "run", "--no-capture-output", "-n", "paint-dss", "python", "-u"]`，三步命令（`:69`/`:72`/`:76`）全部 `py + [...]` → 无遗漏、无混用 `sys.executable` ✓。
- **`--no-capture-output -n paint-dss` 正确**（`:64`）：`-n` 指定环境；`--no-capture-output` 让子进程 stdout 直泄到父 stdout，与 `-u` 配合才真正解决 P29（若 conda run 默认捕获，则缓冲到结束才输出）。
- **真实 dry-run 实测输出**（`python spike_w3/run_mainline_retrain.py --dry-run`）：
  ```
  [window] 7 周滚动窗：2026-09-14 → 2026-11-02（最新数据 2026-11-02 16:35）
  [dry-run] 步骤1（W1 主线原表）：conda run --no-capture-output -n paint-dss python -u spike_w1/01_learn_takt.py --win-start ... --approved-by <批准人> ...
  [dry-run] 步骤2（W2 主线原表）：conda run ... python -u spike_w2/01_learn_v2.py --learn-start ... --approved-by <批准人> ...
  [dry-run] 步骤3（2D 派生表）：  conda run ... python -u spike_w3/run_2d_learn_pipeline.py --win-start ... --stab-start 2026-08-10 --stab-end 2026-11-02 --approved-by <批准人> ...
  ```
  三步均显示 conda run + `-u` + 占位符 + 12 周 stab 窗 ✓。
- **嵌套 conda run 可执行性**（P01 修复是否真能落地，只读验证）：在 `conda run -n paint-dss python` 内 `shutil.which("conda")` → `D:\000_software_install\miniconda3\Scripts\conda.EXE` ✓；再实际 `subprocess.run(["conda","run","--no-capture-output","-n","paint-dss","python","-u","-c","print(42)"])` → **rc=0, out=42** ✓。即父脚本按 §2 经 conda run 启动时，子步骤的 conda run 包装能解析并执行。
- 新增测试 `test_build_steps_uses_conda_run_and_unbuffered`（`tests/test_w3_mainline_retrain.py:65-71`）断言 `s[0]=="conda"`、`--no-capture-output`/`-n`/`paint-dss`/`-u`，实测 PASSED ✓；`order` 测试改子串匹配（`:59-62`）与路径前缀兼容 ✓。

### 2. F4-03 复验（§7 收敛 5 步）

**到位。** `docs/retrain_protocol.md:144-153`：
```
1. 查最新数据日期。
2. 跑入口 run_mainline_retrain.py --approved-by <批准人>（内部：7 周滚动窗 + W1→W2→2D、2D 已含在第 3 步）。
3. 验证（§6）。
4. 登记 learn_version_log.md。
5. 上线。
> 只重训 2D 表（不碰原表）的场景用 §2 的 2D 单独入口 run_2d_learn_pipeline.py。
```
→ 原步骤 3「算 2D 滚动窗」/4「跑 run_2d_learn_pipeline.py」已删除，与入口脚本第 3 步不再重复 ✓；2D-only 场景仅指向 §2（`:153`）✓。§2 `:72-78` 保留 2D 单独入口及 `--stab-start/--stab-end` 参数 ✓，与脚本一致。

### 3. F4-04 复验（2D 闸改用 check_approved）

**到位，且行为经直接验证。**
- `run_2d_learn_pipeline.py:257`：`if not vlock.check_approved(approved_by):` → 替代原内联 `== "user"` ✓；`vlock` 已在 `:36` 导入，实测 `p.vlock is version_lock` 为 True。
- **单独跑 2D 时的拒绝行为**（内存实验：`patch.object(p.common,"connect", boom)` 使任何连库尝试抛错，再调 `run_pipeline`；只读、不写表）：
  ```
  "USER"→1, " user "→1, 0→1, None→1, "user"→1, ""→1, []→1   （全部 [gate] FAIL 且未触库）
  "julius(20261109)"→ True（放行）
  ```
  → 大小写/空白/非 str 全部在 `:257` 拒跑、`return 1` 先于 `:260 conn = common.connect()` ✓，正是 F4-04 目标。
- `version_lock.check_approved`（`:36-46`）已含 `isinstance(str)` 拒非 str + `.strip().lower()` 归一，实测 8 种输入行为正确 ✓。
- **回归**：`tests/test_w4_2d_gate.py` **63 passed**（`:691-694` 仅检查 `run_pipeline` 签名含 `segmented`，不受闸改动影响）；全量无新增失败 ✓。

### 4. F4-05 / F4-06 / F4-07 / F4-08 复验

- **F4-05 ✓**：`retrain_protocol.md:110` 补「窗按日期粒度传 `%Y-%m-%d`，下游补 `00:00:00~23:59:59`…该时段无数据，不构成实际前视泄漏」；§4 示例 `:104-105` 保持「7 周（49 天）→2026-10-27」「12 周（84 天）→2026-09-22」（上轮已复核算术正确）✓。
- **F4-06 ✓**：`run_mainline_retrain.py:111-116`，任一步 rc≠0 时 `return rc` 并打印 `[WARN] 现网可能处于跨代不一致（已跑步骤已覆盖、未跑仍旧代）` + 恢复指引（重跑入口 / 回滚 F3 `_bak_<tag>` 快照）✓。
- **F4-07 ✓**：`retrain_protocol.md:69` 注明「dry-run 需只读连库（查 max DATE_EVT 算窗，不覆盖表）」✓；与 `run_mainline_retrain.py:96-98` 的实际行为一致。
- **F4-08 ✓（附带 R-01）**：`:105-107` dry-run 打印时以占位符替换批准人，实测输出 `--approved-by <批准人>` ✓，默认 `"user"` 不再出现在打印命令中。

### 5. 回归复验

- **全量**：`851 passed, 1 failed in 20.43s`。唯一失败 `tests/test_db_smoke.py:48` —— 硬编码 2026-10-18 存量快照 `{"0":5764124,...}` vs 续更后 `{'0':6266432,'1':552701,'2':296458,'-':5290}` → **数据快照过期，与 F4 修订无关** ✓ 符合任务书「除既有 db_smoke 硬编码快照失败」。
- **F4 文件**：`7 passed`（较上轮 6 例 +1 = 新增 `test_build_steps_uses_conda_run_and_unbuffered`）✓。
- **2D 编排器**：`tests/test_w4_2d_gate.py` 63 passed ✓（专门回应任务书范围 5）。
- **真实 dry-run**：`rc=0`、只读 SELECT max DATE_EVT、无写操作 ✓。

---

## 三、残留 / 新引入发现清单（位置 + 正确值 + 证据）

| 编号 | 级别 | 位置 | 现状 | 正确值 / 事实 | 证据 |
|:--|:--|:--|:--|:--|:--|
| **R-01** | **低（本次新引入）** | `spike_w3/run_mainline_retrain.py:106` | `disp = ["<批准人>" if c == a.approved_by else c for c in cmd]` | 占位符是**全量等值替换**：凡与 `approved_by` 相等的命令元素**都**被替换，不止 `--approved-by` 后的值。若批准人字符串恰等于命令中其它 token（`python`/`conda`/`-u`/`paint-dss`/`--no-capture-output`/某窗口日期/`reason`），这些 token 也被遮成 `<批准人>`，打印命令失真。实测 `approved_by="python"` → `disp.count("<批准人>")==2`（conda wrapper 的 `python` token + 批准人值本身均被替换）。**影响有限**：仅 dry-run 显示（`:107` 的 print），不影响 `subprocess.run(cmd)` 实跑（`:110` 用原始 `cmd`）；触发需批准人字面等于命令 token，实际少见。建议改为按 `--approved-by` 后一位索引替换，或用 `cmd.index("--approved-by")+1` 定点 | 内存实测（approver=`python`）：`count=2`、被替换 token `['python','python']`；`run_mainline_retrain.py:64,69-78,104-110` |
| **R-02** | 低（测试覆盖） | `tests/test_w3_mainline_retrain.py:1-113`（7 例） | 无断言覆盖 F4-06 跨代告警、F4-08 占位符、rc≠0 中止行为 | 三项新增行为仅有源码实现、无测试守护；grep `WARN|跨代|占位符|批准人|subprocess.run` 在该测试文件**零命中**。另 `test_build_steps_uses_conda_run_and_unbuffered` 只静态断言命令元素，未验证 `subprocess.run` 实际调用形态（cwd=`ROOT`）与失败中止。建议补 2 例（mock `subprocess.run` 断言 rc≠0 不发后续调用 + `[WARN]` 输出；dry-run 输出断言含 `<批准人>`） | `tests/test_w3_mainline_retrain.py` 全文；`run_mainline_retrain.py:110-116`；任务书 §8 仅补 conda run/-u 断言 |
| **R-03** | 低（文档示例） | `spike_w3/run_mainline_retrain.py:16-17` | docstring 用法示例 `conda run --no-capture-output -n paint-dss python spike_w3/run_mainline_retrain.py ...`（**无 `-u`**） | 与 `retrain_protocol.md:65` 命令模板（含 `python -u`）不一致；按 docstring 裸跑、且输出重定向到日志时，父脚本仍可能命中 P29（子步骤已有 `-u`，但父脚本 print 缓冲）。建议 docstring 示例补 `-u` 与 §2 对齐 | `run_mainline_retrain.py:16-17`；`retrain_protocol.md:65,70`；`PITFALLS.md:50`（P29） |

---

## 四、核实通过项（留痕）

1. **F4-01/F4-02**：三步命令全 `conda run --no-capture-output -n paint-dss python -u`，真实 dry-run 输出一致；`shutil.which("conda")` 在嵌套场景解析到 `conda.EXE`，嵌套 conda run 实测 `rc=0/out=42` ✓
2. **F4-03**：§7 五步、无重复 2D 重训、2D-only 指向 §2；§2 单独入口参数与脚本一致 ✓
3. **F4-04**：`:257` 实改 `vlock.check_approved`；7 种非法批准人在连库前拒跑（patch connect 抛错验证未触库）；`test_w4_2d_gate.py` 63 passed ✓
4. **F4-05/06/07/08**：§4 日期粒度说明、`:114-115` 跨代告警、§2 dry-run 只读连库说明、dry-run `<批准人>` 占位符实测输出 ✓
5. **窗口/顺序/参数/治理**（上轮通过项未被本次修订破坏）：49 天滚动 + `SET TIME ZONE` 双保险、12 周 `--stab-start/--stab-end`（实测 `2026-08-10~2026-11-02`）、W1→W2→2D、参数名与各 argparse 一致、入口闸 + 下游三闸双重保护、cwd=ROOT ✓
6. **回归**：全量 `851 passed / 1 failed`（唯一 db_smoke 数据快照过期）、F4 7 passed、2D gate 63 passed；真实 dry-run rc=0 且不写表 ✓

---

## 五、建议（不代写，供关账前顺手处理）

1. **R-01**：`disp` 改为按 `--approved-by` 索引定点替换，避免命令 token 碰撞（低危但属本次新引入，建议修）。
2. **R-02**：补 2 个行为测试（失败中止 + `[WARN]`、dry-run 占位符），并 mock `subprocess.run` 断言 `cwd=str(ROOT)`。
3. **R-03**：docstring `:16-17` 示例补 `python -u`，与 §2 对齐。

> 三项均低危，不改变「8 项修订到位、可关账」判定；若本波不处理，建议按 AGENTS.md 登记为后续工单而非静默略过。

---

## 六、只读声明

本复验为**只读复验**：未修改 `run_mainline_retrain.py`、`run_2d_learn_pipeline.py`、`version_lock.py`、任何测试、文档或配置；仅 `Read`/`Grep`/只读 `git status` + `pytest`（测试为 SELECT / 纯内存 FakeConn，不写被审文件；pytest 缓存为工具副产物）+ 只读内存实验（真实 `--dry-run` 仅 `SELECT max(DATE_EVT)`、嵌套 conda run 只读 `print(42)`、`patch connect` 阻断写库后的闸行为验证、占位符碰撞复算）。本报告为本 agent 自身工作产物，按任务书指定路径写出。按 AGENTS.md「审核/复核类 agent 只读原则」，残留项由主 agent 处理后交复验。

*复验完毕。*
