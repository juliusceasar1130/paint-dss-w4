# CHANGELOG — 代码变更摘要

> **粒度**：波次级，每波关账时写入（非逐 commit；逐 commit 明细看 `git log`）。
> **分工**：设计决策 / 口径 / 踩坑 → BM 线程笔记（`basic-memory/projects/paint-dss/`）；验收证据细节 → `output/` 下各波报告；本文件只记代码产物时间线。

## 2026-12-15 — PSIS 工艺模型编辑器 E3 发布预检与确认流程

- **E3 实现**：发布预检与范围准入——`GET /api/model/export/preview` 复用 E1 `validate_model(operation="publish")`，确认发布/候选发布、冻结图读取与下载；草稿恢复（恢复预览与应用，一次性令牌绑定会话/模型/修订/设备摘要）；设备配置漂移比对。后端 `topology_editor/{app,service,contracts,errors,__main__}` 与 E1 `topology/{review,storage}` 配套调整。
- **E3-Delta**：PLC 组名显示——提取脚本 `scripts/extract_plc_names.py`（paint-dss 环境跑）生成 local-only 工件 `data/plc_names.json`，编辑器经 `GET /api/plc-names` 做显示层注释，PLC 码仍是法定键（不进草稿/映射/导出/对账）；左侧设备目录调宽、折叠与浏览器记忆。
- **确认流程与证据体验**：批量核对（按区域筛选、勾选本次核对的映射/节点/连线、复用核对资料；确认节点需核对其全部映射、确认连线需核对两端节点）与发布范围预检（按区域预览范围增减、跨区连线需显式补齐依赖、停喷入口误设允许阻断发布）；前端新增 ReviewBatch/PublicationScope/scopeSelection/reviewPlan/uiPanel/VersionViews 组件与 Playwright e2e（editor、left-panel、review-batch、publication-scope 及 fixture）。
- **验收**：提交前复跑离线 pytest：141 通过、1 项真实 PG 冒烟按默认跳过；前端类型检查、Vitest 50 项、契约对比（生成类型与 E1 及 OpenAPI 一致）、生产构建全通过。复审证据：[E3 实现复审](PSIS/docs/tool/psis-工艺模型编辑器-E3-实现-复审_codex_20261213.md)、[左侧设备目录实现复审](PSIS/docs/tool/psis-工艺模型编辑器-左侧设备目录-实现-复审_codex_20261214.md)、[确认流程与证据体验实现复审](PSIS/docs/tool/psis-工艺模型编辑器-确认流程与证据体验-复审_codex_20261215.md)（后者含 Playwright Chromium 31 项与验收 wheel SHA-256 记录）。

## 2026-12-13 — PSIS 工艺模型编辑器 E2 画布与绑定

- 新增 `PSIS/src/psis/topology_editor/`：仅回环 FastAPI 本机服务（模型创建/打开/校验/保存、设备目录、底图接口）与 React Flow 画布前端 `PSIS/ui/topology_editor/`（构建静态产物同源提供，wheel 经 package-data 携带）。
- 画布覆盖嵌套分组折叠展开、平行边与返回边、父子绝对坐标换算、标签搜索与整组/部分绑定、三态绑定、标签合拆、会话撤销重做、底图导入与缺失回退；许可视图以服务端校验结果为唯一来源。
- E1 配套：`_check_unicode` 拒无法 UTF-8 编码的孤立代理项；`read_stored_draft` 增不与现配 reconcile 的已存稿只读入口。新增 `editor` 可选依赖（fastapi 0.165.0 / uvicorn 0.55.0 / pillow 12.3.0 锁定）。
- 验收：U01–U12 离线验收（含 Chromium 实跑）、前端 16 项单测、类型检查、契约对比与生产构建通过；后端与前端两轮整改后独立复验通过。提交前复跑离线 pytest：101 通过、1 项真实 PG 冒烟按默认跳过。证据见 [E2 实现复审](PSIS/docs/tool/psis-工艺模型编辑器-E2-实现-复审_codex_20261213.md)。

## 2026-12-12 — PSIS 工艺模型编辑器 E1 数据基础

- 新增 `PSIS/src/psis/topology/`，提供设备索引、独立映射、有向多重图、基准许可校验和本机版本化模型存储。
- 增加 `topology` 可选依赖、随包 JSON Schema、脱敏草稿与发布样例。缓存查询和拓扑共用设备键解析。
- T01–T12 和既有缓存查询均随 PSIS 离线回归核对。证据见 [E1 实现复审](PSIS/docs/tool/psis-工艺模型编辑器-E1-实现-复审_codex_20261212.md)。

## 2026-12-10 — PSIS 首版：缓存区在制车身查询

- **定位**：PSIS 子项目首个功能实现——按缓存区 `process_area` 标签查询在制车身（只读 `ods.rb_position_data`），产出 `area_summary.csv`（9 项计数）+ `vehicle_details.csv`（逐车明细）。执行 spec = BM 任务卡 `psis: 实现缓存区在制车身查询首版`（to-spec 生成），口径原件 = `PSIS/docs/PSIS_缓存区在制车身查询_首版输出规范.md` V0.1。
- **产物**　`PSIS/src/psis/cache_query/` 包含数据契约、配置读取、PG 只读查询、聚合、CSV 发布和命令行入口。每次查询发布一个独立快照目录，区域汇总及逐车明细一次发布。工程配置及脱敏测试样例位于 `PSIS/`。
- **验证**　提交前运行 PSIS 离线测试，26 项通过，1 项真实 PG 冒烟按默认设置跳过。面漆 2 线后缓存真实 PG 只读验收仍待执行。
- **数据位置**　滚床配置及现场数据位于 `PSIS/data/`，生成的快照位于 `PSIS/outputs/`，两者按 Git 忽略规则在本机维护。

## 2026-11-28 — `.env` 三层制治理落地：代码默认值漂移修复 + 测试门升级为四道门 + 模版孤儿键修复 + `.env` 对账（codex 独立评审「有条件通过」意见全部采纳）

- **定位**：三方一致性扫描发现代码内置默认 = W1 时代出厂值（`DSS_GATE_THR_DAY=0.15` 现行 0.12；`DSS_LEARN_WIN_START/END=2026-04-14/08-15` 现行 `08-22/09-30`）——裸 worktree/CI 会跑旧政策；叠加当日 21:14 W6 监测工作流改模版 +6 键致本地 `.env` 落后，暴露配置漂移无人守门。用户拍板三层制方案，派 codex-env（新 pane）独立评审后按 v2 实施（报告 `output/env-governance-独立评审_codex_20261128.md`：D2 G4 条件式 + 显式物化法定配置、D5 测试排除消息串/区分注释声明/不得手工填预期值、D8 代码-模版例外表应为空，全部采纳）。
- **产物**：`spike_w3/common.py` 5 处（`gate_thr_day` 0.15→0.12、学习窗 04-14/08-15→08-22/09-30 + 旧注释修正）；`tests/test_env_coverage.py` 由「键声明」升级为 T1 键声明 / T2 值一致（仅模版有效赋值断言、缺失/空值区分、数值归一化、同键多读取点分别验证）/ T3 孤儿键登记（`DSS_2D_LEARN_ENABLED` 零读取点，实际开关 = `DSS_2D_LEARN_SEGMENTED`）/ T4 行为级断言（MANUAL 表达式键 4 项 + bootstrap 跟随死车窗 + G2 裸环境常设断言），SCAN_DIRS 补 `spike_w6`；`AGENTS.md` 新增「.env 三层制与默认值规定」（含 override 清单、法定配置基线、自主调试红线、worktree 配环境、对账检查点）；`.env.example` 2D 段注释指认现行入口；本地 `.env` 对账补齐 6 键 `DSS_W6_MONITOR_*`（110/110 键，唯一值差 `DSS_PLAN_ANCHOR_ENABLED` 0/1）。
- **验收**：G1 `pytest tests/test_env_coverage.py` 7/7；G2 裸环境 asdiff diff = 恰好 3 字段（`plan_anchor` 保持 0，其余 44 字段零变，基线 `scratch/env_v2_baseline_{before,after}.json`）；G3 开发机 `.env` 生效值零 diff；G4 法定回放「给定相同、显式物化法定配置」下零影响（`replay_m5_w5.py:156` 硬覆盖学习窗 + 本修复后裸环境日班阈值亦为 0.12）。
- **踩坑关联（PITFALLS P42）**：python-dotenv 1.2.3 把 `KEY=   # 注释`（空值 + 行内注释）解析为含注释文本 → 空值一律显式引号 `KEY=""`；`.env.example` `DSS_BYPASS_DWELL_MAX` 已修为 `""`（同日）。

## 2026-11-26 — 2026 生产计划簿 V2 升级：plan_extract 源簿切换 + 317→332 天（旁线数据更新；独立复核 27 天 0 偏差；仅源簿路径 + 排序键点号修订兼容）

- **定位**：用户以 `2026每周生产计划V2.xlsx` 替换源簿（原 `2026每周生产计划.xlsx` 已被改名 V1），要求核对提取正确性并更新数据、日期重复以后面 sheet 覆盖。V1→V2 全簿 cell 级比对：+5 张新 sheet（`KW46 (2)` 11-09~15 / `KW47` 11-14~22 / `KW47.2`·`KW47.3` 11-16~22 点号修订 / `KW48` 11-21~30），`KW46` 基础表 14 格修订（11-12/13/14，均被后续表整条覆盖、终值不受影响），其余 common sheet 字节一致。
- **产物**：`plan_extract/extract_production_plan.py` 源簿 → V2；`sheet_sort_key` 兼容点号修订（`KW47.2/.3` → (47,47,2/3)，此前与基础表同键、仅靠 workbook sheet 序稳定排序侥幸正确）；输出 `output/2026每日作息与产量计划表.xlsx` 332 天（2025-12-20~2026-11-30）+ 桌面镜像。
- **覆盖归属（后者覆盖）**：11-09~13 ← `KW46 (2)`（11-12 终值 1150/1150→1170/1240、11-13 920/880→630/630）、11-14/15 ← `KW47`（11-14 综 11/11→8/8、690/810→630/630）、11-16~20 ← `KW47.3`、11-21~30 ← `KW48`。交叉验证：新 11-12/13/14 与 `plan_inbox/README.md` 所记 11-13 截图转录（1170/1240、630/630、630/630）逐格一致。
- **核验**：旧/新宽表 310 天字节一致、7 天变更 + 15 天新增；27 天（全新增 + 全变更 + 3 旧日抽检）× 20 数值字段从 V2 源簿 cell 独立重算 0 偏差；对账进车 332/332 OK、出车 273/332 OK（59 非 OK 天与 V1 逐一同日：48 源内矛盾 + 11 缺总计，均 06-17~10-09 区间，新增周全 OK/OK）；分班次表 665 行 = 1+332×2。
- **文档同步**：`plan_extract/README.md`（源簿/范围/覆盖 8 组/KW48 布局观察/对账统计）+ 根 `README.md` 目录/运行节；W6 计划日历（`dss.dim_weekly_plan` 现至 11-15）可据此扩至 11-30，待另派单。
- **A/B 班组列修复（同日发现）**：分班次表 A/B 列中班行误复用日班字母（11-15 班次标签提取的存量缺陷，如 11-16 源表 日A/中B 但两行均写 A）——中班行改用中班列值；宽表列语义不变（存日班班组字母）。全 332 天 A/B 对源表逐格复核 0 实际偏差（仅剩 21 天空值 + 8 天仅日班有值，均源表缺值非脚本丢失）；与 plan_inbox 截图转录（KW46 日B/中A、KW47 日A/中B）一致。

## 2026-11-17 — 工艺区探测点地图 v2 轨道+带范式（3 全长轨道 × 11 工艺带 + 右端跨线支线轨，146 核心站）

