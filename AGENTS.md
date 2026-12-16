# 涂装车间 DSS — 开发项目

> 本文件是项目 agent 全局指令（AGENTS.md 开放标准），pi / OpenAI Codex / Antigravity /
> GitHub Copilot 等支持该标准的 agent 启动时自动加载项目根部的本文件。
> `.claude/CLAUDE.md` 仅是对只读 CLAUDE.md 的 agent 的镜像；**改规则以本文件为原件，两边同步更新**。

## 项目定位

涂装车间决策支持系统（物流均衡 + 班次产量达成预测 + 缺口预警），开发顺序：先做模块②。

- **设计与口径单一事实源**：Basic Memory 笔记（见下节「知识库（Basic Memory）约定」）；本仓库 `README.md` 的口径对照表是其固化快照——写代码前先对表，口径变更时先改 BM 笔记，再同步此表与代码。
- 本仓库只放代码 + 验证脚本 + 报告，不放生产数据与业务侧原始文档（设计 spec/议案在 docs/，状态句只作指针）。

## PSIS（油漆车间智能排产系统）— 后续新项目归属（2026-12-06 立）

PSIS 负责排产优化（开停线与班次作息 MILP），DSS 负责预测和预警。复用 DSS 资产时逐项核对工艺和数据口径，见 PSIS 主线笔记「开放问题」。PSIS 目前在本仓库的 `PSIS/` 下作为 Python 子项目开发。**对 `PSIS/` 做任何改动或回答 PSIS 问题前，先读 `PSIS/AGENTS.md`**（任务分流：开发测试 / 文档 / BM 归属）。

**BM 归属（单一事实源）**：主线笔记 `basic-memory/projects/psis/PSIS-油漆车间智能排产系统-方案主线`（研究摘要/迭代记录/开放问题）；任务用 **`psis:` 前缀**（现任务卡 `Tasks/psis-迭代更新智能排产系统总体建设方案`）。**PSIS 设计决策/口径/迭代记录只写主线笔记，不写 paint-dss 线程笔记**（2026-12-06 用户拍板）。P0 开工建独立 PSIS 仓库后，归属迁至该项目自己的 AGENTS.md，本节降级为指针。

## 知识库（Basic Memory）约定

本项目的工作知识（设计决策 / 口径拍板 / 实测结论 / 踩坑沉淀）在 Basic Memory 项目
`basic-memory`（F:\basic-memory），单线程笔记：
`basic-memory/projects/paint-dss/涂装车间-dss-方案设计与开发路线`。

1. 读写走 BM MCP 工具（本目录 `.mcp.json` 已注册 `basic-memory` server，锁定该项目）；
   不可用时降级 CLI `bm tool <动词>`（1.0 动词 = read/write/edit/move/delete/list/find/search/context/project/schema，镜像 bm_* 工具；管道不再自动切 JSON，脚本加 `--json`；中文需 `PYTHONUTF8=1`）；裸文件直写永远禁止。
   豁免：本仓库与 BM 仓库的非笔记配置文件（AGENTS.md、CLAUDE.md、.mcp.json 等）与路径检查可用原生文件工具。
2. BM 操作前先读 Startup Router（`memory://instructions/startup-router`，用 `bm_read` 读；无法解析时 `bm_search` mode=title 按标题搜该笔记），
   按其分发表加载对应指令笔记；加载完成前不写。
3. 写入前先 `bm_search` 搜 "paint-dss" 确认线程笔记，再按操作分流：
   **纯追加**（往笔记尾部加决策/发现/踩坑观察值）→ 直接 `bm_edit`（command=`append`），免读全文（线程笔记 ~800KB，`bm_read` 读不全，不靠读）；
   **整篇覆盖**（改既有内容 / 重排结构）→ 先 `bm_read` 读全文（大笔记用 start_line/end_line 分页读完）再 `bm_write` 覆盖，保留原有结构（分节 / changelog / observations）。
