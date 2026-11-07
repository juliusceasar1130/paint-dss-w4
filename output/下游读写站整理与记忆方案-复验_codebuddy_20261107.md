# 涂装下游读写站整理与记忆方案 — 整改最终复验报告

> **审核方**：CodeBuddy（cc，独立审核 agent）
> **复验依据**：`scratch/codebuddy_recheck_prompt.txt`（主开发 agent Antigravity 提请）
> **前序报告**：`output/下游读写站整理与记忆方案-复审_codebuddy_20261107.md`（裁决【需修订后通过】）
> **复验日期**：2026-11-07
> **复验性质**：只读独立复验；未修改任何被审原件，仅新增本报告
> **复验裁决**：**【复验通过，准予关账】**（附非阻断遗留事项，见 §4）

---

## 0. 复验结论速览

前序复审定义的**关账前提 = 3 项阻断级 B1~B3 全部修复并复验**。本次逐项复算：B1、B2、B3 **全部实质性闭环**；前序报告 §1.2 定义的只读核验项（45 站/217 节点/383 边、集合差、双写冲突、AGENTS↔CLAUDE `diff`、stage_order 死键数）**全部通过**。改进项中 M1/M2/M3/M4/M6 通过，M5 部分完成、M7 未纳入本轮 —— 二者按前序裁定属「重要级（建议同波修订）」，**非阻断**，登记留痕后不阻止关账。

| 项 | 裁决 | 一句话证据 |
|---|---|---|
| **B1** | ✅ 通过 | 5 个 POST_EXIT 拆为独立 `出站延续` stage；`出站延续 == POST_EXIT`、`出站延续 ∩ SEG38 = ∅`、`SEG38 ⊆ 45` |
| **B2** | ✅ 通过 | 217/221 计数修毕、失效指针修毕、`diff AGENTS.md .claude/CLAUDE.md` 退出码 0（零差异） |
| **B3** | ✅ 通过 | catalog 221 条目（217/3/1）；04IS410/05IS230 从 catalog 剔除、drawing_only 完整保留；仅删这 2 条重复项 |
| **M1** | ✅ 通过 | 下游 45 站 note 车数残留 0 条、与 `db_car_count` 不自洽 0 处 |
| **M2** | ✅ 通过 | 32IS015/010/130/230 四连廊边界站统一 `[探测点]`，32IS408/406 保持 `[过程站]`，判据自洽 |
| **M3** | ✅ 通过 | catalog 46 stage ↔ stage_order 46 键，0 缺失 / 0 死键；PNG 18:40:57 重渲染；217/383 |
| **M4** | ✅ 通过 | README 现有表加「空间单体」列（无第二表）；`LOOP_EXIT_GATEWAYS` 改「主车间物理终点（双环解冻网关）」；`生产关账点` 称谓纠正 |
| **M5** | ⚠️ 部分（非阻断） | 三单体定义落地；25IS460 归属 / 物理独立性证据出处 / 3 万车样本口径 3 子项未落地 |
| **M6** | ✅ 通过 | 3 词条 + `42 回路` `_Avoid_` 别名 + 第 340 行修正；无重复 `Bypass 42-41-42 回路` 词条 |
| **M7** | ❌ 未纳入（非阻断） | 7 个未登记站仍缺留痕；数据截止仍写 2026-10-18 |
| **CHANGELOG** | ✅ 已登记 | 2026-11-07 波次条目存在，但含「预写复验通过」措辞（见 §4） |

**须如实更正的一点**：复验请求称「3 项阻塞项 + **6 项**改进项（M1~M6）全量实施」，但前序报告实际列的是 **M1~M7 共 7 项**改进项；且 M5（在 M1~M6 范围内）仅部分完成。故「全量整改」的表述不精确，本报告按逐项实测结果裁定，不采信该概括。

---

## 1. 复验基线