- **定位**：v1 三车道版 11-16 关账后，用户 11-16 grill 拍板 v2 轨道+带范式——数据层复用 v1（placed/traf 不动），只换渲染；11-17 交付。
- **产物**：`topology/build_process_zone_map.py` 新增 `render_map_tracks`（每站 station_id + 第二行站名、完整图例框、主流 15 边全黑粗实线 / 回流 12 边彩色虚线、环色按 ROLE_COLORS 键序取主角色 R11）；main() 并行产出 `output/工艺区探测点地图-轨道_<日期>.png`（PNG 不入库，定版靠自检 md5 对钉）；T4 自检纳入 v2 md5（同参双跑 + PYTHONHASHSEED=42 子进程逐位一致）+ 146 核心站零遗漏断言。
- **踩坑**：P41 渲染函数不自含字体 rcParams → 产出随调用序漂移（53KB/1px，独立复检图 ≠ 交付图）→ v2 函数内显式设字体自含；P40 拓扑 json 节点 stage 滞后 catalog（39/217 陈旧）→ stage join 一律走 catalog。

## 2026-11-16 — 工艺区探测点与读写站可视化地图全链关账（docs/30 spec v2；T0–T5 六票闭环；定版基线 PNG 5028×1406）

- **定位**：全厂 231 站（217 物理 + 10 规划 + 02IS120 登记）的静态参考地图——11 工艺区长条块 ×（3 车道 + 通用区）、L1–L4 四级站点、主流 15 边 + 回流五类箭头（car_count 聚合）、三单体边界竖虚线、bypass 黑顶/报交移载张力徽标。只读 `topology/*.json`，不连 DB，确定性重跑字节级一致。spec = `docs/30`（qoder 立项复审 F1–F12 + 用户 D1–D4 拍板 → v2 修订 R1–R13）。
- **产物**：`topology/build_process_zone_map.py`（落位引擎 + 流量聚合 + 渲染 + 图例/自检/确定性，851 行）+ `tests/test_process_zone_map.py`（37 测试全绿）+ `output/工艺区探测点地图_20261116.png`（md5 870eebf5…，定版基线）/ `-图例_20261116.csv`（231 行，86b3bb87…）/ `-自检_20261116.json`（383 边全量分类清单，8f810590…）。
- **复审闭环（qodercn 只读，`output/工艺区探测点地图-复审_qoder_20261116.md` §1–§12）**：初审无 P0，P1×2（§6.5 无文字重叠 / §6.3 全量分类清单产物缺失）+ P2×12（spec 措辞 4 处修、徽标措辞恢复、死代码 3 处删、分类域限定反向+块内环、数字 6pt、近接受 1 项等）；五轮复验全闭环——P1-1 历经 4 轮修-验迭代（双排→单行回归/归一总量无效/full-bleed+单位 bug/fig_w 34 根治），§12 终审硬墨迹碰撞归零（仅 1 对 0.6px halo 相切豁免，块10 墨迹剖面 16/16 全白间隙）。
- **踩坑沉淀（PITFALLS 新增）**：matplotlib 默认 subplot 边距把 axes 压到 ~77.5% figure 宽，`bbox_inches="tight"` 后图宽由边距而非 fig_w 决定——密度布局的像素 pitch 被边距锁死；`ax.get_position().width` 是 figure 分数，算 px_per_unit 必须乘 `fig.get_size_inches()[0]`；herdr agent 长会话静默退出（缓冲只剩裸提示符），须在幸存 pane 重启重发。详见 BM 线程笔记 2026-11-16 段。

## 2026-11-11 — 2026生产计划提取脚本定版（旁线任务；pi 六维复审 P1–P7 全修闭环；11-15 拍板独立旁线目录 `plan_extract/`）

- **定位**：从桌面 `2026每周生产计划.xlsx`（51 张 KW 周表 + Sheet1）提取每日综合作息/分条线作息（MEB专线/Mix混线/PP上下线口）/备注/产量进出车，产出 `output/2026每日作息与产量计划表.xlsx`（317 天宽表 26 列 + 分班次 634 行 + 元数据审计表）+ 桌面镜像。旁线数据准备任务，非 W 波次、不连库、不写 dss schema。
- **复审闭环（pi，`output/2026生产计划提取-复审_pi_20261110.md`）**：六维只读复审发现 P1–P7——CPA2 锚点取错行（18 表伪差）/多版本整条覆盖致 6 天备注错位/MEB 出车无标签 31 行错位（7 天）/对账 total=0 隐藏 13 天矛盾/元数据未披露 2 个 7 天缺口周/列名与死注释。修复后独立重算复验：317 天 × 20 数值字段 0 偏差，进车对账 317/317 OK，出车 258 OK + 48 天源数据内部矛盾（带符号差额）+ 11 天`缺总计(+200)`显形，全部归因到源簿自身不一致（P5，需上报计划负责人）。
- **口径拍板（详见 `plan_extract/README.md` 与 BM 线程笔记）**：多版本表按 (周次,子周次,版本号) 排序后者覆盖前者；备注「后表未覆盖当天则保留前表」合并；CPA2 口径 = L1上线/L5下线（老版块行直取）或 L1/L5 Total（新版块+2）；MEB 含爬坡、出车具名 L5出车行优先；对账 = Total 行 vs 三分量之和，total=0 且 sum>0 标`缺总计(+sum)`。
- **目录**：2026-11-15 用户拍板从 `spike_w3/` 迁出为根目录旁线 `plan_extract/`（与 `plan_inbox/` 同族）；AGENTS.md 目录节 + README 目录/运行节同步；脚本文件名不变。另补提取两行班次标签：`生产班次 Shift`（A/B 班组，部分日空值）+ `综合班次 Shift`（日/中标签，全库 317 天 0 不一致，替代分班次表硬编码并作交叉校验）；宽表 26→28 列，对账终态无回归（进车 317/317 OK）。

## 2026-11-07 — 下游读写站标准化（45 站分类）与全厂三单体空间边界治理关账（CodeBuddy 复验通过准予关账；B1~B3 阻断项通过，M5部分/M7留痕）

- **定位**：下游连廊至法定出口及出站延续段 45 个读写站标准分类与工艺阶段定义对齐，空间边界（主车间/架空连廊/跨线独立建筑体）与网关语义治理。CodeBuddy (`cc`) 独立复审出具【需修订后通过】，经 B1~B3 阻塞项与 M1~M4/M6 改进项全量修订后，复验出具【复验通过，准予关账】（M5部分与M7未登记站转待办留痕）。
- **读写站分类与收尾段对齐（B1/B3/M1/M2）**：
  - 剔除 `topology/stations_catalog.json` 中与 `drawing_only_stations.json` 重复的 `04IS410`、`05IS230`，总条目严格恢复至 **221 条目**（217 MATCHED 物理站 + 3 EXCLUDED_EMPTY_SKID 排除项 + 1 DRAWING_ONLY `1J460RB`），规划/备用站 10 站。
  - 下游 45 站规范分类为：① `出站延续` 5 站（`09IS350/09IS360/K1IS225/K2IS165/K3IS230`，`POST_EXIT出站延续站，下线后交接，严禁入收尾段集`）；② `bypass黑顶` 10 站（`41IS315` 探测点 + `42IS*` 9 过程站）；③ `空腔注蜡` 30 站（4 连廊探测点 + 2 移载 + 6 F26 + 2 存储 + 5 F28 + 1 空橇 + 2 开门机器人 + 6 下线主干/出口 + 2 Purple 支线）。与收尾段常量 `SEG_SURVIVAL_STATIONS_38`（38 站）+ 5 POST_EXIT + 2 非物理条目完全对称。
- **拓扑与阶段映射优化（M3）**：
  - `topology/build_shop_topology_graph.py` 的 `stage_order` 清理 21 个历史死键，实现与 catalog 现存 46 个 stage 双向 1:1 精确映射（0 缺失、0 死键），重新渲染 `output/full_shop_topology.png`（217 节点、383 边）。
- **记忆与文档边界治理（B2/M4/M5/M6）**：
  - 恪守单一事实源硬边界，杜绝在全局指令中冗余列举站明细与长篇空间叙述。
  - `AGENTS.md` 与 `.claude/CLAUDE.md` 镜像消除 8 行漂移并对齐：修正 217 物理站/221 条目与「计算用站角色对照」节指向；补充 3 行空间硬规则（三空间单体、双环出环网关 `LOOP_EXIT_GATEWAYS` ⊂ `UNIVERSAL_EXIT_STATIONS` ⊃ `EXIT_STATIONS` 下线口，严禁混淆出环与下线）。
  - `README.md`「计算用站角色对照」表扩充「空间单体」列，修正 `LOOP_EXIT_GATEWAYS` 措辞为「主车间物理终点（双环解冻网关）」，严禁称「生产关账点」。
  - `GLOSSARY.md` 补充 `跨线独立建筑体`、`双环出环网关`、`出厂架空连廊` 词条；`42 回路` 补充 `_Avoid_: Bypass 42-41-42 回路`；更正第 340 行 `09IS360` 标注（澄清其为 `POST_EXIT` 延续站，非主下线口）。
- **审核门**：CodeBuddy 独立复审（`output/下游读写站整理与记忆方案-复审_codebuddy_20261107.md`，11 轮对话深度剖析，定性【需修订后通过】），全部阻塞项与改进项整改复验通过。
- **红线**：零删除原则（catalog 严格 221 条目）/ 双镜像同步（AGENTS.md 与 CLAUDE.md 零 diff）/ DB 只读（SET TIME ZONE 'Asia/Shanghai'）/ agent 不执行 git commit（呈报用户提交）。

## 2026-11-06 — 工单 B Phase2：计划量锚 + 条件门控落地 predict() + 生产接线 + 日志（开关 DSS_PLAN_ANCHOR_ENABLED 已开；三方确认 + 零 diff 铁证 + 法定回放 0 回退）

- **定位**：工单 B 架构翻转——从“自下而上逐车 rem 计数”换成“自上而下计划量锚 + 条件门控”（不依赖那张过期的 rem 表）。pi 候选臂经三方独立确认（pi/主 agent/codebuddy，PASS/max 逐格一致、无算错、无泄漏），落地为 predict() 新分支。**生产接线完成**（build_plan_anchor_tables per-date 因果滚动 + replay_m5_w5 构建 + A 实时 a_of）+ **日志 3 项**（每班 source + dim_replay_log 回退计数 + fallback warning）+ **开关已开**（.env=1，法定回放 0 回退）。
- **代码**：`spike_w3/common.py`（DSSConfig 加 `plan_anchor_enabled` + 6 参数 `p5_day/p5_mid/gate_thr_day/gate_thr_mid/gate_floor_day/gate_floor_mid/p5_window_days`，全 env 化）+ `spike_w3/predictor.py`（`plan_anchor_predict()` H_plan〔日=plan×因果份额 PF→1、中=plan−日班实际〕+ 双条件门控 + 回退 + **p5 per-date 键读取** + **A 缺失时 a_of 实时求取** + **fallback warning**）+ `build_plan_anchor_tables()`（静态 plan + per-date 因果滚动 share 28d/p5 56d+act≥50/day_act 16:30 封口，防泄漏）+ `predict()` 接入 + `spike_w3/replay_m5_w5.py`（load_tables 后构建 plan-anchor tables + rows.append 记 plan_source + dim_replay_log 回退计数）+ `spike_w3/02_shadow_replay.py`（run_rolling 记 plan_source）+ `spike_w3/alert_engine.py` + `spike_w3/dashboard.py`。
- **p5 滚动学**：codebuddy 复审定案 **56d**（非 28d——p5 是门控判别参照要慢变，28d 会被近期慢段吸收进基线、稀释判别力）+ act≥50 排停产/半产离群。窗长 `DSS_P5_WINDOW_DAYS=56` 定死，值天天重算跟数据走（不写死 0.472/0.556）。
- **TDD**：`tests/test_w3_plan_anchor.py` 12 单测全绿。
- **验证**：影子回放逐格复现探针（KW42 5.09%/9-11、KW43/44 1.40%/15-15、全26 3.18%/24-26）；**法定回放（replay_m5_w5）0 回退、G2 5.09%/9-11 PASS**（source 分布 10 plan_anchor + 5 plan_anchor_gated）；零 diff 铁证（开关关五臂 maxabs=0.000000）；812 全量测试过（仅 db_smoke 既有失败）。
- **审核门**：codebuddy Phase2 复审 + 修复复验 + **生产接线 gap 复审**（`output/工单B-生产路径plan-anchor接线gap复审_codebuddy_20261106.md`，证实 gap：开关=1+没接线=法定回放静默回退 pred=A −58%，紧急拨回 .env=0，三层拆分接线方案）。
- **打开前置已清**：N-b day_total 口径（用户拍板选项 B：整日目标=total_plan，delta≡0 green，逐班告警为主信号）；reliable=False 帧已修（跳 scope）；生产接线完成（build_plan_anchor_tables + 日志 3 项）；仅剩 N-c day_act=0 伪零（低）。
- **治理**：`docs/replay_registry.md` 登记 plan-anchor **生产臂**（状态=生产、开关已开、法定回放 0 回退）；`docs/retrain_protocol.md` 加架构变更注记（rem 表降为回退 + p5 56d 滚动学口径 + 参数动态/静态）。
- **红线**：不覆盖生产学表（dim_remaining_time md5=2e9df007 不动）/ 冻结基线不碰（md5 0e984447）/ DB 只读（SET TIME ZONE 'Asia/Shanghai'）/ agent 不 commit（本次例外：用户明确“帮我提交”）。