4. 每次 BM 调用显式传 `project: "basic-memory"`（1.0 笔记工具强制显式 project scope，无默认项目兜底），绝不写到别的项目。
5. 设计决策 / 重要发现 / 踩坑追加到上述线程笔记（同一线程、不新建重复笔记）。
6. 任务 → Basic Memory 的 Task Board（笔记前缀 `paint-dss:`）；代码事实 / 口径速查 → 本仓库 `README.md`。
7. BM 1.0.0（2026-10-29）工具面重写：旧工具 search_notes / read_note / edit_note / write_note 等全部移除且无别名，一律用 `bm_*` 系列（bm_search / bm_read / bm_edit / bm_write / bm_move / bm_delete / bm_list / bm_find / bm_context / bm_project / bm_schema；新旧映射查 `read_tools_migration_7` man 页或 `bm man tools-migration`）。调 BM MCP 工具前，先 `mcp describe <工具名>` 查参数 schema（如 `bm_search` 的 `page_size` 可选、默认 10、上限 100，且无 `limit` 参数；`bm_write` 必填 `content`+`project`）；调用失败时报错已列出 Expected parameters——先读报错再重试，不盲目重发。注意：`bm_search` 默认（hybrid/semantic）模式依赖 LiteLLM extra（1.0.0 起为可选安装）。2026-11-15 已补装（`uv tool install --force "basic-memory[litellm]" --prerelease=allow --python 3.14`，litellm 1.91.5），semantic/hybrid 已恢复；嵌入后端 = llama.cpp Qwen3-Embedding-0.6B @ 100.69.44.20:8081，其 ctx-size 仅 2048 tokens——chunk 超限会 400 exceed_context_size_error，实体反复 deferred 时先查这条（服务端应加大 `--ctx-size`）。extra 若再丢，临时用 `mode:"text"` 或 `"title"` 兜底。

## 知识库分工：Basic Memory × OpenWiki（2026-10-06 拍板）

两级 agent 记忆 + 仓库词汇源（双项目路由见下文 `Domain docs`）：**BM = 决策记忆**（为什么、拍板了什么、实测结论、踩坑），
**OpenWiki = 代码记忆**（代码现在长什么样、模块怎么连、怎么跑）、**GLOSSARY.md = 命名词汇**（叫什么；按项目分 `GLOSSARY.md` / `PSIS/GLOSSARY.md`，只收项目特有黑话/术语，懒创建）。OpenWiki 产物在仓库 `openwiki/`
（随 git 入库），排除边界 `.openwikiignore`，brief 为 `openwiki/INSTRUCTIONS.md`（用户自撰，OpenWiki 只读不改）。

- 定位：BM 线程笔记是**口径唯一事实源**（项目级、跨仓库、不可再生）；OpenWiki 是**派生产物**
  （代码 grounding、可再生、仅本仓库有效、所有接入 agent 可读）。
- 分工硬边界（每类内容只写一处，不重复）：
  - 口径 / 决策理由 / 演进历史 → 只进 BM（`README.md` 口径表是其快照）；OpenWiki 只引用出处（README 行 / docs 编号 / BM 笔记），不复制口径细节
  - 代码架构 / 模块职责 / 运行路径 / `DSS_*` 参数 → 只进 OpenWiki；BM 只提产物路径，不展开代码结构
  - 架构 / 代码决策（含 Matt 技能拟创建的 ADR）→ 只进 BM 线程笔记；本仓库不建 `docs/adr/`；`GLOSSARY.md` 只收代码命名词汇（黑话/术语），不复制 OpenWiki 的结构 / 职责 / 运行路径描述（2026-10-11 拍板）
  - 读写站物理查明信息（PLC/工段/工艺阶段/进出口/车流）→ 只进 `topology/stations_catalog.json`（全量 217 站，文件 222 条目 = 217 MATCHED + 3 EXCLUDED_EMPTY_SKID 排除项 + 1 REGISTERED_NO_FLOW `02IS120` + 1 DRAWING_ONLY `1J460RB`；规划/备用站见 `topology/drawing_only_stations.json`（10 站）；2026-10-18 明确、10-29 下游 4 站补录后 189→193、10-30 补 1J460RB 后 196→197 条目，其后随波次补录累积至 213、2026-11-06 官方点表对齐复核补录 8 低频真实车流站后 213→221 条目、2026-11-14 02IS120 定性 REGISTERED_NO_FLOW 后 221→222 条目）；滑撬目标工位码对照表（SkidDest）→ `output/skiddest_code_crosstab_20261009.md`；计算用核心站对照见 `README.md`「计算用站角色对照」节
  - 实测结论与验收结果 → BM 存「结论 + 理由 + 日期」；数字在 `output/` 报告；OpenWiki 只引报告文件名（`output/` 被 ignore）
  - 踩坑 / 调试经验 → 完整叙事进 BM 线程笔记（理由 / 讨论 / 日期）；仓库根 `PITFALLS.md` = 其授权症状索引快照（grep 用；冲突以 BM 为准；人工显式同步、不自动自愈；`.openwikiignore` 已排除、防 OpenWiki 再索引）
  - 任务 / 工单 → BM Task Board（前缀 `paint-dss:`）；OpenWiki 不管任务
  - 代码变更时间线 → `CHANGELOG.md`（波次级）；设计决策 → BM
  - `docs/` spec 里的状态 / 决策句 → 只作指向 BM 的指针，不拷贝状态本身：spec 承载设计（稳定），任何「哪 Phase 已关账 / 哪方向已降级 / 验收结果」句都指向 BM 任务笔记 / 线程笔记——拷贝即第二个真相源，BM 一动就漂移（先例：`docs/21 §7` 真相源声明，2026-10-18）
