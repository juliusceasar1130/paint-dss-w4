# Issue tracker: Basic Memory Task Board

本仓库的工单/spec 不是仓库文件，而是 Basic Memory 项目 `basic-memory`
（F:\basic-memory）里的任务笔记。

## Conventions

- 任务笔记前缀：`paint-dss:`（AGENTS.md 约定）
- 写入通道：BM MCP 工具（本仓库 `.mcp.json` 已注册的 `basic-memory` server）：
  `write_note` / `search_notes` / `read_note`。MCP 不可用时降级 CLI
  `bm tool <verb>`（中文需 `PYTHONUTF8=1`）。
- **裸文件直写永远禁止**（AGENTS.md 硬边界）
- 任务结构遵循 `memory-tasks` 技能：`type: Task`，
  status 枚举 active/blocked/done/abandoned，steps / current_step / context
- 设计决策 / 口径 / 发现 → 线程笔记（不是 Task Board）：
  `basic-memory/projects/paint-dss/涂装车间-dss-方案设计与开发路线`
- 每次 BM 调用显式传 `project: "basic-memory"`

## When a skill says "publish to the issue tracker"

用 `write_note` 建一条 `paint-dss:` 前缀的任务笔记（遵循 memory-tasks Task schema）。

## When a skill says "fetch the relevant ticket"

`search_notes` 按 `paint-dss:` 前缀搜，再 `read_note` 读全文。
用户通常直接给任务标题或 BM 笔记 URL。

## Blocking / 依赖

BM 无原生 blocking 链接，依赖记在任务的 `blockers` 字段，
列出所依赖的任务标题。