## 2026-11-06 — topology 数据驱动代码与数据正确性核查 + 6 项整改关账（agy 复审 5 项+2 新发现 / 复验 6 项全 PASS）

- **定位**：核查 `topology/` 数据驱动代码与数据正确性（官方点表对齐后）。主 agent（pi）查 5 项缺陷，agy 只读复审独立 PG 复证全部成立并追加 2 项新发现（投影伪边 + DRAWING_ONLY 漏滤），pi 整改 6 项后 agy 复验 6 项全 PASS 零回归。
- **缺陷与整改**：① `paint_shop_graph.py` 色漆/清漆标反（L3ACC=色漆先/L3ABC=清漆后，与 PG 实测相反：正向 L3ABC→L3ACC 中位 28.1min、反向 380min 返修）+ 1线把 400 当串联出口（实为 260↔400 盲端）→ 角色/边方向/盲端/docstring/query_demo/可视化标签全修；② `build_shop_topology_graph.py` stage_order 漏 4 种 stage（面漆/UBS/Audit·HRK/UBS准备 = 9 站静默 fallback 错位）→ 补全 40 种覆盖 + 清 4 冗余 key；③ `append_48_stations.py` 死代码（schema 断言与现 catalog 100% 不匹配、跑即崩、末尾覆盖写 catalog）→ 封存至 `scratch/archive/`；④ 产物陈旧（210 节点/窗口卡 10-29）→ 重生成 217 活跃节点 + 8 补录站纳入 + 1J460RB(DRAWING_ONLY)与 3 空橇站排除 + 窗口动态；⑤ 边生成器在 `scratch/`（管线割裂）→ 归位 `topology/regen_transitions.py` + 硬编码窗口改动态 `SELECT MAX("DATE_EVT")`（现 11-02）；⑥ `__init__.py` 导出错版 + 数据驱动脚本返修回流误标物理直连 → 两版并存导出 + docstring 注明投影伪边（20IS225→23IS005 全厂 99.996%）。
- **新发现（agy + pi 独立 PG 复证）**：返修回流 `20IS225/21IS580→*IS015` 是限定 30 站子图后 LAG 跳中间站的**跨工段投影伪直接边**（全厂 20IS225 出炉 98,415 次/99.996% 先进报交出口 23IS005 中位 2.6min，21IS580 进点修补区 21IS565/22IS625，物理无直通打磨滚床）；`build_shop_topology_graph.py` 只滤 `EXCLUDED_EMPTY_SKID` 漏滤 `DRAWING_ONLY`，致 1J460RB(0 车 0 事件) 混入图成孤立虚节点 → 改 `status=='MATCHED'`。
- **产物刷新**：`major_transitions.csv` 383 边（转移 6,869,922→7,001,956，窗口 10-29→11-02 动态）· `shop_topology.json`/`.graphml` 210→217 节点 · `output/full_shop_topology.png` 重绘。
- **审核门**：agy 复审（`output/topology-数据驱动-复审_agy_20261106.md`，5 项全认同 + 2 新发现）+ 复验（`output/topology-数据驱动-复验_agy_20261106.md`，6 项全 PASS）。
- **红线**：DB 只读（SET TIME ZONE 'Asia/Shanghai'）/ 不碰 ods·dim·fct·mart·meta 与冻结基线 / 审核 agent 只读（agy 不改正代码）/ agent 不 commit（全部用户提交）。

## 2026-10-22 — W5 环内表 eff 键重学与分环窗刷新（学习器 --only-loop 模式 + 现网环内表基线替换为分环窗 eff 键表；A/B 三臂全门 PASS；本波待提交）

- **定位**：环内表（dss.dim_loop_remaining）两个叠加病灶——窗口漂移（停在旧窗 04-14~08-15，返修环 eff=1 高估 ~19h、MedAE 20.42h）+ 学习/消费键不一致（学习按净化 flag、消费按 eff，死行 n=7,324/796/385）。执行 spec = [[paint-dss 环内表按 eff 键重学与分环窗口刷新执行 spec]]（A 并入 B：同窗换键作 A/B 对照臂 + 分环窗影子表 A/B）。
- **代码（`spike_w1/01_learn_takt.py` +312 行）**：新增 `--only-loop` 模式——eff 键学习 SQL（分组键 flag→eff、谓词同形只换键列）+ eff 由与消费端同源双环状态机派生（非裸 139）+ 分环学习窗（`--eff1-win-*`/`--eff2-win-*`）+ 自校验重标定（S2a' 返修簇/S2b 黑顶归位/S4' 事件量独立界/S7 三出环网关站零行/S8 主线表指纹）+ 分环窗 meta 键（`win_start_eff1/2`、`n_eff1/2_events`、`key_semantics`）+ 版本锁定接入（覆盖前快照+日志，批准人+理由）；flag 键 SQL 逐字不变（冒烟比对），主线表/takt/future/主线 meta 键零触碰，消费端引擎零改动。
- **现网基线替换**：`dss.dim_loop_remaining` = 分环窗 eff 键表（eff=1 新窗 08-22~09-30 / eff=2 旧窗 04-14~08-15，2,540 行/78 站，指纹 2e872d92caba，与影子表逐位恒等）——环内锚点 MedAE eff=1 20.42→8.74h（锚点窗，≤9h 门）、长窗 24.14→9.92h，eff=2 no-op 9.06/9.08h；G2 改善 11.58→11.02%（锚点窗 15 班）/ 14.91→14.12%（长窗 63 班）；主线表 2e9df007aa 与全环兜底表 111f4e738e 指纹零漂移；死行已除。回滚护栏：`_bak_f9dd91d42f`（原 flag 键现网）/`_bak_bd1ba5aa3b`（Part A 产物）在库，版本日志 8 行。
- **新坑**：P29（窗边界约定差：日期串参数 vs 23:59:59 截止，跨协议锚点/事件量对比会错位；S4' 逐位相等误判 + 9h 绝对门误套长窗两度假 FAIL 的根因）。
- **报告**：`output/w5-环内表eff键与分环窗重训-研究报告_20261022.md`（验收：治理前置/代码改动/Part A 三门/影子表/A/B 三臂门判/现网替换/零漂移回归/范围外事项/证据索引）。
- **范围外（未动）**：主线表（学习谓词构造上已是 eff=0 人群）/ 环内表自身小格收缩（中位 N 34/36，缓做另立）/ 滑窗+漂移触发定期重训机制（另立）/ W2 表·节拍·前决策概率（已在新窗）。

## 2026-10-21 — W5 第三层负结果关账（D2-A 纯度规则 v2 重学学表 6,080→4,256 行/16 码 + S62 单车 ETA 价值验证 + 机制封存；原 10-20 头条 5.59%→3.48% 判为主线尾穿透伪影作废）

- **定位**：第三层四阶段执行（10-20 波）后，全体复审（cc+agy）发现纯度判据退化与主线尾穿透，用户拍板 D2-A 纯度规则 v2（(码,站) 翻转率≥90% 且 n≥30 才学 eff=0 行）重学，四臂全重跑 → **原头条 5.59%→3.48% 判为主线尾穿透伪影**（改善全部来自被删的 1,824 行低翻转 eff=0 行；删后四臂 raw 中位逐位=冻结基线 0.0558659、门判 FAIL）。S62 单车 ETA 最小验证进一步坐实：**“无害但无用”升级为定论**——单车口径对真分支车群（n=30,559）实质恶化（shift +26.3%、vehicle +8.7%，bootstrap 95%CI 不含 0；最差 B 域 eff=2 真分支 shift +174.8%），主线尾（n=41,718）零劣化。
- **处置**：`DSS_PATH_PRIOR_ENABLED` **永不打开**（保持 0）；第三层代码保留为**已验证的负结果**（正确性/安全性全过、价值为零且单车口径有害）；学表重学为 4,256 行/16 码（D2-A 纯度 v2）。
- **报告**：`docs/skiddest/目标位路径先验-完整项目报告_20261021.md`（自包含负结果记录）+ `output/w5-第3层-phase4-终局全厂G2攻坚-研究报告_20261020.md` §0 D2-A 勘误块 + `output/w5-第3层-路径先验单车ETA价值验证-研究报告_20261021.md`（S62）。口径与决策以 BM 线程笔记为准。

## 2026-10-20 — W5 第三层 SkidDest 多路径感知全波关账（Phase 1 底座 + Phase 2 联合学表 + Phase 3 G1 等价性 + Phase 4 终局 G2 攻坚；四阶段全验收门 PASS，门判 5.59%→3.48%【后被 2026-10-21 D2-A 勘误判为穿透伪影作废，见上条负结果关账】；commit d99b148/f951685/2bcfb6f/61d845d + 本波待提交）

