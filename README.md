# 涂装车间 DSS — 开发仓库

模块②（班次产量达成预测）为核心起点。设计定稿见 Basic Memory 笔记
`basic-memory/projects/paint-dss/涂装车间-dss-方案设计与开发路线`（口径唯一来源）。

**当前状态（2026-10-19）**：W1/W2/W3/W4/W5 全部关账（W5 = G2 精度修复 + 作息工时掩码，Phase 4 于 2026-10-18 关账，见 `docs/21`）；
M5 内网 5 天在线验收已关账（验收窗 2026-10-12~16；终审 FAIL = G2 中位 27.64%、11 计门班 2 PASS/9 FAIL，归因以 BM 线程笔记为准；
W5 上位生产候选、M6 接手，M6 内网运行手册 `docs/24`；收账脚本 `spike_w3/04_m5_acceptance.py`、D0 快查 `d0_check.py`）。全套件 571 测试用例（W5 2026-10-18 基线）。
**最新演进（2026-10-22）**：W5 第三层（全厂 SkidDest 目标位多路径先验，`docs/26`/`docs/27`）四阶段执行后**确认为负结果——机制封存**（“无害但无用”：5h 锚点 G2 零净收益、原 3.48% 头条判为主线尾穿透伪影作废；单车 ETA 口径对真分支车实质恶化；`DSS_PATH_PRIOR_ENABLED` 永不打开）。完整证据链见 `docs/skiddest/目标位路径先验-完整项目报告_20261021.md`，口径与决策以 BM 线程笔记为准。另：环内表 eff 键重学 + 分环窗刷新已执行并替换现网基线（返修环 20.42→8.74h，见 `output/w5-环内表eff键与分环窗重训-研究报告_20261022.md`）。

**工单A 二维门控（2026-11-01~11-03，已实施）**：137位×紫色支线二维门控机制坐实——DM833- 上游 rem 早估 43.9h 根因 = clean_suffix 谓词把进黑顶环的双色车上游事件 100% 剔出 rem 表 + expected_delay 漏 p2（全车型扫 13 个双色车型都有此缺口）；YM33J- long rem 真因 = Audi 紫色下线口 1J440RB 间歇排队（非黑顶）。修法 = 机制级引入 **四象限路由**（137位 × 紫白名单）+ v3.2 方案（学习侧 7 表 + 独立 2D 模块 + 编排器 set_id + 消费侧门控）经 **agy/cc 四轮独立复审**定稿（回退链采 cc 弃 agy Option B、N10 紫色维极简化砍 entry_station 管道、门④ 重定义「痛点站≥30事件落原表=0 + 整体≤10% + Q4 换窗 W26」、guard 纠偏误杀 4 紫车型），**已实施**（Step 1-3 全落地 + P1 护栏/稳定性检测器/7 表治理/预测窗留痕/术语对齐全闭合；P0×2+P1×5+P2×6 经 agy/cc 多轮复审确认关账），待 Step 4 开关灰度 + Step 5 验收（KW43/44 窗口）。**2D 表月度重训协议（2026-11-04 拍板，运营重点）：每月数据同步后用滚动窗（2D 7 周/稳定性 12 周，窗止=最新数据）重训 2D 六表+稳定性表，走学表版本锁定治理，防爬坡车型（如 DM833-）表值漂移——操作手册见 `docs/retrain_protocol.md`**。详见 BM 线程笔记 + `output/工单A-137位×紫色支线二维门控-研究报告_pi_20261101.md` + `scratch/ticketA_v3_2_plan.md`。

## 数据源

