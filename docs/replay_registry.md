# 回放程序登记表（Replay Registry）

> **用途**：登记本仓库全部回放/验收程序的治理属性——**位置 / 时代 / 协议指纹 / 用途 / 状态 / 依据 / 基线产物**。这是"哪 Phase 用哪个回放程序、什么指纹、法定是谁"的**生命周期台账**（churn：每波次加臂/翻状态）。
> **本表是索引，不是百科**：协议指纹只放短 token，**完整口径定义住 `docs/27 §2`（法定基线口径合同）与 BM 线程笔记**，防双向漂移。
> **法定拍板在 BM**：「法定 = G2 对外结论唯一来源」的拍板进 BM 线程笔记；本表「法定」格 + 「依据」列是其**带溯源的操作层映射**，不是第二个真相源。
> **只登记治理属性**：模块职责/运行路径/代码结构归 OpenWiki，本表不展开代码结构。

## 硬规则

- **法定回放程序 = G2 对外结论的唯一来源**。判 G2 达不达标，只用「法定」行的程序；其余行（哨兵/实验/已弃）不用于 G2 对外结论。
- **协议指纹不可直接相减**：两行若「栈版本 / actual 口径 / 班集 / 锚点+聚合 / 学习窗 / profile 窗」任一 token 不同，其中位数**不可直接比较**（先例：W2 静态哨兵 12.42% vs 法定 6.70% 是跨协议假象，非回退）。任何「G2 回退/改善」结论必须附两臂的协议指纹。
- **状态生命周期**：实验 → 候选 → **法定** → 已弃。状态翻转 = BM 拍板 + CHANGELOG + 本表一行（臂"毕业"流程）。
- **冻结基线禁删**：登记在册的基线产物是消融逐位比对门的物理依赖，禁随手清理（见文末）。
- **G2 分母禁止硬编码 ODS 字典（2026-11-10 复审立）**：回放/评估脚本的 G2 分母必须**运行时从生产函数求值**——`predictor.a_of(conn, shift, shift.end)` 或静态参照 `actual`（生产口径 04:45–16:30 / 16:30–次日04:00 + `78202` 前缀，单一事实源 `spike_w2/shifts.py` ATTR_DAY_START/TANK_DAY_END/MID_START/MID_END_TIMES）。**禁止手抄一个窗的 ODS 字典**（如 08:00–19:00 / 19:00–04:00 无前缀）——那是错窗，会把 G2 从 1.54% 虚增到 27.20%（2026-11-10 新方法高 G2 复审根因）。h2h / 评估脚本须加**口径校验门**：运行时 `a_of` 值与静态参照 `actual` 不一致则拒跑（防口径漂移）。

## 登记表

