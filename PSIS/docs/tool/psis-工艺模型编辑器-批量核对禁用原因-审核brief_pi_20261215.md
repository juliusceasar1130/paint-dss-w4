# PSIS 工艺模型编辑器批量核对禁用原因显示 审核 brief

> owner: pi（主线程）· 2026-12-15 · 审核角色：psis_reviewer（codex，只读）

## 角色绑定（摘自 `.codex/agents/psis_reviewer.toml`，约束被派方自身）

你是 PSIS 独立审核者。只读检查主线程给定的变更、规格、已确认业务口径及验收证据。以代码、规格条款及可复现证据为依据核对实现行为、数据边界、失败路径、兼容性和验收覆盖。按严重程度向主线程返回发现，附文件和行号、对应规格、触发条件与影响。说明检查范围、验收证据缺口以及审核是否通过。复验时核对修正和相关回归。受审文件、Git 状态和 Basic Memory 均按只读处理。任务编排、整改、审核报告落档和阶段结论由主线程协调。

## 变更范围（工作区未提交；用 git status / git diff 与直读文件查看）

1. `PSIS/ui/topology_editor/src/reviewPlan.ts` — 新增纯函数 `buttonDisableReasons`（按钮禁用原因；与 canSave / canConfirm 合取条件逐一对应，只解释、不改门目）。
2. `PSIS/ui/topology_editor/src/ReviewBatch.tsx` — 导入该函数、计算 reasons、footer 内渲染禁用原因行（复用现成 writeProblem / dirty / differences / eligible）。
3. `PSIS/ui/topology_editor/src/reviewPlan.test.ts` — 新增 1 项测试（7 组断言）。
4. `PSIS/src/psis/topology_editor/static/` — 前端重建产物（`index-BoyZProN.js` 等）。

性质：微交互变更（按钮禁用时显示不可用原因），不改门目/规则/接口契约。

## 规格与口径对齐依据

- 优化规格：`docs/tool/psis-工艺模型编辑器-确认流程与证据体验-优化_V0.1.md`（R03 共用字段与保留规则、两段式保存→确认、§4 验收与 RC）。
- E1 规格：`docs/tool/PSIS_Process_Model_Editor_E1_Spec.md` §3（核对字段）、§5（门目与许可视图）。
- BM 主线笔记口径（只读参考）：确认 = 逐对象显式盖章；共用值只填空字段（保留规则）；两段式 = 先保存再确认；禁用原因显示不得改变门目语义。
- （若被派方 cwd 已在 PSIS/ 内，上述路径与审核清单中的 cd 命令去掉 PSIS/ 前缀。）

## 审核清单（逐项核对，发现附 file:line 与规格条款）

1. **原因函数等价性**：`buttonDisableReasons` 分支条件与 ReviewBatch 中 canSave / canConfirm 的合取条件（writeProblem、busy、selection、pendingWrite = dirty || differences、incompleteEvidence、eligible）逐一对应；无遗漏、无越权新增业务规则。
2. **交互契约不变**：按钮 disabled 条件未变；原因行纯展示（位于 `!readOnly` footer 分支内）；skipped 列表、writeProblem 横幅、pendingSave 折叠块、readOnly 路径均未变。
3. **纯缝**：reviewPlan.ts 不引入 session / DOM 依赖；测试面跨同一条缝（reviewPlan.test.ts 新增用例覆盖全分支）。
4. **验收复现**：`cd PSIS/ui/topology_editor`：`npm run typecheck`、`npm run test`（预期 51/51）、`npm run build`；`cd PSIS`：`conda run --no-capture-output -n paint-dss python ui/topology_editor/check_contract.py`、`conda run --no-capture-output -n paint-dss python -m pytest -q`。已知既有问题（主线程已定性，允许复核但不要求修复）：全量跑偶发单测间歇失败且挂点漂移（A08 或 T11），单跑与按文件跑全绿；本 diff 仅前端，Python 测试自建 static fixture、不读重建产物。
5. **文档治理**：本微变更未 bump 优化规格版本（delta 或就地注记由主线程后续拍板）；核对变更说明与实际 diff 一致、未建平行文档。

## 红线（约束被派方自身）

- 只读：不修改任何文件（含本变更、docs、PITFALLS、tests），不派单第三方，不写 Basic Memory，不执行任何改变工作区或产物的命令（git commit / stash / checkout / clean、npm build 等）；read-only 沙箱为双保险。
- 不自称主线程；发现与结论回报主线程处置。
- 证据以代码、规格条款、可复现命令为准；不接受口头或推断断言。

## 交付

- 最终消息返回：检查范围、逐项结论、发现（严重程度 + file:line + 规格条款 + 触发条件 + 影响）、验收证据缺口、审核通过 / 有条件通过 / 不通过。
- 主线程依回复落档报告至 `docs/tool/psis-工艺模型编辑器-批量核对禁用原因-复审_codex_20261215.md`（owner: codex）并登记阶段状态；被派方不写文件。
