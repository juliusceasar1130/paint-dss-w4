# topology 数据驱动代码与数据正确性 — 独立复审报告

> **复审责任人**：审核 agent（agy）  
> **复审日期**：2026-11-06  
> **复审性质**：只读独立复审（遵循多 agent 协作只读原则，不修改任何业务被审代码与文档）  
> **数据环境**：PostgreSQL `analytics_db` @ 127.0.0.1:5432（`SET TIME ZONE 'Asia/Shanghai'`，数据截止 2026-11-02 16:35，831.1 万过站流水）  
> **复审基准**：`docs/10-涂装读写站拓扑五种边的定义与判别规范.md`、Basic Memory 线程笔记 `2026-11-06 官方点表对齐复核` 拍板节  
> **复审对象**：`topology/` 目录全量代码与数据、`scratch/` 关联边生成器及验证脚本  

---

## 摘要与复审裁决

| 审查维度 | 复审对象 | 主 agent (pi) 判定 | agy 独立复核裁决 | 核心结论概括 |
| :--- | :--- | :---: | :---: | :--- |
| **F1** | 喷房工艺顺序 | 标反 | **认同并追加发现** | PG 独立实测证实：正向 `L3ABC->L3ACC`（色漆中位 28.1m，清漆出站 7.6m）；手工版反向且 `__init__.py` 导出了错版。 |
| **F2** | `stage_order` 映射 | 漏 4 种 | **认同并补全清单** | 坐实 catalog 40 种 stage 中遗漏 4 种（9 站），fallback 到 5 导致面漆 DL 缓存错插细密封；冗余 4 种无用 key。 |
| **F3** | `append_48_stations.py` | 死代码 | **认同并警告风险** | 预期 9 字段与现 catalog 8 字段 100% 不匹配，运行必 assert 崩；全库零引用，属于历史死代码。 |
| **F4** | 拓扑图与边产物 | 陈旧 | **认同并量化缺口** | 拓扑图 210 节点漏录 11-06 补录的 8 个活跃站（应 218 站）；转移边窗口卡在 10-29，遗漏 11.7 万事件。 |
| **F5** | 边生成器位置 | 管线割裂 | **认同并建议归位** | 生产者放 `scratch/` 导致核心拓扑数据源无受管上游，应规范化移入 `topology/`。 |
| **设计对齐** | 清单 1 ~ 5 条 | 逐条对照 | **4条通过, 1条纠偏** | 边判别方法学、30站清单、空雪橇排除均通过；返修回流单跳边纠偏为“子图投影假象”。 |

---

## 一、 主 agent (pi) 五项发现独立复核（F1 ~ F5）

### 1. F1: 色漆/清漆标反（L3ABC vs L3ACC）
- **复核裁决**：**完全认同 pi 判定，并追加两项系统级关键事实**。
- **独立 PG 实测证据（`SET TIME ZONE 'Asia/Shanghai'`，样本：产品车 `78202%`）**：
  1. **喷房内部相邻过站时序与转移方向**：
     - **2线（当前主力产线，10.2 万辆车样本）**：
       - `L3ABC21IS02 -> L3ACC21IS02`：**转移量 113,030 次，涉及独立车身 102,316 辆，耗时中位数 28.1 分钟**（均值 29.4 min，P90 33.2 min）。此为稳定、刚性的工艺主干流水。
       - `L3ACC21IS02 -> L3ABC21IS02`：转移量 10,721 次，车数 10,051 辆，耗时中位数 **398.0 分钟（~6.6 小时）**，均值 1114.3 min。此为出炉质检不合格后重新打磨、排队重喷的质量缺陷返修大回路（具有典型的高额闭环时间惩罚）。
     - **1线**：
       - `L3ABC11IS02 -> L3ACC11IS02`：**转移量 13,370 次，车数 12,616 辆，中位数 27.7 分钟**。
       - `L3ACC11IS02 -> L3ABC11IS02`：转移量 754 次，中位数 **872.2 分钟（~14.5 小时）**。
     - **3线**：
       - `L3ABC31IS02 -> L3ACC31IS02`：**转移量 11,626 次，车数 9,589 辆，中位数 27.2 分钟**。
       - `L3ACC31IS02 -> L3ABC31IS02`：转移量 2,037 次，中位数 **971.1 分钟（~16.2 小时）**。
  2. **前后工序物理串联实测**：
     - 上游流入：`13IS260 -> L3ABC11IS02` (13,391次), `14IS260 -> L3ABC21IS02` (113,063次), `15IS260 -> L3ABC31IS02` (11,654次)。产品车从控制缓存出站后，**100% 先进入 L3ABC**，直接进入 L3ACC 的流水为 0。
     - 下游流出：`L3ACC11IS02 -> 16IS200` (13,261次，中位 7.6m), `L3ACC21IS02 -> 17IS200` (112,836次，中位 7.6m), `L3ACC31IS02 -> 18IS225` (11,615次，中位 9.0m)。车身完成清漆喷涂后直接送入烘房入口升温段。
  3. **工艺语义与行业缩写**：
     - Base Coat（底色漆/色漆，行业缩写 **BC**，对应 `L3ABC` = Line 3 Auto Base Coat）；
     - Clear Coat（罩光清漆/清漆，行业缩写 **CC**，对应 `L3ACC` = Line 3 Auto Clear Coat）。
     - 汽车涂装工艺客观规律必须是：先喷色漆（~28min），随后湿碰湿喷涂清漆（~7.6min），最后进烘房高温固化。
  4. **代码漏洞定位**：
     - `topology/paint_shop_graph.py` L32-33、L44-45、L57-58 将 `L3ACC` 标为“色漆/中涂”、`L3ABC` 标为“清漆/面漆”，并在边定义处写为 `L3ACC -> L3ABC`，为**完全颠倒**；
     - **追加发现（高危）**：`topology/__init__.py` L4-13 对外导出的正是该错误的手写版函数 `build_paint_shop_graph` 和 `visualize_paint_shop`，若外部调用该模块将获取错误拓扑。

