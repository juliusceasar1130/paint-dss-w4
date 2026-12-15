# PSIS 工艺模型编辑器 PLC 显示名实现复审

2026-12-14 · [审核 brief](psis-工艺模型编辑器-E4-审核brief_pi_20261214.md) · [PLC 显示附录](PSIS_Process_Model_Editor_E4_Spec.md) · [总体规格](PSIS_Process_Model_Editor_Spec_V0.2.md)

**建议整改后提交。** 显示注释的总体方向与需求一致。源表刷新、工件使用和缺名回退仍有可复现的缺陷。

## 审核发现

| 优先级 | 位置 | 复现与期望 |
| --- | --- | --- |
| P2 | `PSIS/scripts/extract_plc_names.py:93–111` | 交叉表姓名不一致时先覆盖 `--out`，最后才退出 1。脱敏样例证实刷新失败也会替换既有有效工件，运行中按请求读取该工件的编辑器随即使用新内容。应先完成阻断校验，失败保留旧工件，成功后原子替换。 |
| P2 | `PSIS/scripts/extract_plc_names.py:54–69,96` | 要求使用 `durr` 时，工作簿缺该 sheet 或列头变化，均退出 0 并把 `durr` 填入 `cross_check_sheet`。证据字段会宣称实际未完成的交叉校验。显式传空值时可以跳过，其他情况应核对 sheet、必要列及覆盖，并按实际结果记录。 |
| P2 | `PSIS/ui/topology_editor/src/plc.ts:3–5` | E1 接受非空白 PLC 字符串。已配置有效注释表但未收录的码 `constructor`、`toString` 等查到 JavaScript 对象的继承值，调用 `.trim()` 抛错。独立 Chromium 使用合成设备数据复现整个编辑器白屏。应只读自有字符串值，所有缺名码应回退原码。 |
| P3 | `PSIS/scripts/extract_plc_names.py:44–53` | 对照表增加备注列就因整行拆包异常退出。重复码的第二行为空名时只给空名提示，仍退出 0。建议识别必需列并独立追踪已见码，让多余列和空名按清晰规则处理。 |
| P3 | 审核 brief §2、§4 | `ui/topology_editor/static/` 在本工作区不存在，现行 Vite 只写入 `src/psis/topology_editor/static/`，后者及 `data/` 实测被 Git 忽略。命令块切入前端目录后继续用 `scripts/…`，应先回到 `PSIS/` 再提取。 |

## 需求对齐与证据

- PLC 名称只用于设备筛选下拉的显示标签和详情 chip 提示。筛选值、缓存标签、滚床行、对账、草稿、映射与冻结导出仍用原 PLC 码。运行时仅按可选参数读取 JSON。新增 GET 端点受原回环中间件约束，U01 将新增路由纳入路由全集。
- 独立从当前 Excel 重提到 `PSIS/outputs/e4-plc-main-repro/`。重建映射 46 条，与本机已有映射相同。L3F30、L3F31 无名称，10 个名称码在现配中无配置点。原工件摘要保持相同。脱敏反例工作簿及结果文件同目录留证。
- Python 离线回归 141 通过，真实 PG 冒烟默认跳过。TypeScript 类型检查、23 项 Vitest、E1／OpenAPI 契约比对、Vite 隔离生产构建和差异空白检查通过。Vite 仍有既有包体和 React 编译指令提示。现有 P01 覆盖 200、404、503，成功回执只核了 `source.sheet`。独立请求确认五项来源字段原样透出，允许 `cross_check_sheet=null`。负数或不匹配的 `row_count` 仍返回 200，附录可明确完整性规则后补测。
- 独立接口验证错误 Host 和写请求错误 Origin 均返回 403，同源 POST 返回 405。更换显示名后草稿、映射、摘要及对账结果一致，发布和下载保留原有字段。独立 Chromium 验证正常映射、缺名、空名、404、503 与连接失败的显示和回退，筛选请求仍携原码，工艺标签保持原值。追加原型同名的未映射 PLC 合成负例后复现白屏。证据位于 `PSIS/outputs/e4-plc-independent/ui-result.txt`。
- 受审改动与 E3 已有未提交内容共用工作树。核查依据为 brief §2 的新增文件和相关 diff 片段，提交时应按片段保留这一范围。Vite 隔离产物写入 `PSIS/outputs/e4-plc-main-build/`。8766 实测服务仍返回 E3 前端 `index-BkMhmPxE.js`，且 OpenAPI 无 PLC 名称端点。源码默认构建目录已有 `index-C7PqVTcV.js`，运行实例与源码构建目录是不同位置。
- 截至本次审核，Basic Memory 任务仍在 E3，A10 待用户实操验收。PLC 显示名附录只覆盖可选显示功能。正式 E4 仍按总体规格 §7 逐区核图、确认归属与许可。本次审核仅归档报告，保留正在试用的服务和业务数据。
