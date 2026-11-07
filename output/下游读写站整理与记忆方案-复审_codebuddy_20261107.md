# 涂装下游读写站整理与全厂空间三单体记忆引用方案 — 独立复审报告

> **审核方**：CodeBuddy（cc，独立审核 agent）
> **任务书**：`scratch/codebuddy_review_task_20261107.md`（派发方 Antigravity，主开发 agent）
> **审核日期**：2026-11-07
> **审核产物**：`output/下游读写站整理与记忆方案-复审_codebuddy_20261107.md`
> **审核性质**：只读独立复审。按 AGENTS.md「审核/复核类 agent 只读原则」，未修改任何被审原件与主 agent 文档；发现问题以「位置 + 正确值 + 证据」回报，由主 agent 修改后交审核方复验。
> **最终裁决**：**需修订后通过**（不建议直接通过；亦不必否决）

---

## 0. TL;DR

主体事实基本成立，但存在 3 项阻断级问题，必须修订后再关账。

**成立的部分**（已复算）：
- 零删除规则成立：当前 223 条目（217 MATCHED / 3 EXCLUDED_EMPTY_SKID / 3 DRAWING_ONLY），相对 HEAD 提交版 213 条目，**删除 0 条**，新增 10 条。
- 下游 45 站恰为 2 种 Stage：`空腔注蜡` 35 + `bypass黑顶` 10；10 站 bypass 清单与任务书逐字一致。
- 拓扑渲染声明成立：MATCHED 节点 217、有效边 383（复算一致）；`output/full_shop_topology.png` 于 2026-11-07 18:01 重新生成（6,339,966 B）。
- 代码常量一致：`LOOP_EXIT_GATEWAYS = {25IS010,25IS110,25IS210}`、`EXIT_STATIONS = {K3IS140,1J440RB,K2IS075,K1IS135}` 与任务书、`README.md:58/60` 一致。
- **无生产代码直接消费 `stage` 字段**（全仓 grep：仅 `topology/build_shop_topology_graph.py` 与 `topology/drawing_only_stations.json` 消费），故 Stage 收敛**不会破坏现网运行依赖**；`stage_order` 对当前 45 种 stage 覆盖 0 遗漏。

**必须修订的 3 项（阻断级）**：
- **B1**：45 站把 5 个 `POST_EXIT_STATIONS`（出站延续站）并入 `空腔注蜡`，抹平了「4 法定下线口之前/之后」的法定边界，与 `README.md:45`、`GLOSSARY.md:68/72`、`docs/28 §8`、`spike_w3/common.py:74` 运行时断言冲突，构成潜在口径漂移与未来派生依赖风险。
- **B2**：`AGENTS.md` 与 `.claude/CLAUDE.md` 镜像失同步（AGENTS 改 217 站、CLAUDE 仍 193 站），且 AGENTS.md 现存物理查明数字（221 条目 / 1 DRAWING_ONLY / 193 站）与当前 catalog（223 / 3 / 217）不一致；方案拟再向 AGENTS.md 注入物理/决策事实 → 第二真相源 + 漂移。
- **B3**：`04IS410` / `05IS230` 同时存在于 `stations_catalog.json` 与 `drawing_only_stations.json`，且 `stage`、实际物理探头互相矛盾（双写冲突）。

**重要修订项**：Note 车数与同条目 `db_car_count` 多处不自洽；全库 stage 由 40→45、`stage_order` 66 键含 21 死键，与 agy 2026-11-06 复验 F2「40/40 零冗余」裁定不符；「主车间终点…关账点」措辞混淆 `LOOP_EXIT_GATEWAYS` 与 `EXIT_STATIONS`；「三单体」定义与背景 4 要素不一致；GLOSSARY 拟录 5 词条中 1 条与既有「42 回路」重复、1 条与「收尾段」重叠。

**遗漏排查**：无高频遗漏（`SEG_SURVIVAL_STATIONS_38 ⊆ 45`，差 0；2 万样探针中 ≥100 车的 29 站 100% 落在 45 内），但存在 7 个未登记的低频/空橇下游站与 1 个边界高频站（`25IS460`）归属未定义。

---

## 一、审核范围、基线与证据

### 1.1 基线

审核对象为**当前工作树**（`git status --short` 显示 15 个受管文件 M/D、多个 `topology/stations_catalog.json.bak*` 快照、若干未跟踪 output 报告）。对照基线取 `git show HEAD:topology/stations_catalog.json`（提交版）。两者差异显著，凡任务书用「原先 / 保持」措辞处，均须明确指代的是哪个状态。

| 指标 | HEAD 提交版 | 当前工作树 |
|---|---|---|
| catalog 条目 | 213（209 MATCHED / 3 EXCLUDED / 1 DRAWING_ONLY） | **223**（217 / 3 / 3） |
| distinct stage | 40 | **45** |
| `[探测点]` / `[过程站]` | 0 / 0 | **114 / 53**（另 56 条无标记） |
| 下游 45 站 distinct stage | 6（HRK 7、注蜡下线 8、出站连廊 5、车身下线 1、空腔注蜡 14、bypass黑顶 10） | **2**（空腔注蜡 35、bypass黑顶 10） |

任务书 §2.2 所述「10 种碎化标签 / HRK 4 站」对应的是工作树中间快照 `topology/stations_catalog.json.bak_downstream_stages`（223 条目、54 种 stage，含 `注蜡下线1线/2线/3线`、`注蜡连廊1线/2线`、`HRK 4`、`出站连廊`、`注蜡下线`、`车身下线`），**不是 HEAD 提交基线**。从 git 可复现的「原先」只有 6 种标签、HRK 7 站。审计留痕须写明该中间态来源，否则结论不可复现。

