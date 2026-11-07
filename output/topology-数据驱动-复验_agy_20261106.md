# topology 数据驱动整改 — 独立复验报告

> **复验责任人**：审核 agent（agy）  
> **复验日期**：2026-11-06  
> **复验性质**：只读独立复验（对照上一轮报告 `output/topology-数据驱动-复审_agy_20261106.md` 的整改清单，逐条核验主 agent pi 的修复落实情况）  
> **数据环境**：PostgreSQL `analytics_db` @ 127.0.0.1:5432（`SET TIME ZONE 'Asia/Shanghai'`，数据截止 2026-11-02 16:35，831.1 万过站流水）  
> **复验基准**：`docs/10-涂装读写站拓扑五种边的定义与判别规范.md`、BM 线程笔记 `2026-11-06 官方点表对齐复核` 节  
> **复验结论**：**全部通过（ALL PASS）**，6 项整改改对、改全、零回归，设计对齐严密，**整改关账可进入下一步**。

---

## 逐条复验核对总表

| 编号 | 复验项目 | 核验要点 | 预期目标 | 实测结果 | 裁决 |
| :---: | :--- | :--- | :--- | :--- | :---: |
| **F1** | 喷房与盲端拓扑 | `paint_shop_graph.py` | 色漆先清漆后、边正向、1线盲端对偶 | 3条喷房线均 `L3ABC->L3ACC`，1线 `260<->400` 闭环且直通进色漆 | **通过** |
| **F2** | `stage_order` 全覆盖 | `build_shop_topology_graph.py` | 覆盖全部 40 种 stage，无静默 fallback | 40 种 stage 100% 精确映射，无冗余无遗漏，未落列数 0 | **通过** |
| **F3** | 死代码封存 | `append_48_stations.py` | 移出 `topology/` 避免误触污染 | `topology/` 下已无此文件，归档至 `scratch/archive/` | **通过** |
| **F4** | 拓扑产物全面刷新 | `shop_topology.json/graphml/png` | 217 活跃节点（MATCHED），纳入 8 站，排除 4 站 | 节点数精确为 217，8 补录站全入，1J460RB 及 3 空撬站全排除 | **通过** |
| **F5** | 边生成器归位与动态窗 | `regen_transitions.py` | 移入 `topology/`，动态 `MAX(DATE_EVT)` | 成功归位，动态取至 11-02，转移总数升至 7,001,956 次 | **通过** |
| **F6** | 顶层导出与注释澄清 | `__init__.py` & `data_driven.py` | 双版本安全导出，补充宏观投影边注释 | 导出 6 个标准符号，docstring 严谨注明 99.996% 真实出炉流向 | **通过** |

---

## 一、 六项整改逐条复验明细