- **定位**：预测引擎感知报文 209..213 位目标位码（SkidDest）——同站同车型车被写到不同目标位（返修区/点修补/黑顶 bypass）时剩余时间分布不同；用路径先验在零污染主线的前提下修正这批车。docs/27 v1.3 蓝图四 Phase 串行，基线防篡改贯穿全程。
- **Phase 1（底座，d99b148）**：`skiddest` 纯观测字段贯通流式管道（Event/VehicleState + 4 条 SQL 切片 `FROM 209 FOR 5` + 行映射 + 池内单点刷新），预测零扰动；G1 零 Diff 实证（PRED_DIFF_COUNT=0）+ 性能门 Δ+0.044µs（门余量 1130×）；20 条新单测，全套件 592 零回归；agy+cc 双审 PASS。
- **Phase 2（联合学表，f951685）**：`spike_w3/05_learn_path.py` 一次学全三域 20 码 → `dss.dim_remaining_time_by_path`（6,336 行/92,278 车/348,475 准入锚点；学习窗 04-14~09-30 全史、单位秒、三层回退、纯度双条件、N=distinct 车）；五道退出门全 PASS；两大发现：42280 不纯 eff=0 零入表（纯度护栏实战首验）+ 晚九月返工排队积压（小窗 p50 197h 真实信号）；新坑 P26（临时表无统计信息关联子查询退化 30+min）。
- **Phase 3（G1 等价性，2bcfb6f+61d845d）**：`spike_w2/eta_v2.py` 引擎契约层（`resolve_path_hierarchical` 三层回退 + `path_prior_admissible` 穿透准入 + `estimate_event_unified` skiddest 参数 + `DSS_PATH_PRIOR_ENABLED/DOMAINS` 开关；路径先验返回 raw 秒、命中 delay=0、α 单消费点不碰）+ 接线（`load_tables` path_rem 可选表 / `rem_of` 透传 / dashboard 单车 CLI）；G1 六门全 PASS（S2 复现 5.59%/4.52% + 消融 15 班零差异 + 穿透 0-Diff 6,055/93,136 事件逐位一致 + S10 同序 404,444 事件 0 不一致 + 护栏零行 + 全套件 671）；重大发现：S10 ETL 事件序工件（ID 序≠物理序，3 车实锤 + 学习窗 154 对逆序），用户拍板接受（P27）。
- **Phase 4（终局 G2 攻坚，本波待提交）**：`spike_w3/06_layer3_gate.py` 纯决策模块（M10 回归规则 + 配对指标 + 虚增峰值分类 + 终局门判五条件合成，29 条纯契约测试）+ 参数化回放驱动/评估器（scratch）；累积式开域 A→A+B→A+B+C 双臂影子回放：**中位 5.59%→A 5.31%→A+B 5.31%→终局 3.48%**，无域 REGRESSED，终局门判 **PASS**（硬条件 <5.59% + 法定 ≤10% + G1 零 Diff + 消融 0 差异 + 峰值门）；重大发现：α×路径交互（终局改善 α-on 口径 −2.11pp、α-off 仅 −0.11pp；低产日 α-off 过预测 +90% 被 α 钳制救到 +24%；agy 定性 = 低产日钳制 + 中位槽位竞争双重机理）；全套件 700 passed 零回归；零引擎代码改动（纯配置 + 对打 + 报告）。
- **红线**：基线五件套表零触碰（3,767 行/19 键不变性断言每波复验）/ `.env` 五件套窗口 08-22/09-30 冻结 / 切片铁律 M1 零错位 / α 纪律零违反 / agent 不 commit（全部用户提交）/ M6 隔离（Layer 3 不并入 M6 部署包 w5@18f1c28/2a1fa30）。
- **审核门**：四次派单——P1 双审 PASS / P2 单审（cc 配额中断，用户拍板降级先例）/ P3 单审 PASS（agy 14/14 对齐 + 3 已知发现独立定性）/ P4 单审 PASS with Minor（α 敏感性表列头算术歧义已闭环 + agy 机理定性已收录报告 §5）；cc 的 herdr pane 缺位（Phase 2 配额中断后会话未重建），按规则「agy 或 cc」派 agy 呈报知悉。
- **报告**：`output/w5-第3层-phase1-*`（双审）· `output/w5-第3层-phase2-学表溯源-研究报告_20261020.md` · `output/w5-第3层-phase3-G1等价性验证-研究报告_20261020.md`（含拍板注记）· `output/w5-第3层-phase4-终局全厂G2攻坚-研究报告_20261020.md` + 四份 agy/cc 复审报告。
- **遗留**：α×路径交互完整机理（立专门研究任务，不阻塞）/ S11 shift 模式 mean 删失处置（待用户拍板）/ 候选码筛选专门课题（backlog）/ docs/27「−1 天」措辞已勘误（本波）。

## 2026-10-18 — M5 内网在线验收关账：终审 FAIL（G2 中位 27.64%，11 计门班 2 PASS/9 FAIL），W5 上位生产候选、M6 接手（本波无代码产物，关账 = 运行验收收口）

- **验收结论**：M5 现场在线实跑（10-10 16:51 → 10-18 08:30，183h39m / 2,205 帧；旧引擎 = 04-14~08-15 旧训练窗、α off、无 M1 停工钳制/无 M2 Cap/无作息掩码）终审 **FAIL**——KW42 验收窗（10-12~17）12 班次，1 班 PF 停产豁免（D1 中，实际 3 台），11 计门班 **2 PASS / 9 FAIL**（仅 D4 日 +5.65%、D6 日 +5.86% 达标），班次级 |Δ实际| 中位 **27.64%**（范围 +5.65% ~ +148.26%）。
- **归因闭环**：中班系统性高估（M1 缺停工钳制，02:00 线停外推到 04:00，+27%~+96%）/ 日班积压跨班溢出（M2 缺容量约束，D1 +148% 转嫁 D2 超产）/ 早高峰流速无作息掩码（D3/D5 日班高估）/ α 全周期关闭——W5 Phase 1~4 四大机制（M1 停工钳制 / M2 Cap / 同窗重训 / Phase 4 作息工时掩码）逐条命中，同窗影子回放 G2 27.64% → **5.59%**（稳态 4.52%，7/11 达成）→ **W5 定案生产候选版本**。
- **夜间窗 DB 定性修正**：10-11/14/15/16/17 夜间为事件流延迟非停线（全表 259 站无零事件段，恢复帧 A 跳变与各班 DB 终局精确相等 +27/+33/+58/+8/+16/0）；下线段每晚 01:30–03:20 真停；真·全厂停线仅 10-11 深夜 7.4h 与 10-13 两段——B3「移交模式A=真停线」过度定性，验收判分不受影响。
- **审计产物**：`output/m5-在线日志全周期审核-复审_agy_20261018.md`（agy 全周期终审）· `output/w3-m5-运行数据评审_20261018.md`（Pi 运行数据评审：夜间窗三态定性 + cross_check 观察 + 死车峰值 16 定性）· `output/w5-m5回放效果评估-研究报告_20261018.md`（W5 影子回放效果）· cc 独立改善机会分析/评审（`output/w5-第1层-改善机会分析_cc_20261017.md` 等）。
- **交接**：M6 内网在线验收（KW43：10-19~23，7 计门班）已立项，D0 部署 + 冒烟通过（run_tag=m6），D1~D5 在线运行中（守护循环 10-18 16:15 启动）。

## 2026-10-18 — W5 在线守护接线与 M6 内网部署准备（Phase 4 作息掩码接线守护 + nominal_takt 单事实源去重与 env 声明全量补齐 + W5-cc 独立复核 4 阻断项闭环；全量 571 passed 零回归）

- **产物（生产守护接线）**：
  - `spike_w3/dashboard.py`：`build_t6_components` 初始化启动 `build_hourly_profile` 提取全厂作息工时剖面，每 5 分钟轮询计算中在 `build_frame_ctx` 注入动态有效工时预算与 M2 Cap 折算；`make_t6_hook` 支持 `cfg.nominal_takt` 优雅回退；
  - `spike_w3/predictor.py` 与 `dashboard.py`：抽取并导出 `derive_nominal_takt(sub_profile, shift)` 单事实源，消除剖面边界硬编码（日班 `{5},{16}`、中班 `{16},{0..4}`）双写漂移隐患；
  - `spike_w3/common.py`：`DSSConfig` 新增 `profile_start`、`profile_end` 及 `nominal_takt` 支持，支持通过 `DSS_PROFILE_START/END` 与 `DSS_NOMINAL_TAKT` 配置；
  - `spike_w3/alert_engine.py`：`AlertEngine._split_pool` 支持 `budget_sec` 有效工时预算判定；
  - `spike_w3/02_shadow_replay.py`：支持 `cfg.nominal_takt` 统一标尺覆盖；
  - `.env.example` 与 `.env`：对齐 W5 重训窗口（08-22 ~ 09-30）与 Phase 4 长窗（04-15 ~ 10-15），补齐全量遗留参数声明（`DSS_CONSOLE`、`DSS_SNAPSHOT_DIR`、`DSS_PLAN_CSV`、`DSS_G4_HARD` 等）。
- **W5-cc 独立复核闭环（4 大阻断项已解决）**：
  - A1 打包源：工作区 6 个核心接线文件须由用户先执行 git commit 提交入库后再使用 `git archive HEAD` 打包，防止内网漏带 Phase 4 代码；
  - A2 收账命令：纠正 `04_m5_acceptance.py` 的 `--dates` 参数逗号分隔语法；
  - A3 验收口径：明确终审判定口径为 7 个有效班次逐班 $|Δ实际| \le 10\%$ 刚性门；
  - A4 维表 Dump：明确必须导出包含 `dss.dim_weekly_plan` 历史排产的完整 14 张表。
- **测试**：全量回归测试通过（571 passed）。
- **BM 资产归档**：
  - 任务笔记：`basic-memory/tasks/paint-dss-m6-内网在线运行与验收`
  - 线程笔记追加：`basic-memory/projects/paint-dss/涂装车间-dss-方案设计与开发路线`
  - `Task Board` 任务台账同步登记 `paint-dss M6 内网在线运行与验收` (in-progress)。

## 2026-10-17 — W5 Phase 4 作息工时掩码（预测端有效工时积分；6 票垂直片；agy 两轮复审定案+抓 2 bug；样本外回放 10-01~15 G2 11.28%→8.66% 含异常日无条件进 ≤10% 门；567 passed 零回归）

- **机制（agy 两轮复审定案 spec v2）**：废 v1 机制 2（钟点条件化=修 2 覆辙）/ 机制 3（改 actual 地面真值）；**真解=预测端有效工时积分**。数据源=长窗 PG 学全厂 `(班次型×工时档×日内小时)` 出口流速 P50 剖面（`build_hourly_profile` 纯函数，全厂聚合足够——EXIT 站计量、错峰就餐在出口汇聚为平滑复合凹陷）+ 行政 Sanity Guard 三门禁只读核验（日班午间低谷落 10-12h/午间+晚间降幅 25-65%/平稳段 CV<0.2 只剔已知作息凹陷留异常停线）。预测端消费：`w(h)=P50(h)/v_nominal`、`effective_hours=∫w(s)ds`（O(1) 逐段积分）、单车 ETA 判定 `(rem/α)≤budget_seconds`（替自然流逝加法）、M2 Cap=`cap_rate×effective_hours`（Cap 联动收缩）。严格班次型隔离（日班 profile 不污染中班）。
- **逐票**：票1 `build_hourly_profile`（长窗 PG，4 下线点产品车，归班窗 04:45-16:30/16:30-次日 04:45，周计划工时档优先+自学回退）· 票2 `phase4_sanity_guard` 只读核验（三门禁+中班校验，HourlyProfile 数据类）· 票3 `effective_work_seconds`+`effective_hours` 纯函数 · 票4 `predict()` 接有效工时（ETA 判定+Cap 预算工时+`hourly_profile`/`nominal_takt` 参向后兼容 None=名义工时）+ `run_rolling`/`run_anchor_predict` 接线 · 票5 验收回放 · 票6 全量回归+关账。
- **agy 复审抓 2 bug（已修）**：Bug1 `predict()` 缺 `nominal_takt` 时 fallback 取 `median(sub_profile)` 被夜半拖尾污染拉低 30.0 JPH→w=P50/30 反向放大中班工时 +23min（中班全线虚假膨胀）；修=改取稳定工时小时中位（剔 ramp/tail），中班稳定中位精准=38.0 JPH 对齐 takt 基线。Bug2 `build_hourly_profile` 半整点桶（日班 16h=0.5h/4h=0.25h/中班 16h=0.5h）绝对计数当 JPH 用双重打折；修=归一化为 JPH=计数/桶时长。
- **实测（修复后 10-01~15 样本外回放，报告 `output/w5-Phase4-作息掩码关账_20261017.md`）**：全厂 G2 全 14 班中位 **11.28%→8.66%**（含 3 极端异常日无条件进 ≤10% 门，较 Phase 3 基线降 2.62pp）/ 稳态 11 班 8.11%→7.47%。靶向：10-14_day +11.8%→+7.7%（早高峰真修）/ 10-13_day -1.6%→-9.6%（Bug2 修复回升）/ 10-10_mid +22.1%→+7.5%（Bug1 修复，中班虚假膨胀消除）/ 10-14_mid +6.6%→+6.1%（回收）。异常班外部物理异常非模型（10-08 国庆冷启动 -52.9%/-43.6%、10-11_mid 突发提前 4h 停工 +57.3%）。
- **红线**：不改 `build_takt_baseline`（修 2 覆辙）/ 不改 G2 actual（篡改地面真值）/ 向后兼容 `hourly_profile=None`=名义工时 / 严格班次型隔离。
- **定位**：**明确达成**（非 M1/α 的“必要不充分”）——全厂 G2 8.66% 含异常日无条件进 ≤10% 门；日班早高峰真修（Phase 2 复审定的 D3 日班高估唯一真解）；中班不仅未受作息掩码误伤反获正向收益。
- **审核**：agy 两轮复审（spec 方向纠偏：废机制 2/3+真解=预测端有效工时积分；数据源方案：全厂聚合足够+长窗 P50 免疫偶发故障+Sanity Guard 兜底+O(1) 落地）+ 验收回放复审（抓 2 bug）+ 终验 APPROVE（`output/w5-Phase4-终验_agy_20261017.md`）。
- **关键文件**：`spike_w3/predictor.py`（build_hourly_profile+effective_work_seconds+effective_hours+predict 接有效工时+修 2 bug）· `spike_w3/phase4_sanity_guard.py`（新增，三门禁只读核验）· `spike_w3/02_shadow_replay.py`（run_rolling/run_anchor_predict 接线）· `spike_w3/common.py`（ATTR_DAY_START/TANK_DAY_END 导出）· `tests/test_w3_hourly_profile.py`/`test_w3_phase4_sanity_guard.py`/`test_w3_effective_work_seconds.py`/`test_w3_phase4_predict.py`（新增）· `tests/test_w3_cap_predict.py`/`test_w3_cap_wiring.py`/`test_w3_stop_wiring.py`/`test_w3_run_rolling_stopmap_semantics.py`（向后兼容断言同步）· `scratch/tmp_phase4_replay.py`（验收回放 driver，只读 importlib 引 02_shadow_replay 原函数）· `output/w5-Phase4-{作息掩码-spec,数据源方案-复审,作息掩码-spec-v2,验收回放-复审,终验,作息掩码关账}_agy_20261017.md`