### 1.2 证据来源

- 原件：`topology/stations_catalog.json`、`topology/drawing_only_stations.json`、`topology/build_shop_topology_graph.py`、`topology/major_transitions.csv`、`spike_w1/common.py:33`、`spike_w2/eta_v2.py:125-157`、`spike_w3/common.py:41-74`、`README.md`、`GLOSSARY.md`、`AGENTS.md`、`.claude/CLAUDE.md`、`CHANGELOG.md`、`docs/22`、`docs/28`。
- 既有报告：`output/topology-数据驱动-复审_agy_20261106.md`、`output/topology-数据驱动-复验_agy_20261106.md`（F2/F4 裁定）。
- 主 agent 验证脚本（只读阅读/复跑）：`scratch/update_building_two_stages.py`、`scratch/verify_clean_bcd.py`、`scratch/verify_bcd_paths_consistency.py`、`scratch/data_driven_between_corridor_and_exits.py`。
- DB 只读核验：`analytics_db @ 127.0.0.1:5432`，一律 `SET TIME ZONE 'Asia/Shanghai'`；查询 `ods.carbody_history` 的 `SELECT DISTINCT/GROUP BY`（无写操作）。当前库 distinct 站 **259**，与 README/AGENTS 的「259 站」一致；通过（连廊出口 ∩ 法定出口）的产品车 **108,183** 台（数据已续更至 2026-11-02，超 README 所载 2026-10-18 快照）。

---

## 二、审核重点逐项回答

### Q1｜Stage 归一评估：是否完全合理？是否破坏其他未预期的依赖？

**结论：部分合理，但不「完全合理」。不破坏现网运行依赖，但破坏既有口径/法定边界，且引入潜在派生依赖与复验回归。**

#### 1.1 已核验成立

| 核验项 | 结果 | 证据 |
|---|---|---|
| 223 条目 / 217+3+3 | ✅ | JSON 计数 |
| 零删除 | ✅ HEAD 213 个 `station_id` 全保留，`DELETED=[]`；新增 10 = 8 MATCHED 低频真实车流站 + 2 DRAWING_ONLY | git show HEAD 对照 |
| 45 = 35 + 10 | ✅ | JSON `stage` 计数 |
| bypass 10 站清单 | ✅ 逐字一致 | `41IS315,42IS015/050/110/135/210/230/245/255/455` |
| 217 节点 / 383 边 | ✅ 复算一致（383 行边、383 个 distinct (u,v)） | `build_shop_topology_graph.py:17-24` + `major_transitions.csv` |
| stage_order 无静默 fallback | ✅ 当前 45 种 stage 全部命中，未覆盖 0 | `build_shop_topology_graph.py:115+` AST 解析 |
| 生产代码不消费 `stage` | ✅ 全仓 `*.py` grep：`stage` 消费方仅拓扑渲染脚本 | 见下 |

生产侧全部使用**站 ID 常量**：`EXIT_STATIONS`(`spike_w1/common.py:33`)、`POST_EXIT_STATIONS`(`spike_w3/common.py:49`)、`SEG_SURVIVAL_STATIONS_38`(`spike_w3/common.py:55-74`)、`LOOP_EXIT_GATEWAYS`(`spike_w2/eta_v2.py:157`)、`UNIVERSAL_EXIT_STATIONS`(`spike_w2/eta_v2.py:125-138`)。因此**目录 JSON 的 `stage` 字符串改写不会触发任何现网计算路径的回归**——这一点是本次整理最大的安全面，应予确认。

#### 1.2 不合理 / 风险（阻断级 B1）

把 45 站按 `stage` 拆开后，与法定站集的关系为：

```
45 = SEG_SURVIVAL_STATIONS_38(38) + 5 POST_EXIT + 2 非物理条目
```

精确集合差（复算）：

- `SEG38 − 45 = ∅`（38 站段集 100% 被 45 覆盖）
- `45 − SEG38 = {09IS350, 09IS360, K1IS225, K2IS165, K3IS230, 1J460RB, 35IS545}`
- 其中前 5 个正是 `POST_EXIT_STATIONS = ("09IS360","09IS350","K3IS230","K2IS165","K1IS225")`（`spike_w3/common.py:49`），后 2 个分别是 `DRAWING_ONLY`（1J460RB，DB 0 记录）与 `EXCLUDED_EMPTY_SKID`（35IS545，纯空橇 330 次）。

**问题**：这 5 站是「4 法定下线口**之后**的连廊/总装交接记录站」，不是注蜡工艺站。既有事实源一致把它们排除在收尾段之外：

- `README.md:45`：「出站延续站全集（5）：09IS360 / 09IS350 / K3IS230 / K2IS165 / K1IS225（连廊/总装交接站，99.97% 紧随 4 下线点）」
- `GLOSSARY.md:68`：「**5 出站延续站（09IS360/350、K3IS230/K2IS165/K1IS225）虽在下游 PLC 但属下线口之后 POST_EXIT，严禁入段集**」
- `docs/28 §8 第 2 项`（`docs/28:173`）：「5 个出站延续站…**严禁入段集**」
- `spike_w3/common.py:74`：**运行时断言** `assert not (SEG_SURVIVAL_STATIONS_38 & frozenset(POST_EXIT_STATIONS)), "5 出站延续站严禁入收尾段集"`

整理后，这 5 站的 catalog `stage` 变成 `空腔注蜡`，且 Note 写成「MEB/MQB 车型注蜡下线交付总装出厂站 [探测点]」。这**抹平了「下线口前/后」这一本项目最刚性的法定边界**——恰是方案 §3.1 红线自己要禁的「混淆」。