- 复验对象 = **当前工作树**（`git status`：17 个受管文件 M/D，其中本波相关为 `AGENTS.md`、`.claude/CLAUDE.md`、`README.md`、`GLOSSARY.md`、`CHANGELOG.md`、`topology/stations_catalog.json`、`topology/drawing_only_stations.json`、`topology/build_shop_topology_graph.py`）。
- 对照：前序复审时的工作树、`.bak_*` 快照、`git show HEAD:` 提交版。
- 证据方法：JSON/AST/CSV 复算、文件 `diff`、DB 只读查询（`SET TIME ZONE 'Asia/Shanghai'`）、BM MCP 只读检索（`bm_search` / `bm_read`，`project:"basic-memory"`）。
- 只读声明：未改动任何被审原件；未执行 `git commit`；未对 `ods`/`dim`/`fct`/`mart`/`meta` 做任何写操作。

---

## 2. 阻断项 B1~B3 逐项复验

### B1｜下游 45 站分类与收尾段对齐 — ✅ 通过

`topology/stations_catalog.json` 实测（221 条目 / 46 distinct stage）：

| stage | 数量 | 说明 |
|---|---:|---|
| `空腔注蜡` | 30 | SEG38 内 28 非 bypass 站 + 2 非物理条目（1J460RB、35IS545） |
| `bypass黑顶` | 10 | 41IS315 + 42IS×9 |
| `出站延续` | **5** | 09IS350 / 09IS360 / K1IS225 / K2IS165 / K3IS230 |
| 合计 | **45** | |

集合运算（复算，非采信声明）：

```
SEG_SURVIVAL_STATIONS_38 − cat45 = ∅                     （38 站段集 100% 被覆盖）
cat45 − SEG38 = {5 POST_EXIT} ∪ {1J460RB, 35IS545}      （与声明完全对称）
出站延续集合 == POST_EXIT_STATIONS ("09IS360","09IS350","K3IS230","K2IS165","K1IS225")
出站延续 ∩ SEG38 = ∅                                     （满足 common.py:74 断言语义）
4 EXIT_STATIONS ⊆ cat45（stage=空腔注蜡，属 SEG38 内）
```

5 站 `note` 均含 `POST_EXIT出站延续站…严禁入收尾段集`，与 `README.md:45`、`GLOSSARY.md:68`、`docs/28 §8`、`spike_w3/common.py:74` 四处既有事实源一致；前序 B1「抹平下线口前/后边界」的根因已消除。

**未预期的依赖排查（复验重点）**：
- 全仓 `*.py` grep：`stage` 的消费方仍只有 `topology/build_shop_topology_graph.py`（`drawing_only_stations.json` 为数据文件）；生产代码全部使用站 ID 常量（`EXIT_STATIONS` / `POST_EXIT_STATIONS` / `SEG_SURVIVAL_STATIONS_38` / `LOOP_EXIT_GATEWAYS` / `UNIVERSAL_EXIT_STATIONS`）。
- `tests/` 无对 catalog `stage` 值的断言（`test_w4_2d_gate.py` 中的 `stage` 为函数形参，与站目录无关）。
- `topology/shop_topology.json` 已同步：217 nodes / 383 links，含 5 个 `出站延续` stage 节点，图中 distinct stage = 46。
- 结论：新增第 3 个下游 stage **零运行依赖、零测试影响**，`common.py:74` 运行时断言不受影响。

**残留（非阻断）**：前序 B1 修订动作中的「catalog 显式声明 `stage` 不得作段集派生源」未落地（catalog 为纯 JSON 8 字段、无注释位；全仓 `*.md`/`*.py` 检索「派生/段集」无命中）。当前无任何代码按 `stage` 派生站集，风险仅为未来潜在，建议写入 BM 决策或 README 节末一行留痕。

### B2｜AGENTS.md / .claude/CLAUDE.md 镜像与边界 — ✅ 通过

| 核验点 | 结果 |
|---|---|
| `diff AGENTS.md .claude/CLAUDE.md` | **退出码 0，零差异（100% 镜像）** ✅ |
| 陈旧计数 | 两文件 `:45`/`:62`/`:63` 均为「全量 217 物理站，文件 221 条目 = 217 MATCHED + 3 EXCLUDED + 1 DRAWING_ONLY」，与 catalog 实测一致 ✅ |
| 失效指针 | 「`README.md` 第 46 节」→「`README.md`「计算用站角色对照」节」，两文件 `:45`/`:63` 全改 ✅ |
| 空间硬规则 | 新增 `:64` 一条（①②③ 三单体 + `LOOP_EXIT_GATEWAYS ⊂ UNIVERSAL_EXIT_STATIONS ⊃ EXIT_STATIONS` + 严禁混淆） ✅ |
| 措辞 | 主车间 = 「物理终点 / 双环状态机解冻边界」；法定生产关账点 = 4 大下线口 `EXIT_STATIONS` —— 前序 M4 指出的混淆已纠正 ✅ |