- `analytics_db` @ 127.0.0.1:5432（root/root，本机超管）
- 核心表：`ods.carbody_history`（过站事件流，**7,608,982 行 / 100,351 车 / 259 站**，2026-04-14 16:36 ~ 2026-10-18 15:41，2026-10-18 实测；5min 增量 ETL）
- 数据截止随用户同步（源库在车间内网，公网环境不自动续更）
- **所有时间查询必须 `SET TIME ZONE 'Asia/Shanghai'`**（会话默认 UTC，工厂时 = UTC+8）
- 列名大写需双引号：`"DATE_EVT"`, `"BODY_ID"`, `"BODY_TYPE"`, `"RW_STATION_ID"`, `"MDS_DATA"`, `"SKID_ID"`, `"SKID_IS_EMPTY"`
- **只读原则**：`ods` / `dim` / `fct` / `mart` / `meta` 层任何表与视图只读；本项目产物只写 `dss` schema（`dss.dim_*` / `dss.v2_*` / `dss.work_*`，dss 内可 DROP + CREATE）
- **ETL SLA（2026-09-23 拍板，两段式）**：开发期（公网）= 用户按需同步快照、不设 RTO；生产期（内网实时连接）= 链路故障由内网数据负责人（角色）处理、RTO ≤1h；断流时段预测/预警单独统计、不计入验收门

## 关键口径（2026-09-19 五确，详见 BM 笔记）