---

### 2. F2: `stage_order` 漏映射核对
- **复核裁决**：**完全认同 pi 判定，并精确测定漏映射与冗余映射明细**。
- **独立验证数据**：
  1. `topology/stations_catalog.json` 现有 221 个站点，共包含 **40 种 distinct stage**。
  2. `topology/build_shop_topology_graph.py` 的 `stage_order` 字典定义了 40 个 key，但两者并非严格对齐，存在 **4 种漏映射 + 4 种冗余无用 key**。
  3. **Catalog 中存在但 `stage_order` 遗漏的 4 种 stage（涉及 9 个站点）**：
     - `'面漆'`（2 站：`13IS330`, `15IS330`，总事件 15,323 次）：实为 1线和 3线打磨后 DL 前缓存（Decklack Buffer）。被 `.get(stage, 5)` 静默 fallback 到第 5 列（细密封/准备），导致属于面漆工段（第 6 列）的高频主干站逆流错位到细密封列！
     - `'UBS'`（4 站：`07IS010`, `09IS010`, `07IS100`, `08IS010`，总事件 384 次）：底盘防石击涂料相关站，被 fallback 到第 5 列，应归属第 4 列（UBS与底盘）。
     - `'Audit/HRK'`（2 站：`25IS025`, `25IS125`，总事件 314 次）：25IS 终检抽检 Audit 站，被 fallback 到第 5 列，应归属第 9 列（终检与报交）或第 10 列（空腔注蜡/HRK）。
     - `'UBS准备'`（1 站：`11IS345`，总事件 125 次）：11IS 线体 UBS Audit 2.2 站，fallback 到第 5 列（虽列号碰巧一致，但属隐式 fallback，未显式受控）。
  4. **`stage_order` 中存在但 Catalog 中无站点的 4 种冗余 key**：
     - `'底盘喷涂/烘房'`、`'底盘烘干'`、`'未明确'`、`'辅助工艺'`。
  5. **布局破坏证据**：静默 fallback 机制导致绘制全厂拓扑图时，`13IS330` 与 `15IS330` 被强制排在第 5 列，与第 6 列的喷房前后站点产生非预期的跨工段交叉连线。

---