**未预期依赖的具体形态**：目前无人按 `stage` 派生站集，所以今天不会炸；但一旦有人（含未来 agent / OpenWiki 生成物）以 `stage == '空腔注蜡'` 重建「注蜡段站集」，将得到 **35 站**（含 5 个 POST_EXIT + 2 个非物理条目），与 `SEG_SURVIVAL_STATIONS_38`（38 站，含 4 法定出口、不含 5 POST_EXIT）既不等也不相容，直接撞上 `common.py:74` 断言，并污染 `06_learn_seg_survival.py:52-56`、`predictor.py:503` 的按站分工。这是典型的「文档层口径漂移 → 未来代码层破门」路径。

**另外两点**：
- 「45 站」不等于 45 个真实下游读写站：其中 43 个 MATCHED，1 个纯空橇排除项、1 个 0 车规划站。任务书 §2.2 措辞需修正口径。
- 任务书称「零删除规则保持：严格保持 223 条目」，但相对 HEAD 是 **213→223（净增 10）**；零删除成立，但「保持 223」只对 Stage 收敛这一步（`scratch/update_building_two_stages.py` 内 `assert len(items)==223`）成立，不应写成整波的性质。

#### 1.3 「消除碎化标签」只在 catalog JSON 内成立（重要级 M）

- `topology/build_shop_topology_graph.py` 的 `stage_order` 仍硬编码 **21 个已废弃/无对应 stage 的死键**：`HRK, 注蜡下线, 注蜡下线1线, 注蜡下线2线, 注蜡下线3线, 注蜡连廊1线, 注蜡连廊2线, 出站连廊, 车身下线, 报交, 报交检查, 点修补, 面漆, 面漆喷房, 面漆检查, 面漆烘烤, 色漆喷涂, 前处理, 返修准备, UBS缓存, PVC缓存`。即整理声称「消除」的标签，在渲染脚本里全部保留（无害但构成第二处残留）。
- 上游 stage 被细化为线别（`点修补→点修补1/2/3线`、`报交→报交1/2/3线`、`面漆→面漆1/2/3线`、`PVC→PVC1/2/3线` 等），全库 distinct stage **40 → 45**，`stage_order` 键数 **66**（注释 `:114` 仍写「36 种」）。
- 与 `output/topology-数据驱动-复验_agy_20261106.md:17,54-62` 的 F2 裁定直接冲突：该复验认定「现行 catalog 全部 **40 种 stage**，`stage_order` **40 键、无冗余无遗漏**，静默 fallback 消除，全部 PASS」。当前工作树已变为 45 种 / 66 键 / 21 死键 —— **agy 2026-11-06 的复验结论已不覆盖当前状态**，本波关账前须重新复验或显式说明演进。同报告 F4（`:19,84`）称排除「1J460RB 及 3 空撬站」共 4 个非 MATCHED，当前为 6 个（多出 04IS410/05IS230 两个 DRAWING_ONLY），进一步印证复验后仍有改动。

**修订建议（Q1）**：
1. 保留「2 种工艺 Stage」作为**工艺归属**维度，但**另立或保留「关卡角色」维度**（至少区分 `段内38 / 4 法定下线口 / 5 出站延续 / 非物理排除`），并在 catalog 中显式标注与 `SEG_SURVIVAL_STATIONS_38`、`POST_EXIT_STATIONS` 的包含/互斥关系；最简做法是把 5 个 POST_EXIT 从 `空腔注蜡` 拆出为独立 stage（如 `出站延续`），使「2 种 Stage」收敛为「3 种（含非工艺边界类）」或在 `note` 首段强制声明。
2. 明确写死「`stage` 不得作为段集/站集的派生源；站集唯一事实源 = `spike_w3/common.py` 常量」。
3. 清理 `stage_order` 21 死键、修正 `:114` 注释计数，重跑 agy F2 等价复验。
4. 任务书/文档中「45 站」「223 条目」「10 种碎化标签」分别注明口径与基线（含/不含非物理条目；HEAD vs 中间快照）。

---

### Q2｜探测点 vs 过程站判定：45 站定性是否准确？

**结论：主体判定准确，但存在 1 处判据不对称、1 处范围错配、1 类数字不自洽。**

45 站标记分布（复算）：`[探测点] 12`、`[过程站] 31`、`NO_MARKER 2`（`35IS545` EXCLUDED、`1J460RB` DRAWING_ONLY）。

12 个探测点：`32IS015, 32IS010, K1IS135, K2IS075, K3IS140, 1J440RB, 09IS350, 09IS360, L3ATK11IS01, L3ATK11IS02, 35IS025, 41IS315` —— 与任务书 §2.3 示例（汇流枢纽 / 机器人注蜡 / 4 大法定下线口 / 交付口 / 黑顶喷房）一致，加上连廊 1/2 道进站，定性**基本准确**：`41IS315` 是 bypass 段唯一核心工艺站，`35IS025` 是 B/C/D 汇流枢纽，4 个下线口 + 2 个交付口是宏观关卡，均符合「宏观推进探针」语义。

#### 2.1 判据不对称（建议修订）

连廊成对站定性不一致：

| 站 | note 关键句 | 标记 |
|---|---|---|
| `32IS015` | 注蜡连廊1道**进站**（主车间至跨线注蜡/Bypass建筑体） | `[探测点]` |
| `32IS010` | 注蜡连廊2道**进站**（主车间至跨线注蜡/Bypass建筑体） | `[探测点]` |
| `32IS130` | 注蜡连廊1道**出站**（**进入注蜡/Bypass车间**） | `[过程站]` |
| `32IS230` | 注蜡连廊2道**出站**（**进入注蜡/Bypass车间**） | `[过程站]` |