- 冲突优先级：**代码 > BM 笔记 > GLOSSARY > README / PITFALLS 快照 > OpenWiki**（GLOSSARY 只裁决「叫什么」；定义与名字冲突时以 BM 笔记为准——BM 持定义、GLOSSARY 持名字，GLOSSARY 条目向 BM 修正）。OpenWiki 口径漂移 → 相关页面标注差异、以 BM 为准、下次 update 自愈；代码与 BM 口径不一致 → 流程违规（代码应跟随拍板），报出修代码，文档层不得掩盖。
- 生成与维护：`init` / `update` **仅由用户发起**（2026-10-20 用户拍板，agent 不自行执行 `openwiki update`——含波次关账流程中的该步）；多 agent 可并行读 / 搜，生成写串行（`openwiki/` 队列为单写者）。
- 波次关账流程：用户提交代码 → BM 线程笔记追加本波决策 / 实测 → `CHANGELOG.md` →（有新坑时）同步 `PITFALLS.md` → Pi 发起 `openwiki update` → 呈报文件清单 + 建议 commit message → 用户提交。
- 踩坑录入：主 agent 解决新坑后当场登记 BM 线程笔记 + `PITFALLS.md`（task 内，不等波次关账）；非主 agent 遇坑在自己的产物（复审报告 / scratch）里提一句，主 agent 见到时收录。
- 新 agent 上手顺序：本文件（自动加载）→ `README.md` 口径表（速查）→ 撞新报错 / 异常现象先 grep `PITFALLS.md` 症状关键词（错误串 / 退出码 / 命令形状），未命中再走 BM `bm_search` → 涉读写站物理属性/进出口查 `topology/stations_catalog.json`（涉滑撬目标位 SkidDest 工位码查 `output/skiddest_code_crosstab_20261009.md`）→ 涉口径 / 决策查 BM 线程笔记（按上节 BM 协议）→ 遇陌生项目专有术语（黑话/命名）按 `Domain docs` 双项目路由查对应词汇表（DSS 查根 `GLOSSARY.md`，PSIS 查 `PSIS/GLOSSARY.md`；查不到 = 缺口信号，走 `/domain-modeling` 拍板后录入）→ 涉代码结构用 OpenWiki `search` / `read`（可选上下文，非每次任务起手式）。

## 数据访问（analytics_db）