## 2026-10-17 — W5 Phase 3 四参数同窗重训（重训运行非代码改动；W1+W2 同窗 08-22~09-30；样本外回放 10-01~15 对拍 G2 13.77%→11.28%；agy 复审推翻 no-op；521 passed 零回归）

- **产物（重训运行，无主代码改动）**：`dss.dim_*`（W1 主 takt：dim_remaining_time 3767 行/dim_station_takt 7303 行/dim_future_flag 4485 行）+ `dss.v2_*`/`dim_expected_delay`（W2 8 表：cohort 4932→更少/expected_delay 1793→1352）全部重训到当前形态窗 **2026-08-22~09-30**；`.env` 学习窗同步切 08-22~09-30。loop 表（dim_loop_duration/loop_remaining）**有意保留旧窗 04-14~08-15**（新窗返工/黑顶样本薄 W1 S3/S4 FAIL + 工艺时长不随形态变）。
- **关键教训（agy 复审坐实）**：只重训 W1 `01_learn_takt.py` 会被未重训的旧 W2 表（`v2_cohort_remaining`，76.1% 在制车截胡）锚定 → 静态侧零变化 → 假性 no-op（两窗 G2 均 13.77% 是中位数数学巧合，第 7 位 -0.30pp/第 8 位 +0.32pp 抵消）。**必须 W1+W2 一起重训**才显效（Run 3 完整重训 G2 11.28%）。
- **实测（同窗 10-01~15 样本外对拍，报告 `output/w5-Phase3-完整重训关账_20261017.md`）**：Run 2 旧窗 W1+W2 = 13.77% / Run 1 新窗 W1+旧窗 W2 = 13.77%（零改善）/ **Run 3 新窗 W1+W2 = 11.28%（-2.49pp）**。日班早高峰真修（10-09_day 750→669、10-13_day 687→613、10-14_day 679→596）；个别中班过修（10-10_mid 394→425 +22.1%）；异常班外部物理异常非模型（10-08 国庆冷启动 -52.9%、10-11_mid 突发提前 4h 停工 +73%）。
- **自校验 caveat**：W1 新窗 S3/S4 FAIL（返工/黑顶 loop 样本薄→旧窗 loop 表兜底）；W2 新窗 W2-S3 FAIL（comp_excl 特定格 (2N54Y-,21IS565) 没进豁免集，minor）；全套件 **521 passed 零回归**。
- **定位**：必要改善但不充分（同 Phase 1/2），G2 仍 >10%，残余（日班早高峰线性外推 + 中班过修）转 Phase 4 就餐/作息日历掩码/时段条件化。滑窗+漂移触发定期重训机制未实施（本波一次性重训到固定窗，会随时间陈旧，另立）。
- **审核**：agy 独立复审推翻主 agent「no-op」误判（量测屏蔽 + 中位数巧合 + 逐班双向对冲），点出 W2 漏训是关键（`output/w5-Phase3-重训零效果-复审_agy_20261017.md`）。
- **关键文件**：`spike_w1/01_learn_takt.py`（--win-start 08-22 重跑）· `spike_w2/01_learn_v2.py`（--learn-start 08-22 重跑）· `.env`（学习窗 08-22~09-30）· `scratch/tmp_phase3_replay.py`（对拍 driver，只读 importlib 引 02_shadow_replay 原函数）· `output/w5-Phase3-{重训零效果-复审请求,重训零效果-复审_agy,完整重训关账}_20261017.md` · `output/w1_learn_sanity_20261017.md` / `w2_learn_sanity_20261017.md` · 回滚护栏 `dss.*_bak_oldwin`/`dss.*_bak_newwin`（库内表，非 git 产物）

## 2026-10-07 — W4.4h 班次型档延误实验（新表并存 + `DSS_SHIFT_TIER_DELAY` 开关默认 off；TDD 449→470 绿；KW37 双臂复测：off 零漂移逐位 / on G2 11.26→11.90 +0.64pp 未改善 → 拍板停线，开关保持 0、机制保留）

- **产物**：`dss.dim_expected_delay_shift` 新表（2,768 行 DAY 1,657/MID 1,111；学习 SQL `01_learn_v2.SQL_EXPECTED_DELAY_SHIFT` 与 `SQL_EXPECTED_DELAY` 同源同纪律 + 入口事件班次固定带 DAY [04:45,16:30)/MID [16:30,04:45) 归属；与现有 `dim_expected_delay` 并存、现有表冻结未触碰）；`eta_v2` + `entry_shift_of`（固定带纯函数）/ `resolve_expected_delay_shift`（车型→前缀→ALL，p50 列，双人群双门槛，缺行→None）/ `shift_tier_delay_enabled`（严格 1/0，默认 0）+ `estimate_event_unified`/`estimate_for_replay` + `entry_shift` 可选参数（缺省 None = 零漂移；shift 档仅接 DUAL_RING=1 路径）；透传链 = `02_replay_shift`（load_tables 新键缺表→空 dict + 计数循环 entry_shift_arr）/ `02_shadow_replay`（静态参照侧 + 尾带）/ `predictor.rem_of`（←VehicleState.entry_ts）/ `dashboard` 单车 CLI（入口事件单查询）；`.env.example` + `DSS_SHIFT_TIER_DELAY=0` 模版；`01_boot_online` 新表不进必填清单（可选表，注释注记）
- **测试**：`tests/test_w4_shift_tier_delay.py` 21 新增（固定带边界/回退链/双门槛/开关/零漂移/G1 parity）+ 两既有 stub 文件 +1 入口归属查询响应；全套件 **470 passed**（449 基线 + 21 零回归）
- **实测（KW37 M9 影子回放 09-05→09-13，报告 `output/w4-W4.4h-班次型档-KW37双臂复测.md`）**：off 臂零漂移 ✓（静态 11.63 / 滚动 off 11.26 / 滚动 on 13.99 与 10-06 基线逐位一致）；on 臂 G2 门指标 11.26→**11.90%（+0.64pp 劣）**（静态 11.04 −0.59pp / 日班中位 12.46 −0.76pp / 中班 7.34 −1.42pp / 逐班 9 改善 2 平 3 劣）；shift 行回退率 DAY 0.0% / MID 0.6% → **归因错配（入口班次 ≠ 计入班次窗）非数据量地板**；学习方向与 F-05 计数层暗示相反（2N54Y-@01IS205：DAY 185 > 共享 136 > MID 69min）；旁证（非门）：α-on 13.99→11.96（班次条件化与 α 自适应正向交互，留档）
- **结论（2026-10-07 拍板停线条件触发，如实）**：G2 未达「降 1–2pp」目标 → 不继续调参；`DSS_SHIFT_TIER_DELAY` 保持默认 0（= 现状零漂移）；机制（表 + 引擎 + 测试）整体保留，「计入班次窗」归属 = 未来重启候选方向；docs/15 §0.2 契约不动（未采纳）
- **同波输出（单车/班次回放核验系列，非代码产物）**：`output/w1_replay_10_sample_cars_kw39_mid.md` · `output/w4_replay_10_sample_cars_kw39_mid.md`（KW39 10 台旧式 vs W4 双轨）· `output/w4_replay_100_sample_cars_kw37.md`（KW37 100 台双臂）· `output/w4-KW37-影子回放.md/.json`（KW37 基线 11.63/11.26/13.99）· `output/w4-KW37-影子回放_{off,on}_4h.md/.json`（W4.4h 双臂）
- **关键文件**：`spike_w2/eta_v2.py` · `spike_w2/01_learn_v2.py` · `spike_w2/02_replay_shift.py` · `spike_w3/02_shadow_replay.py` · `spike_w3/predictor.py` · `spike_w3/dashboard.py` · `spike_w3/01_boot_online.py`（仅注释）· `.env.example` · `tests/test_w4_shift_tier_delay.py`（新增）· `tests/test_w4_engine_wiring.py` / `tests/test_w4_loop_exit_guard.py`（stub +1）

## 2026-10-07 — W4 关账：物理双环统一状态机 + 净延误第一迭代（TDD 297→449 绿；M10 8/8；G2 10.60%/11.26% 留痕 FAIL 关账；agy 计划审 + 定向审 + 二次审核通过）