| 位置 | 时代 | 栈版本 | actual 口径 | 班集 | 锚点+聚合 | 学习窗 | profile 窗 | 用途 | 状态 | 依据 | 基线产物 |
|:--|:--|:--|:--|:--|:--|:--|:--|:--|:--|:--|:--|
| `spike_w1/02_replay_eta.py` | W1 | 单车 ETA 三估计器对打 | 因果切分（学习窗外后窗） | —（单车） | 单车中位 \|err\| ≤ 30min | 至 08-15 | — | W1 单车 ETA 回放门判 | 已关账（历史门） | W1 门定义（BM） | — |
| `spike_w1/replay_10_sample_cars.py` | W1 | 单车全周期跟踪 | 抽样 10 台代表车 | —（单车） | 全周期诊断 | — | — | W1 抽样诊断 | 诊断（非门） | — | — |
| `spike_w2/02_replay_shift.py` | W2 | **W2 静态直估（无五件套）** | 首出口（要求入口+出口都在窗内，丢无入口车） | 16 班事件自学（含计划休班幽灵班） | 多锚点 3/4/5/6h，全厂逐班 \|err%\| 中位 | — | — | W2 班次级回放 | **哨兵（非法定）** | W2 D1' 门 | — |
| `spike_w3/02_shadow_replay.py` | W3/M9 | 在线引擎（α on/off） | KW36/37 实测 | KW36/37 09-05→09-13 | 5min 滚动，锚点 3/4/5/6h，门 @5h | — | — | M9 影子回放验收（G1–G4） | 验收仪器 | M9 门（docs/04 §5） | — |
| `spike_w3/01_boot_online.py --replay_cursor` | W3 | 在线引擎回放干跑 | replay_cursor 时钟 | 在线流 | 在线引擎回放**模式**（区别于离线影子回放） | — | — | 在线引擎回放干跑 | 在线模式 | — | — |
| `spike_w3/04_m5_acceptance.py` | M5/M6 | 在线收账器 | 在线快照 | 在线验收班 | 5h 锚点 ±10% 判分 | — | — | M5/M6 在线验收收账（非回放） | 验收仪器 | docs/24 | — |
| **`spike_w3/replay_m5_w5.py`** | **W5/M5** | **滚动五件套 α=on**（M1 停工钳制 + M2 Cap + M3 α + Phase 4 作息掩码 + 在线池 eff 状态机） | **ODS 4 下线点 DISTINCT BODY_ID（含无入口事件车）** | **11 计门班**（KW42 D1~D6，10-12~10-17，10-12_mid 计划休班除外） | **5h 简单中位** | **08-22~09-30** | **04-15~10-15** | **G2 法定门判回放**（5.59% 冻结基线 / 6.70% 现网）。**P2-6：6.70% 现网臂 = 2D 门控开 + 护栏，其 2D 表学习窗 08-22~10-09、稳定性窗 07-20~10-09，与法定学习窗 09-30 不同 token → 6.70% 是实验/现网臂，非法定基线** | **法定** | **docs/27 §2** | **`.scratch/replay_m5_w5.json` / `0e9844477727bad79b9925f250658427` / 5,152B / 15 行** |
| `scratch/replay_g1_p3.py` | W5 P3 | 五件套 | ODS（取冻结基线 actual_ods） | 14 班（11 计门 + 3 预跑） | 5h | 08-22~09-30 | 04-15~10-15 | G1 等价性影子回放 | 实验 | docs/27 §P3 | 读 `.scratch/replay_m5_w5.json` |
| `scratch/replay_p4.py` | W5 P4 | 五件套 + 路径先验臂 | ODS（取冻结基线 actual_ods） | 11 计门班 | 5h | 08-22~09-30 | 04-15~10-15 | 路径先验开域实验（`--config ABL/A/AB/FINAL`） | 实验 | docs/27 §P4 | 读 `.scratch/replay_m5_w5.json` |
| `scratch/replay_forward.py` | B 域 | 23IS005 前瞻折扣原型（monkey-patch 注入） | ODS | 11 计门班 | 5h | — | — | B 域前瞻最小验证（24060/22060 × eff=0） | 实验/一次性 | B 域前瞻归因报告 | — |
| `scratch/shadow_replay_b_domain.py` | B 域 T4 | 五件套 α=on + B 域前瞻完工计数折扣开关消融（DSS_FORWARD_DISCOUNT_ENABLED 0/1 两臂，其余协议 token 不变） | ODS（取冻结基线 actual_ods） | 11 计门班 | 5h | 08-22~09-30 | 04-15~10-15 | B 域前瞻 T4 G2 影子回放 A/B（**实验/负结果**；Arm A 机制关 = 现态锚点 6.7039%，非冻结 5.5866%；Arm B 折扣开 +2.129pp 为中位槽单班效应；5h 法定门不显著 -0.13pp CI 含 0；机制封存默认关，不合入 w5-3；tag b-domain-forward-experiment-20261025） | 实验/封存 | B 域前瞻 spec / T4 工单 | 读 `.scratch/replay_m5_w5.json`（actual 口径）；G1 零 diff 门已改用现态锚点 |
| `scratch/pi_b5_arm202122.py` | 工单 B | 五件套 α=on + **表形态臂**（Arm0 生产表 / Arm5 尾过滤全窗 / Arm16 双成分 / Arm20-23 分段 w·滚动 w） | ODS 4 下线点 DISTINCT BODY_ID | **KW42 11 计门班**（10-12~10-18 除休班）+ **KW43/44 15 实验班**（10-19~10-28）拆 **12 正常班 + 3 专属车型缺席班**（10-19_day/10-20_day/10-20_mid，K3 专属车型缺席非出口故障）+ **6 高产白班 + 6 正常中班**（均 12 正常子集） | 5h（+3h~9h 锚点曲线） | Arm0=08-22~09-30 / Arm5 系=04-14~10-18（全窗） | 04-15~10-15 | 工单 B 表形态创新（27 臂穷尽，无单一臂同赢日班+中班；KW42 门 5h 锚点度量性质不可过） | 实验 | 工单 B 三方合议 / Arm16-17 / Arm20-23 报告 | — |
| `scratch/cdf_calibration.py` | 工单 B 第 1 步 | 五件套 + **CDF 概率命中**（`DSS_CDF_HIT_ENABLED` 0/1 两态；生产表 P0/P1 + Arm5 表 P2/P3 + 交付默认协议 D0/D1）+ **F6 校准检验**（按 rem/thr 分桶 vs 逐车真实出口） | ODS 4 下线点 DISTINCT BODY_ID | 同上（KW42 11 计门 + KW43/44 15 班 / 12 正常 / 6 高产 / 6 中班） | 5h | 同 pi_b5 | 04-15~10-15 | 工单 B 第 1 步 CDF 落地验证 + F6 校准（**结论：CDF 冻结默认 0，修 rem 不修 CDF**） | 实验（CDF 封存默认关） | CDF 落地复审（pi/codebuddy）/ CDF 校准复核 | — |
| **`spike_w3/predictor.py::plan_anchor_predict` + `build_plan_anchor_tables` + `spike_w3/replay_m5_w5.py`** | **工单 B Phase2** | **计划量锚 + 条件门控**（`DSS_PLAN_ANCHOR_ENABLED` 0/1 两态；H_plan 日=plan×因果份额〔PF→1〕/中=plan−日班实际〔**工单B P1 B080 下限 h=max(plan−day_act, k×plan×(1−share)) k=0.8**〕+ 双条件门控〔日 dprog<−0.15、中 e_day<−0.10 且 mprog<−0.10〕+ **8h 联合门〔日 dprog8 单条件、中 mprog8 单条件，工单B P1 A8_10 去 e_day 双条件+mprog8 下调〕** + 无计划/负H_plan/day_act缺失回退）+ **生产接线**（build_plan_anchor_tables per-date 因果滚动 + replay_m5_w5 构建 + A 实时 a_of）+ **日志**（每班 source + 回退计数 + warning） | ODS 4 下线点 DISTINCT BODY_ID | 同上（KW42 11 计门 + KW43/44 15 班 / 12 正常 / 6 高产 / 6 中班） | 5h | share=因果 28d 滚动；**p5=因果 56d 滚动（act≥50，codebuddy 复审定案 28→56d，门控判别参照要慢变）** | —（不消费 hourly_profile） | 工单 B Phase2 计划量锚落地 + **生产接线**（**法定回放 0 回退、G2 5.09%/9-11 PASS**；影子探针 KW42 5.07%/9-11、KW43/44 1.40%/15-15、全26 3.04%/24-26；三方确认 pi/主agent/codebuddy；零 diff 铁证 maxabs=0.000000）。**打开前置已清：N-b day_total 口径（用户拍板选项 B：整日目标=total_plan，delta≡0 green，逐班告警为主信号）；N-c day_act=0 伪零仍待知悉（低）；reliable=False 帧已修（跳 scope）；生产接线完成（build_plan_anchor_tables + 日志 3 项）** | **生产（开关已开 =1，生产接线完成，法定回放 0 回退）** | 工单 B 三方合议 / pi 候选臂复现 / codebuddy Phase2 复审+复验 / 生产接线 gap 复审 | — |
| `spike_w3/09_learn_upstream_survival.py` + `predictor.py::upstream_survival_p` / `load_upstream_survival` | 工单 B Phase2（上游生存） | 五件套 α=on + **上游 gap 条件化经验生存**（195 站 = distinct 产品车站 − SEG38，全经验无 CDF，4 层收缩 min_n=30，右删失哨兵 10^18，gap≥120h 死车剔除）；**predict() 消费接线 2026-11-12 完成**（H-1/p_contrib 统一出口，按 v.station 非 SEG38 路由上游分支，`DSS_UPSTREAM_SURVIVAL_ENABLED` 默认 0 逐位零漂移） | ODS 4 下线点 DISTINCT BODY_ID（接线后同法定） | KW42 11 计门班（接线后验证用） | 5h | **04-14~10-09**（首建样本外窗，KW42 前） | 04-15~10-15（接线后同法定） | 上游 gap 经验生存消费臂（修残余上游低估；**建表 + 消费接线完成 2026-11-12，开关默认 0 逐位零漂移**；样本充分性 qoder DP2：95.4% 站专属覆盖 / 2.2% 全局回退） | **实验（建表 + 消费接线完成，开关默认 0 零漂移；开启须过 G2 门）** | 工单B Phase2 任务书 / qoder DP2/DP3 / 段生存开启方案 v2 | `dss.dim_upstream_survival`（首建指纹见 `docs/learn_version_log.md`）；接线后读 `.scratch/replay_m5_w5.json` |
| `scratch/cc_review_replay_m5_w5_20261020.py` | W5 | =`replay_m5_w5.py` 自包含副本 | ODS | 11 计门班 | 5h | 08-22~09-30 | 04-15~10-15 | cc 审核自包含副本 | 已弃（审核副本） | — | — |