### 3. F3: `append_48_stations.py` 死代码确认
- **复核裁决**：**完全认同 pi 判定，且确认其具备破坏性风险，必须封存**。
- **独立验证数据**：
  1. `append_48_stations.py` L171 断言：`keys_expected = ["station_id", "name", "section", "area_code", "stage", "status", "db_total_events", "db_car_count", "note"]`。
  2. 2026-10-29 字段归一后，`stations_catalog.json` 统一为 8 个字段：`["station_id", "stage", "status", "db_total_events", "db_car_count", "note", "plc", "name"]`。
  3. 实测：现行 catalog 221 站中匹配其预期 schema 的比例为 **0 / 221 (0%)**。若执行该脚本，首个 entry 即触发 `AssertionError: 字段不匹配` 崩溃。
  4. 全库检索：工程内除该文件自身外，**无任何 Python 代码或 shell 脚本引用该文件**；其依赖的数据输入 `output/crops_fullmap/db_product_car_stations.csv` 亦属早期探索废弃产物。
  5. **危害性**：该脚本末尾包含直接覆盖写入 `topology/stations_catalog.json` 的代码，一旦后续被误触，将对已被官方点表对齐复核固化的 catalog 造成致命破坏。

---

### 4. F4: 产物陈旧度核对
- **复核裁决**：**完全认同 pi 判定，产物明确落后于当前输入数据与数据库流水**。
- **独立验证数据**：
  1. **拓扑结构图文件落后于 catalog 221 站**：
     - `topology/shop_topology.json` 和 `topology/shop_topology.graphml` 的最后修改时间为 **2026-11-01 19:52:54**。
     - 其包含的有效节点数为 **210 个**；
     - 现行 `stations_catalog.json` 共有 221 个站点，扣除 3 个纯空雪橇排除项（`status == 'EXCLUDED_EMPTY_SKID'`）后，活跃节点应为 **218 个**；
     - 拓扑文件漏掉了 2026-11-06 官方点表核对后正式录入的 **8 个真实车流辅助站**：`['01IS275', '07IS010', '09IS010', '10IS016', '10IS026', '22IS500', '24IS520', '24IS565']`。
  2. **转移边数据落后于数据库流水**：
     - `topology/major_transitions.csv` 修改时间为 **2026-11-01 19:24:39**；
     - 其生成脚本 `scratch/workitem2_regen_transitions.py` 硬编码了 `WINDOW_END = '2026-10-29 23:59:59+08'`；
     - PG 实测：`ods.carbody_history` 最新事件时间为 **2026-11-02 16:35:06+08**，总记录数已达 **8,311,029 行**；2026-10-29 之后存在 **116,957 条**新增过站事件未被统计。

---

### 5. F5: 边生成器在 `scratch/` 是否合理
- **复核裁决**：**完全认同 pi 判定，生产者在 scratch/ 严重不合理，必须归位**。
- **架构评估**：
  1. 依据项目规范，`scratch/` 属于一次性草稿或临时排查脚本目录；
  2. `major_transitions.csv` 是全厂网络拓扑（`shop_topology.json`、`full_shop_topology.png` 等）的唯一数据事实基石；
  3. 边生成器置于 `scratch/` 并冠以临时工单名 `workitem2_regen_transitions.py`，造成数据流水线割裂，后续维护人员无法通过受管代码追溯或重新生成该核心转移边文件；
  4. 建议将该脚本移除硬编码时间戳后，正式归位到 `topology/regen_transitions.py`（或 `extract_transitions.py`）。

---

## 二、 设计对齐清单逐条核对（1 ~ 5）

### 1. Catalog 的 `stage` 分类口径与 `docs/10` 五边口径、BM 线程笔记的一致性
- **核查结论**：**设计原理一致，微观 stage 命名需收敛**。
- **对照分析**：
  - `docs/10` 核心五边判别体系依赖时序阶梯 $Stage(u)$ 与 $Stage(v)$ 的比较（顺推、逆序返修、同工段串联、盲端暂存、调序微环）；
  - catalog 221 站中的 212 站均严密归属于涂装 11 大核心工艺阶段；
  - 存在的瑕疵是 catalog 中存在 4 种非标准 stage 命名（`面漆`、`UBS`、`Audit/HRK`、`UBS准备`）。这 4 种命名未在 `docs/10` 和图生成器中建立明确的标准序，导致降级为弱契约字符串，应同步收敛为标准 11 阶段细分子类。

### 2. `paint_shop_graph_data_driven.py` 三项物理断言复核
- **断言①：“先色漆 L3ABC (~28min) -> 后清漆 L3ACC (~7min)”**
  - **复核结论**：**通过**。PG 实测 2线 `L3ABC -> L3ACC` 中位数 28.1min，`L3ACC -> 17IS200` 中位数 7.6min，完全吻合。
