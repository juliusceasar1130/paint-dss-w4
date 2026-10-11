# Domain Docs

工程技能探索代码库时如何消费本仓库的域文档。

## Before exploring, read these

- 仓库根部的 **`GLOSSARY.md`**（不存在则静默跳过，不预建、不提示；
  由 `/domain-modeling` 在术语/决策真正落定时懒创建）
- **`docs/adr/`**：读与你即将动工的领域相关的 ADR（同上，不存在则跳过）

## 本仓库的分工硬边界（2026-10-11 拍板）

- 代码层词汇（表名 / 列名 / 模块名 / 脚本名 / `DSS_*` 参数）→ 仓库 `GLOSSARY.md`
- 业务口径 / 决策理由 / 演进历史 → BM 线程笔记（唯一事实源）；
  `README.md` 口径表是其快照
- 代码结构决策 → `docs/adr/`；业务决策 → BM 线程笔记
- 冲突优先级遵循 AGENTS.md：代码 > BM 笔记 > README > OpenWiki

## Use the glossary's vocabulary

输出中涉及领域概念（issue 标题、重构提案、假设、测试名）时，
用 `GLOSSARY.md` 里的术语，不漂移到同义词。
需要的概念不在 glossary 里 = 信号：要么在用项目不存在的语言（重新考虑），
要么是真实缺口（交给 `/domain-modeling`）。

## Flag ADR conflicts

输出与现有 ADR 矛盾时显式标出，不静默覆盖：

> _与 ADR-XXXX（……）矛盾，但值得重开，因为……_