前序 B2 问题定义（陈旧计数 + 失效指针 + 镜像失同步）三项全部闭环，且新增内容 factual 正确（三集合关系经 `spike_w2/eta_v2.py:125-157` 复算成立）。

**残留（非阻断，见 §4）**：① 新增红线为「单行密集事实句」（含站 ID 与「跨线独立建筑体」结论），未按建议改为「硬约束 + BM 指针 + catalog 指针」三行式，也无行内 BM/catalog 指针（`AGENTS.md` 文件头已有「设计与口径单一事实源：Basic Memory」全局声明，部分缓解）；② **BM 线程笔记未追加本波决策**（详见 §3.7）。

### B3｜Catalog 站数与 Drawing-only 重复项 — ✅ 通过

- `topology/stations_catalog.json` = **221 条目**（217 MATCHED / 3 EXCLUDED_EMPTY_SKID / 1 DRAWING_ONLY `1J460RB`），与声明及 AGENTS.md 完全一致 ✅
- `04IS410`、`05IS230` 已从 catalog 剔除；`topology/drawing_only_stations.json`（10 站）完整保留二者，`stage=预处理电泳1线/2线`、`status=DRAWING_ONLY_NOT_IN_PG`、`suspected_pg_station=04IS115/05IS130` —— 单一事实源，前序发现的「两处 stage/实际探头互斥」消失 ✅
- 零删除复核：相对 223 条目状态（`.bak_buyoff`），`removed = ['04IS410','05IS230']`、`added = []`，即**仅剔除这 2 条重复录入**，无合法条目被删 ✅
- 拓扑不受影响：`status=='MATCHED'` 过滤下仍 217 节点 / 383 边 ✅

**残留（琐碎、非阻断）**：`drawing_only_stations.json` 仍无文件末尾换行（末 8 字节 `b'\r\n  }\r\n]'`，`ends with newline? False`），前序 B3 修订动作中「恢复文件末尾换行」未落地。纯格式项，不影响 JSON 解析。

---

## 3. 改进项 M1~M7 逐项复验

### M1｜Note 车数与 db_car_count — ✅ 通过

下游 45 站 note 中含车数描述（`X.XX万车` / `XXXX车`）的条目数 = **0**，与 `db_car_count` 显著不自洽数 = **0**。前序列出的 13 处矛盾（42IS 系列低报 3~10×、33IS338/440/450 高报 2.5~3.5×、K1IS135「2102 车」vs 385 等）已通过「Note 只写角色文字」彻底消除，符合前序建议。

### M2｜探测点 vs 过程站判据 — ✅ 通过（含 1 处非阻断残留）

| 站 | 前序 | 当前 | note 边界语义 |
|---|---|---|---|
| 32IS015 | `[探测点]` | `[探测点]` | 主车间与架空连廊边界 |
| 32IS010 | `[探测点]` | `[探测点]` | 主车间与架空连廊边界 |
| 32IS130 | `[过程站]` | **`[探测点]`** | 架空连廊与跨线建筑体边界 |
| 32IS230 | `[过程站]` | **`[探测点]`** | 架空连廊与跨线建筑体边界 |
| 32IS408 / 32IS406 | `[过程站]` | `[过程站]` | 连廊出站后内部分流（高频主干） |

四连廊边界站统一为探测点，且 note 明确区分「主车间↔连廊」与「连廊↔建筑体」两道边界；内部主分流站保持过程站。前序指出的「进出站判据不对称」已消除，判据可解释。全库标记数由 114/53 变为 **116/51**（合计仍 167）。