按「宏观推进探针 = 宏观阶段跃迁」的定义，「进入跨线独立建筑体」比「离开主车间」更应算宏观边界。若判据是「进站=探测、出站=过程」需写明；若判据是「跨建筑体边界」，则 4 站应同为探测点。另 `32IS408`/`32IS406`（连廊出站后主分流，6.00 万 / 1.50 万车，高频主干）标 `[过程站]` 而车流远大于部分探测点，也说明判据不是「车流量」，需在 Note 规范里补一条可执行的判定规则。

#### 2.2 数字不自洽（建议修订）

Note 中的车数与同条目 `db_car_count` 多处矛盾（下表为 JSON 复算）：

| 站 | note 所述 | `db_car_count` | 偏差 |
|---|---|---|---|
| `42IS455/050/245/210/230` | 0.50 万车 | 16,596 / 16,528 / 16,518 / 16,515 / 15,872 | 低报约 3.2× |
| `42IS110/135` | 0.15 万车 | 14,770 / 14,749 | 低报约 9.8× |
| `42IS015` / `41IS315` | 0.45 万车 | 10,651 / 15,017 | 低报 2.4~3.3× |
| `33IS338/440/450` | 0.78 万车 | 2,220 / 2,526 / 3,162 | 高报 2.5~3.5× |
| `K1IS135` | 2102 车 | 385 | 高报约 5.5× |
| `K3IS140/K3IS055/K3IS230` | 8.45 万车 | 68,504 / 68,452 / 68,508 | 高报约 1.23× |
| `1J440RB` | 1.81 万车 | 14,318 | 高报约 1.26× |

其余（`35IS025` 4.42 万↔44,177、`09IS360` 7.21 万↔72,114、`L3ATK11IS01` 7.00 万↔70,320 等）自洽。Note 数字显然来自另一套口径/窗口，与 catalog 自身 DB 统计列并置会造成读者误判。建议：**Note 只写角色文字，数字统一由 `db_car_count` / `db_total_events` 承担**；若必须保留数字，须注明口径与数据截止。

#### 2.3 范围错配（建议澄清）

`[探测点]/[过程站]` 是**全库**规范，不是下游 45 站的规范：当前全库 114 + 53 = **167 站**带标记，HEAD 为 0，经 `.bak`（18/2）→ `.bak_buyoff`（70/20）→ `.bak_downstream_stages`（108/30）→ 当前（114/53）逐步扩散；`topology/drawing_only_stations.json` 的 04IS410/05IS230 note 也被加入 `[探测点]`。任务书 §2.3 将其描述为下游整理的附属性动作，与实际改动范围不符；且 2 个非物理条目无标记，故「45 站全部完成 Note 规范化」措辞不准确。

---

### Q3｜记忆引用方案：分工是否符合 2026-10-06 知识库分工硬边界？有无漂移风险？

对照 `AGENTS.md:40-49` 硬边界逐项裁定（2026-10-06 拍板 + 2026-10-11 GLOSSARY 补充拍板）：

| 落点 | 方案内容 | 归属判定 | 裁决 |
|---|---|---|---|
| **BM 线程笔记** §3.4 | 追加「物理边界拍板 + Stage 统一收敛」决策事实 | 决策记忆（为什么/拍板了什么） | ✅ **合规**，且是本次唯一应承载「拍板」的地方 |
| **AGENTS.md / CLAUDE.md** §3.1 | 《全厂空间三单体与工艺边界红线》「强制注入全局认知…严禁混淆」 | 口径/决策句 + 物理查明信息 | ⚠️ **不合规风险**（见 3.1） |
| **README.md** §3.2 | 《三大物理建筑单体与关键读写站速查表》「空间单体→关卡站→代码常量」 | 物理查明信息 + 代码常量映射 | ⚠️ **不合规风险**（见 3.2） |
| **GLOSSARY.md** §3.3 | 5 个命名黑话词条 | 命名词汇 | ⚠️ **部分不合规**（见 3.3） |

#### 3.1 AGENTS.md 红线：第二真相源 + 现存漂移（阻断级 B2）

硬边界原文：「口径 / 决策理由 / 演进历史 → **只进 BM**（`README.md` 口径表是其快照）；OpenWiki 只引用出处」「读写站物理查明信息（PLC/工段/工艺阶段/进出口/车流）→ **只进 `topology/stations_catalog.json`**」「docs/ spec 里的状态 / 决策句 → **只作指向 BM 的指针，不拷贝状态本身**」。AGENTS.md 不在受 sanctioned 的快照清单内；把「主车间终点 / 建筑体归属 / 严禁混淆」这类**拍板结论**原文注入 AGENTS.md，等于新建第二真相源——BM 一改即漂移，与先例（`docs/21 §7` 真相源声明）同类。

更严重的是**该处现状已经漂移**：

