# PSIS 工艺模型编辑器 PLC 显示名注释 —— 审核 brief（E3 Delta 窗口）

> 编号注：本 brief 旧名/旧标题曾含「E4」，为旧存档编号（与正式 E4 阶段编号撞号，总体规格 §7：
> 现场核图与修正）；2026-12-14 随附录改名一并纠正为「PLC 显示名」，旧名不留桩；
> `psis-工艺模型编辑器-E4-实现-复审_codex_20261214.md` 第 3 行对旧名的相对链接为历史断链（BM 兜底）。
> 本 brief 所审功能属 E3 Delta 窗口，见 `PSIS_Process_Model_Editor_E3-Delta_Spec_V0.1.md`。

> 派单用自包含任务书：需求源、修改内容、设计对齐清单、红线、证据位置、报告路径。
> 审核方只读；发现错误以「位置 + 正确值 + 证据」回报主 agent，不直改仓库文档/BM/本 brief。

## 0. 审核方角色与红线

- 角色：独立审核方（实现复审）。**只读**：不派单、不自居主 agent、不直改仓库既有文档 / `PITFALLS.md` / BM / 本 brief。
- 审核范围含**设计需求对齐**（§1 逐条对照实现），不止正确性审查。
- 报告写 `PSIS/docs/tool/psis-工艺模型编辑器-E4-实现-复审_<agent>_20261214.md`（命名规则同 E3 先例）。
- 工作区注意：仓库树在本功能之前已有一批未提交 E3 WIP 改动（`topology/review.py`、`storage.py`、
  `topology_editor/errors.py`、`ui/App.tsx`、`Canvas.tsx`、`graph.ts`、`session.ts`、`style.css`、
  `editor.test.ts`、`package*.json`、`tsconfig.json`、`vite.config.ts`、`ui/.gitignore`、`docs/README.md` 等）。
  本功能的文件集见 §2；审查 diff 时用 §2 路径限定 `git diff -- <paths>`，勿把 WIP 改动计入本功能。

## 1. 需求（源句与拍板）

用户源句（原样）：

1. 「`C:\Users\julius\Desktop\作息\PLC清单.xlsx` 的 sheet 对照表是 plc 的 name，为了方便显示，是否应该先提取，再映射到 psis 显示，请制定方案」
2. 「我的意思是 PSIS 中 PLC 是否在我提供的 excel 中能找到 name 用于注释？」
3. 「先完成提交。等到我确认后试试」（= 实施到可提交态；编辑器试跑待用户确认）

实测需求事实（审核可复核）：

- 对照表 sheet：2 列（PLC、name），46 条码→名，无重复码；与 durr sheet 中文列逐码交叉校验 0 不一致。
- deviceConfig.json（编辑器数据源）：38 个 PLC 段 / 2748 行滚床点；其中 L3F30、L3F31（黑顶线，102+49 行）
  在对照表与 durr 中**均无名**；对照表另有 10 码（L3F08/19/20/22/29/41–45）deviceConfig 无点、编辑器永不出现。
- 编辑器原先 PLC 码裸显（筛选下拉、chip），读图不直观。

拍板（主线程提议默认 + 用户令实施，未逐条复确认，审核可质疑任一条）：

1. 工件位置 `PSIS/data/plc_names.json`（local-only，见 §2 末）；
2. 显示范围最小面：PLC 筛选下拉 + 详情 chip；滚床行/对账视图不改；
3. chip 显原码·点数、名字进 `title` tooltip；下拉 option 显「码 · 组名」；
4. 流程轻路径：主线程起草 E4 附录 + 实现 + psis_reviewer 复审；
5. 缺口 L3F30/L3F31 回退显原码，工件不造占位名。

边界（设计硬约束）：

- 名字是**显示元数据**：PLC 码仍是草稿/映射/导出/对账的法定键（E1 digest 按码走）；名字不进 draft。
- 编辑器**运行时不读 xlsx**；xlsx 为业务侧原件、桌面路径、不入仓库。
- 不传 `--plc-names` = 零回归（端点 404、前端回退原码）。

