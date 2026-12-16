# Domain Docs

工程技能探索代码库时如何消费本仓库的域文档。

## Before exploring, read these

- **双项目词汇路由**（2026-12-16 拍板，按业务领域直查对应词汇表，不另建顶层映射文件）：
  - 预测、预警、实时状态检测（paint-dss）→ 仓库根 **`GLOSSARY.md`**
  - 工艺建模、排产、优化求解（PSIS）→ **`PSIS/GLOSSARY.md`**
  - 跨项目引用：由原属项目词汇表维护定义，使用方仅作引用
- **架构/代码决策（ADR）**：本仓库不建 `docs/adr/`（见 AGENTS.md 分工硬边界）；决策存于 BM 笔记（DSS 写线程笔记，PSIS 写方案主线），任务涉及时按 BM 协议查询

## 本仓库的分工硬边界（2026-10-11 拍板）

- 代码命名词汇（黑话/术语，如「死车」「盲窗」「基准工况」）→ 对应项目的 `GLOSSARY.md`（DSS 根表 / `PSIS/GLOSSARY.md`）；
  不收结构/职责/运行路径（归 OpenWiki），不收参数定义
- 业务口径 / 决策理由 / 演进历史 → 对应 BM 笔记（唯一事实源）；`README.md` 口径表是其快照
- 术语变更同步（2026-12-16 立）：已收录术语发生定义、适用范围或正式名称变化时，随 BM 口径变更或阶段关账自检同步核对对应 `GLOSSARY.md`、现行 SPEC、代码字段及 UI 文案（历史归档保留原始记录）；术语替换后须同步核对业务对象层级、时间范围及计算聚合口径，防止字面统一引发业务语义漂移
- 一切架构/代码决策（含 Matt 技能拟创建的 ADR）→ BM 笔记；本仓库不建 `docs/adr/`
- `DSS_*` 参数：值与机制 → OpenWiki；含义与拍板理由 → BM；GLOSSARY 不收
- 冲突优先级遵循 AGENTS.md：代码 > BM 笔记 > GLOSSARY > README / PITFALLS 快照 > OpenWiki

## Use the glossary's vocabulary

输出中涉及领域概念（issue 标题、重构提案、假设、测试名）时，
用 `GLOSSARY.md` 里的术语，不漂移到同义词。
需要的概念不在 glossary 里 = 信号：要么在用项目不存在的语言（重新考虑），
要么是真实缺口（交给 `/domain-modeling`）。

## Flag ADR conflicts

输出与现有 ADR 矛盾时显式标出，不静默覆盖：

> _与 ADR-XXXX（……）矛盾，但值得重开，因为……_