- `analytics_db` @ 127.0.0.1:5432，用户 `root`（本机超管）。
- **所有时间/班次查询必须 `SET TIME ZONE 'Asia/Shanghai'`**——会话默认 UTC，工厂时 = UTC+8，否则边界全部错位 8 小时。
- 列名大写需双引号：`"DATE_EVT"`、`"BODY_ID"`、`"BODY_TYPE"`、`"RW_STATION_ID"`、`"MDS_DATA"`、`"SKID_ID"`。
- 核心表 `ods.carbody_history`（过站事件流，9,075,151 行 / 119,424 车身（全库含 `-%` 车身；剔除 `-%` 的有效车身流 7,783,600 行 / 119,423 车）/ 260 站（事件流 distinct 站 ID，含历史/未验证；已验证的 217 物理站 + 10 图纸站见下方读写站查明字典），DATE_EVT 2026-04-14 16:36 ~ 2026-11-13 16:57，2026-11-14 复审实测）；数据截止随用户同步（已续更至 2026-11-13；源库在车间内网，公网环境不自动续更，再续更取决于用户）。
- **读写站查明字典**：库内已验证存在的物理读写站全量信息见 `topology/stations_catalog.json`（全量 217 物理站，文件 222 条目 = 217 MATCHED + 3 EXCLUDED_EMPTY_SKID 排除项 + 1 REGISTERED_NO_FLOW `02IS120` + 1 DRAWING_ONLY `1J460RB`；规划/备用站见 `topology/drawing_only_stations.json` 10 站）；计算引用的核心站对照见 `README.md`「计算用站角色对照」节。
- **全厂空间三单体与网关边界**：① 主车间（物理终点为 `LOOP_EXIT_GATEWAYS` 三出环网关 25IS010/110/210，双环状态机解冻边界）；② 架空连廊（32IS015/010 进，32IS130/230 出）；③ 跨线独立建筑体（含 `bypass黑顶` 与 `空腔注蜡`，法定生产关账点为 4 大下线口 `EXIT_STATIONS`，后接 5 个 `出站延续` 站）。出环网关 ⊂ `UNIVERSAL_EXIT_STATIONS` ⊃ 下线口，严禁混淆出环与下线。
- **滑撬目标位字典（SkidDest）**：`"MDS_DATA"` 209..213（5 位十进制序列化）与工位名称全量对照见 `output/skiddest_code_crosstab_20261009.md`（709 万行 DB 实测 × 官方清单交叉表，81 官方匹配 / 77 待补录 / 2 哨兵；2026-10-09 实测；决定返工/点修/出车等流向）。
- **只读原则**：不得修改 `ods` / `dim` / `fct` / `mart` / `meta` 层任何表与视图；本项目产物只写 `dss` schema（`dss.dim_*`、`dss.work_*`），dss 内可 DROP + CREATE。
- **ETL SLA（2026-09-23 拍板，两段式）**：开发期（公网）= 用户同步快照、按需同步、不设 RTO，离线验收（影子回放）公网完成；生产期（内网实时连接）= 链路故障由内网数据负责人（角色）处理、RTO ≤1h，断流时段预测/预警单独统计不计入验收门，5 天在线验收在内网生产环境跑；盲窗运行时行为由 B3 新鲜度熔断兜底（STALE 冻结告警 + 横幅）。
- 连接凭据不离开本机：将来若推 GitHub remote，先把凭据移到环境变量或 gitignore 的配置文件。

## 开发约定

