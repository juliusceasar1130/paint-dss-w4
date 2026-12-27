# PSIS 子项目指引

本文件适用于 `PSIS/`，与[仓库根指引](../AGENTS.md)配合使用。PSIS 负责车间排产。复用 DSS 的站点、数据或算法前，先核对两边的业务口径。

## 按任务查资料

- **开发与测试**读[项目 README](README.md)。常规开发和验收使用离线样例及离线测试。真实 PG 只读验收按任务约定单独执行。运行缓存查询 CLI 前确认数据来源，当前 CLI 会直接连接 PostgreSQL。
- **总体方案、工艺、排产和缓存**从[文档索引](docs/README.md)进入，按主题选取标为`现行`的规格。历史过站轨迹用于复核流向，排产可用路线以已确认的基准工况、运行模式和放行规则为准。
- **专有术语与撞词消歧**查[命名词汇表](GLOSSARY.md)（覆盖设计、开发、测试、复审）。跨项目术语由原属项目词汇表维护定义，PSIS 仅作引用。
- **设计决策、开放问题和任务状态**查 Basic Memory 中的 PSIS 方案主线 `Projects/PSIS/PSIS-油漆车间智能排产系统-方案主线.md` 和 `psis:` 任务卡。项目范围为 `basic-memory`，按[仓库根指引](../AGENTS.md)的 Basic Memory 流程读取或记录。

## 任务接续与交接

新会话恢复 PSIS 工作时，按场景走最短路径（纯工程操作直达 [项目 README](README.md)，纯查规格直达 [文档索引](docs/README.md)，纯查术语直达 [词汇表](GLOSSARY.md)）：

1. **打开任务卡**：先按[仓库根指引](../AGENTS.md)执行 Basic Memory 协议（读 `Startup Router`，每次调用显式传 `project: "basic-memory"`）。已知精确任务名、路径或 permalink 时直接 `bm_read` 打开原卡，不必通读完整 `Task Board`；仅知简称、无标识或需找回已结案任务时用 `bm_search` 检索 `Tasks/` 下 `psis:` 任务（多卡匹配先按目标与阶段消歧，仍无法唯一确定时只向用户确认一次）。
2. **按需补上下文**：需核对业务口径或开放问题时检索 PSIS 方案主线；需新建、变更状态或关账任务时加载 `Task Instructions` 并遵循其关账与看板规则。
3. **核对现行规格与工作区**：从原卡指向的[文档索引](docs/README.md)主题入口读取`现行`规格（任务卡与静态入口不写死当前版本号）。涉及实现或验收时，执行 `git status --short --branch` 与 `git rev-parse --short HEAD`（按需 `git diff -- <路径>`）核对分支、基点与未提交改动。
4. **冲突与异常处置**：冲突优先级遵循[仓库根指引](../AGENTS.md)（代码 > BM 笔记 > GLOSSARY > README / PITFALLS 快照 > OpenWiki）。发现旧版本号指针且确认仅为路径漂移时，按索引现行入口继续并由主线程汇总修复（历史验收报告与变更记录保留原版引用）；关键来源不可读时按规则降级（MCP → CLI），列出受阻项并暂停受影响的写入或关账。
5. **交接落笔（复用原任务卡）**：阶段切换、跨会话交接、遇阻暂停，以及多子批阶段内的**门控放行进入执行**或**子批双轴通过**时，由主线程在原 BM 任务卡落笔，步骤拆解、并行游标口径与交接落笔统一遵循 Basic Memory `Task Instructions`（原地覆盖唯一一段 `## 当前交接快照（YYYY-MM-DD）`，结案改名 `## 结案交接（YYYY-MM-DD）`，同步 `current_step`、`## Steps`、`## Changelog` 与 `Task Board.md`；不另建交接文件或堆叠多段活跃快照；子批里程碑仅更新说明尾注/快照/Changelog/Task Board，不提前勾选整批 `## Steps` 或递增阶段整数游标）。段内固定维护以下 6 项：
   - 阶段／当前步骤
   - 现行规格入口（索引主题）／待裁决项
   - 最新已完成与验证证据（命令或复审报告路径、结果范围）
   - 剩余项或阻塞／责任人（显式区分「当前阻塞／门控」与「另行跟踪」）
   - 下一步动作／完成条件
   - 工作区状态（分支、HEAD 基点、未提交改动或本机工件位置）

## 详细 SPEC 编制与审核

在项目主线程输入「编制 PSIS <阶段> SPEC」，例如「编制 PSIS E2 SPEC」，即可按以下顺序委派设计工作。

1. 主线程核对总体 SPEC、阶段范围和已确认的业务决策，指定 `PSIS/docs/` 下由 [psis_spec_writer](../.codex/agents/psis_spec_writer.toml) 负责写入的详细 SPEC 文件。编制角色交付草稿、验收用例及待决问题。
2. [psis_reviewer](../.codex/agents/psis_reviewer.toml) 独立只读审核草稿，检查与总体 SPEC、BM 已确认口径和本阶段边界是否一致，以及交付和验收条件能否验证。主线程将审核发现交给编制角色修订，再委派审核角色复验。
3. 主线程将重大业务冲突交给用户裁决，汇总复验结论并定稿。用户发出「启动 PSIS <阶段>」后进入开发委派流程。

文档命名与写者治理遵循工作区根 `AGENTS.md`「文档命名与写者治理」一节（系列闭集/语法/owner/查表/桩判据/关账审计）；本节阶段 SPEC 命名用阶段系列，非阶段加项用 `<主题>-扩展_V<x.y>` 语法。

## 开发委派与阶段复审

PSIS 阶段开发固定使用仓库 `.codex/agents/` 中的两个 Codex 角色。主线程先核对已确认的 SPEC 和任务边界，再按顺序派单。

1. [psis_developer](../.codex/agents/psis_developer.toml) 负责实现、离线验收和修复。主线程向它交付规格、授权写入范围和验收清单。
2. [psis_reviewer](../.codex/agents/psis_reviewer.toml) 在实现交付后独立只读复审，对照 SPEC 和 BM 决策核查变更与验收证据。它向主线程报告发现和审核结论，由开发角色整改并交审核角色复验。
3. 主线程核对变更与验收证据，将 PSIS 复审报告归档到 `PSIS/docs/` 下的对应专题目录，并按现行项目规则登记阶段状态。阶段关账须按规格完成验收，且取得复审通过或用户对复审的明确降级批准。

PSIS 阶段复审以上述 Codex 审核角色为准，本节替代仓库根指引中对 PSIS 的 Herdr `agy`／`cc` 派单及相应 Herdr 事后对账要求。

## 修改后核对

- 文档改动涉及工艺、模型或接口口径时，更新版本与变更说明，并检查[文档索引](docs/README.md)及相关引用。当前填写中的数据表从索引打开。
- 已收录术语的定义、适用范围或正式名称变更时，同步核对 BM 主线、[GLOSSARY.md](GLOSSARY.md)、现行 SPEC、代码字段及 UI 文案（历史归档文件保留原始记录）。
- 代码改动用 [README](README.md) 中的离线测试核对。若变更影响接口，同步核对对应规范及实际输出。
- 交接或关账更新 BM 任务卡后，运行 1 条只读契约自检确认未写漂（退出码 0 为通过，2 为存在漂移告警）：
  `PYTHONPATH='F:\000_dev\Python\workplace\bm-progress-dashboard\src' PYTHONUTF8=1 python -B -m bm_dashboard --config 'F:\000_dev\Python\workplace\bm-progress-dashboard\configs\psis_roadmap.json' --check-only --strict`
