# Domain Docs

工程技能探索代码库时如何消费本仓库的域文档。

## Before exploring, read these

- 仓库根部的 **`GLOSSARY.md`**（不存在则静默跳过，不预建、不提示；
  由 `/domain-modeling` 在术语/决策真正落定时懒创建）
- **架构/代码决策（ADR）**：本仓库不建 `docs/adr/`（见 AGENTS.md 分工硬边界）；决策存于 BM 线程笔记，任务涉及时按 BM 协议查询

## 本仓库的分工硬边界（2026-10-11 拍板）

- 代码命名词汇（黑话/术语，如「死车」「盲窗」）→ 仓库 `GLOSSARY.md`；
  不收结构/职责/运行路径（归 OpenWiki），不收参数定义
- 业务口径 / 决策理由 / 演进历史 → BM 线程笔记（唯一事实源）；`README.md` 口径表是其快照
- 一切架构/代码决策（含 Matt 技能拟创建的 ADR）→ BM 线程笔记；本仓库不建 `docs/adr/`
- `DSS_*` 参数：值与机制 → OpenWiki；含义与拍板理由 → BM；GLOSSARY 不收
- 冲突优先级遵循 AGENTS.md：代码 > BM 笔记 > README > OpenWiki

## Use the glossary's vocabulary

输出中涉及领域概念（issue 标题、重构提案、假设、测试名）时，
用 `GLOSSARY.md` 里的术语，不漂移到同义词。
需要的概念不在 glossary 里 = 信号：要么在用项目不存在的语言（重新考虑），
要么是真实缺口（交给 `/domain-modeling`）。

## Flag ADR conflicts

输出与现有 ADR 矛盾时显式标出，不静默覆盖：

> _与 ADR-XXXX（……）矛盾，但值得重开，因为……_