- `AGENTS.md:42` 仍写「文件 **221 条目** = 217 MATCHED + 3 EXCLUDED + **1 DRAWING_ONLY** `1J460RB`」；实际为 **223 / 3 / 3 DRAWING_ONLY**（多出 04IS410、05IS230）。
- `AGENTS.md:63`「读写站查明字典」仍写「**193 站**」与「10-29 下游收尾段 4 站补录」；实际 217。
- `AGENTS.md:63` 与 `.claude/CLAUDE.md:63` 的指针「计算引用的核心站对照见 `README.md` **第 46 节**」为**失效指针**：当前 README 无编号节，站角色对照表是无编号的 `## 计算用站角色对照`（`README.md:51`）。任务书 §3.2「在原第 46 节前增设」沿用了这个失效锚点，插入位置无法定位。
- **镜像失同步**：`AGENTS.md` 已改「217 物理站」，`.claude/CLAUDE.md:63` 仍为「193 物理站」（`diff` 8 行）。`AGENTS.md` 文件头明示「改规则以本文件为原件，**两边同步更新**」—— 现状违反该规则。方案 §3.1 虽写「AGENTS.md & .claude/CLAUDE.md」都要改，但**先要把已存在的 8 行差补齐**，否则新红线又会只落一边。

**修订建议**：AGENTS.md 只保留三行——① 硬约束一句话（出环网关 ≠ 下线口，不得混淆）；② 指向 BM 线程笔记（口径唯一事实源）；③ 指向 `stations_catalog.json`（物理查明唯一事实源）。不抄站清单、条目数、建筑结论。同步修 CLAUDE.md 镜像、修 221/193 陈旧计数、把「第 46 节」改为「README 计算用站角色对照节」。

#### 3.2 README 速查表：重复 + 越界（重要级 M）

- **重复**：`README.md:51-68` 已有「计算用站角色对照（62 站）」，逐常量列出 `ENTRY/EXIT/LOOP_EXIT_GATEWAYS/POST_EXIT/UNIVERSAL_EXIT_STATIONS` 及站清单。再建一张「空间单体→关卡站→代码常量」表，会把同一批站 ID / 常量写两处，是 README 内部的第二个真相源（口径表快照只允许有一处）。
- **越界**：硬边界允许 README 承载的 physical station 例外只有「**计算用核心站对照**」；「三大物理建筑单体」「工艺边界」属物理查明信息（PLC/工段/进出口/车流）与口径决策，不属计算用对照。
- **锚点失效**：「原第 46 节」不存在（见 3.1）。

**修订建议**：不新增第二张表；在 `README.md:51` 现有表加一列「空间单体」+ 一段指向 BM 的注记即可；若坚持新表，则退化为纯索引（只列「概念 → 出处文件/行」，不含站 ID、不含数字、不含结论句）。

#### 3.3 GLOSSARY 5 词条逐一消歧（重要级 M）

GLOSSARY 自述「本表只裁决『叫什么』……不复制 OpenWiki 的结构 / 职责 / 运行路径描述」（`GLOSSARY.md:3-4`，`AGENTS.md:44` 2026-10-11 拍板）。

| 拟录词条 | 裁定 | 依据 |
|---|---|---|
| `Bypass 42-41-42 回路` | ❌ **重复，不应新建** | `GLOSSARY.md:64-65` 已有「**42 回路**」：「黑顶 bypass 段内 **42-41-42** 的回路状往返路线（路径 C 过 41…路径 D 不过 41）」。完全同义。应作为该条的 `_Avoid_` 别名收录。 |
| `跨线独立建筑体 (Detached Waxing/Bypass Building)` | ⚠️ **与既有「收尾段」重叠，需定义关系** | `GLOSSARY.md:67-69` 已有「收尾段 = 38 个读写站」（`SEG_SURVIVAL_STATIONS_38`），且明确 5 出站延续站「严禁入段集」。新词引入第二个空间概念，必须说明与之的包含/同义/互补关系；且正文只裁决命名，不得复制站清单/PLC/车流。 |
| `法定注蜡下线口 (EXIT_STATIONS)` | ⚠️ **近义重复** | `GLOSSARY.md:323`「当班下线」已用「**4 法定下线口**」、`:359` 已有「**专属出口**」、`:340` 已称「4 法定下线口之一」。建议作为既有词条别名，不新建。 |
| `出厂架空连廊 (Elevated Corridors)` | ⚠️ **词序不一致 + 消歧缺失** | 任务书 §1.2 写「**架空出厂连廊 (Corridors)**」，词条写「**出厂架空连廊**」，同一概念两种词形。且「连廊」在本项目已指两处：`GLOSSARY.md:76` 的「F25 入口连廊 4 站（32IS010/230/408/015）」与 `README.md:45` 的「出站延续站（**连廊**/总装交接站，09IS350/360 等）」。新词若不消歧会加剧混淆——正是红线要禁的那类混淆。 |
| `双环出环网关 (LOOP_EXIT_GATEWAYS)` | ✅ **基本合规**（无既有词条） | 但正文须避免复制站清单/结构描述，并注明其与 `UNIVERSAL_EXIT_STATIONS` 的包含关系（见 3.4）。 |

附带一处**既有矛盾**应在本次顺手消歧：`GLOSSARY.md:340`「1J440RB…**主下线是 09IS360**」与「4 法定下线口 = K3IS140/1J440RB/K2IS075/K1IS135」冲突（09IS360 是 POST_EXIT 出站延续站，非下线口）。新增「法定注蜡下线口」前若不修，GLOSSARY 内部将出现三套出口说法。

#### 3.4 关键口径措辞风险（必须修）

任务书 §1.1：「主车间终点以 3 个双环出环网关…为物理和工艺边界，**此为车间主线生产关账点**」。此句与代码语义冲突：