## 2. 修改内容（本功能文件集）

新增：

| 文件 | 内容 |
|---|---|
| `PSIS/scripts/extract_plc_names.py` | 提取脚本（paint-dss 环境跑）：对照表→`data/plc_names.json`；内置 durr 中文列交叉校验、重复码/空名检查、对 deviceConfig 覆盖报告；退出码 0 可用 / 1 = 重复码或交叉校验不一致 |
| `PSIS/src/psis/topology_editor/plc_names.py` | 工件加载器：strict_json + 结构校验（names dict[str,str]、source provenance 四字段、cross_check_sheet 可空）；失败抛 TopologyError |
| `PSIS/ui/topology_editor/src/plc.ts` + `plc.test.ts` | 显示 helper `plcLabel`/`plcName`（有名=「码 · 名」，缺名/空名=原码）+ 回退单测 |
| `PSIS/docs/tool/PSIS_Process_Model_Editor_E3-Delta_Spec_V0.1.md` | E3 Delta 规格契约快照（背景/边界/契约/工件维护/验收；旧名 E4_Spec 已改名、不留桩） |

修改：

| 文件 | 内容 |
|---|---|
| `topology_editor/contracts.py` | +`PlcNamesSource`、`PlcNames`（Versioned）契约模型 |
| `topology_editor/service.py` | +`plc_names(source)`：未配置 404 `NOT_FOUND`；TopologyError→503 |
| `topology_editor/app.py` | `create_app(..., plc_names=None)`；+`GET /api/plc-names` 只读路由（loopback 中间件覆盖） |
| `topology_editor/__main__.py` | +可选 `--plc-names PATH`（只读，不传零回归） |
| `ui/topology_editor/check_contract.py` | API_TYPES +`PlcNames`；`--write` 重生成 TS |
| `ui/topology_editor/src/contracts.generated.ts` | 重生成产物（含 PlcNames/PlcNamesSource） |
| `ui/topology_editor/src/api.ts` | +`api.plcNames()` |
| `ui/topology_editor/src/DeviceBrowser.tsx` | 挂载按 token 拉映射（404/503/异常→null 静默回退）；筛选 option label=`plcLabel(...)`（value 仍码）；chip 加 `title={plcName(...)}` |
| `tests/test_topology_editor.py` | +`test_P01_plc_names_artifact_endpoint`（200 映射 / 503 损坏 / 404 未配置三态）；U01 路由全集断言加入 `/api/plc-names`（契约变更的守门点同步） |
| `PSIS/README.md` | 「本机工艺模型编辑器」节 + 可选参数/工件/刷新规程/回退口径 |

Local-only（.gitignore 覆盖，不入 commit，可重跑重建）：`PSIS/data/plc_names.json`（46 名，
extracted_at 2026-12-14，根 .gitignore `data/` 规则，与 deviceConfig.json 同等待遇）；
`src/psis/topology_editor/static/*`（Vite outDir 唯一写入点；`ui/topology_editor/static/`
不存在；被 `PSIS/.gitignore` static 忽略规则覆盖、local-only）。

## 3. 设计对齐清单（审核逐条核）

