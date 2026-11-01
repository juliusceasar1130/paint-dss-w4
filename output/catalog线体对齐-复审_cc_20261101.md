# catalog 线体对齐（官方 PLC 清单）独立复核报告

> 2026-11-01。复核人：cc（只读复核，未修改任何受跟踪文件、未连库）。
> 对象：pi agent 工作项 1「catalog 对齐官方 414 行 PLC 清单」。
> 证据：`topology/stations_catalog.json`（d9bab0137676f0541208036bf3a311ca，63136 B，16:49）
> / 备份 `topology/stations_catalog.json.bak_align_20261101`（f1e3d886acfcbfebc65e765db20fe401，61269 B，16:49）
> / 官方清单 `scratch/official_plc_stations.tsv`（7ef876f2f144ee8f649dde3321c0fb10，414 数据行）
> / 对照表 `scratch/catalog_align_diff.tsv`（fc26f477734ba028488905f11c5b20fc，158 数据行）
> / 38 站集 `spike_w3/common.py:55-74`。
> 方法：独立重写核验脚本（不调用 pi 的 `align_catalog_plc.py` 逻辑），逐站逐字段比对；
> 复现脚本与全量日志见 `scratch/cc_catalog_align_verify*.py`、`scratch/cc_align_verify_output.txt`、`scratch/cc_align_verify_extra.txt`。

## 结论：**PASS**

pi agent 报告的 6 项核心声称全部独立复现通过：plc 197/197 官方对齐、28 处错归全修且零漏零多、name 159→4（4 处全为受保护 38 站）、38 站 name 零改动、未动字段零差异、对照表 158 行无漏无多且逐行值可对账。新发现均为「对齐忠实度高但存在下游同步/官方源自身瑕疵」的提示项，不构成本工作项缺陷（详见 §6）。

| # | 核验项 | 要求 | 实测 | 判定 |
|---|---|---|---|---|
| 1 | plc 对齐 | 197 站全部 = 官方区域码 | **197/197**，不一致 0 | PASS |
| 2 | name 对齐 | 归一化后与官方一致 | **159→4**；残差 4 全为 38 站保护项 | PASS |
| 3 | 38 站保护 | name 对照备份未动 | **0 站改动**（plc 亦 0 改动） | PASS |
| 4 | 未动字段 | 6 字段零差异、197 条、键集不变 | **0 差异**；197/197；键集 = 标准 8 键 | PASS |
| 5 | 对照表 | 158 行、每改动站一行、无漏无多 | **158 行 = 实际改动集**，逐行值 0 错误 | PASS |
| 6 | 新发现 | 漏改/误改/其他 | 无漏改、无误改；5 条提示项（§6） | PASS |

---

## ① plc 对齐核验

- **197/197 站 plc == 官方 `区域码`**（逐站按 station_id 从 TSV 查区域码比对），不一致 **0**；官方清单查不到的 catalog 站 **0**（无幽灵站）。
- **备份（改动前）plc 与官方不一致 = 28 处**，恰好等于实际改动集：`plc 改动集合 == 备份错归集合`（28/28），**零漏改、零多改**，且 28 处全部伴随 name 改动（与 pi 报告一致）。
- TSV 结构：414 数据行、4 列、**0 脏行、0 重复站码、0 空区域码**（pi「无重复站码」声称成立）。
- 28 处明细与 pi 报告列出的 28 站完全一致（`02IS190 L3F02→L3FKT1` … `25IS460 L3F16→L3F18`），本报告不重复抄录；独立清单见 `cc_align_verify_extra.txt` §[C]。
- 抽查合理性：28 站的新区域码与 stage 组合无自相矛盾（电泳→L3FKT1/2、粗密封→L3FUB*、面漆喷房→L3FCC*、点修补/双色→L3F14/15 等），与官方名语义一致。

## ② name 对齐核验

**归一化口径**（任务书「去空白 / 去括号站码 / 去[]」）：
1. 去除全部空白字符；
2. 去除括号内容为「站码形态」（同时含字母+数字，如 `(42IS2450)`、`(32IS135)`、`(L3ATK11)`、`[rp_16IS2700]`）的括号组，半角/全角/方括号均适用；
3. 去除 `[ ] 【 】` 括号符；保留纯中文括号（官方清单中唯一非站码括号内容为 `（反挂）`，3 行）。