- Git：`main` 分支；commit message 用中文（例：`W1: 节拍学习器 v1，五张学习表产出`）；**暂不推 remote**；**agent 不执行 git commit（2026-09-20 用户拍板）——提交全部由用户自行执行；agent 只在任务/波次完成时呈报变更文件清单 + 建议 commit message，用户核对后自己提交**。
- **外部断言核验（版本/发布、官方规定、能力是否可用）**：下结论前先对一手来源核验，规则见 `docs/agents/verification.md`（2026-10-11 立）。
- `CHANGELOG.md`：代码变更摘要，波次级粒度、每波关账时写入（非逐 commit）；设计决策/口径/踩坑进 BM 线程笔记，本文件只记代码产物时间线。
- 目录：`spike_w1/` = W1（01 学习器 → 02 回放），`spike_w2/` = W2，`spike_w3/` = W3~W5（W4 跨切重构、W5/M5/M6 均在 `spike_w3/` 原地做，无独立波次目录，CHANGELOG 2026-10-07 明示）；**W6 起建独立波次目录**（2026-11-15 用户拍板）：`spike_w6/` = W6（面漆多模态实时状态机 + 全厂咽喉节拍透视），W6 模块内部扁平（不嵌套子包，line_mode_detector = 门面 + 兄弟模块 events/features/unit_state/line_state/artifact/audit），W3~W5 存量留 `spike_w3/` 不动；`output/` 存运行报告 / CSV（内容默认忽略，正式报告 `*.md`/`*.json` 入库——见 .gitignore 的 `output/*` + 放行规则）。旁线目录 `plan_extract/` = 2026 生产计划提取脚本与口径（作息 + 产量进出车；非 W 波次，2026-11-15 拍板从 `spike_w3/` 迁出；口径速查见 `plan_extract/README.md`，决策与实测结论见 BM 线程笔记）。
- **命名（output/ 报告文件；2026-10-10 用户拍板）**：
  - 交付报告 = `<主题>-研究报告_<日期>.md`；证据层 = `<主题>-<独立评审|spike|交叉表>_<日期>.md`；过程审核 = `<主题>-复审_<agent>_<日期>.md`；
  - 主题词用 `-` 连接，元数据（agent/日期）用 `_`；日期一律 `YYYYMMDD` 放最后；角色词固定 5 个：研究报告 / 复审 / 独立评审 / spike / 交叉表（旧词“审核”并入“复审”；交叉表正式词形用中文，英文 crosstab 仅存量文件保留）；
  - 归属波次的产物仍带 `wN-` 前缀（本约定只约束跨波次研究专题）；外部产物（他方 agent 原产出）保留原名；
  - 存量文件不批量改名（引用散在主报告索引/审核报告/BM）；确需改名时随波次关账一次改齐引用。
- 运行：专用 conda 环境 `paint-dss`（`environment.yml` 固化；`conda activate paint-dss` 后 `python spike_w1\01_learn_takt.py --approved-by <批准人>`）。F3（2026-11-09）：学习器全量路径接版本锁定治理——审批硬闸（默认 `--approved-by user` 拒跑），覆盖学表须传真实批准人；快照 + 指纹 before/after + learn_version_log 登记。
  - Windows 运行坑 ①（2026-09-21 实测修正）：连库脚本（psycopg2）一律用 `conda run --no-capture-output -n paint-dss python <脚本>` 启动（不依赖 shell 激活状态）——直调环境解释器 `D:\000_software_install\miniconda3\envs\paint-dss\python.exe` 实测出现过 `psycopg2.connect` 处 access violation 崩溃（exit -1073741819 = 0xC0000005；依赖 shell 的 DLL/PATH 状态、非必现，09-19 / 09-21 均遇过），旧指引「改用环境解释器直调」作废；`conda activate paint-dss` 后交互直跑 `python` 正常。（症状索引与 2026-10 新变体见 PITFALLS.md P01）
  - Windows 运行坑 ②：`conda run -n paint-dss python -c "多行代码"` 报错（不支持含换行的参数）——`-c` 仅限单行；脚本文件不受此限。另：02 脚本门判 FAIL 时约定 `exit 2`，conda run 会打印 `ERROR conda.cli... failed` 行——属上报约定而非运行失败，以产物为准。（见 PITFALLS.md P02/P03）