### 1. F1: 色漆/清漆角色与盲端缓存（`paint_shop_graph.py`）
- **核验对象**：[`topology/paint_shop_graph.py`](file:///F:/000_dev/Python/workplace/paint-dss-w5-3/topology/paint_shop_graph.py)
- **核验指标与实测证据**：
  1. **喷房角色定义与物理位置**：
     - 3线：`L3ABC31IS02`（色漆喷房3，角色：色漆/中涂，x=4.3），`L3ACC31IS02`（清漆喷房3，角色：清漆/面漆，x=5.1）；
     - 2线：`L3ABC21IS02`（色漆喷房2，角色：色漆/中涂，x=4.3），`L3ACC21IS02`（清漆喷房2，角色：清漆/面漆，x=5.1）；
     - 1线：`L3ABC11IS02`（色漆喷房1，角色：色漆/中涂，x=4.3），`L3ACC11IS02`（清漆喷房1，角色：清漆/面漆，x=5.1）。
  2. **工艺推进边方向（NetworkX 查验）**：
     - 1线：`L3ABC11IS02 -> L3ACC11IS02` 存在（True），反向边存在（False）；
     - 2线：`L3ABC21IS02 -> L3ACC21IS02` 存在（True），反向边存在（False）；
     - 3线：`L3ABC31IS02 -> L3ACC31IS02` 存在（True），反向边存在（False）。
     - 三喷房线全部落实先色漆后清漆，烘房入口连线全部由 `L3ACC*` 引出，无任何残留反向边。
  3. **1线盲端暂存与主干接线**：
     - `13IS075 -> L3ABC11IS02`（加粗直连主路，打磨直通喷房色漆）；
     - `13IS075 -> 13IS260`（分流进入控制缓存）；
     - `13IS260 <-> 13IS400`（双向对偶，盲端往复暂存）；
     - `13IS260 -> L3ABC11IS02`（缓存出口进色漆喷房）；
     - 旧错边 `13IS400 -> L3ACC11IS02`（串联进清漆）已彻底消除（False）。
  4. **配套同步**：docstring 规则说明、`query_demo()` 路由校验、`visualize_paint_shop()` 文本标签均已同步更新，无代码与注释脱节。
- **裁决**：**通过（PASS）**。

---

### 2. F2: `stage_order` 全覆盖与映射清洗（`build_shop_topology_graph.py`）
- **核验对象**：[`topology/build_shop_topology_graph.py#L115-L138`](file:///F:/000_dev/Python/workplace/paint-dss-w5-3/topology/build_shop_topology_graph.py#L115-L138)
- **核验指标与实测证据**：
  1. **全量 stage 覆盖核算**：
     - 现行 `stations_catalog.json` 全部 40 种 stage 在 `stage_order` 中的未覆盖数：**0 种（集合为空）**；
     - 217 个活跃 MATCHED 站点涉及的 stage 未覆盖数：**0 种（集合为空）**；
     - `stage_order` 中已彻底清理 `底盘烘干`、`底盘喷涂/烘房`、`未明确`、`辅助工艺` 4 种无用冗余 key，映射键总数精简且完全闭合为 **40 个**。
  2. **关键补录 stage 列号验证**：
     - `"面漆": 6`（13IS330/15IS330 正确归位至色漆喷涂与打磨列，彻底消除错插细密封列的历史缺陷）；
     - `"UBS": 4`（07IS010 等 4 站归位至 UBS 与底盘列）；
     - `"Audit/HRK": 9`（25IS025/25IS125 归位至终检与报交列）；
     - `"UBS准备": 4`（11IS345 归位至 UBS 与底盘列）。
  3. **静默 fallback 消除**：由于全量 40 种 stage 均已显式配置，原 `.get(stage, 5)` 永远不会被触发，彻底消除了未知 stage 隐式沉降的风险。
- **裁决**：**通过（PASS）**。

---

### 3. F3: 死代码封存（`append_48_stations.py`）
- **核验对象**：`topology/append_48_stations.py` 与 `scratch/archive/append_48_stations.py`
- **核验指标与实测证据**：
  - `Test-Path topology/append_48_stations.py` 返回 **False**（源文件已完全移出受管代码目录）；
  - `Test-Path scratch/archive/append_48_stations.py` 返回 **True**（已安全归档至草稿存档区）；
  - 全工程再无误执行该脚本导致 catalog 被旧 schema（9 字段）覆写的破坏性隐患。
- **裁决**：**通过（PASS）**。

---

### 4. F4: 拓扑产物全面刷新（`shop_topology.*` 与 `major_transitions.csv`）
- **核验对象**：`topology/shop_topology.json`、`topology/shop_topology.graphml`、`output/full_shop_topology.png`、`topology/major_transitions.csv`
- **核验指标与实测证据**：
  1. **节点精确收敛**：
     - `shop_topology.json` 节点数：**217 站**（原 210 站）；
     - `shop_topology.graphml` 节点数：**217 站**；
     - 11-06 补录的 **8 个真实车流辅助站 100% 纳入**：`['01IS275', '07IS010', '09IS010', '10IS016', '10IS026', '22IS500', '24IS520', '24IS565']` 全部在 nodes 字典中；
     - **排除项严格生效**：`1J460RB`（DRAWING_ONLY）以及 3 个纯空雪橇站（`27IS105`、`29IS300`、`35IS545`）在 nodes 字典中的命中数为 **0（完全排除）**；
     - 过滤逻辑采用 `x.get('status') == 'MATCHED'`，与 catalog 规范完美对齐。
  2. **高清拓扑图刷新**：
     - `output/full_shop_topology.png` 大小为 **6,362.4 KB**，修改时间为 **2026-11-06 10:21:24**，渲染成功。
  3. **数据驱动转移边刷新**：
     - `major_transitions.csv` 边数为 **383 条**，总转移次数自原 6,869,922 次提升至 **7,001,956 次**（完整吸收了 10-29 至 11-02 期间新增的 11.7 万条过站事件）。
- **裁决**：**通过（PASS）**。

---

### 5. F5: 边生成器归位与动态窗口（`topology/regen_transitions.py`）
- **核验对象**：[`topology/regen_transitions.py`](file:///F:/000_dev/Python/workplace/paint-dss-w5-3/topology/regen_transitions.py)
- **核验指标与实测证据**：
  1. **位置受管**：`scratch/workitem2_regen_transitions.py` 已彻底移除（`Test-Path` 返回 False），脚本正式移入 `topology/regen_transitions.py`，成为标准受管资产；
  2. **动态窗口机制**：
     ```python
     cur.execute('SELECT MAX("DATE_EVT") FROM ods.carbody_history')
     window_end = cur.fetchone()[0]
     ```
     彻底废除了原硬编码 `WINDOW_END='2026-10-29'`，实测动态获取到数据库最新事件时间戳 `2026-11-02 16:35:06.013000+08:00`，后续数据库持续同步时无需再人工改脚本。
- **裁决**：**通过（PASS）**。

---

### 6. F6: 顶层导出与数据驱动脚本投影边注释
- **核验对象**：[`topology/__init__.py`](file:///F:/000_dev/Python/workplace/paint-dss-w5-3/topology/__init__.py) 与 [`topology/paint_shop_graph_data_driven.py`](file:///F:/000_dev/Python/workplace/paint-dss-w5-3/topology/paint_shop_graph_data_driven.py)
- **核验指标与实测证据**：
  1. **顶层安全导出**：
     - `topology/__all__` 包含：`['build_paint_shop_graph', 'visualize_paint_shop', 'query_demo', 'build_data_driven_graph', 'visualize_data_driven_graph', 'STATIONS_30']`；
     - 实现了手写定制版（已修复）与数据驱动权威版的清晰并存，外部模块可安全导入。
  2. **工程认知纠偏注释**：
     - `paint_shop_graph_data_driven.py` L9-13 显式补充声明：
       > *“⚠ 注意：该回流边是限定 30 站子图后 LAG 跳过中间站的【跨工段投影伪直接边】——全厂实测 20IS225 出炉 99.996%(98415次/中位2.6min) 先进报交出口 23IS005，21IS580 进点修补区 (21IS565/22IS625)，物理上无直通打磨滚床；返修是在报交质检 23IS340 剔除后经 14IS120 返修准备线再回打磨（2026-11-06 agy 复审 + PG 实测）。”*
     - 彻底消除了初学者将子图投影边误判为现场物理直连滚道的风险。
- **裁决**：**通过（PASS）**。

---

## 二、 设计对齐复核确认

1. **喷房色漆(L3ABC)与清漆(L3ACC)工艺时序对齐**：
   - 代码修复与 `docs/10`（工段内步进边时序递增）、BM 线程笔记（2026-11-06 拍板）、PG 独立实测（色漆喷涂中位 28.1min，清漆出站进烘房中位 7.6min）**100% 对齐**，代码无任何倒退或残留。
2. **过滤口径与空雪橇排除规范对齐**：
   - 过滤口径统一为 `status == 'MATCHED'`，不仅彻底遵循了 `docs/10` 排除 3 空雪橇站（`27IS105`、`29IS300`、`35IS545`）的规范，同时严密阻断了未经验证的图纸规划站 `1J460RB`（DRAWING_ONLY），保证图谱节点 100% 具备真实生产车流。

---

## 三、 终审裁决与关账声明

本次复验通过静态代码审计、NetworkX 图论拓扑查询、独立脚本自跑与数据库时间窗口核验，确认上一轮提报的 6 项缺陷已**全部精准修复、产物全部成功刷新、零回归**。

✅ **裁决：整改通过，予以关账。可正式进入下一阶段开发。**