- **断言②：“控制缓存 400 站是 *IS260 ↔ *IS400 盲端/回转暂存，非串联出口”**
  - **复核结论**：**通过**。PG 实测 2线 14IS400 转移出度中 99.98%（63,026次）原路退回 14IS260，中位数 18.3min；1线 13IS400 100% 退回 13IS260。完全符合 `docs/10` 第 4 类“盲端暂存往返边”定义，推翻了串联出口假设。
- **断言③：“返修回流 20IS225/21IS580 下线后流回打磨入口 (*IS015)”**
  - **复核结论**：**技术纠偏（重要）**。
  - **机理证实**：该断言是**子图过滤诱导出的宏观投影伪直接边**！
  - **证据**：在仅筛选 `STATIONS_30` 的 SQL 视图中，报交、终检、返修工段被隐去，LAG 窗口计算确实产生从 `20IS225` 跳至 `*IS015` 的转移；但在全厂物理事件流中实测，`20IS225` 出炉后 **98.5%（98,415 次，中位 2.6min）直接进入报交出口 `23IS005`**。车身绝无从面漆缓存直通打磨的机械通道，返修是在报交质检（`23IS340`）被剔除后进入返修准备线（`14IS120`），再进入打磨线。代码中的该边应标注为“跨工段投影边”，不能在物理拓扑图上绘制为直连物理滚床。

### 3. 边生成方法学与 `docs/10` 判别口径的一致性
- **核查结论**：**100% 一致**。
- **对照分析**：
  - 过滤条件：`car_count >= 50`（稳定转移边门槛，抑制低频偶发抖动）；
  - 过滤雪橇哨兵：`BODY_ID <> '--------------'`；
  - 过滤传感器抖动与原地停留：`prev_station <> station`；
  - 窗口聚合：按 `(BODY_ID, DATE_EVT, ID)` 取 `LAG`，计算 `median_duration_min` 与 `p90_duration_min`。
  - 完全符合 `docs/10` 第二、三节对于经验马尔可夫物理转移边挖掘的标准数学定义。

### 4. `build_shop_topology_graph.py` 过滤 `EXCLUDED_EMPTY_SKID` 逻辑与 catalog 一致性
- **核查结论**：**通过，并指出 1 处边界优化项**。
- **对照分析**：
  - catalog 中标注为 `EXCLUDED_EMPTY_SKID` 的站点共有 3 个：`27IS105`、`29IS300`、`35IS545`，均为 100% 空雪橇哨兵事件、0 产品车过站。脚本准确排除了此 3 站；
  - **边界注意点**：catalog 中还有 1 个站点 `1J460RB`（标注为 `DRAWING_ONLY`，0事件0车）。当前脚本仅排除 `EXCLUDED_EMPTY_SKID`，导致 `1J460RB` 被保留为无边孤立节点进入了图谱。建议过滤条件改为显式保留 `status == 'MATCHED'`。

### 5. 两脚本“30 面漆读写站”清单一致性
- **核查结论**：**100% 完全一致**。
- **对照分析**：
  - `topology/paint_shop_graph.py`（手工版 30 站）与 `topology/paint_shop_graph_data_driven.py`（`STATIONS_30` 30 站）的集合完全相同，无任何差异；
  - 1线、2线、3线各 10 个站点完全对应，涵盖打磨入口/出口、控制缓存入口/盲端、色漆喷房、清漆喷房、烘房入口/出口、面漆缓存入口/出口。

---

## 三、 agy 增量审查发现与缺陷清单

除 pi 提出的 5 项发现外，本轮只读审查增量发现以下 3 处缺陷与风险：