- Windows 运行坑 ③（2026-10-20 实测）：后台长任务输出重定向到日志文件时，Python stdout 默认块缓冲 → 日志全程为空，轮询循环分不清「在跑 / 崩溃 / 完成」（只能靠进程数 + 产物 mtime 猜）。凡要轮询日志的后台长任务，一律 `python -u`（unbuffered）或设 `PYTHONUNBUFFERED=1` 启动，日志随写随刷、进度可查。（见 PITFALLS.md P29）
- Windows 运行坑 ④（2026-11-15 实测）：纯中文 CJK 直打控制台（无 ✓/✗ 符号、无重定向）不崩溃但**静默乱码**（中文变怪字符，如 `python -c` 打 stage 分布）——凡要产出/核对中文内容的脚本，一律把结果写 UTF-8 文件（`encoding='utf-8'`）再读回，或进程设 `PYTHONIOENCODING=utf-8`；控制台显示的中文不可信。（见 PITFALLS.md P04 变体）
- 验收门（不达标不进入下一步，如实上报）：
  - W1：单车 ETA 中位误差 ≤ 30min（三估计器对打，设计见 BM 笔记）——W1 波次已关账（历史门）
  - W2：班次级第 5 小时预测误差 ≤ ±10%——W2 波次已关账（历史门）
  - 现行门（W5/M6）：G2 5h 锚点预测误差 ±10%；门定义与修复设计见 `docs/21`（W5 G2 修复 + 三层框架），M6 内网在线验收执行见 `docs/24`；门达成状态（哪些班 PASS/FAIL）是状态句，以 BM 线程笔记为准。
  - G2 门判回放程序与协议指纹（法定/哨兵/实验分类、法定=G2 对外结论唯一来源、冻结基线禁删）见 `docs/replay_registry.md`。
- **参数配置与调试规范（2026-09-22 用户拍板）**：关键业务与算法参数（新鲜度熔断、死车超时、α 窗口、预警阈值、驱动模式等）一律支持环境变量（前缀 `DSS_*`）配置与调试；统一使用 `python-dotenv` 加载根目录 `.env`；`.env` 不入库，由 `.env.example` 提供配置模版。
- **`.env` 三层制（2026-11-28 拍板，codex 评审修订；机制见 `tests/test_env_coverage.py` T1-T4 与 BM 线程笔记）**：① 代码默认 = 当前政策 / off-by-default 安全缺省（代表裸 worktree/CI）；② `.env.example` = 模版，有效赋值（未注释行）必须 = 代码默认，测试守门——新增读取键或改默认先跑 `pytest tests/test_env_coverage.py`；③ `.env` = 模版 + override 清单（当前仅 `DSS_PLAN_ANCHOR_ENABLED=1`，增删改 = 用户拍板），波次关账对账（键 ⊆ 模版、值 ∈ 模版 ∪ 清单）。
  - **政策参数值决策**：代码默认 + 模版 + `.env` 同一动作三方同步。
  - **法定回放（G4 条件式）**：须显式物化法定配置（基准 = 模版 + override 清单；生效值随产物留痕、不 dump 全环境/凭据）；未物化的法定实验不适用「零影响」断言。
  - **调试红线**：调试值只走进程环境变量（`DSS_X=0.5 conda run ...`），**禁写 `.env`**（共享持久状态，他人法定回放可能读到）。
  - **新 worktree**：`copy .env.example .env` + 应用 override 清单；不配 = 代码默认 = 当前政策（T4 G2 常设断言防回归）。
- **学表版本锁定与重训治理（精简版；2026-10-21 用户拍板）**：任何会覆盖学表的学习脚本（`spike_w3/05_learn_path.py` 等）跑之前，**用户须显式批准**；agent 把批准人 + 理由记进 `docs/learn_version_log.md`，并在覆盖前**自动快照**当前表（`spike_w3/version_lock.py` 的 fingerprint + snapshot + append_log，已接入 05_learn_path）。学表内容指纹 = 全列排序全行 md5，指纹变 = 发生重训/漂移。对比基线靠快照表（`<table>_bak_<tag>`）锁死，不被重训覆盖。全量版（PG 版本表 + `DSS_LEARN_APPROVED` 硬闸门）待需要时在 fingerprint 之上补。
- **学表基线联动约定（2026-10-22 用户拍板）**：任何学表内容变动（覆盖 PG 学习表 / 变更学习窗口）即视为**比较基线变动**，须同时：① **登记**——`docs/learn_version_log.md` 对应行必填「基线失效范围 + 受影响比较清单」（不止记表指纹：哪张冻结基线/哪个比较臂现在 stale、哪些结论要重放）；② **重放**——所有**消费了变动表/窗的现行比较**用新基线重放；冻结历史验收（如 W5 L3 既往回放快照）不重放、但标注漂移。未重放前，旧基线数字不得用于新结论。重放范围限定于实际消费变动表/窗的比较，不做无差别全量重放。窗口变动 = 表内容变动（窗变→学的值变），是同一触发器。
- **重训协议同步约定（2026-11-04 用户拍板）**：需定期重训的学表对象与内容记在 `docs/retrain_protocol.md`（运维手册）+ BM 月度重训任务（`paint-dss-2d-表月度重训`）。**开发中凡新增/删减需定期重训的学表**（如新 2D 表、P2 重启分段表、某表废弃），**agent 必须在同一开发动作里同步更新** `docs/retrain_protocol.md` 的重训范围/参数/验证 + BM 月度重训任务 + BM 线程笔记，不得只改代码不改协议——否则月度重训会漏掉新表或多训废弃表。判断标准：一张表若「值随车型成熟/队列漂移而变、需滚动窗定期重学」就属重训范围；原表（W1/W2 主线车，由各自学习器管）和纯静态表不属。
- 口径拿不准：先查 BM 笔记；笔记未覆盖的，问用户，不猜不拍板。