**结果**：
- **改动前（备份）name 与官方不一致 = 159**（pi 声称 159 ✅）；
- **改动后（当前）name 与官方不一致 = 4**（pi 声称 4 ✅），残差全部为受保护 38 站：
  - `1J440RB`：catalog `Purple下线口` vs 官方 `L500点_注蜡1线_Purple下线口`
  - `K1IS135`：catalog `注蜡线1下线` vs 官方 `L500_1 注蜡1线进口转换站（反挂）(K1IS135)`
  - `K2IS075`：catalog `注蜡线2下线` vs 官方 `L500_2 注蜡2线进口转换站（反挂）(K2IS075)`
  - `K3IS140`：catalog `注蜡线3下线` vs 官方 `L500_3 注蜡3线进口转换站（反挂）(K3IS140)`
- **口径敏感性说明**：若只剥离与 station_id *完全相等* 的括号（不识别站码变体），残差为 19。多出的 15 处全部是 38 站名，差别仅在官方括号内站码 ≠ catalog 站号（如 `(42IS2450)` vs `42IS245`、`(32IS135)` vs `32IS130`、`(33IS440)` vs `33IS450`、`(L3ATK11)` vs `L3ATK11IS01/02`），即**括号站码变体**，按任务书口径应剥离；**非 38 站中不存在任何此类残差**。
- **非 38 站（159 站）name 与官方原串（strip 后）逐字完全一致 = 159/159**——对齐忠实度 100%。
- 158 处 name 改动分类：**155 实质改名 + 3 纯格式补齐**（`K1IS225`/`K2IS165`/`K3IS230`，仅补尾部括号站码），与 pi 声称一致；无「新名归一化后仍 ≠ 官方」的异常改名。

## ③ 38 站保护核验

- 从 `spike_w3/common.py:55-74` 解析 `SEG_SURVIVAL_STATIONS_38` = **38 站**（集合大小断言成立，且与 `POST_EXIT_STATIONS` 无交集）。
- 38 站全部存在于 catalog；对照备份：**name 被改动 = 0**、**plc 被改动 = 0**、**出现在对照表 = 0**（与 pi「对照表中出现 38 站数 = 0」一致）。
- 38 站当前 plc 与官方不一致 = 0（保护只针对 name，plc 本已全部对齐，无需改动）。
- 38 站中 34/38 归一化后 = 官方；剩余 4 即上述 §2 残差（10-29 拍板保留项），属预期保护，不判错。

## ④ 未动字段核验

- 条目数：当前 **197** / 备份 **197**；唯一 station_id 197/197；**顺序完全一致**；**键集全部 = 标准 8 键**（station_id / stage / status / db_total_events / db_car_count / note / plc / name），无增删键。
- `station_id / stage / status / db_total_events / db_car_count / note` 逐条比对：**差异 0**（197 × 6 字段全对齐）。

## ⑤ 对照表核验

- `scratch/catalog_align_diff.tsv`：**158 数据行 + 1 表头**，每行 5 字段，**158 唯一 station_id**（无重复行）。
- **完整性**：实际发生 plc 或 name 改动的站 = 158，与对照表集合**完全相等**（缺失 0、多余 0）。
- **逐行值可对账**：每行 `old_plc/old_name` = 备份值、`new_plc/new_name` = 当前值，错误 **0**。
- 对照表中 plc 改动行 = 28（与实际 plc 改动一致）；38 站出现在对照表 = 0。

## ⑥ 新发现（不影响本工作项判定，供主 agent / 用户决策）

**确认项（无问题）**
- 无幽灵站（197 站全部在官方 414 行清单中）；无重复站码、无脏行；catalog 未被任何 spike 运行模块 import（grep 全仓：仅 topology 构建/绘图脚本与文档引用），故本次 name/plc 变更不影响运行期预测链路。
- pi 报告「官方清单 414 行中物理站 314 个、差 117 个」可复现：414 − 96 行 MES 数据源 − 3 行 L3VGL 视觉 − 1 行 TRPID-UPDATE = **314**；314 − 197 = **117**（该分类口径 pi 报告未写明，此处补全）。