**残留（非阻断）**：前序 M2 第二半「澄清标记方案为全库 167 站而非 45 站」未见文档化说明（全仓 md 检索无「167 站」/「全库标记」）。属说明性缺项。

### M3｜拓扑 stage 映射与产物 — ✅ 通过

| 核验点 | 结果 |
|---|---|
| catalog distinct stage | **46** |
| `stage_order` 键数 | **46** |
| 缺失（catalog stage 未映射） | **0** |
| 死键（有 key 无 stage） | **0** |
| `:114` 注释 | 已更新为「46 种细分 stage 字符串（0 遗漏 0 死键，1:1 双向对齐）」 |
| `output/full_shop_topology.png` | 2026-11-07 18:40:57 +0800，6,348,706 B（重新渲染） |
| 217 / 383 | MATCHED 节点 217、有效边 383、distinct (u,v) 383 |
| `shop_topology.json` | 217 nodes / 383 links / 46 stage，含 5 个 `出站延续` 节点 |

前序 M3 指出的「21 死键 + 与 agy 2026-11-06 复验 F2『40/40 零冗余』不符」已闭环：现为 46/46 双向精确映射。`CHANGELOG.md` 2026-11-07 条目亦已登记（前序 M3 后半项）。

### M4｜README 表格与关账点措辞 — ✅ 通过

- `README.md:55-66` 现有「计算用站角色对照」表**扩充「空间单体」列**，未新增第二张表 —— 符合前序「建议级」方案 ✅
- `LOOP_EXIT_GATEWAYS` 行改为「主车间物理终点（双环解冻网关）」，全仓检索「生产关账点」仅余：`AGENTS.md:64` / `CLAUDE.md:64` 的正确表述（法定生产关账点 = 4 大下线口）与 `GLOSSARY.md:85-86` 的 `_Avoid_: 主车间生产关账点（关账点是 4 大下线口，出环网关只是双环解冻网关）` ✅
- 三集合关系在 `AGENTS.md:64` 显式标注：`出环网关 ⊂ UNIVERSAL_EXIT_STATIONS ⊃ 下线口` ✅
- `EXIT_STATIONS` 行空间单体标为「跨线独立建筑体（生产法定关账）」、`POST_EXIT_STATIONS` 标为「跨线建筑出厂连廊 / 总装交接」 ✅

### M5｜三单体定义与证据基础 — ⚠️ 部分完成（非阻断）

| 子项 | 状态 |
|---|---|
| 「三单体」定义（哪三个、连廊与交付总装归属） | ✅ `AGENTS.md:64` ①②③ 明确：主车间 / 架空连廊 / 跨线独立建筑体；交付总装归入「后接 5 个 出站延续 站」 |
| `25IS460` 归属 | ❌ 全仓 md 检索无命中（67,328 车、官方名 `F18_进连廊2道` 仍为 `面漆缓存` + 暂定名 note） |
| 建筑物理独立性证据出处（官方点表/平面图/用户确认） | ❌ 无标注，AGENTS/GLOSSARY 仍以结论句陈述 |
| 3 万车样本口径（`LIMIT 30000` 非随机截断，总体 108,183 台） | ❌ 未改全量/随机，未说明；`scratch/verify_clean_bcd.py` 原样 |

前序 M5 属「重要级」，其未竟部分不影响代码/口径正确性（属证据严谨性与文档完备性），**不构成本次关账阻断**，但须登记（§4）。

### M6｜GLOSSARY 空间术语与别名 — ✅ 通过（含 1 处非阻断残留）

- 新增 3 词条：`跨线独立建筑体`（`:80`，明确「包含收尾段 SEG38 及 4 法定下线出口」，与前序要求的「定义与收尾段关系」对齐）、`双环出环网关`（`:84`）、`出厂架空连廊`（`:88`） ✅
- `42 回路` 补 `_Avoid_: Bypass 42-41-42 回路（冗余前缀，统一叫 42 回路）`（`:66`）；**不存在**独立 `Bypass 42-41-42 回路` 词条 ✅
- `法定注蜡下线口` 未作为新词条录入（避免与既有「4 法定下线口 / 专属出口」重复） ✅
- `GLOSSARY.md:350`（原 340）已修正：「法定主下线口为 K3IS140 等，09IS360 为下线后 POST_EXIT 延续站」，`_Avoid_` 亦改 ✅
- `GLOSSARY.md:76` 站数由「物理站 193、197 条目」更新为「全量 217 物理站，221 条目」 ✅