| 项 | 口径 |
|---|---|
| 产品车（学习样本） | `"BODY_ID" LIKE '78202%'` |
| 上线点（3） | 01IS205 / 1L360RB / 01IS045 |
| 下线点（4） | K3IS140 / 1J440RB / K2IS075 / K1IS135 |
| 行程口径 | 逐车：实际经过的上线点事件 → 下线点事件（单程，返工/黑顶为线内环） |
| 返工/黑顶标志 | `SUBSTRING("MDS_DATA" FROM 139 FOR 1)`（1-based）：0=正常 1=返工 2=黑顶二喷 -=未填充 |
| 主分布样本 | 每车**最后一次 flag∈{1,2} 事件之后**的 flag=0 事件（干净后缀） |
| 环分布 | `车型 × 标志{1,2} × 站` 剩余时间分布（现网环内表键值现为 eff=1/2、来自双环状态机，列名 flag 为命名债，见 GLOSSARY「环内表」词条与 BM 待办 flag→eff 改名清理） |
| 标志位语义 | **车身实时状态机**：返工/黑顶在生产中决策、决策后才翻转 139 位 → 在线读最新事件标志 = 当前状态（flag=0 同时覆盖“未返工”与“返工完成回主线”） |
| 前决策补偿（W1/W2 旧公式，W4 已改净延误表） | 旧公式（最新事件 flag=0 且位于决策站簇**上游**时）：`ETA = P50(主) + p(车型,站)×L(车型,环)`，p = 未来标志概率（车型×站），L = 环时长中位数（车型×环）——**已被 W4 统一引擎替代**（`DSS_DUAL_RING=1` 生产默认）：`estimate_event_unified` 主线分支 delay 直接取净延误表 `delay_p50_s`（代码 docstring 原句「新表替代旧 p×L1+p×L2，doc10 合流日语义」），环内分支直接消费环内剩余、不叠加补偿（C8）；p×L 旧路径仅真回滚保留（`DSS_DUAL_RING=0` ∧ `DSS_USE_NET_DELAY=0`）。决策站物理事实仍有效（在线状态机与出环锚定依据，非 ETA 公式输入）：返工 97% @ 15IS065/13IS065/14IS065；黑顶二喷 99.0% 归位 @ 报交质检出口簇（24IS185/24IS115/22IS170/23IS170/23IS110/22IS110，报交 1/2/3 线 6 个出口读写站）+ 返修打磨线（14IS065/13IS065/15IS065）；实际打标后标志翻转、直接进环内分支 |
| 黑车顶大环线锚定（2026-10-05 doc12/doc14 定版） | **方案 A（面漆烘房出口后置法）为离线训练主基线 + 方案 C 为在线流式防护**（详见 `docs/12` 与 `docs/14`）：① 强制 `SUBSTRING("MDS_DATA" FROM 137 FOR 1) = '1'`（严防 4,941 辆单色闪现车二次污染）；② 仅采纳出 1/2/3 线面漆烘房出口站（16IS305/17IS305/18IS345；原列 20IS010 已勘误为 2 线烘房储存线入口站、剔除，`OVEN_OUT_STATIONS` 3 站，见 doc15 C2）之后的 139=2 事件作为环起点，出环终点锁定三线报交网关组（25IS010/25IS110/25IS210），彻底消除 536 辆 14IS260 假首发车（缓存线合计 581 辆）中位 3.38h/均值 9.28h 虚增；③ 方案 B（干净后缀逆推）存在 5.3% 漏锚/错锚降级为无烘房兜底；④ 方案 C 在线白名单放行（报交簇 + 打磨返修线 13/14/15IS065）+ 14IS260/13IS260 前置静默抑制 |
| 质量返工回路锚定（2026-10-05 doc13/doc14 定版） | **物理双锚点（三大打磨站入口 + 三线通用报交网关组 25IS010/25IS110/25IS210）+ 车型分级退化**（详见 `docs/13` 与 `docs/14`）：① 进环起点 97.17% 集中于三大打磨站（15IS065/13IS065/14IS065）；② MES 电报 86.62% 出环不复位（单向粘滞），以三线通用报交网关组（1线 25IS010 / 2线 25IS110 / 3线 25IS210）为物理出环锚点强制解冻为 0，闭环覆盖率跃升至 98.17%（出站完工车漏失仅剩 16 辆），2线主干与正常车剩余时间中位仅差 2.1min；③ 在线防漏抑制全集扩充至 37 站（补齐 L3ATK11IS01、K3IS230、32IS015、42IS* 等）；④ 车型耗时 10 倍断层（4.05h~39.95h），建立车型→平台族群→ALL 三级收缩退化链 |
| 双环统一状态机与净延误（W4，2026-10-07 关账） | **`DSS_DUAL_RING=1` 生产默认**（统一引擎：`MDS_DATA` 137/139 双位状态机 + 面漆烘房出口 3 站 `16IS305`/`17IS305`/`18IS345` + 25IS 三网关 `25IS010`/`25IS110`/`25IS210` 出环锚定 + R3' 出环记忆：出环后 raw 位残留归 '0'）；净延误 shift/vehicle 两档均消费 `delay_p50_s` 列（2026-10-06 (b)≡(d) 拍板，mean 列仅诊断）；**真回滚 = `DSS_DUAL_RING=0` ∧ `DSS_USE_NET_DELAY=0`**（ND 单开为半迁移退化态、非安全回滚）；`DSS_SHIFT_TIER_DELAY`（W4.4h 班次型档）= 0 停线保留 |
| 作息工时掩码（W5 Phase 4，2026-10-18 关账） | 预测端有效工时积分：`predictor.build_hourly_profile` 提取全厂作息工时剖面，5min 轮询注入动态有效工时预算 + M2 Cap 折算（防池膨胀）；`derive_nominal_takt(sub_profile, shift)` 单事实源（消除剖面边界硬编码双写，`DSS_NOMINAL_TAKT` 可覆盖回退）；三门禁只读核验 `phase4_sanity_guard.py`；设计定版见 `docs/21 §8`（agy 两轮复审定案 + 2 bug），样本外回放 10-01~15 G2 11.28%→8.66%（含异常日无条件进 ≤10% 门） |
| 08IS/09IS 并行线 | 等价工艺线（负荷分派），无需分桶；**W1 实测：分叉前共享站存在线别 P50 差**（2N54Y- rel_diff ~0.17–0.30，细节见 `output/w1-验证摘要.md` cohort 分桶） |
| 班次窗口与窗末（W2.1；中班口径 2026-09-23 用户拍板） | **严格对齐车间报表与交接班制度**：日班 11h 05:00–16:30 / 10h 06:00–16:30 / 8h 08:00–16:30；中班 11h 16:30–次日 04:00 / 10h 16:30–次日 03:00 / 8h 16:30–次日 01:00（窗末 = 工时干满 03:30/02:30/00:30 + 30min 交班尾，唯一计算口径，交班尾实测 0 台差异）；日班提早开工（04:45–正式开班）计日班 |
| 排班日历接口（W2.1） | **极简设计**：业务层仅录入 `8` / `10` / `11` / `休`（或留空），后台自动映射窗末；无排班时自动 fallback 自学保证高可用；**训练阶段 0% 依赖排班表**（物理节拍与几点上下班无关，免翻陈年旧账），仅在预测期按需提供 |
| 预测计数规则（v3） | **锚点重锚定**（`t_anchor + rem ≤ 窗末`）：排除过期在制车误算，计数逻辑为纯函数 |
| 两种班次级预测方法（工单B，2026-11-08 术语拍板） | `predict()` 里两条通路，由 `DSS_PLAN_ANCHOR_ENABLED` 开关切：①**计划量锚（自上而下）**——开关 ON+有计划日，钉计划量 H_plan（日班=total_plan×share、中班=total_plan−day_act，**工单B P1 B080 下限**：中班 H_plan=max(total−day_act, 0.8×total×(1−share))，防日班超产残差压低，2026-11-11），只在落后时门控下调（8h 中班 mprog8 单条件，工单B P1 A8_10），可靠预测取门控后预测与同帧已完工量的较大值，H_plan 照常作为班次告警目标；不依赖 rem 表→对 regime 漂移鲁棒（全窗对打 G2 中位 3.40%、28/31 PASS）；②**逐车 ETA 投影（自下而上）**——开关 OFF 或无计划回退，pred=A(t)+Σ[t+rem_v/α≤stop_cut]，依赖 rem 表→漂移敏感（漂移周 G2 崩至 19.30%）。命名见 GLOSSARY「计划量锚」「逐车 ETA 投影」；开关行为不是回放程序区别（法定/影子/哨兵回放程序经 `predict()` 可切两种，全窗影子回放 `scratch/fullwin_shadow_replay.py` 直调 `plan_anchor_predict()` 纯计划量锚） |
| 三个偏差指标（2026-10-10） | **Δ** = (pred−目标)/目标：对计划、实时 5min 帧、供缺口预警（红 ≤−10% / 黄 ≤−5%）、无硬门；**回放偏差（G2）** = (pred−收班最终实际)/最终实际：对实际、收班后算、5h 锚点 ±10% = **唯一未达刚性线**；**G1** = 双臂（静态/滚动）逐班 \|Δ\| 中位 ≤0.5pp：重构等价门，W4.4c 已销账 |
| 出站延续站与进出围栏（W3 T2） | **出站延续站全集（5）**：`09IS360 / 09IS350 / K3IS230 / K2IS165 / K1IS225`（连廊/总装交接站，99.97% 紧随 4 下线点）；**双保险防幽灵车**：① 已出站车未过入口前绝对禁止触发 R4 收养；② 5 个出站延续站事件不收养、在池触发池移除（防幽灵车膨胀 300% 阻断 T2.4 交叉核对） |
| 参数配置与调试规范 | **环境变量与 .env 支持**：关键业务与算法参数一律支持环境变量（前缀 `DSS_*`）配置与本地调试；统一使用 `python-dotenv` 从项目根目录 `.env` 加载（模版见 `.env.example`） |
| 验收基线（至 W4 关账） | W2 离线基线 14.16% → W2.1 排班接入：全窗 12.30%、KW36/37 完备排班周全厂 **8.08% ✅（达标 ≤10%）**（中班中位 3.38%、符号 +1.39%）；W4 新栈（双环统一引擎 + 净延误 p50）G2 5h @KW36/37：W2 回放 **10.60%** / M9 滚动 **11.26%** 留痕 FAIL 关账（刚性线不软化不删门、残留转在线，明细见 BM 线程笔记与 `output/w4-双环重构验证摘要.md`） |
| M5 在线验收（2026-10-18 关账） | **全厂 ≤10%（班次级 5h 预测误差、T-5h 锚点）= 唯一未达刚性线**，M5 内网 5 天在线验收（窗 2026-10-12~16）终审 **FAIL**（G2 中位 27.64%、11 计门班 2 PASS/9 FAIL，明细与归因以 BM 线程笔记为准）；W5 上位生产候选、M6 接手（内网手册 `docs/24`，D1–D5 在线跑 5 天）；收账 `spike_w3/04_m5_acceptance.py` |
| 137位×紫色支线二维门控路由（工单A，2026-11-01~03 **已实施**） | **四象限路由**（137位 × 紫白名单）：Q1 direct（137=0 非紫，不进门控）/ Q2 purple（137=0 紫）/ Q3 two_color（137=1 非紫）/ Q4 two_color_purple（137=1 紫）。137位 = `SUBSTRING("MDS_DATA" FROM 137 FOR 1)`（双色黑顶环前标志，数据驱动逐车型进环率 22%~100%，DM833- 99%/XV32Q-/XV38W-/XV33R-/VH229- 100% 强、VS52N- 76.7% 中弱、IM120- 22% 弱）；紫白名单 = 学习派生（经 `1L360RB` 的 body_type，guard: `share≥0.9 ∧ (n_360≥30 ∨ n_cars<30)`，零新在线字段）。v3.2 设计（已落地）：学习侧 7 表（6 *_2d：`rem_2d`/`cohort_2d`/`line_prob_2d`/`future_flag_2d`/`delay_2d`/`delay_shift_2d` + `dim_model_stability`，独立 2D 模块 `01_learn_2d.py` DDL 只碰 `*_2d`/`dim_model_stability` + 原表零改动指纹断言）+ 消费侧 `resolve_quadrant` 门控（Q1 短路原路径=构造性零 diff）+ **稳定性护栏**（`dim_model_stability` 分类 stable→2D 链 / nonstable·unknown→回退原路径，DM833- 等非稳定爬坡车型防 +45h 离谱值）+ 编排器 `set_id`/`active-set` 发布（autocommit=False 专用连接 + 暂存交换单事务 RENAME + 指纹门失败=拒绝上线 + 7 表 set_id 一致性）+ 两开关（`DSS_2D_LEARN_ENABLED`/`DSS_2D_GATE_ENABLED`）。回退链 `(bt,st,quad)→(prefix,st,quad)→原表`。门④ 重定义：门控事件≥30 痛点站落原表=0 + 整体事件加权≤10% + Q4 换窗 W26。已知限制：eff='2' 环内分支（工单B）、队列漂移/模型成熟度爬坡（rem_2d 对非稳定爬坡车型如 DM833- 偏晚，稳定性护栏已防离谱值，真优化需 B1 波动段拆分/队列态估计=P2/P3）、VS52N- 中弱漏判。**P2 波动段拆分（2026-11-04 cc 独立复审）：不泛化，降级**——生产人群（flag='0'，2D 链唯一服务人群）13 双色车型净赢 0 型（连 VS21J-/VS22K-/IM120- 三 stable 都 bias 恶化），pi 三臂验收的 MAD 优势为 flag12 环内事件测量伪影（生产上 eff='1'/'2' 走 loop_rem/loop_dur 不进 2D 链）；bias 恶化机制 = vol 表 flag 混合（已修回 flag='0'）+ 结构性 δ（和之中位≠中位之和，分段固有缺陷）+ 评测前视。**工单A 有效交付 = P1 护栏（稳定性表 12 行：3 stable 放行、9 unknown 回退）+ 原表兜底；P2 代码保留、5 张分段表已 DROP 清理（2026-11-05，消费者侧 `to_regclass` 容错安全，P2 重启需加 `--segmented` 重建；DSS_2D_SEGMENTED_ENABLED 默认 0 零漂移，未通过泛化验收）**。详见 BM 线程笔记 + `output/工单A-P2分段三臂验收-复审_cc_20261104.md` + `scratch/ticketA_v3_2_plan.md` |