1. 零回归：不传 `--plc-names` 时端点 404、前端 `plcNames()` 失败回退 null、UI 显原码——核 `service.plc_names`、`DeviceBrowser` effect 错误分支、`plc.test.ts`。
2. 法定键不变：`plc_names` 数据流不触碰 draft/mappings/export/digest——核改动文件是否只读工件、只写 UI 态。
3. 回退矩阵：未配置(404) / 工件损坏(503) / 码缺名(L3F30/31) / 空名——四态均显原码——核 `plc_names.py` 校验分支 + `plc.ts` + test_P01 + plc.test.ts。
4. 粒度口径：组名只挂 PLC 码旁（筛选/chip），不替换 process_area 标签名——核 DeviceBrowser 改动面。
5. 工件 provenance 完整：source{file,sheet,cross_check_sheet,extracted_at,row_count} 经端点原样透出——核 contracts + test_P01 断言。
6. 提取脚本自检与退出码语义（0 可用 / 1 阻断）与 README/E3 Delta 规格描述一致——核 `extract_plc_names.py`。
7. U01 路由集断言更新属契约变更同步（非绕过）——核 `/api/plc-names` 确为新增合法路由、中间件 Host/Origin 约束覆盖它。
8. 范围 containment：§2 文件集之外无本功能改动；WIP 文件未被语义触碰——核 `git diff --stat` 与 §2 对照。
9. local-only 处置与 gitignore 规则一致（data/、static/），README/E3 Delta 规格表述与之一致。
10. 验收可复跑：§4 命令全绿。

## 4. 验收证据（审核可复跑）

```powershell
cd F:\000_dev\Python\workplace\paint-dss-w5-3\PSIS
conda run --no-capture-output -n paint-dss python -m pytest -q
conda run --no-capture-output -n paint-dss python ui/topology_editor/check_contract.py
conda run --no-capture-output -n paint-dss python scripts/extract_plc_names.py --xlsx "C:\Users\julius\Desktop\作息\PLC清单.xlsx"   # exit 0；覆盖报告 L3F30/31 缺名
cd ui/topology_editor ; npm run typecheck ; npm run test ; npm run build   # npm 命令须在前端目录内
```

工件样例：`PSIS/data/plc_names.json`；运行实例：127.0.0.1:8766（PID 28660，**改前启动的旧后端**，
static 磁盘已新 → 混合态下前端回退原码；完整功能需带 `--plc-names data\plc_names.json` 重启，待用户确认）。

## 5. 已知未决（审核可议）

- 五拍板未逐条复确认（§1）；
- 在跑实例混合态是否需立即重启试跑（用户未发话）；
- BM PSIS 主线笔记追加与关账登记待关账流程（未做）。

## 6. 整改记录（2026-12-14 codex 复审 → 主 agent）

复审报告 `psis-工艺模型编辑器-E4-实现-复审_codex_20261214.md`（结论：建议整改后提交），五项发现全整改：

- **P2-1 / P2-2 / P3-1** `extract_plc_names.py` 重写：阻断校验（重复码、跨 sheet 名不一致、交叉核验
  sheet/列/覆盖不可跑、源表缺 PLC+name 列名）**前置于写入**；失败 exit 1 且**旧工件保留**；成功才
  temp+`os.replace` 原子替换。按列索引拆包（多余列忽略）；空名 skip+warn（非阻断）、重复码带名阻断。
  交叉核验真跑过（sheet 在、码/中文列在、共享码 ≥1）才在 provenance 记 `cross_check_sheet`；显式
  `--cross-check ''` 跳过记 null。
- **P2-3** `plc.ts`：自有属性查表（`Object.prototype.hasOwnProperty.call`）防 `constructor`/`toString`
  等命中原型继承值 `.trim()` 抛错白屏；`plc.test.ts` 加 5 码反例。
- **P3-2** README / 本 brief cwd 与 static 位置修正（npm 命令限前端目录、extract 命令回 `PSIS/`；
  static 唯一写入点 `src/psis/topology_editor/static/`）；E4 附录补完整性规则（`row_count == len(names)`，
  否则 503）与交叉核验策略。
- 复审附加建议（row_count 完整性）一并落：loader 503 + test_P01 负例与 `cross_check_sheet=null` 例。

复跑门（2026-12-14）：extract exit 0（46 名、原子写、durr 交叉通过）；pytest **141 passed, 1 skipped**；
`check_contract.py` 通过；`npm run typecheck` / vitest **24** / `npm run build` 全绿（新 static 在磁盘，
8767 实例刷新即生效）。8767 未重启（保用户试跑会话；其后端 loader 为整改前版本，row_count 完整性
检查下次重启生效）。