### 1. 【严重】`topology/__init__.py` 导出反向拓扑函数
- **位置**：[`topology/__init__.py#L4-L14`](file:///F:/000_dev/Python/workplace/paint-dss-w5-3/topology/__init__.py#L4-L14)
- **现状**：
  ```python
  from .paint_shop_graph import (
      build_paint_shop_graph,
      visualize_paint_shop,
      query_demo,
  )
  ```
- **风险**：直接将存在严重方向颠倒的手工版作为模块顶层 API 暴露，外部若 `import topology` 调用即中招。
- **正确值**：应改写或在修复 `paint_shop_graph.py` 后再行导出，或直接重定向到数据驱动版本。

### 2. 【中等】`topology/raw_transitions.csv` 属未受管陈旧资产
- **位置**：[`topology/raw_transitions.csv`](file:///F:/000_dev/Python/workplace/paint-dss-w5-3/topology/raw_transitions.csv)
- **现状**：修改时间为 2026-10-19，大小 26.2 KB，记录 741 条转移边。
- **分析**：该文件是早期全量转移边抽取的遗留快照，与现行 `major_transitions.csv`（383条）形成双轨冗余，且全库无脚本负责续更。建议明确其定位，或由统一的数据提取脚本联动管理。

### 3. 【轻微】`paint_shop_graph_data_driven.py` 对返修边的注释缺乏物理说明
- **位置**：[`topology/paint_shop_graph_data_driven.py#L9`](file:///F:/000_dev/Python/workplace/paint-dss-w5-3/topology/paint_shop_graph_data_driven.py#L9)
- **建议**：在注释中补充澄清“该返修回流为限定 30 站子图后的宏观投影边，实际物理路径经由 23IS 终检与 14IS120 返修准备线”。

---

## 四、 主 agent (pi) 整改建议清单（位置 + 正确值 + 证据）

根据审核只读原则，agy 不直接改动业务代码，请主 agent（pi）按以下清单实施整改：

| 序号 | 缺陷项 | 文件位置 | 当前值 | 建议正确值 | 依据与证据 |
| :---: | :--- | :--- | :--- | :--- | :--- |
| **1** | 喷房角色与边反向 | `topology/paint_shop_graph.py:32,44,57,76,88` | `L3ACC*=色漆`, `L3ABC*=清漆`, `L3ACC->L3ABC` | `L3ABC*=色漆/中涂`, `L3ACC*=清漆/面漆`, `L3ABC->L3ACC` | PG 实测 2线主干转移 11.3 万次，耗时 28.1min；清漆出站进烘房 7.6min |
| **2** | 盲端缓存串联错误 | `topology/paint_shop_graph.py:5,98-100` | `13IS260->13IS400->L3ACC11IS02` 串联 | `13IS260 <-> 13IS400` 双向，`13IS260 -> L3ABC11IS02` 主干 | PG 实测 400 站出度 99.98%~100% 原路退回 260 站，无通向喷房直接滚床 |
| **3** | 包顶层错误导出 | `topology/__init__.py:4-8` | 导出错版 `paint_shop_graph` | 修复 `paint_shop_graph.py` 后导出，或导出数据驱动版本 | 隔离错误手工拓扑，防止污染下游调用方 |
| **4** | 补齐 stage_order 映射 | `topology/build_shop_topology_graph.py:115-138` | 漏 `面漆`、`UBS`、`Audit/HRK`、`UBS准备` | 加入 `"面漆": 6, "UBS": 4, "Audit/HRK": 9, "UBS准备": 5`；清理 4 个冗余 key | 消除 `.get(stage, 5)` 静默 fallback，防止 13IS330/15IS330 错插细密封列 |
| **5** | 排除图纸孤立站 | `topology/build_shop_topology_graph.py:18` | `x.get('status') != 'EXCLUDED_EMPTY_SKID'` | `x.get('status') == 'MATCHED'` | 防止 `1J460RB`（DRAWING_ONLY，0车0事件）混入活跃车身拓扑 |
| **6** | 边生成器归位 | `scratch/workitem2_regen_transitions.py` | 位于 `scratch/`，硬编码 10-29 窗口 | 移至 `topology/regen_transitions.py`，取消静态时间上限 | 消除管线割裂，使拓扑数据生成标准化受管 |
| **7** | 封存死代码脚本 | `topology/append_48_stations.py` | 位于 `topology/`，assert 必崩 | 移入 `scratch/archive_append_48_stations.py` 或添加弃用警告 | 防止误跑对 catalog 造成破坏 |
| **8** | 刷新陈旧产物 | `topology/major_transitions.csv` 等 | 2026-11-01 生成，漏 8 站与 11.7 万事件 | 运行归位后的生成脚本与画图脚本，全量刷新 csv/json/graphml/png | catalog 221 站与 DB 831 万行流水已就绪 |

---
**复审结论**：本次复审确认主 agent 提交的 5 项发现真实、准确、依据扎实；设计对齐清单总体符合规范，物理断言③需在工程认知上纠偏为“子图投影假象”。整改清单清晰明确，待主 agent 修改完成后即可进入下一轮快速复验。