## 计算用站角色对照（2026-10-12 定版；62 站，agy AST 独立复审全 PASS）

W1~W4 代码（spike_w1/2/3）字面量引用的读写站共 **60 IS 站 + 2 RB 滚床站**（1J440RB / 1L360RB），角色如下；其余有数据的站全部走数据驱动（学习表 / 池统计按 站×车型 全格聚合，不硬编码）。本表为对照速查，**计算语义以代码常量为权威**（见节末）。

| 角色组（常量） | 空间单体 | 站 | 计算角色 |
|---|---|---|---|
| 入口锚 `ENTRY_STATIONS` | 主车间（主线上线） | 01IS045, 01IS205（+1L360RB） | 车身上线 = 旅程起点（学习人群 entry_t、池起算） |
| 出口锚 `EXIT_STATIONS` | 跨线独立建筑体（生产法定关账） | K1IS135, K2IS075, K3IS140（+1J440RB） | 注蜡下线 = 旅程终点（exit_t、池移除） |
| 烘房出口 `OVEN_OUT_STATIONS` | 主车间（烘房出口） | 16IS305, 17IS305, 18IS345 | passed_oven 单调标记 + 黑顶二喷物理前置门槛 |
| 出环守卫 `LOOP_EXIT_GATEWAYS` | 主车间物理终点（双环解冻网关） | 25IS010, 25IS110, 25IS210 | 过了 = 已出环（R3' 冻结 139 位残留）——三线注蜡入口网关组 |
| 出站延续 `POST_EXIT_STATIONS` | 跨线建筑出厂连廊 / 总装交接 | 09IS350, 09IS360, K3IS230, K2IS165, K1IS225 | 连廊/总装交接记录站，防幽灵车误收养（R4 双保险；全库跟随率 98.5~100% 实测） |
| 返修决策簇 `REWORK_CLUSTER` | 主车间（返修决策） | 13IS065, 14IS065, 15IS065 | 返修「六确」决策点（首条 flag=1 集中度 97%） |
| 黑顶白名单 `BLACKTOP_ONLINE_WHITELIST`（W1 `BLACKTOP_CLUSTER` 单一事实源对钉） | 主车间（报交与打磨返修） | 24IS185, 24IS115, 22IS170, 23IS170, 23IS110, 22IS110（报交1/2/3线出口读写站 6 站，决定车身后续返工/黑顶/点修等路径；原曾称报交入口簇）+ 14IS120, 14IS065, 13IS065, 15IS065（打磨返修线 4 站）= 10 站 | 黑顶二喷锚点归位率 + 在线准入（88.1% / 10.8%） |
| 喷房排队黑名单 `SPRAY_QUEUE_BLACKLIST` | 主车间（一喷排队缓存） | 13IS260, 14IS260 | 一喷喷房前排队缓存，黑顶假首发闪现高发区（净化用） |
| 出环白名单 `UNIVERSAL_EXIT_STATIONS`（36 IS + 1J440RB = 37） | 主车间出环网关 + 跨线独立建筑体全集 | 三线网关+移载（6）：25IS010/110/210, 25IS365/395/460；注蜡/总装支路 A（8）：32IS010/230/408, 33IS005/025, 35IS025/045/050；支路 B（13）：32IS015/130/406, 34IS230/340, 35IS075/080, 41IS315, 42IS050/210/230/245/455；出站走廊（9）：L3ATK11IS01/02, K3IS055/140/230, K2IS055/075, K1IS135, 09IS360 | 双环通用解冻网关：过其中任何一站 = 该车视为已出环（delay 解冻、池判定）；与 Doc14 §5 逐字一致 |
| 单点探针 | 跨单体探针点 | 09IS350（W1 回放 cohort 探针）、09IS360（W2 线概率）、11IS240/11IS310（W2 11IS A/B 并行线 rel_diff 检查）、15IS065（W2-S2 决策簇周度 p1 检查）、21IS565（W2-S3 补偿豁免集必含 (2N54Y-)）、L3ACC21IS02（W1 调试脚本） | 各自只在特定校验/学习里出现 |