**提示项**
1. **7 站 name 被官方占位名替换，描述性中文名只剩 `note`**（pi 报告未提及）：`17IS270→[17IS2700]`、`17IS285→[rp_17IS2850]`、`16IS270→[rp_16IS2700]`、`16IS285→[rp_16IS2850]`、`18IS325→[rp_18IS3250]`、`1C470RB→[rp_1C470RB0]`、`1F250RB→[rp_1F250RB0]`。按「name 对齐官方清单」红线属合规，但 `[rp_...]` 非功能名、可读性明显下降；若下游报告用 name 展示，建议用户拍板：接受官方占位名，或后续增设 `name_official` / 保留描述名。`1J460RB` 改动前已是 `[rp_1J460RB0]`，非本次引入。
2. **官方清单自身内部不一致 37 行**（括号内站码 ≠ 本行站码）。与本 catalog 相关的关键行：`32IS130`（官方括号 `(32IS135)`）、`32IS230`（`(32IS235)`）、`33IS450`（`(33IS440)`）——均属 38 站保护，未被传播；`1L360RB`（官方名 `L100_3 转换站…APT车身(01IS360)`，括号站码 `01IS360` 在官方清单中无独立行）——**已传播**到 catalog（`1L360RB` 现名引用 01IS360）。另 17 行为 `[rp_...]` 占位名、15 行为 L3xxx 合成站码（括号 = 真实 PLC 码，可解释）。官方清单还存在重复完整名 `F26_8道出口(33IS440)` ×2（33IS440 / 33IS450）；catalog 因 38 保护两站同名 `F26_8道出口`，该重复**改动前即存在**（非本次引入）。
3. **派生拓扑产物已 stale**：`topology/shop_topology.json`（194 节点 = 197 − 3 台 EXCLUDED_EMPTY_SKID、327 条 links）与 `shop_topology.graphml`（生成于 16:30，早于 catalog 对齐 16:49）仍存**旧 plc 与旧 name**（实测 `02IS190 plc=L3F02`、`1C470RB plc=1C470`、`09IS360 name=连廊交接MQB` 等）。`topology/build_shop_topology_graph.py` 明确从 catalog 派生 name/plc，若这些图/报告仍被消费，需重跑该脚本刷新（会同时更新 graphml/report/PNG）。属对齐后的下游同步项，非 pi 改动的错误。
4. **`09IS055` 线体归属需域确认**：新 plc = 官方 `L3FUB3`，但 note 仍写「图纸标注为 L3AUB31IS02，实际以 PG 数据库 09IS055 为准」。对「结构条件化」而言该站落在 L3FUB3 还是 L3AUB31 会影响线体成员计数；本次按官方清单对齐合规，建议用户确认官方区域码即为最终口径。
5. **官方名含连续空格 7 行**（`13IS075/13IS260/14IS075/14IS260/15IS065/15IS075/15IS260`，如 `到DL /  重打磨  / 进出站`），已逐字复制到 catalog，仅显示层瑕疵。
6. **历史拓扑脚本硬编码旧值**：`topology/append_48_stations.py`、`paint_shop_graph.py`、`paint_shop_graph_data_driven.py` 内仍有旧 name/plc（如 L3FP1/L3F12/1C470 等）；均非运行期 import，重跑前需先更新，避免反向污染 catalog（`append_48_stations.py` 会直接写 catalog，属危险脚本）。

## 裁定

**PASS。** 6 项核验全部通过，pi agent 的核心声称（28 处 plc 修正、158 站改名、38 站零改动、未动字段零差异、159→4）均被独立复现；未发现漏改、误改或不应改的站。§6 的提示项建议随本波关账一并决策（尤其 O1 占位名、O3 拓扑图重生成、O4 09IS055 口径确认）。

## 复现与留痕

- `scratch/cc_catalog_align_verify.py` → `scratch/cc_align_verify_output.txt`（①~⑥ 全量明细）
- `scratch/cc_catalog_align_verify_extra.py` → `scratch/cc_align_verify_extra.txt`（广义归一化 / 备份错归基数 / 官方括号分类）
- `scratch/cc_catalog_align_verify_extra2.py`、`scratch/cc_catalog_align_verify_extra3.py`（重复名 / [rp_] 占位名 / 派生拓扑 staleness / 空白扫描）
- 红线遵守：未连库、未改 `stations_catalog.json`/备份/TSV/`common.py`/`.scratch/replay_m5_w5.json`；本报告为唯一 output 产物，其余产物均在 `scratch/cc_*`。