## 多 agent 协作规则（2026-10-09 用户拍板）

- **审核/复核类 agent 只读原则**：审核/复核类 agent 对被审文档与主 agent 发起的文档**只读**，不得直接修改；发现错误以「位置 + 正确值 + 证据（SQL/文件行号）」回报，由主 agent 修改后交审核方复验。
- **逃生门**：直接修改仅在用户明确认可、或任务书明确指定该 agent 为某文件的写者时允许；授权范围以任务书为准，不默认延伸。
- **各自产物不受限**：审核 agent 写自己的工作产物（验证日志、scratch、自己的 brain 工件）自由；主 agent 修改审核方产物不受限（主 agent 为默认写者）。
- **理由**（2026-10-09 复盘）：单一写者 = 可追责；审者不动笔保独立性与「审前/审后」基线；本仓库已发生审核 agent（agy）先改两份文档后上报、迫使主 agent 写后反查的事故——审计成本应前置（写前审）而非后置（写后查）。
- **阶段完成审核门（2026-10-20 用户拍板）**：每完成一个开发阶段（波次 / Phase / 票批），主 agent 必须用 herdr 派单给 agy 或 cc 做代码审核，审核范围**必须包含设计需求对齐**（实现逐条对照 docs / spec / BM 线程笔记的设计决策，不止正确性审查）；审核只读（同上规则），报告写 `output/<主题>-复审_<agent>_<日期>.md`（归属波次带 `wN-` 前缀，命名规则同上节）；阶段视为关账的前提 = 审核通过或用户拍板降级；派单用 `herdr agent prompt <agy|cc> "<任务书>" --wait`，先确认对方 agent 状态 idle 再派，任务书须自包含（范围 / 设计对齐清单 / 红线 / 证据位置 / 报告路径）。
- **防越界规则（2026-11-15 用户拍板，qodercn 越界事故沉淀）**：
  - **派单提示词写死角色与只读红线**：派单提示词必须明确子 agent 角色（审核方/执行方）+ 红线——审核方只读、不派单、不直改仓库文档/PITFALLS/BM、不自称「主 agent」；发现与坑一律报回主 agent 处置。约束必须绑住被派方**自身**，不能只给它提到的第三方写只读（11-15 qodercn 事故：任务书只写了 cc 的只读，没绑住 qodercn 自己，于是它自居主 agent、派单 cc、直改 PITFALLS+BM）。
  - **单一写者**：`PITFALLS.md` / BM 线程笔记 / 任务书**只由主 agent 写**；子 agent 只回报、主 agent 落笔。子 agent 不得直改仓库既有文档或追加 BM。
  - **子 agent 不编排**：herdr 的 `agent start`/`agent prompt`/`pane split` 只由主 agent/用户调；子 agent 不派单。子 agent 若派了第三方，即使动作对、权威也错——主 agent 须复核接管、补授权。
  - **产物前缀 + 不越界写**：子 agent 工作产物统一前缀（如 `_qcl_`/`_cc_`）只写 `scratch/`；复审报告落 `output/`（它自己的交付物，命名规则同前）；不碰仓库既有文档。
  - **事后对账（主 agent 固定收尾动作）**：子 agent 跑完，主 agent 必查 `git status` + BM 追加记录 + `herdr agent list`，核对越界写/越界派单，呈报用户；不等用户发现。