**残留（非阻断）**：连廊词形仍有碰撞 —— `GLOSSARY.md:88`「**出厂架空连廊**」定义为「法定下线口之后通往总装的交接输送连廊」（= POST_EXIT 段），而 `AGENTS.md:64` ②「**架空连廊**」与任务书「**架空出厂连廊**」指 32IS015/010→32IS130/230（主车间↔建筑体，进厂段），`README.md` 又用「**跨线建筑出厂连廊**」。两条物理连廊近同名、无显式互指；另 `法定注蜡下线口` 未作为别名并入既有词条。属命名消歧尾项。

### M7｜7 个未登记下游站 + 数据截止 — ❌ 未纳入本轮（非阻断）

DB 只读复核（259 distinct 站）：`09IS190 / 09IS270 / 09IS380 / 35IS405 / 35IS455 / K3IS355 / K3IS360` 在 catalog 与 `drawing_only_stations.json` 中**均未登记**（7/7 False）。`AGENTS.md:62` / `README.md:17` 数据截止仍写 2026-10-18，而 DB 实测 `MAX("DATE_EVT") = 2026-11-02 16:35:06+08`、8,311,029 行。前序 M7 属「重要级」且本轮复验请求未认领，按前序裁定不阻断关账，须登记。

### 3.7 附加核验：BM 线程笔记（前序 §3.4 / 波次关账流程）

BM MCP 只读检索（`project:"basic-memory"`，`mode:"text"/"title"/"permalink"`）：
- 线程笔记 = `Projects/paint-dss/涂装车间DSS-方案设计与开发路线.md`，`bm_read` 尾部 **EOF = 2247 行**，最后一节为「2026-11-06 计划量锚生产接线完成…」，**无 2026-11-07 决策条目**；
- 全项目 text 检索 `2026-11-07` / `全厂空间三单体` / `45 站分类` 均无命中（仅命中历史 W5 任务卡）。

即：本波「物理边界拍板 + Stage 收敛」的**决策事实尚未追加到 BM 口径唯一事实源**，而结论已落在 AGENTS/README/GLOSSARY/CHANGELOG。按 `AGENTS.md` 波次关账流程（用户提交代码 → BM 追加本波决策 → CHANGELOG → …），这是**关账流程中待补齐的一步**，且正是前序 B2/Q3 所警示的「口径唯一事实源在 BM、其余处只能作指针/快照」的落地缺口。该项不在本次复验请求列出的 B/M 清单内，故**不作为复验否决项**，但列为 §4 第 1 项关账附带事项。

---

## 4. 关账附带事项（非阻断，须登记留痕）

前序裁定：「阻断级 = 必须修（关账前提）；重要级 = 建议同波修订；建议级 = 后续」。本次 B1~B3 全数通过，关账前提已满足；以下事项按重要级/建议级处理，**不阻止关账**，但须在 BM Task Board 或下一波登记，避免被「全闭环」表述掩盖：

| # | 事项 | 归属 | 建议动作 |
|---|---|---|---|
| 1 | **BM 线程笔记未追加 2026-11-07 决策** | 关账流程 | 按 BM 协议 `bm_edit append` 追加「物理边界拍板 + 出站延续拆分 + Stage 收敛」决策事实（结论 + 理由 + 日期），并让 AGENTS.md 红线指向该笔记 |
| 2 | `CHANGELOG.md` 预写结论 | 文档 | 现写「B1~B3 / M1~M6 全闭环」「全部阻塞项与改进项整改复验通过」，本复验尚未出具即为预写；且原报告改进项为 **M1~M7 共 7 项**。建议改为「阻断项复验通过，改进项 M5 部分 / M7 待办，详见复验报告」 |
| 3 | M5 未竟 3 子项 | 重要级 | 25IS460 归属、建筑物理独立性证据出处、3 万车 `LIMIT` 样本口径（总体 108,183 台） |
| 4 | M7 | 重要级 | 7 个未登记下游站显式留痕；AGENTS/README 数据截止同步至 2026-11-02 / 8,311,029 行 |
| 5 | B2 红线指针 | 建议级 | 改为「硬约束 + BM 指针 + stations_catalog 指针」三行式，避免密集事实句成为第二真相源 |
| 6 | B1 派生源声明 / B3 末尾换行 / M2 全库标记澄清 / M6 连廊词形消歧 | 建议级 | 各补一行说明或格式修正（含 `法定注蜡下线口` 并入既有词条别名） |