- `LOOP_EXIT_GATEWAYS = {25IS010,25IS110,25IS210}`（`spike_w2/eta_v2.py:153-157`）=「出环守卫站 / R3' 感知已出环、冻结 139 残留位」，是**双环状态机解冻锚点**，不是产量关账点。
- 产量关账真值 = **4 法定下线口** `EXIT_STATIONS`（`spike_w1/common.py:33`、`GLOSSARY.md:323`「当班下线 exit_by_end」、`docs/28 §1`）。
- 集合关系（复算，`eta_v2.py:125-138`）：`LOOP_EXIT_GATEWAYS(3) ⊆ UNIVERSAL_EXIT_STATIONS(37)`、`EXIT_STATIONS(4) ⊆ UNIVERSAL_EXIT_STATIONS(37)`、二者不相交；`POST_EXIT_STATIONS(5)` 仅 2 个落入 37 站集。**即「出环网关」与「下线口」不是互斥的物理两段，而是同一 37 站解冻网关集里两个不同语义的子集**，且 37 站集横跨主车间（25IS*）与跨线建筑体（32IS/33IS/34IS/35IS/41IS/42IS/K*/L3ATK/09IS360）。

方案 §3.1 红线「严禁混淆出环网关与下线口」方向正确，但方案自己的「关账点」措辞已踩线。建议改为「主车间主线**物理终点 / 双环解冻边界**」，并显式标注三集合关系，避免把空间边界与状态机边界混为一谈。

#### 3.5 「三单体」定义缺失与证据基础

- 背景 §1 列 **4 个**物理要素：① 主车间 ② 架空出厂连廊（2 道）③ 跨线独立建筑体 ④ 出厂交付总装（09IS350/360）；方案却称「**三单体**」，且 GLOSSARY 又要录「出厂架空连廊」。哪三个算「单体」、连廊与交付总装各归谁，全文未定义。注入 AGENTS.md 后将成为全局歧义。
- **证据不足**：任务书称「经过数据驱动验证（30,000 台量产车 `BODY_ID LIKE '78202%'` 轨迹跟踪）及对照 docs/22、docs/28，车间下游物理布局已确认」。核验：
  - `scratch/verify_clean_bcd.py` 确有 `'78202%'` + `LIMIT 30000`，但这是**非随机截断**：满足（连廊出口 ∩ 法定出口）的产品车实测 **108,183** 台，`LIMIT 30000` 仅取约 27.7%，且 `INTERSECT` 去重后按 BODY_ID 排序取前 3 万，可能集中于特定批次/时段。
  - `scratch/data_driven_between_corridor_and_exits.py` 用 per-car `min(连廊出口 DATE_EVT)` → `max(法定出口 DATE_EVT)` 作全历史窗口，返修再入车会把主车间事件混入区间，导致输出 **131 站**（含 14IS/17IS/20IS/23IS/06IS/08IS/L3ACC 等上游站，每站仅 3~6 车）。该原始探针不能直接当「下游站全集」用（其高流量部分 ≥100 车的 29 站 100% 落在 45 内，见 Q4）。
  - `docs/22`（路径感知学习议案）、`docs/28`（G4-32 生存表提案）是**算法议案**，不是厂房布局权威；`carbody_history` 轨迹只能证成站序/车流，**不能证成建筑体是否物理独立**。物理独立性须来自官方点表 / 平面图 / 用户确认。
  
  **建议**：把 AGENTS.md 红线中的建筑体表述降级为「工作假设（依据官方点表/平面图/用户 2026-11-07 确认）」，并指向该证据出处；样本改全量或随机抽样并写明抽样方法。

#### 3.6 流程完整性

拟落地清单（§3）缺 `CHANGELOG.md`：按 `AGENTS.md` 波次关账流程「BM 追加 → `CHANGELOG.md` →（有新坑）`PITFALLS.md` → Pi 发起 `openwiki update` → 呈报清单 + 建议 commit message → 用户提交」，本波 catalog/拓扑/文档改动需补一条波次级 `CHANGELOG.md`（当前 `CHANGELOG.md` 顶部仍为 2026-11-06 两条，无 11-07 条目）。`openwiki update` 仅用户发起，不列入方案是正确的。BM 写入须按协议执行：先读 Startup Router、`bm_search` 确认线程笔记、`project:"basic-memory"` 显式传、纯追加用 `bm_edit(command=append)`、semantic 模式不可用改 `mode:"text"/"title"`（AGENTS.md BM 约定）。**本报告未核验 BM 线程笔记实际内容**（§3.4 为拟落地项且属只读审核范围之外），此项仅作协议提示。

---

### Q4｜遗漏与盲区排查：下游是否存在未纳入 45 站的遗漏读写站？

**结论：无高频遗漏；存在 7 个未登记的低频/空橇下游站、1 个边界高频站归属未定义、2 个双写冲突条目。**

#### 4.1 覆盖完整性的正面证据

- `SEG_SURVIVAL_STATIONS_38 ⊆ 45`（差集 ∅）；4 法定下线口 ⊆ 45；10 bypass ⊆ 45。
- 只读探针「连廊出口（32IS130/230）→ 4 法定出口」2 万样（`scratch/data_driven_between_corridor_and_exits.py`）：**≥100 车的 29 个站 100% 落在 45 站内**（`L3ATK11IS01` 16,017 → `K1IS055` 377）。其余 102 站均为 3~6 车的返修再入噪声，不是下游遗漏。
- catalog 217 个 MATCHED 站在 DB 中**全部有事件**（`catalog MATCHED − DB = ∅`），无幽灵条目；同时 catalog 的 3 个 EXCLUDED 均有空橇事件、3 个 DRAWING_ONLY 均 0 记录，状态标注自洽。

#### 4.2 未纳入 catalog 的下游站（DB 259 − catalog 223 = 39，按下游前缀筛 7）