## 文档命名与写者治理（2026-12-14 立）

1. **系列闭集**：阶段号（源=项目总体规格阶段表）／波次号（源=CHANGELOG）／版本号（源=工件 README）；新系列须用户显式批准；**单文件名至多一个系列号**；版本 bump：契约/行为变=minor，纯文档=不升。
2. **语法**：阶段件 `<项目>-<阶段>-<角色词>[_V<x.y>].md`；非阶段工作 `<项目>-<主题>-<扩展|优化|修复>_V<x.y>.md`（主题必带、禁阶段号）；事件件 `<对象>-<角色词>_<agent>_<YYYYMMDD>.md`。角色词闭集 {spec, 研究报告, 复审, 独立评审, spike, 交叉表, brief}。
3. **owner 机器可读**：新文档头必带 `> owner: <角色/agent>` 行；他方跨主题追加走 owner 合并或另开新文件，禁就地直改他方 artifact。
4. **命名前查表**：核系列登记表 + 目标目录清单；撞名改名/合并，不建平行文件。
5. **桩去留判据**：有不可变归档件引用旧名 → 留一行桩；无 → 删；改名必全仓链接同步 + BM 记录。
6. **关账必跑**：命名自检（系列撞名/单名单系列/角色词闭集，`check_doc_naming.py` 或人工 grep）+ 断链检查；另核文件名 vs 内容、跨写者改动。

> 判例：2026-12-14 E4_Spec 撞号事件（delta 附录改名 `E3-Delta_Spec_V0.1`、桩删、codex 报告旧名两断链 BM 兜底）。

## Agent skills

Matt Pocock 工程技能配置（详见 `docs/agents/`）。

### Issue tracker

任务存 Basic Memory Task Board（`paint-dss:` 前缀），走 BM MCP 读写。
见 `docs/agents/issue-tracker.md`。

### Triage labels

5 个标准角色映射到 BM Task 状态机。见 `docs/agents/triage-labels.md`。

### Domain docs

双项目词汇路由（2026-12-16 拍板，不另建映射文件）：
- 预测、预警、实时状态检测（paint-dss）→ 仓库根 `GLOSSARY.md`；业务口径/决策 → BM 线程笔记。
- 工艺建模、排产、优化求解（PSIS）→ `PSIS/GLOSSARY.md`；业务口径/决策 → BM PSIS 方案主线。
- 跨项目引用由原属项目词汇表维护定义；已收录术语变更时随 BM 口径变更或阶段关账同步核对影响。
见 `docs/agents/domain.md`。

## 文件删除安全

全局规则适用（见 `C:\Users\julius\.pi\agent\AGENTS.md`）：删除前列清单、等用户明确确认才动手；拿不准移 `C:\Users\julius\.Trash\` 代替删。

<!-- OPENWIKI:START -->

## OpenWiki

This repository has a generated `openwiki/` evidence index. It is optional just-in-time context, not required startup reading.

- Do not enumerate, preload, or search wikis at task start. Use retrieval when the user asks for it, when unfamiliar architecture or dependency behavior materially affects the task, or when source inspection leaves an important uncertainty. Stop once the question is grounded.
- When those conditions apply and OpenWiki retrieval tools are available, use `openwiki_search` for just-in-time context and `openwiki_read` for the relevant complete sections. If search returns `workspace_required`, ask which listed workspace to use and retry with its ID.
- Use `openwiki_list_workspaces` or `openwiki_list_wikis` when workspace membership itself needs to be discovered.
- If the retrieval tools are unavailable, read `openwiki/quickstart.md` and follow its links to the relevant pages.
- Treat source code and tests as authoritative. A brief's unknowns and review items are verification gaps, not automatic requirements.
- Prefer the narrowest quiet validation that proves the changed behavior. Preserve complete failure output.

The scheduled OpenWiki GitHub Actions workflow refreshes the repository wiki. Do not hand-edit generated OpenWiki pages unless explicitly asked; prefer updating source code/docs and letting OpenWiki regenerate.

<!-- OPENWIKI:END -->