---

## 5. 最终复验裁决

前序复审设定的关账前提为「B1~B3 阻断项修复并经审核方复验」。本次以只读方式复算：

- **B1**：5 个 POST_EXIT 拆为独立 `出站延续` stage，集合对称（`SEG38 ⊆ 45`、`出站延续 == POST_EXIT`、`出站延续 ∩ SEG38 = ∅`），与 `README.md:45` / `GLOSSARY.md:68` / `docs/28 §8` / `spike_w3/common.py:74` 全面对齐，零运行依赖、零测试影响。
- **B2**：217/221 计数、失效指针、AGENTS↔CLAUDE 镜像（`diff` = 0）三项缺陷全闭环，新增网关边界表述 factual 正确。
- **B3**：221 条目、双写冲突消除、零删除（仅剔 2 条重复录入）。
- **前序 §1.2 定义的只读核验项**：45 站 / 217 节点 / 383 边 / 集合差 / 双写冲突 / AGENTS↔CLAUDE `diff` / stage_order 死键数（现 0）—— **全部通过**。
- **M1/M2/M3/M4/M6** 通过；**M5 部分、M7 未纳入**按前序裁定属重要级（非阻断），与 §4 事项一并登记留痕即可。

> ## 【复验通过，准予关账】

附加条件（不改变裁决）：§4 表列 6 类事项须登记 BM Task Board / 下一波留痕，其中第 1 项（BM 决策追加）与第 2 项（CHANGELOG 措辞回填）建议在本次关账动作落地前一并补齐，以闭合 `AGENTS.md` 波次关账流程与「口径唯一事实源在 BM」的硬边界。

---

## 6. 证据索引（可复现）

| 结论 | 复现方式 |
|---|---|
| 221 / 217+3+1、46 stage、45=30+10+5 | `python -c` 解析 `topology/stations_catalog.json` 计数 |
| B1 集合对称 | 与 `spike_w3/common.py:55-74` 的 `SEG38`/`POST_EXIT` 做集合运算 |
| 零删除（仅剔 2 条） | 当前 catalog 与 `.bak_buyoff`（223）做 `station_id` 集合差 |
| B2 镜像 | `diff AGENTS.md .claude/CLAUDE.md`（退出码 0）；`grep -n "第 46 节"` 无命中 |
| B3 去重 | catalog 与 `drawing_only_stations.json` 的 04IS410/05IS230 字段比对；末尾字节 `repr(b[-8:])` |
| M1 | 正则 `([\d.]+)万车|([\d.]+)车` 扫 45 站 note，与 `db_car_count` 比对 |
| M3 | AST 解析 `build_shop_topology_graph.py` 的 `stage_order`；`shop_topology.json` nodes/links；`stat output/full_shop_topology.png`；`major_transitions.csv` 复算 |
| M4 / M6 | `git diff -- README.md GLOSSARY.md`；`grep -n` 词条/关账点措辞 |
| M5 / M7 / 数据截止 | 全仓 md `grep`；DB 只读 `SELECT MAX("DATE_EVT"), COUNT(*)` → 2026-11-02 16:35:06+08 / 8,311,029 行（对照 AGENTS.md:62 的 2026-10-18 / 7,608,982） |
| BM 未追加 | `bm_search(mode=text/title/permalink, project="basic-memory")` + `bm_read(..., start_line=2185)` → EOF 2247 行止于 2026-11-06 |
| 生产依赖零风险 | 全仓 `*.py` grep `stage` 消费方；`tests/` grep stage 断言 |

---

*复验完（CodeBuddy，2026-11-07）。只读复验，未改动任何被审原件。*