| 站 | 事件数 | distinct BODY_ID | 判定 |
|---|---:|---|---|
| `09IS190` | 29,004 | 1（全 `'--------------'` 空橇） | **纯空橇高频站，未登记** |
| `09IS270` | 28,781 | 1（全空橇） | **纯空橇高频站，未登记** |
| `09IS380` | 28,761 | 28,756 空橇 + **5 台真实产品车** | 近纯空橇 + 5 真实车，未登记 |
| `35IS405` | 1 | 空橇 | 低频 |
| `35IS455` | 2 | **2 台真实产品车** | 低频真实车流 |
| `K3IS355` | 4 | **4 台真实产品车** | 低频真实车流 |
| `K3IS360` | 1 | **1 台真实产品车** | 低频真实车流 |

要点：

- catalog 现有 3 个 `EXCLUDED_EMPTY_SKID`（`27IS105` 13,056 次、`29IS300` 14,534 次、`35IS545` 330 次），但 `09IS190/270/380` 的空橇事件量（各约 2.9 万）**远高于它们**，却完全未登记（也不在 `drawing_only_stations.json` 的 10 站里）。排除规则覆盖不全、无留痕。
- 4 个低频真实车流站（1~5 台车）虽不足以影响任何统计口径，但「零删除 223 条目 / 全量 217 物理站」的完备性声明需要它们的**显式排除依据**（登记为「未验证/低频排除」或补入 catalog）。
- 注：DB 现有 259 站而 README/AGENTS 记载的数据截止为 2026-10-18，实际已续更至 2026-11-02（agy 复验报告 `:6` 亦记 831.1 万流水）；上述低频站可能来自续更窗口，建议在 catalog 维护注记中同步数据截止。

#### 4.3 边界高频站归属未定义

`25IS460`（`db_car_count` 67,328，与 `32IS010` 的 67,281 几乎相同）官方名 **`F18_进连廊2道`**，但 `stage` 为 `面漆缓存`（主车间侧），`note` 仍写「暂定名：面漆修补移载过渡站B，后续人工需要核准正式的名称」。它是连廊 2 道入口侧的高频主干站，任务书的三单体边界未提及；若边界划在 25IS 三网关，则它位于网关之后、连廊之前，归属（主车间 / 连廊 / 建筑体）需明确，否则「空间单体→关卡站」映射会缺这一环。同类：`25IS365`（`HRK桥` 19,519 车）、`25IS110/25IS010/25IS210`（`到 Audit Lack … / HRK桥`）均为主车间侧 HRK 桥站，未纳入 45 是合理的，但建议在红线里点明「25IS 网关组与 HRK 桥同属主车间侧」。

#### 4.4 双写冲突（阻断级 B3）

`04IS410` / `05IS230` 同时存在于两文件，且内容互斥：

| 字段 | `stations_catalog.json` | `topology/drawing_only_stations.json` |
|---|---|---|
| 04IS410 `status` | `DRAWING_ONLY` | `DRAWING_ONLY_NOT_IN_PG` |
| 04IS410 `stage` | `电泳缓存` | `预处理电泳1线` |
| 04IS410 实际探头 | 「实际 L200.1 换撬站为 **06IS050**」 | 「PG 实际物理探头为 **04IS115**(2.1万车)」，`suspected_pg_station=04IS115` |
| 05IS230 `stage` | `电泳缓存` | `预处理电泳2线` |
| 05IS230 实际探头 | 「实际 L200_2 换撬站为 **06IS140**」 | 「PG 实际物理探头为 **05IS130**(6.5万车)」，`suspected_pg_station=05IS130` |

同一物理站在两处给出**不同的 stage 与不同的实际物理探头**，直接违反硬边界「每类内容只写一处，不重复」，且 `AGENTS.md:42` 仍称「规划/备用站见 `drawing_only_stations.json`（10 站）」—— 若两处相加计数会重复。`drawing_only_stations.json` 本波还被改了 stage（电泳缓存→预处理电泳1/2线）、note 加 `[探测点]`、并丢失文件末尾换行。须二选一：或只留在 `drawing_only_stations.json`（从 catalog 移除这两条 DRAWING_ONLY，回到 221 条目口径），或统一 stage/探头/状态到一处。

---

### Q5｜最终裁决与修订建议

## 裁决：**需修订后通过**

不建议直接通过：B1/B2/B3 均为会污染法定口径或制造第二真相源的实质缺陷，且 AGENTS.md 红线一旦注入全局指令，修订成本会显著上升。亦不必否决：45 站主体收敛、零删除、217/383 渲染、常量一致性均已复算成立，生产代码零依赖风险，修订是局部且可控的。

### 阻断级（必须修，修完请审核方复验）

| 编号 | 问题 | 修订动作 |
|---|---|---|
| **B1** | 5 个 POST_EXIT 并入 `空腔注蜡`，抹平下线口前/后边界（Q1.2） | 拆出为独立 stage 或在 `stage` 之外强制增设「关卡角色」维度；catalog 显式声明 `stage` 不得作段集派生源；与 `common.py:74` / `docs/28 §8` / `README.md:45` / `GLOSSARY.md:68` 对齐 |
| **B2** | AGENTS.md 陈旧计数 + 失效「第 46 节」指针 + CLAUDE.md 镜像失同步（Q3.1） | 修 221→223、1→3 DRAWING_ONLY、193→217；「第 46 节」改为「README 计算用站角色对照节」；补齐 `.claude/CLAUDE.md` 8 行差；新增红线改为「硬约束 + BM 指针 + catalog 指针」三行，不复制物理/决策状态 |
| **B3** | 04IS410/05IS230 双写且 stage/探头互斥（Q4.4） | 二选一去重，统一 stage / `suspected_pg_station` / status；恢复文件末尾换行 |