- **产物（跨切重构，无 `spike_w4/`；W3 冻结红线仅最小契约扩展）**：W4.1 统一纯净抽取（`sqlbase._EV_BASE_SQL` 全史复现 + 消费端零改动坐实）→ W4.2 净延误学习（`dim_expected_delay` 1,793 格 + loop_dur 扩列 + 4 表前缀三层行 + 覆盖率报告）→ W4.3 统一状态机引擎（`eta_v2.resolve_effective_flag` + `estimate_event_unified` + `estimate_event_net_delay` ND retrofit；管道契约 flag137 + passed_oven + rem_of + 25IS 出环信号；dashboard 统一路径）→ W4.4 全量回放验证（W1 窗延展 / W2 班次 / W3 M9+M10 / doc10 对账 / KW38/39 跨窗）
- **关键拍板（详见 docs/15 + BM 线程笔记）**：D1–D8（含 D6 `DSS_DUAL_RING` 默认 1 / D8 烘房通道存储死车列已知假阳）；W4.4b (b)≡(d) shift 档 delay 改消费 `delay_p50_s`（mean 列肥尾否决）；W4.4c (α) 出环记忆 R3'（25IS 三网关置 `loop_exited` + 再过入口站重置 + 黑顶 '2' 同守；agy-2 二审裁决 (A) 接受实现偏差）；G2 留痕 FAIL 关账（W2 (a) / W3 (i)，不软化不删门）
- **验证（证据 = `output/w4-双环重构验证摘要.md` + 各波报告）**：全套件 **449 passed**（297 基线 + W4 新增 152）；W1 回放 186.6min（−3.9% 无退化，三估计器形态一致，主力/返工组 −9%/−14%）；W2 sc3 G2 = 10.60%（符号中位 −5.61→+0.71% 系统性低估消除；同机基线 9.02%）；M9 (α) 后 G1 逐班 14/14 + 全厂 0.374pp ✅（中班 0.565pp 边际）、G2 11.26% 留痕、残留 13 辆 4 类逐车闭核（无一 (α) 致因）；**M10 8/8 ✅**（G1 3.78pp / G1b 14/14 / G4 bad []）；KW38/39 跨窗无结构性恶化（门模式不变，交叉对拍 ≤2 台）；doc10 5 门对账闭合（ND=1 半迁移实测 11.00%/11.99% ❌ → 真回滚 = DUAL_RING=0 ∧ ND=0 语义澄清）；回滚 288/288 零 diff（DUAL_RING=0）
- **审核**：agy 计划审 1 轮（3 阻断 + 4 建议全修）+ agy/cc 双审（W4.2/W4.4b 各 1 轮）+ agy-2 W4.4c 一轮 + (α) 二次审核通过（2026-10-07）
- **关键文件**：`spike_w1/sqlbase.py` · `spike_w1/01_learn_takt.py` · `spike_w1/eta.py`（仅注释行形状）· `spike_w2/eta_v2.py` · `spike_w2/01_learn_v2.py` · `spike_w2/02_replay_shift.py` · `spike_w3/stream_pipeline.py` · `spike_w3/predictor.py` · `spike_w3/dashboard.py` · `spike_w3/common.py` · `spike_w3/02_shadow_replay.py`（零改动红线的明示例外 3 处：estimate_for_replay 分发 ×2 / SELF_CHECK_BAND 重锚 / 参数化）· `.env.example` · `pytest.ini`（新建）· `tests/test_w4_*.py`（9 文件）· `docs/03`（契约同步）· `docs/14`（v1.4）· `docs/09`（假阳类别节）· `docs/15`（关账）· `output/w4-*.md`（验证报告群）
- **跟办单（不阻塞 M5）**：P2×1（F1 YM33J- 净化效应诊断）；P3×7（ID/ts 乱序 7 辆 / 池 stale 守卫 3 辆 / dashboard 窗口查询 / F2 251 格覆盖 / 跨窗口径位移 / 回滚语义注记 / 09-26_mid 贴线根因）；第二迭代（doc10 深层链/返工组单车精度：SCC 切环 + 环类型条件化）

## 2026-09-29 — W3-M5 准备件：验收收账脚本 04 + 内网运行手册 docs/09 + agy 一审 5 项修复（TDD 297/297 绿；未 commit，待二轮审核）

- **产物**：`spike_w3/04_m5_acceptance.py` 新增（M5 验收收账 CLI：5h 锚点 Δ实际 ±10% 判分 / 实际终局 = 4 下线点产品车闭区间计数（日 [04:45,16:30] / 中 [16:30,次日按型]）/ 四桶互斥 reason（gated/actual_zero/stale/anchor_missing）/ 断流连续段归并 / 告警台账 / 多目录合并收账 + 同前缀 -rN 目录 WARNING；只读零库写）+ `tests/test_w3_m5_acceptance.py` 21 新增+ `docs/09-M5内网在线验收运行手册.md` 新增（阶段 0 / D0 checklist / D1–D5 PowerShell 自动重启循环 + 每日检查单 + 三张记录模板 / 收账 / 红线 / 排障速查 7 项）
- **agy 一审（BLOCK 3 阻断 / 2 中等）修复**：F1 = `spike_w1/common.py` DSN 支持 `DSS_DB_*` env 覆盖（`_dsn()` 纯函数 + `connect()` 现解析，此前硬编码 127.0.0.1 导致 .env 改了不生效）；F2 = `01_boot_online.next_grid_wait()` 纯函数 5min 网格对齐 + 漂移补偿（帧 ts 分钟恒落网格，M5 锚点帧可匹配）；F3 = `dashboard.resolve_run_tag` 显式 tag 幂等追加同目录（重启不再割裂 -r2）+ 04 多目录收账 + `find_sibling_run_dirs` 提醒；F4 = 04 结构化 reason 四桶互斥（旧 note 子串匹配会误判 actual=0 为锚点缺失 + STALE 双重计数）；F5 = 04 锚点按班次型（日 11h→10:00 / 10h→11:00 / 8h→13:00；中恒 21:30）+ 容差匹配 ±180s（旧硬编码 10:00 对 10h/8h 日班错锚）
- **验证**：全套件 **297 passed**（基线 270 + 27：M5 收账 21 + DSN env 4 + 网格对齐 2；分项见各测试文件）；冒烟 t6dry1 09-09 数字与修复前逐位一致（日 Δ实际 −10.4% / 中 +11.6% / 578+378=956，回填日预期 FAIL）；DSN 覆盖 / 网格对齐 / 显式 tag / 多目录均有独立单测
- **关键文件**：`spike_w3/04_m5_acceptance.py` · `spike_w1/common.py` · `spike_w3/01_boot_online.py` · `spike_w3/dashboard.py` · `tests/test_w3_m5_acceptance.py` · `tests/test_w1_dsn_env.py` · `tests/test_w3_snapshot.py` · `tests/test_w3_mainloop.py` · `docs/09-M5内网在线验收运行手册.md` · `scratch/tmp_m5prep_review_findings.md`（agy 一审）

## 2026-09-28 — W3-T6-lite 关账：控制台四件套 + 5min 快照 + ETA 菜单 + 主循环挂接（TDD 270/270 绿；干跑门 G0–G3 全过；agy 两轮审核 r1 BLOCK 全整改 / r2 PASS）

- **产物**：`spike_w3/dashboard.py` 新增（`active_shifts_at` 动态班次解析含跨日 union / `build_frame_ctx`+`render_frame` 纯函数帧渲染（班次轨 target=split_target 分摊、day_total 轨仅中班窗激活、池三分复用 `AlertEngine._split_pool`、pre 锚点「观测进度」无红黄绿、`[DSS] ` 前缀=G1 机械判据）/ `write_snapshot` 原子写 + tag -r2 防覆盖 + `validate_snapshot` / `compute_eta`+CLI `--eta`（仅 4 下线点、已出站=最近事件∈下线点∪POST_EXIT、n≥30 不猜数、返修标注）/ `make_t6_hook`+`build_t6_components`+`EngineGuardAdapter`）+ `spike_w3/01_boot_online.py`（`run_replay`/`run_wall_clock` +`round_hook=None` 默认零影响；main() console 门装配，装配失败 WARNING 不阻断）+ `spike_w3/alert_engine.py` 仅 +`deb_state()` 纯读（拍板⑥）+ `spike_w3/common.py` DSSConfig +3 env 字段（DSS_CONSOLE 严格 1/0 / DSS_RUN_TAG / DSS_SNAPSHOT_DIR，纯新增）；`tests/test_w3_{dashboard,snapshot,eta_menu,t64_hook}.py` 55 新增；全套件 **270 passed**（基线 215 + 55 零回归；分项 12/10/6/18/9，2026-09-28 agy 关账复审纠错）
- **红线核验（git diff）**：02/03/predictor/stream_pipeline 零改动；冻结代码唯一微动 = alert_engine `deb_state()`；`run_one_round`/`_render_status_line` 字节不变
- **拍板（2026-09-28「全部推荐」，六项）**：① ETA v1 仅 4 下线点 ② ETA 降级不猜数（无样本=显式报错/返修=环内残差+标注）③ G2 单日锚点 ±10% 软线 + 956 回填诚实注记 ④ 控制台默认 ON + pre 锚点观测进度 + replay 诊断「不适用」⑤ dry-run 窗 09-09 24h/288 步 ⑥ alert_engine 仅纯读 `deb_state()`
- **干跑门（报告 `output/w3-T6-lite-干跑报告.md`，证据 `scratch/tmp_t6_dry1_out.txt` + `output/snapshots/t6dry1/` 288 快照）**：G1 帧 288/288（中班帧 126 = 36 跨日 + 90 当日）+ console=0 两跑状态行序列（各 288）逐字一致 + 快照 288/288 schema 过；G2 锚点重算管线一致（A 精确 + grade 回推）：日 10:00 Δ+8.4% 绿 / 中 21:30 Δ−11.7% 超软线 1.7pp 如实报告（同刻全天 +4.6% 绿 = 班次间转移）；G3 ETA 全量对打 924 出口事件：skip 0.108%、中位 0.3s（K3IS055 固定段主导）、P90 342s / max 50min（L3ATK11IS02 方差）
- **踩坑沉淀**：`write` 工具整文件覆盖（追加必用 edit）；`run_replay` `while cur < end` 排他（288 步须 T_END=次日 00:00）；快照 Decimal 序列化；G1 回归判据 = 状态行序列（非全输出）；importlib 模块名禁含 `.`；帧告警键 = `sid`；中班 end 按型（MID_END_TIMES）
- **关键文件**：`spike_w3/dashboard.py` · `spike_w3/01_boot_online.py` · `spike_w3/alert_engine.py` · `spike_w3/common.py` · `tests/test_w3_{dashboard,snapshot,eta_menu,t64_hook}.py` · `docs/07`（v1.3 + 拍板 + 执行状态）· `output/w3-T6-lite-干跑报告.md` · `scratch/tmp_t6_dryrun.py`（门脚本）

## 2026-09-27 — W3-T1-lite 关账：周计划解析器（T1.1–T1.4 TDD 215/215 绿；M1-lite 离线验收 G0–G4 全过；agy 两轮计划审 0 阻断）

- **产物**：`spike_w3/plan_loader.py` 新增（CSV/Excel 双格式解析 + BOM + M/D 候选年算法（file_year±1 三候选、ISO 周双对齐、唯一性已证）+ 坏行收集不崩 + 跨文件合并（异值 ValueError 写库前抛）；persist_plan 文件哈希幂等 upsert（ON CONFLICT (plan_date) DO UPDATE 显式列清单，同事务失败回滚）+ `work_plan_file_meta` sha256；因果兜底 classify_completed_day（15min 桶阈值复用 shifts）/ infer_shift_causal（纯函数、同星期几众数）/ recent_shift_history（max_date 钳制：未观测日≠休、DATE_EVT<now 因果上界）/ resolve_shift（plan 优先→inferred））+ `spike_w3/01_boot_online.py` 接线（load_week_plan 三模式 / plan_note_text 三态 / replay_rest_days / load_rest_days 垫片委托 parse_csv（02/03 冻结回放器依赖，禁删）/ DSS_DIM_TABLES 12→13 / boot 顺序 ensure→check→persist（失败=警告不中止））+ DDL 两表 `dss.dim_weekly_plan`（plan_date PK）/ `dss.work_plan_file_meta`（inferred 不入库，2026-09-27 拍板①）；`tests/test_w3_plan.py` 41 新增 + `tests/test_w3_bootstrap.py` FakeConn 补 commit/rollback；全套件 **215 passed**（基线 174 + 41 零回归）
- **M1-lite 验收（报告 `output/w3-T1-lite-干跑报告.md`）**：G0 215/215；G1 plan_inbox 4 文件 23 行坏行 0 + KW38 逐格与用户确认值一致；G2 真库幂等（23 行 + meta 4 行，二次 0 写入，改一格→仅 7 行）；G3 真库 boot 两档（档 1 钉 09-24 23:27：池 837 逐字 / cross_check 0.358% / 13 表全 ✓ / STALE 预期；档 2 墙钟：0.12% ≤1% + STALE）；G4 兜底（空目录/缺日标注、缺计划日 total=None 不猜、无历史 (11,11,inferred) 不崩）
- **拍板（2026-09-27，全按推荐）**：① DDL 两表确认 ② 日/中目标拆分复用 `split_target`（零公式重复）③ 缺计划日 total=None 不猜（宁可不报不报假数）
- **踩坑沉淀**：Windows 文本模式换行回环（read_text/write_text LF↔CRLF）破坏文件哈希幂等——文件哈希比较/临时副本必须字节级（read_bytes/write_bytes）；plan_loader 本体 read_bytes 不受影响
- **关键文件**：`spike_w3/plan_loader.py` · `spike_w3/01_boot_online.py` · `tests/test_w3_plan.py` · `docs/06`（v1.2 + 拍板记录）· `output/w3-T1-lite-干跑报告.md`