## 冻结基线产物（禁删）

| 产物 | md5 | 大小 | 行数 | 说明 |
|:--|:--|:--|:--|:--|
| `.scratch/replay_m5_w5.json` | `0e9844477727bad79b9925f250658427` | 5,152B | 15 | **法定基线冻结产物**（w5_on G2=5.59% / w5_off=5.37%，11 计门班）。`replay_p4.py`/`replay_g1_p3.py`/`replay_forward.py` 等 10+ 脚本的消融逐位比对门读它。**禁随手清理 scratch/.scratch 误删**——删了消融门失去参照。 |

## 深度约束

法定回放程序 `spike_w3/replay_m5_w5.py` 用 `ROOT = Path(__file__).resolve().parent.parent`，**要求自身位于仓库根下恰一层**。`spike_w3/`（一层）满足；若未来深嵌套（如 `spike_w3/replay/`）会打断 ROOT 解析，须同步改 ROOT 逻辑。

## 维护约定

- 新回放程序/臂产生时，加一行（位置/时代/指纹 token/用途/状态=实验）。
- 臂"毕业"为法定：BM 拍板 + CHANGELOG + 本表状态翻转 + 原法定行改"已弃"。
- 协议指纹完整定义变更 → 改 `docs/27 §2` / BM，本表 token 随之更新（不展开定义）。
- 本表随波次关账更新；churn 频率高于 README，故独立成文、README 只放一行指针。