**权威来源与审计留痕**：站计算语义以 `spike_w2/eta_v2.py` 四物理常量集（单一事实源，Doc14 §5 逐字一致）+ `spike_w3/common.py` `POST_EXIT_STATIONS` docstring（三条延续链 + 跟随率）为准；工艺角色标注在 `topology/stations_catalog.json` 的 `name`/`stage`/`note`；滑撬目标工位码（SkidDestination，`MDS_DATA` 209..213）与工位名称全量对照见 `output/skiddest_code_crosstab_20261009.md`（160 码交叉表，决定报交出口返工/点修/出车等物理分流）。本对照经 agy 2026-10-12 独立复审全 PASS（AST 重扫对称差空集、归属/对钉/文档逐项 PASS）：`output/计算用IS站统计审核brief_20261012.md`、`output/计算用IS站统计复审_agy_20261012.md`。

## 目录

- `docs/` — 计划与口径文档：`01` 开发阶段计划；`02`–`07` W3 实施/步级计划；`08` 周计划与排班输入数据规范；`09` M5 内网在线验收运行手册；`10` 读写站拓扑五边口径 + 返工净延误重构方案；`11`–`15` 净延误实施 / 黑顶与返工环锚定 / 双环统一状态机 / W4 步级计划；`16`–`18` MDS 200 字节官方定义 / 滚床 30 字符实时报文字典 / MDS 237 字符电报 PG 映射参考；`19` 共享环境准备与首跑手册；`20` 项目背景需求与系统架构-场景审核上下文；`21` W5-M5后G2修复与三层框架 spec（含作息工时掩码 §8）；`22` bypass 注蜡车间路径感知学习议案；`23` SkidDest 路径条件化时间先验研究报告；`24` M6 内网在线验收运行手册；`25` 点修补工位路径时间感知与G2改善议案；`26` W5第三层全厂SkidDest统一多路径感知与时间条件化研究方案 (v1.2)
- `spike_w1/` — W1 节拍学习器（`dss.dim_*` 六张学习表；学习器五步：过滤 → 分段 → 清洗 → 聚合 → 自校准）+ 单车 ETA 回放（三估计器对打）；`sqlbase.py` = W4 统一纯净抽取 SQL（W1/W2 学习器与回放共用）；W1 已关账（2026-09-19，30min 单车门结构性不可达 → 三项式关账，见 `output/w1-验证摘要.md`）
- `spike_w2/` — W2 学习器 v2（`v2_*` 六表 + 净延误表 `dim_expected_delay` + 班次型档可选表 `dim_expected_delay_shift`）+ 班次日历 `shifts.py` + `eta_v2.py` ETA 引擎（W4 统一状态机 / 净延误 / 严格 1/0 门）+ 班次级回放（D1' 门判）；W2.1 排班接入关账（KW36/37 全厂 8.08% ✅，见 `output/w2-验证摘要.md`）
- `spike_w3/` — W3 在线引擎：入口脚本 `01_boot_online.py`（生产主循环 5min）/ `02_shadow_replay.py`（M9 影子回放）/ `03_alert_backtest.py`（M10 告警回测）/ `04_m5_acceptance.py`（M5 验收收账）；核心模块 `stream_pipeline.py`（WIP 池状态机 R1–R7 + B3 新鲜度护栏）/ `predictor.py`（滚动预测 + α + W5 作息工时剖面 `build_hourly_profile` / 有效工时预算）/ `alert_engine.py`（红黄绿缺口告警、双 scope）/ `dashboard.py`（控制台帧 + 5min 快照 + ETA 菜单）/ `plan_loader.py`（周计划解析 → `dim_weekly_plan`）/ `common.py`（DSSConfig 参数层）+ `phase4_sanity_guard.py`（W5 Phase 4 三门禁只读核验）
- `tests/` — 全套件 571 用例（W5 2026-10-18 基线；仓库根 `python -m pytest`；`test_db_smoke` 的 DB 快照断言随数据同步刷新——每次数据同步后按维护惯例刷新，2026-10-18 同步后已刷新、当前全绿）
- `plan_inbox/` — 周计划输入文件夹（`week_plan_YYYYKWww*.csv`；`DSS_PLAN_FOLDER` 可覆盖；命名/监听约定见 `plan_inbox/README.md`）
- `plan_extract/` — 2026 生产计划提取（旁线，非 W 波次）：`extract_production_plan.py` 从桌面 `2026每周生产计划V2.xlsx`（56 张 KW 周表，V1 为 51 张）提取每日综合作息/分条线作息/备注/产量进出车 → `output/2026每日作息与产量计划表.xlsx`（332 天宽表 + 分班次表 + 元数据，含对账列）；多版本表按 (周次,子周次,版本号，兼容点号修订如 KW47.3) 排序后者覆盖前者、备注按「后表未覆盖当天保留前表」合并；对账口径与源数据矛盾（P5）见 `plan_extract/README.md` 与复审报告 `output/2026生产计划提取-复审_pi_20261110.md`
- `topology/` — 读写站拓扑图资产（五种边分类，口径见 `docs/10`）
- `d0_check.py` — 内网部署机 D0 快查（DB 连通 + ETL 活性 + dss 表盘点）
- `output/` — 运行报告 / CSV（内容默认忽略，正式报告 `*.md`/`*.json` 入库——见 .gitignore 放行规则；含 SkidDest 工位码交叉表 `skiddest_code_crosstab_20261009.md`）
- `openwiki/` — 代码记忆 wiki（生成物：只读检索、不手改；`openwiki update` 再生成；引用纪律见 `openwiki/INSTRUCTIONS.md`）
- `.env.example` — `DSS_*` 参数模版（`.env` 不入库）