## 2026-09-27 — W3-T4c + KW38 真前瞻计划模拟（渲染器窗自适应；用户原计划周 09-14~09-20 回测 M9 G2❌/M10 6-8 门；agy 独立复核 22/22 通过）

- **代码**：`03_alert_backtest.py::_render_report` 窗自适应 2 处（门判逻辑零改动，174/174 绿）：① 报告注记按 `all_day_final` 计划性质条件化（全 0 → 旧「实测回填」注记逐字保留；非零 → 真前瞻计划注记）② 硬编码计数标签（14/14、21 scope-day、shift scope 14、全天 7）→ 动态 `len`（KW38 窗实际 12 shift + 6 全天 = 18 scope-day；KW36/37 窗重渲染逐字不变）
- **KW38 模拟**（用户原计划，出车 810/980/980/990/940/800/0，行序经用户两轮确认；M9 经 scratch 包装器绕过 2 项 KW36/37 窗专属回归——固定带 [8.0,10.5] + scratch 对拍，其余门判全保真；M10 直跑；M9 328.9s/2016 轮，M10 346.5s）：
  - **M9**：G1 ✅（滚动==静态 0.19pp）G2 ❌（α=off 全厂 5h 中位 14.32% > 10% 硬线——线按 KW36/37 的 8.74% 标定；本窗 = 周内漂移（周二~四日班低估 11~26%）+ 周五崩产（中班高估 49.2%））G3 ✅ G4 ❌（α=off + G2 未达 → 不软化）。α 对打：全厂 on 8.69% 过线 / off 14.32%，但中班 on 16.67% 劣于 off 13.35% → **α 收益周依赖**（坐实 BM 挂账「α 窗/就餐日历」任务）
  - **M10（真计划 dfinal≠0，G1 首次诚实度量）**：G0/G1b/G2/G4/G5/G6 ✅，G1 ❌（21:30 锚点 vs 终局中位 5.55pp>5pp；逐日 8.52/2.55/3.47/2.42/19.47/7.62pp，剔除周五 3.47pp；21:30 零红）G3 ❌（miss 09-14_mid/09-18/09-18_mid/09-19_mid，真漏报仅周五 1 例）
  - **业务事实**：周二~四中班红警 = 真信号（中班实际 380/361/371 vs 拆分目标 490/490/495，产量向日班迁移；21:30 预测 405/395/347 误差仅 25/34/24 台，全周最准）；周一/周六零误报；**周五崩产（786 vs 940，−16.4%）= 21:30 锚点结构性盲区（崩在锚点后），23:05 黄（缺 68 台）→ 00:45 红（缺 104 台）自救**
- **agy 独立复核（2026-09-27，不信任复核：独立查库 + 重算 + 字节级对账）**：22/22 项通过，0 阻断 0 中；唯一低 = 执行方口头报「剔除周五 3.9pp」口算误差，正确 3.47pp（未污染产物，门判如实记 False）
- **数据转录教训（本会话沉淀）**：原计划表两条数值行靠「贴近实测」推断行序猜错（贴近实测的是进车计划——进车跟产线节拍走量级本就接近出口）→ **行序以表头标签为准，实测贴近度只能当辅证**；用户两轮纠偏后定稿
- **待拍板（不阻断 T1-lite）**：① G2 10% 硬线窗自适应化 or 保持（换窗=回归门，模拟跑用宽带）② 周五型锚点后崩产：加中班深夜二次锚点（23:00）or 接受为已知边界（B3 STALE 熔断兑底）；另 M3 交付物：段映射表 85 待确认站名待用户补
- **关键文件**：`plan_inbox/week_plan_2026KW38.csv`（用户原计划）· `output/w3-KW38-影子回放.{json,md}` · `output/w3-KW38-缺口告警回测.{json,md}` · `spike_w3/03_alert_backtest.py`（渲染器）· `scratch/tmp_kw38_m9_run.py`（模拟包装器）· `scratch/tmp_kw38_review_findings.md`（agy 复核清单）

## 2026-09-26 — W3-T4 关账：缺口告警 + 瓶颈定位（T4.0–T4.5 TDD 174/174 绿；M10 真库回测 8/8 ✅；agy 关账复审 0 阻断 0 中 2 低；G4 拍板 B）

- **产物**：`spike_w3/alert_engine.py`（split_target H 拆分 / grade 红黄绿 −5/−10 / Debouncer 双向 10min 物理时差 / Alert dataclass / AlertEngine：引擎自算 pred 防 M9 误差传递、双 scope（班次视图 + 全天主视图仅 [16:30, 次日 04:00) 激活 F10）、_split_pool 恒等式池=在制+瓶颈+no-ETA、STALE 冻结、naive ts 抛 TypeError）+ `render_alert_line`（双轨提示：班次红+全天绿 → 拆分偏置注记）+ `build_station_section` 两级段映射（前缀码 + profile 众数 n≥3）+ `02_shadow_replay.run_rolling` 加 `alert_hook`（默认 None 零生产影响）+ `spike_w3/03_alert_backtest.py`（M10 驱动：G0–G6 纯函数门判 + JSON/MD 双产物）+ `tests/test_w3_alert.py`（T4.0–T4.4 66 单测）；全套件 **174 passed**
- **段映射**（T4.2）：`output/w3-T4-段映射表.md` 259 站 = 174 自动 67% + 85 待确认（已呈用户，生产启用前补段名，不阻断关账）
- **M10 真库回测（09-05~09-13，2592 轮 5min 步 ~13min/跑）**：首跑 7/8（G4 旧「转换 ≤3」上限唯一失败 = 09-09_mid 确认转换 7 次）→ agy 关账复审（0 阻断 0 中 2 低）：139 步真库重放逐条验真 7 次转换全部 ≥10min 持续证据（最短间隔 20min）、伪影四类排除（A(t) 逐台闭合 / 死车清扫未跳档 / no-ETA 10–25 台微幅 / hook 与 M9 通路同态）、**物理根因 = 01:50–04:00 停线（2h10m 仅 2 台下线）+ 整夜贴红/黄分界线 ±10 台**、终局 378/478 = −20.9% 深红 → **用户拍板 B（2026-09-26）**：G4 终版 = 5h 锚点前 10min 窗口 [anchor−10min, anchor) 无确认转换 + 次数降观测项（JSON `G4_obs`）→ 重跑 **8/8 ✅**（G1 中位 3.87pp+零红 / G1b 14/14 / G2 21/21 / G3 4/4 中班 / G5 14/14 / G6 21/21；G4_obs = {09-05_day:2, 09-05:3, 09-07_day:2, 09-09_mid:7, 09-12_day:2}）
- **报告注记（agy 2 低已修）**：G1 诚实性注记（plan CSV 出车计划 = 实测回填 → all_day_final ≡ 0，G1 实际度量 21:30 锚点预测 vs 实际）+ G4 窗口开闭区间文档注记；`day_scope_bias_note`（09-12_day 班次红/全天绿 = F8 拆分偏置，不进 G3）
- **首跑踩坑沉淀（已修）**：Debouncer 属性名 current/pending/pending_since；G1 section `t0` 变量遮蔽顶层 datetime.now()（datetime−float）；G4 初版窗口 `t ≥ anchor−10min` 误判锚点后全窗口（正确 = [anchor−10min, anchor)）
- **关键文件**：`spike_w3/alert_engine.py` · `spike_w3/03_alert_backtest.py` · `spike_w3/02_shadow_replay.py`（alert_hook）· `tests/test_w3_alert.py` · `output/w3-T4-缺口告警回测.{json,md}` · `output/w3-T4-段映射表.md` · `docs/05`（v3 拍板版 + G4-B 终版 + 全勾）

## 2026-09-25 — W3-T3 关账：滚动预测 + α 自适应（T3.0–T3.3 TDD 108/108 绿；M9 影子回放三跑 ✅ G1–G3 过 + G4 软化；agy 三轮独立审核全闭环）

- **产物**：`spike_w3/predictor.py`（rem_of / a_of 有界闭区间 SQL / predict α 只作用 rem / build_takt_baseline P50+工时距 fallback / obs_window 3h 尾带截断 / AlphaTracker EMA β=0.3 + 同向 2 周期迟滞 + clamp [0.6,1.5]）+ `spike_w3/02_shadow_replay.py`（Step A 静态参照×2（W2 原窗：自检+对拍 / 延展窗：G1 对比侧）/ Step B 5min 滚动驱动（复用 T2 run_one_round/168h bootstrap/24h rebuild 生产语义）/ Step C p3_inproc+G1–G4 门判（按 DSS_ALPHA_MODE 分判）+报告）+ `tests/test_w3_{predictor,alpha,m9}.py`（10 单测）；全套件 **108 passed**
- **DSSConfig 19→23**（T3.0 +eta_stale_hours/learn_win_start/learn_win_end；M9 拍板轮 +alpha_mode，非法值 ValueError + env 覆盖）
- **M9 真库首跑（2592 轮，13min）FAIL 归因闭环（报告 (vi) 节，逐车对账 14 班 Δ 全精确吻合）**：G1 主因 = 静态窗尾盲区（出口 >09-14 在制车 132 台/84%；静态 spans 对出口表 INNER JOIN 抹除 1079 台窗内入口车）；其余 = F-1 偏斜残留 15（11 台车，毫秒级水位取证）+ P3/ETA/M7 口径差 14；**滚动引擎无新 bug**；G2–G4 = α 参数化追噪声（班次型分化：日班 5/7 改善 14.29→10.34%、中班 1/7 9.04→11.64%，病根 = 观察窗撞 18:30–19:30 就餐停工）；**α=off 9.79% ≤ 10% 达标**；agy 独立审核：「归因成立 + 选项可用」（0 阻断 / 2 中 / 1 低）
- **用户拍板（2026-09-25）+ 二跑（2592 轮，18.5min）✅**：① G1 窗尾 → 静态参照延展窗（尾 +7d 与 7d 前置边对称；容差 p3+2 维持；自检/对拍/基线保持 W2 原窗 8.74% 固定带）→ G1 逐班 Δ 最大 +5（首跑 +37）、全厂相对差 0.256pp / 中班 0.282pp ≤ 0.5pp ✅；② α → 门按 α=off 判定、生产默认 off（`DSS_ALPHA_MODE`，on=实验开关；G2 off 9.79% ≤ 10% ✅、G3 定义成立 ✅）；③ G4 软化默认（G1–G3 达成不阻断 + 敏感性数据；`DSS_G4_HARD=1` 恢复硬门）→ **总判定 ✅**；中班 α 修复（就餐工时日历）另立任务（Task Board：paint-dss 日班 α 启用与多周验证）
- **agy 审核轮 3（二跑关账复审，只读 + 真库重推）**：总判定「拍板落地保真 + 数字闭合 + 无阻断 + 残差可归因」——cls4 消除 14 班精确闭合（二跑 Δ = 首跑 Δ − cls4 台数逐班吻合）；p3 753→757 的 +4 真库核验（4 台首事件 09-16~18、回放窗内未出现，对 p3_inproc 影响 = 0）；残差逐车抽查（09-05_day +5 / 09-09_mid +5 逐台穿透，全归 F-1 残留 + P3 + M7，无新类）。2 条发现已修：中① 正式 JSON 补延展窗逐车明细（`static_ext_view`：5h I_bodies/A_bodies + p3 清单，产物自包含）+ 低① 报告/docs 注明 DSS_G4_HARD=1 仅 DSS_ALPHA_MODE=on 时有生产准入意义；M9 三跑（1585s）数字与二跑逐位一致（确定性）
- **真库踩坑沉淀**：psycopg2 本环境 `execute()` 返回 None（禁链式 fetch）；SQL 站名单引号（双引号=标识符，`_A_OF_SQL`/`_EXIT_HOURS_SQL` 潜在 bug 一并修 + 测试断言单引号形状）；MDS_DATA flag = 定长位 139（`SUBSTRING FROM 139 FOR 1`，`flag=` 正则全 NULL 勿用）
- **关键文件**：`spike_w3/predictor.py` · `spike_w3/02_shadow_replay.py` · `tests/test_w3_*.py` · `output/w3-影子回放验收.md/.json`（含 (vi) 归因与拍板闭环节）· `docs/04`（v2.1 + 拍板终版门判）· `scratch/tmp_w3_m9_{diff,diag3,diag5,diag6}.py`（归因工具）