### 重要级（建议同波修订）

- **M1** Note 车数与 `db_car_count` 对齐（Q2.2 表），Note 只写角色文字。
- **M2** 统一连廊进/出站 `[探测点]` 判据并写明规则；澄清标记方案为全库 167 站而非 45 站（Q2.1/Q2.3）。
- **M3** 清理 `stage_order` 21 个死键、修 `:114` 注释计数，重跑 agy F2 等价复验（Q1.3）；本波在 `CHANGELOG.md` 补一条波次条目。
- **M4** 更正「主车间…生产关账点」为「物理终点 / 双环解冻边界」，并标注 `LOOP_EXIT_GATEWAYS ⊂ UNIVERSAL_EXIT_STATIONS ⊃ EXIT_STATIONS` 的三集合关系（Q3.4）。
- **M5** 明确「三单体」定义（哪三个、连廊与交付总装归属）、`25IS460` 归属；建筑物理独立性标注证据出处（官方点表/平面图/用户确认），3 万车样本改全量/随机并说明（Q3.5）。
- **M6** GLOSSARY 5 词条按 Q3.3 逐一消歧：`Bypass 42-41-42 回路` 并入既有「42 回路」`_Avoid_`；`法定注蜡下线口` 并入既有「4 法定下线口/专属出口」；`跨线独立建筑体` 定义与「收尾段」关系；`出厂架空连廊` 统一词形并消歧；顺手修 `GLOSSARY.md:340`「主下线是 09IS360」。
- **M7** 7 个未登记下游站（Q4.2）显式留痕：3 个高空橇量站补 `EXCLUDED_EMPTY_SKID` 或登记排除依据，4 个低频真实车流站标注「未验证/低频排除」；catalog 维护注记同步数据截止 2026-11-02。

### 建议级

- README 不新增第二张表，改为在 `README.md:51` 现有表加「空间单体」列 + BM 指针（Q3.2）。
- BM 写入按 AGENTS.md BM 协议执行（Startup Router → `bm_search` → `project:"basic-memory"` → `bm_edit append`）。
- 修订后由主 agent 呈报变更清单，审核方按本报告 §1.2 的只读核验项复验（223/45/217/383、集合差、双写冲突、AGENTS↔CLAUDE `diff`、stage_order 死键数），再进入关账。

---

## 三、证据索引（可复现）

| 结论 | 复现方式 |
|---|---|
| 223 / 217+3+3、45=35+10、114/53/56 标记 | `python -c` 解析 `topology/stations_catalog.json` 计数 |
| 零删除、10 新增、旧标签去向 | `git show HEAD:topology/stations_catalog.json` 与当前 JSON 做 `station_id` 集合差 |
| 中间态 10 种标签 | `topology/stations_catalog.json.bak_downstream_stages`（223 条目 / 54 stage） |
| 217 节点 / 383 边 | `build_shop_topology_graph.py:17-24` 过滤逻辑 + `major_transitions.csv` 复算 |
| stage_order 66 键 / 21 死键 | AST 解析 `build_shop_topology_graph.py:115+` 与 catalog stage 集合差 |
| 5 POST_EXIT ⊆ 45、SEG38 ⊆ 45 | `spike_w3/common.py:49,55-74` 与 catalog stage 集合运算 |
| 常量语义 | `spike_w1/common.py:33`、`spike_w2/eta_v2.py:125-157`、`README.md:58/60/65` |
| 出站延续站既有口径 | `README.md:45`、`GLOSSARY.md:68/72`、`docs/28:173`、`common.py:74` |
| AGENTS↔CLAUDE 失同步、失效指针 | `git diff -- AGENTS.md`、`diff AGENTS.md .claude/CLAUDE.md`、`grep -rn "第 46 节"` |
| agy F2 裁定 | `output/topology-数据驱动-复验_agy_20261106.md:17,54-62` |
| DB 259 站 / 108,183 车 / 7 个未登记站 | `SELECT DISTINCT "RW_STATION_ID"`、`GROUP BY` 事件/车数、`INTERSECT` 计数、`BODY_ID` 分布（均只读，`SET TIME ZONE 'Asia/Shanghai'`） |
| 131 站探针与 29 站高流量覆盖 | 复跑 `scratch/data_driven_between_corridor_and_exits.py`（只读 SELECT） |
| PNG 刷新 | `stat output/full_shop_topology.png`（2026-11-07 18:01:57 +0800，6,339,966 B） |

---

## 四、只读合规声明

- 未修改 `topology/stations_catalog.json`、`AGENTS.md`、`.claude/CLAUDE.md`、`README.md`、`GLOSSARY.md`、`CHANGELOG.md`、`PITFALLS.md`、`docs/*`、`topology/*.py` 等任何原件或被审文档；未执行 `git commit`；未对 `ods`/`dim`/`fct`/`mart`/`meta` 做任何写操作。
- 审核方自有产物仅：本报告 `output/下游读写站整理与记忆方案-复审_codebuddy_20261107.md`，以及 `scratch/cc_review_db_stations_20261107.json`、`scratch/cc_review_db_missing_detail.json`（DB 只读探针结果，属 AGENTS.md「各自产物不受限」范围）。
- 复跑的 `scratch/data_driven_between_corridor_and_exits.py` 为主 agent 既有脚本，仅含 `SELECT` 与 `print`，无写库/写文件。

*复审完（CodeBuddy，2026-11-07）。裁决：需修订后通过；修订完成请交审核方复验。*