## 运行

连库脚本一律 `conda run --no-capture-output -n paint-dss python <脚本>` 启动（Windows 运行坑①②见 `AGENTS.md` 开发约定）；门判约定 exit 0 过 / exit 1 sanity 失败 / exit 2 门未过：

```bash
conda run --no-capture-output -n paint-dss python spike_w1\01_learn_takt.py --approved-by <批准人>     # W1 学习器（dss.dim_* 六表 + sanity 自检；F3 审批硬闸，默认 user 拒跑）
conda run --no-capture-output -n paint-dss python spike_w1\02_replay_eta.py     # W1 单车 ETA 回放（三估计器对打）
conda run --no-capture-output -n paint-dss python spike_w2\01_learn_v2.py --approved-by <批准人>       # W2 v2 学习器（v2_* 六表 + 净延误表 + sanity 报告；F3 审批硬闸）
conda run --no-capture-output -n paint-dss python spike_w2\02_replay_shift.py   # W2 班次级回放（D1' 门判）
conda run --no-capture-output -n paint-dss python spike_w3\01_boot_online.py    # W3 在线引擎（生产主循环；DSS_CLOCK_MODE=wall_clock/replay_cursor）
conda run --no-capture-output -n paint-dss python spike_w3\02_shadow_replay.py  # M9 影子回放（5min 滚动 + G1–G4 门判）
conda run --no-capture-output -n paint-dss python spike_w3\03_alert_backtest.py # M10 缺口告警回测（G0–G6）
conda run --no-capture-output -n paint-dss python spike_w3\04_m5_acceptance.py  # M5 验收收账（5h 锚点 ±10% 判分；只读零库写）
conda run --no-capture-output -n paint-dss python spike_w3\replay_m5_w5.py      # G2 法定门判回放（W5 五件套 α=on、11 计门班、ODS actual；协议指纹/法定/哨兵分类见 docs/replay_registry.md）
conda run --no-capture-output -n paint-dss python plan_extract\extract_production_plan.py  # 旁线：2026生产计划提取（不连库；332天→output/2026每日作息与产量计划表.xlsx + 桌面镜像）
conda run --no-capture-output -n paint-dss python -m pytest                     # 全套件（根 pytest.ini：basetemp→scratch/.pytest-tmp）
conda run --no-capture-output -n paint-dss python d0_check.py                   # D0 快查（内网部署机：ETL 活性 + dss 表盘点）
```

顺序约束：W1 学习器先于 W2 学习器（W1 六表是 W2 的**只读**输入——`01_learn_v2.py` 头注钉死「只读不写」护栏；学习器 DROP+CREATE 重建，回放窗只用学习窗之后的数据）。启动存在性清单 = `spike_w3/01_boot_online.py` 的 `DSS_DIM_TABLES`（14 张必填：W1 六表 + W2 v2 六表 + `dim_expected_delay` + `dim_weekly_plan`；`dim_expected_delay_shift` 为可选表，缺表不阻断启动、引擎回退共享行）。M5 内网部署（D0 快查 → 学习器建表 → 预跑 → D1–D5 主循环 → 收账）按 `docs/09-M5内网在线验收运行手册.md` 执行。