## 2026-09-25 — W3-T2 关账：WIP 池 + 增量管道（T2.0–T2.6 全量，96/96 绿，KW37 干跑 GT 真值核对 0.11%）

- **产物**：`spike_w3/`（common 参数层 DSSConfig 19 项 / stream_pipeline 池状态机+增量流+护栏+重建+死车 / 01_boot_online 启动序列+主循环）+ `tests/test_w3_*`（7 文件 43 单测，全套件 96 passed）；`dss.work_alert_log`（死车审计表，DDL 懒建）
- **核心机制**：池状态机 R1–R7（连续同站幂等 / flag 继承 / 多次进出 / 中途收养 + POST_EXIT_STATIONS 双保险 + 动态历史锁 / BODY_TYPE 直取 / loop 计数 / tz 强制）；增量消费（ID 水位 + `:now` 上界 + skew 两档：窗内按车重算 / 更旧审计）；B3 三态护栏（NORMAL/STALE/RECOVERY + 四信号诊断 + 休班日降级）；B4 bootstrap（120h 同状态机回放，**3.7s**，交叉核对 0.36%）；M7 死车（120h 判定 / 复活 / 审计 + STALE 冻结）；主循环（consume → guard.check 唯一调用点 → dead_sweep 恒调用 → 审计）
- **F-1 丢行发现与修复（T2.6 干跑暴露，真库实证）**：consume 水位跳过系统性丢行（真库 0.37%/日 + 09-13 wm 中毒实案 ~11h 丢失，B3 正确报 203 轮 STALE）→ **周期 120h 全量重建**（`DSS_REBUILD_HOURS` 默认 24h，影子池原子置换，失败保旧池）+ **consume 拉取后按 (ts, ID) 排序再 dispatch**（52% ID/ts 逆序消除 per-car 子查询，回放 11h+ → 7.8min）
- **F-2 口径**：dim cross_check 为现态快照、历史时点结构性无效 → 回放验收门 = **GT SQL 真值核对**（120h 窗 GROUP BY，末事件站 ∉ 9 站对称差）
- **KW37 七天回放干跑（09-07→09-14，2016 轮，7.8min）**：池 885→1,105 峰→终态 943（873–1,075 带内）；死车 11 条（含 1 辆真车卡 10IS026 满 120h）；guard STALE 251 轮两段全可归因（周末停产尾 / 周日停产+丢行叠加，休班日降级生效）；**GT 核对差 1 台 0.11% ≤ 1% 过**（差异 = 空撬假号，真车零差）
- **质量门**：96/96 绿（W1/W2 零改动）；agy 三轮独立审核（T2.1 / T2.4 / T2.5+T2.6）阻断 0，中/低全部 TDD 修复；真库安全坑：全表窗口函数曾崩 Postgres → 一律 ts 区间有界 GROUP BY
- **关键文件**：`spike_w3/*.py` · `tests/test_w3_*.py` · `output/w3-T2-干跑报告.md`（定稿）· `docs/03`（步级计划 + 接口契约）· `.env.example`

## 2026-09-23 — W3 计划与地基：计划审核（B1–B7 闭环）+ 实施方案 + T2 步级计划 + 窗口口径拍板

- **W3 计划审核**（`output/w3-计划审核报告_20260922.md`，本地仓库 + 真库实证，tab2 agy 独立复核 7 条全部核实修复）：B1–B7 阻断项全部闭环——B1 死车阈值 8h 窗口实测 / B2 OCR 不需要 / B3 三态护栏 30min + 休班降级 / B4 回放重建 7 点定版 / B5 α 参数族定版 / B6 4 出站点计数确认 / B7 关键站 17 站 A 全量 + 7 日校准
- **实施计划**：`docs/02-W3开发实施方案.md`（T1–T6 task 级 + 接口契约快照，两轮外部审 7+8 条全修）+ `docs/03-T2详细开发计划.md`（T2.0–T2.6 步级 + §0 冻结接口契约，两轮审 7+8 条全修）
- **地基**：`DSS_*` 参数 env 化（python-dotenv + `.env.example`）；周计划输入规范 `docs/08` 窗口口径拍板（窗末 = 工时干满 + 30min 交班尾，含 8h 映射 + 通用拆分公式）；`plan_inbox/` 周计划文件夹（KW36/37 实测 + KW40 样例）；README 口径表 / AGENTS 约定同步

## 2026-09-22 — W2.1 强化关账：排班日历闭环接入（中班多算消除，KW36/37 全厂 8.08% 达标，全窗基线提升至 12.30%）

- **背景与根因定位**：排查确认 W2 中班 +16.06% 系统性高估的根因系缺少排班日历，自学（detect_mid_type）受凌晨炉区排空事件拖尾干扰将 27/28 个中班误判为 11h（04:00 截断），虚构 1.5~2h 工时多算 49 台；日班硬卡 16:30 近似无偏；就餐 15min P50 已均摊且 WIP 解耦无需建模，进日历作为 W3 自动停线免报警白名单。
- **排班接口落地（极简设计）**：`spike_w2/shifts.py` 新增 `normalize_shift_type` 与 `shift_windows(..., schedule=...)` 接口；业务层仅需录入 `10` / `11` / `休`，后台自动映射（10h 日 06:00-16:30 / 中 16:30-03:00；11h 日 05:00-16:30 / 中 16:30-04:00；休息日跳过）；无排班时自动 fallback 自学保证高可用；`tests/test_shifts.py` 增 3 项单测，全套件 **46 passed**。
- **KW36~KW37 真实排班实测与 Tab1 独立复现**：
  - 用户提供 09-05 ~ 09-13 真实排班，样本外无泄漏（训练集 04-14~08-15 零重训、零微调）；
  - 全厂逐班 @5h 中位绝对误差：原自学 10.44% → 排班停工窗末 **8.08% ✅（成功达标 ≤10%）**；
  - 中班中位绝对误差：9.77% 暴降至 **3.38%**，符号偏差从 +6.45% 几乎抹平至 **+1.39%**；
  - 10h 中班精准消除虚增（09-08 差 10 台/+2.82%，09-11 差 12 台/+3.38%，09-12 周六大产差 8 台/+1.39%）；
  - Tab1 独立实证对拍：全量 35 天逐比特 100% 成功复现，确认零数据泄漏；全窗 35 天外推中位误差从 14.16% 降至 **12.30%**。
- **关键决策与口径固化**：
  - 中班窗末严格尊重车间现场报表与交接班制度，定为 10h 到 03:00、11h 到 04:00；
  - 全厂 12.30%（好周 8.08%）固化为 **W2.1 强化基线**；日班冲产追赶与 YM33J- 返工长滞留偏差转 W3 动态流速吸收；
  - 突发故障停线推演（What-If 双轨制：自动感知 + 调度交互推演）确认作为 W3 核心待办；
  - 周生产计划与排班输入数据规范定案（`docs/08-周计划与排班输入数据规范.md`）：极简 4 核心字段，自适应全天总预警与工时比自动拆解，兼顾 Excel/CSV、文本、截图三种形态，训练 0% 依赖。
- **关键文件**：`spike_w2/shifts.py` · `tests/test_shifts.py` · `docs/08-周计划与排班输入数据规范.md` · `CHANGELOG.md`

## 2026-09-21 — W2 关账：班次级回放（v3 重锚定，固化 14.16% 离线基线，终局门转入 W3）

- **产物**：`spike_w2/` 四模块（common 复用 W1 基座 / shifts 班次日历 TDD / eta_v2 纯函数 TDD / 01 学习器 6 张 v2 表 + sanity / 02 回放器 D1' 门判）+ `tests/`（+33 单测，全套件 43 passed）；dss.v2_* 六表（周度 p 滚动 8 周 + 线别 cohort + 线概率 + 质量标记/补偿豁免 + meta）
- **回放验证（v3 终局，窗 08-16→09-19，进门判 59 班）**：
  - 修复计数规则无下界缺陷（v3 重锚定口径：`t + rem ≤ 窗末`，排除 38.3% 过期在制车误算）：全厂逐班 @5h |err%| 中位从 40.24% 骤降至 **14.16%**（符号偏差仅 **+3.41%**，总体近似无偏）；
  - 主车型表现：`IM186-` **7.81% ✅（已达标 ≤10%）**，`2N54Y-` **11.54%（逼近 10%）**，`YM33J-` **42.67% ❌（返工滞留人群偏置）**；
  - 多锚点 3/4/5/6h = 14.33 / 16.55 / 14.16 / 13.58%；⑥b A/B 净效果 −0.44pp；day 12.34% vs mid 16.06%。
- **学习器自校验修正**：W2-S2 阈值从 1000 降至实测匹配的 300（8 周滚动窗实测 343–810），解除 exit 1 虚假报错，S1–S4 全部 PASS（exit 0）。
- **关键决策与关账（用户拍板采纳方案 c）**：14.16% 固化为 W2 离线基线，≤10% 终局目标门刚性保持，未观测到的车间停线、夜间凹陷与返工滞留交付 W3 在线滚动预测吸收；W2 正式关账。
- **关键文件**：`spike_w2/*.py` · `tests/test_{common_w2,shifts,eta_v2}.py` · `output/w2-验证摘要.md` · `output/w2_replay_{shifts,models,gate,report}_20260921.*` · `output/w2_learn_sanity_20260921.md`

## 2026-09-19 — W1 关账：节拍学习器 + 单车 ETA 回放

- **产物**：`spike_w1/` 五模块（common 基座 / sqlbase 事件基座 / eta 纯函数 / 01 学习器 / 02 回放）+ `tests/`（DB 冒烟 + eta 单测）；dss 六张学习表（学习窗 2026-04-14→08-15，57,925 车 / 368.5 万事件）
- **回放验证**（样本外窗 08-16→09-18，22,817 车 / 139.0 万事件）：三估计器对打 Σ中位 114.1min / Σ均值 115.2min / 直接 211.4min；官方门 194.2min > 30min
- **门判关账（用户拍板 (b) 三项式）**：原 30min 单车门备注「结构性不可达」（误差地板 = 车间固有离散 IQR/2 1.3–17h）；结构性地板量化 + 中心偏差量化（主力车型入口符号中位 +44~+87min，记为已知偏差，W2 抓手⑤⑥ 修正）+ 机制验证（两车单车抽查 / 跨窗无漂移 / 6 轮评审）全部达成
- **关键文件**：`spike_w1/*.py` · `tests/*.py` · `output/w1-验证摘要.md` · `output/w1-门判修订_20260919.md`（+ `w1_gate_revised_20260919.json`）
- **W2 交接（设计要点 6 条，已录 BM）**：线别 cohort / 周度 p / 稀有长旅程车型 / 01IS045 不建模 / 站级质量标记 / 补偿净化

## 2026-09-19 — 前 W1：仓库初始化、环境与约定、W1 计划文档

- 仓库初始化（README 口径表 + spike 目录结构）；专用 conda env `paint-dss`（`environment.yml`）
- 全局 agent 配置（`AGENTS.md` + `.claude/CLAUDE.md` 镜像 + `.mcp.json` Basic Memory 接入）
- `docs/01-开发阶段计划.md`（W1/W2/W3 + 模块①③ + 用户输入清单）+ W1 执行计划（`docs/superpowers/plans/2026-09-19-w1-takt-learner-eta-replay.md`）
