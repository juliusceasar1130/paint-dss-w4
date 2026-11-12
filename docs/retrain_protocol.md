# 学表月度重训练运维手册（2D 表 + 主线车原表）

> 老方法（逐车 ETA）消费的学表随车型成熟度、队列漂移而变，**必须定期重训**，否则表里的值是历史窗口学的、代表不了当前状态（DM833- 爬坡期 +45h 离谱值、主线车 rem 表落后 33 天导致漂移周 G2 19.30% 就是这么来的）。本手册是部署/运维时重训的操作依据，**防止忘记重训**。
>
> 决策来源：2026-11-04 用户拍板"月度重训作为日后运营重点任务"（2D 表）；2026-11-09 用户拍板把**主线车原表**也纳入月度重训（此前原表一次性学 08-22~09-30 后再没重训、无固定周期、落后 33 天，是老方法漂移周失败的根因）。
>
> **范围扩记（2026-11-09）**：本手册从"只 2D 表"扩为"2D 表 + 主线车原表"。主线车原表（`dim_remaining_time` 等）此前明说"不属于 2D 重训范围、由 W1/W2 管"，但 W1/W2 侧无等价定期机制 → 原表成无周期孤儿。现统一纳入月度重训。

## 0. 一句话

**每月数据同步后，跑入口 `spike_w3/run_mainline_retrain.py`（自动算窗，按 W1→W2→2D→环内表顺序重训，各步自带学表版本锁定治理），让表跟随车型成熟/队列漂移。主线原表（W1 核心 4 表 + W2 8 表含周度 p）+ 2D 六表 + 稳定性表 + dim_loop_remaining 环内表（eff1 7 周滚动 / eff2 16 周宽窗）全部覆盖，不留人工漏点。窗长：W1 步骤 1 = 16 周（主线表+dim_loop_duration 共用单窗，环内车样本少需 16 周过 S3/S4/S6）、W2/2D = 7 周、环内表 eff1 7 周/eff2 16 周（2026-11-10 实测 7 周窗环内表 S3/S4/S6 不过、放宽 W1 至 16 周后全校验过）。**

## 1. 哪些表要重训

| 表 | 作用 | 重训方式 |
|:--|:--|:--|
| `dss.dim_remaining_time_2d` | 双色/紫色整段剩余时间（进站→出口） | `run_2d_learn_pipeline.py` 自动学 |
| `dss.v2_cohort_remaining_2d` | 双色/紫色线别 cohort 剩余 | 同上 |
| `dss.v2_line_prob_2d` | 双色/紫色线别概率（w08 加权用） | 同上 |
| `dss.v2_future_flag_2d` | 双色/紫色未来 flag | 同上 |
| `dss.dim_expected_delay_2d` | 双色/紫色延误（班次仿真用） | 同上 |
| `dss.dim_expected_delay_shift_2d` | 双色/紫色班次型档延误 | 同上 |
| `dss.dim_model_stability` | 车型稳定性分类（护栏用） | 同上（独立窗，宽） |

**分段表（P2，已 DROP）**：`dim_remaining_time_2d_vol`/`_post`/`dim_2d_seg_map`/`v2_cohort_remaining_2d_vol`/`_post` 5 张——P2 降级封存，**2026-11-05 已 DROP 清理**（消费者侧 `to_regclass` 容错安全，缺表=零漂移）。日常月度重训不带 `--segmented`。P2 重启时需先重建分段表（加 `--segmented` 重学）。

**主线车原表（2026-11-09 纳入月度重训）**：老方法（逐车 ETA）消费的主线车学表，此前无固定重训周期（一次性学 08-22~09-30），现纳入月度重训。

> **N-16 订正（codebuddy 新老方法审核）**：「装载 ≠ 消费」——`load_tables` 把所有表都装载，但生产统一引擎（`DUAL_RING=1`）只消费下表标「✓ 恒」的表；其余（comp_excl / takt / quality / 周度 p / seg_survival / path_rem / *_2d）仅对应开关开时才消费。旧「全套主线原表恒消费」句过宽。

| 表 | 作用 | 恒消费？ | 学习器 / 重训方式 |
|:--|:--|:--|:--|
| `dss.dim_remaining_time` | **主线车逐车剩余（老方法核心）** | ✓ 恒 | W1 `01_learn_takt.py`（入口步骤 1）|
| `dss.dim_station_takt` | 主线车节拍 | ✗（仅 W1 回放 Σ 诊断） | W1（入口步骤 1）|
| `dss.dim_future_flag` | 主线车未来 flag（W1） | ✗（开关专属） | W1（入口步骤 1）|
| `dss.dim_loop_duration`（loop_dur） | 环内时长分布 | ✓ 恒（环内兑底） | W1（入口步骤 1，**学表**非静态）|
| `dss.v2_cohort_remaining` | 主线车线别 cohort 剩余 | ✓ 恒（cohort 混合 P50） | W2 `01_learn_v2.py`（入口步骤 2）|
| `dss.v2_line_prob` | 主线车线别概率（w08 加权） | ✓ 恒（周度行→WEEK_ALL） | W2（入口步骤 2，**周度 p 随 7 周窗滚动**，N-02 已修）|
| `dss.v2_future_flag` | 主线车未来 flag（周度 p） | ✗（仅 U3=1） | W2（入口步骤 2，周度 p 随窗滚，U3=0 休眠）|
| `dss.v2_station_quality` | 主线车质量 | ✗（仅回放诊断） | W2（入口步骤 2）|
| `dss.v2_comp_excl` | 组件排除 | ✗（统一引擎不消费） | W2（入口步骤 2）|
| `dss.dim_expected_delay` / `dss.dim_expected_delay_shift` | 主线车延误 | ✓ / ✗（shift 仅 SHIFT_TIER=1） | W2（入口步骤 2）|
| `dss.dim_loop_remaining` | **主线车环内剩余（老方法环内车核心表）** | ✓ 恒（eff=1/2 恒消费、无开关） | W1 `--only-loop`（**入口步骤 4，N-01 已补**：eff1 7 周滚动 / eff2 16 周宽窗）|

**入口脚本外的表（单独重训，非主线原表核心）**：

| 表 | 作用 | 学习器 | 何时需要 | 依赖开关 |
|:--|:--|:--|:--|:--|
| `dss.dim_remaining_time_by_path` | W5 第三层路径先验（skiddest 准入码查表，**非主线原表**，N-13 订正） | W3 `05_learn_path.py` | 开路径先验前 | `DSS_PATH_PRIOR_ENABLED=1` |
| `dss.dim_seg_survival` | 收尾段生存表 | W3 `06_learn_seg_survival.py`（装载接线 2026-11-10 P0-1 已完成，N-03 关闭） | 开端生存前（开关开仍须过 G2 门 + 与 `DSS_REM_P50_CALIB` 配套，残余上游低估未修） | `DSS_SEG_SURVIVAL_ENABLED=1` |
| `dss.dim_upstream_survival` | 上游 gap 条件化经验生存表（工单B Phase2，195 站，全经验无 CDF） | W3 `09_learn_upstream_survival.py`（首建 2026-11-12；`load_upstream_survival`/`upstream_survival_p` + **predict() 消费接线 2026-11-12 完成**：p_contrib 统一出口、按 v.station 非 SEG38 路由上游分支、load_tables 注入） | 开上游生存消费前（开关开仍须过 G2 门）；**周期维护见 §9** | `DSS_UPSTREAM_SURVIVAL_ENABLED=1`（默认 0 = 逐位零漂移；表缺失/空亦回退二值） |
| `dss.dim_weekly_plan` | **新方法唯一静态输入（业务周计划，非学表）** | 业务侧 `plan_loader` 幂等 upsert 导入 | **每次数据同步须一起导入**（否则 `plan_row=None` → 全班回退 `pred=A`，N-11 补） | —（静态业务输入）|

**静态表不重训**（N-05/N-11 订正，codebuddy 新老方法审核）：
- **真静态业务输入**：`dss.dim_weekly_plan`（业务周计划，新方法唯一静态输入）——非学表，由业务侧 `plan_loader` 幂等 upsert 导入，**每次数据同步须一起导入**（否则回退 `pred=A`）；不随重训、不漂。
- **旧清单误列项订正**：
  - `purple_whitelist`/`active_set_id` **不是表**，是 `dss.dim_2d_meta` 的 key-value 键，且 **2D 编排器每次重训都重写**（`ON CONFLICT DO UPDATE`）→ 会漂，随 2D 重训走，非静态。
  - `gateway_station` **不是表**，是 `load_tables` 内硬编码常量 `'25IS110'`，无重训可言。
  - `seg_map`（`dim_2d_seg_map`）是 P2 分段表，**2026-11-05 已 DROP**（且属学表非静态配置）。
- **loop_dur**=`dim_loop_duration` 是学表（W1 全量跑每次重建，入口步骤 1），非静态（F7 订正）。

**窗长：W1 步骤 1 = 16 周滚动、W2/2D = 7 周滚动**（F4 拍板 2026-11-09 定 7 周对齐 2D 协议；2026-11-10 实测 7 周窗环内表 S3/S4/S6 不过——环内车样本少，放宽 W1 至 16 周，主线表 16 周仍比 33 天陈旧窗新鲜）。重训入口脚本 `spike_w3/run_mainline_retrain.py`（算窗 + 按 W1→W2→2D→环内表顺序调，每步自带 vlock 治理）。

**重训方式**：主线原表重训入口 `spike_w3/run_mainline_retrain.py`（F4 2026-11-09——算 7 周滚动窗 + W1→W2→2D→环内表顺序，每步自带 vlock 治理：审批硬闸 + 快照 + before/after 日志，F3 2026-11-09；周度 p 随窗滚 N-02、环内表 eff1 7 周/eff2 16 周宽窗 N-01）。

**新老方法开关与重训优先级（2026-11-06 架构变更 + 2026-11-09 原表纳入）**：predict() 有两条路径，`DSS_PLAN_ANCHOR_ENABLED` 开关切换：
- **=1（现行生产）**：走**新方法（计划量锚，自上而下）**——用实时 `A(t)` + 业务计划量 + p5/p8（动态、非学表），**pred 计算不消费 rem/cohort/takt 等学表** → 抗漂移（漂移周 G2 3.40%）。**学表此时不参与 pred 计算**（N-12 订正：仅限 *pred 计算*——在线 dashboard 即使 =1 仍 `load_tables` 全装载 + `_pool_view` 逐车 `rem_of` 算 `by_vehicle` 明细显示，告警引擎 shift-scope 采信 `pred`/`h_plan` 不用 `by_vehicle`）。无计划/计划不可靠日返回 `pred=A`（`plan_anchor_fallback`、不可靠、告警层跳过该 scope）——**“回退臂”未接线、不消费 rem**（旧“回退臂消费 rem”句是错的，codebuddy F1；接线回退臂走后续工单）。
- **=0**：走**老方法（逐车 ETA，自下而上）**——`pred = A(t) + Σ[t+rem_v/α≤stop_cut]`，**直接消费 rem/cohort/takt 等全套学表** → 漂敏感（学表落后时漂移周 G2 19.30%）。此时**学表重训是 G2 主预测器的命脉**，优先级最高。

**所以重训优先级随开关定**：=1 时学表不参与 pred 计算（重训保“表新鲜”，供 =0 或回退臂接线时用）；=0 时学表是主预测器（重训保 G2、优先级最高）。**无论开关，学表都要月度重训**（避免落后 33 天）。

> **N-04 注（codebuddy 新老方法审核）**：2D 六表 + 稳定性表的消费依赖灰度开关 `DSS_2D_GATE_ENABLED`（当前 `.env` 缺省 0）。=1 + 门控 OFF 时，2D 表被 `load_tables` 装载但**零消费**，月度重训 2D 对当前 G2 无即时影响——“无论开关都重训 2D”是前瞻性保新鲜（待 Step 4 灰度开 2D 门后才生效），不是当前预测的即时杠杆。

**计划量锚参数动态/静态（2026-11-06 codebuddy 复审）**：
- **p5（A(5h)/act 中位）= 动态**：因果 **56d** 滚动中位（窗长 `DSS_P5_WINDOW_DAYS=56`，定死；值天天重算跟数据走）。p5 是**门控的判别参照**（要慢变），28d 会被近期慢段吸收进基线、稀释判别力（掉班根因）；56d 覆盖两个完整月度节奏、中位稳健且抗漂移。样本：同 kind、act≥50（排停产/半产离群）、a5>0、缺样本<5 回退 env 默认 0.472/0.556。**调用方预计算 tables[“p5”]（同 day_share），不做学表、不进重训清单**——28→56d 窗与样本规则记此处作口径文档。
- **p8（A(8h)/act 中位）= 动态**（N-06 补，codebuddy 新老方法审核）：因果 **56d** 滚动中位（复用 `cfg.p5_window_days`，同 p5 窗长）；日班 8h 锚 `13:00`、中班 `次日00:30`；样本 `act≥50 且 a8>0`；**样本<5 → None（跳过 8h 联合门、不用 p5 兑）**，p8 可为 None。同 p5，不做学表、不进重训清单。
- **day_share = 动态**：因果 28d 滚动（水平量，跟月度漂移）。
- **gate_thr/floor = 静态**（策略参数，拍一次）：gate_thr 需月度触发率监控、floor 需敏感性表。

## 2. 实现（怎么跑）

**月度重训入口（主线原表 + 2D + 环内表，先原表后 2D 后环内表）**：`spike_w3/run_mainline_retrain.py`（F4 2026-11-09——自动算 7 周滚动窗 + 按 W1→W2→2D→环内表顺序调，每步自带 vlock 治理）。
```
conda run --no-capture-output -n paint-dss python -u spike_w3/run_mainline_retrain.py \
  --approved-by <批准人> --reason <理由>
```
- 窗自动算（7 周滚动、止于最新数据），无需手动传 --win-start/--win-end（入口脚本查 max DATE_EVT 算窗）。
- `--dry-run` 只算窗 + 打印命令清单（不实际执行，测试/核对用）；**dry-run 需只读连库**（查 max DATE_EVT 算窗，不覆盖表，F4-07 codebuddy）。
- 后台长任务用 `python -u`（unbuffered，日志随写随刷，PITFALLS P29）。

**2D 单独重训入口**（只重训 2D 表、不碰原表时用）：`spike_w3/run_2d_learn_pipeline.py`（编排器：学 2D 六表 + 稳定性 + 指纹门 + 原子交换 + set_id 发布 + 治理三件套）。
```
conda run --no-capture-output -n paint-dss python -u spike_w3/run_2d_learn_pipeline.py \
  --win-start <2D窗起> --win-end <2D窗止=最新数据> \
  --stab-start <稳定性窗起> --stab-end <稳定性窗止=最新数据> \
  --approved-by <批准人> --reason <理由>
```
- 后台长任务用 `python -u`（unbuffered，日志随写随刷，PITFALLS P29）。
- PowerShell 启动：`Start-Process -WindowStyle Hidden -FilePath <python> -ArgumentList ... -RedirectStandardOutput <log> -RedirectStandardError <err_log>`（reason 用 ASCII、下划线连接，避免中文/空格问题）。
- **不带 `--segmented`**（P2 封存，日常月度重训不碰分段表）。

## 3. 建议周期

**月度**（每月数据同步后跑一次）。理由：
- 数据是按需同步的公网快照，月度同步是自然节奏。
- 车型成熟度/队列漂移是周级~月级现象，月度重训足够跟上（DM833- 爬坡是月级）。
- 太频繁（周级）没必要（表变化慢）；太稀疏（季度）跟不上（爬坡车型会漂移）。

**触发点**：月度数据同步完成后（不是固定日历日——看数据实际同步到哪一天）。

## 4. 参数怎么填（滚动窗）

**核心：窗是滚动的，结束于最新数据，向前推固定长度。** 先查最新数据日期，再算窗：

```sql
-- 查最新数据日期（数据截止）
SELECT max("DATE_EVT") FROM ods.carbody_history;  -- 例：2026-12-15
```

| 参数 | 公式 | 例（最新数据 2026-12-15） |
|:--|:--|:--|
| `--win-end` / `--stab-end` | = 最新数据日期 | 2026-12-15 |
| `--win-start` | W1 步骤 1 = 最新数据 − **16 周（112 天）**；W2/2D = 最新数据 − **7 周（49 天）** | W1: 2026-08-25；W2/2D: 2026-10-27 |
| `--stab-start` | 最新数据 − **12 周（84 天）** | 2026-09-22 |

- **W1 步骤 1 窗 = 16 周**（主线表+dim_loop_duration 共用单窗，环内车样本少需 16 周过 S3/S4/S6；2026-11-10 实测 7 周窗环内表 S3/S4/S6 不过、放宽 W1 至 16 周后全校验过）。
- **2D 表窗 = 7 周**（新鲜，跟上漂移；和现行 08-22~10-09 一致）。
- **稳定性窗 = 12 周**（宽，保证分类器有 ≥3 个有效稳定周才能判 stable；和现行 07-20~10-09 一致）。
- 窗止必须 = 最新数据（不能含未来，防前视）。
- **日期粒度**（F4-05，codebuddy）：窗按日期粒度传（`%Y-%m-%d`），下游学习器自行补 `00:00:00~23:59:59`——名义窗止延到当日 23:59:59（超出最新数据时刻），但该时段无数据，不构成实际前视泄漏。
- **因果性**：窗止 < 回放/预测窗起（学完的表用于之后的预测，不能学预测窗内的数据）。

**治理参数**：
- `--approved-by`：批准人（你的名字 + 日期，如 `julius(20261201)`）。
- `--reason`：理由（如 `monthly_retrain_data_to_20261215`，ASCII 下划线连接）。

## 5. 治理（学表版本锁定，不能跳）

每次重训 = 学表版本锁定流程（覆盖学表必须走）：
1. **批准**：你显式批准（`--approved-by` + `--reason`）。
2. **自动快照**：编排器覆盖前自动 `version_lock.snapshot`（`<表>_bak_<tag>`），已存在 live 表才快照。
3. **登记**：`docs/learn_version_log.md` 记批准人 + 理由 + 表指纹（before/after）+ **基线失效范围 + 受影响比较清单**（哪张冻结基线/哪个比较臂现在 stale、哪些结论要重放）。
4. **指纹门**：编排器算 7 表内容指纹聚合 `set_fp`，sanity 检查（S1-S7）+ Σ 守恒，失败=拒发布（不覆盖现网）。
5. **原子交换**：全或无（6 表 + 稳定性 + meta + active_set_id 同事务 RENAME），失败回滚。

**红线（2026-11-09 N9 适用范围澄清，codebuddy 复审订正）**：
- **N9 门保留**：N9 = 「**2D 重训过程不得改动原表**」的 within-run 一致性门（`run_2d_learn_pipeline.py`/`01_learn_2d.py` 强制「原表指纹前后不变」FAIL→拒发布），**仍生效、必须保留**。不是「原表永不重训」。
- **原表重训是另一次运行**：新增「原表月度重训」是**独立运行**，原表指纹跨重训会变——按学表版本锁定登记（指纹 before/after + 基线失效范围 + learn_version_log），**与 N9 门不冲突**（N9 只比单次 2D 运行内前后）。旧「N9 作废」句是错的（codebuddy F2）。
- **2D 重训不碰原表**：`run_2d_learn_pipeline.py` 只学 2D 六表 + 稳定性，**不覆盖主线车原表**（原表单独重训）。
- **冻结基线**：`.scratch/replay_m5_w5.json` md5 `0e9844477727bad79b9925f250658427` 不动。

## 6. 重训后验证（必做）

1. **稳定性分类**：查 `dim_model_stability`，看目标车型（如 DM833-）是否改判（爬坡→stable 后护栏才放行）。
   ```sql
   SELECT quadrant, body_type, cls FROM dss.dim_model_stability WHERE body_type='DM833-';
   ```
2. **7 表 set_id 一致性**：全表 set_id 单值 = 新 active_set_id。
3. **原表指纹（N9 适用范围澄清）**：若本次重训含主线车原表，指纹会变——核对 before/after 已登记 learn_version_log + 基线失效范围已标注；若本次只重训 2D 表，原表指纹应不变（N9 门：`run_2d_learn_pipeline.py` 单次运行内不碰原表）。
4. **冻结基线 md5**：`.scratch/replay_m5_w5.json` = `0e9844477727bad79b9925f250658427`。
5. **sanity 全 PASS**：S1-S7（编排器打印）。
6. **（可选）回放验证**：跑 `replay_m5_w5.py`（gate on）看 G2 是否不劣化（±10% 门）。
7. **p5 新鲜度监控（工单B P2-A，2026-11-11）**：跑 `spike_w3/08_p5_freshness_check.py`——对 day/mid 各算「近 28 有效生产日 A5/act 中位 vs 当日因果 56d p5」偏离，>5% 告警。**p5 是活算滚动量、非学表、无重训动作**（不进本手册重训清单）；此监控只报漂移 + 提示运营（逐班门控触发率可能变化），不重训、不改窗。结果登记 BM 线程笔记 + 本任务检查表。

## 7. 部署时重训（防遗忘）

**部署/上线时**，如果数据已同步到新窗口，**跑入口 `run_mainline_retrain.py`（内部先原表后 2D、再环内表、再上线）**（2D 由原表派生——`01_learn_2d.py` 读 `dim_remaining_time` 作 base 回退链，入口第 3 步已含 2D；环内表第 4 步，N-01 已补）。步骤：
1. 查最新数据日期。
2. **跑入口 `run_mainline_retrain.py --approved-by <批准人>`**（内部：7 周滚动窗 + W1→W2→2D→环内表顺序、各步自带治理、周度 p 随窗滚、eff2 16 周宽窗）。
3. **同步导入 `dim_weekly_plan`**（业务侧 `plan_loader`，新方法唯一静态输入；不导则回退 `pred=A`，N-11）。
4. 验证（§6）。
5. 登记 `learn_version_log.md`。
6. 上线。

> 只重训 2D 表（不碰原表）的场景用 §2 的 2D 单独入口 `run_2d_learn_pipeline.py`。

**部署表处理对照**（N-08 补，codebuddy 新老方法审核；每表 → 覆盖方式 / 何时需要 / 依赖开关）：

| 表 | 入口覆盖 | 需单独跑 | 触发条件 |
|:--|:--|:--|:--|
| W1 核心 4 表（rem/takt/future_flag/loop_dur） | ✓ 步骤 1 | — | 每月 |
| W2 8 表（含周度 p，随窗滚） | ✓ 步骤 2 | — | 每月 |
| 2D 六表 + 稳定性表 | ✓ 步骤 3 | — | 每月（消费需 `DSS_2D_GATE_ENABLED=1` 灰度，N-04）|
| `dim_loop_remaining` 环内表 | ✓ 步骤 4（eff1 7 周 / eff2 16 周宽窗） | — | 每月（老方法环内车恒消费）|
| `dim_weekly_plan` 业务周计划 | ✗ | 业务侧 `plan_loader` 导入 | 每次数据同步 |
| `dim_remaining_time_by_path` 路径先验 | ✗ | `05_learn_path.py` | `PATH_PRIOR=1` 前 |
| `dim_seg_survival` 段生存 | ✗ | `06_learn_seg_survival.py`（装载接线 2026-11-10 已完成） | `SEG_SURVIVAL=1` 前（装载已接线，N-03 关闭；开启仍须过门 + 两开关配套）|
| `dim_upstream_survival` 上游生存 | ✗ | `09_learn_upstream_survival.py`（首建 2026-11-12；消费接线 2026-11-12 完成；周期维护见 §9） | `UPSTREAM_SURVIVAL=1` 前（默认 0 逐位零漂移；开启仍须过 G2 门）|

**按开关状态的三问**（codebuddy D13）：
1. **当前 =1 部署跑入口够不够？** 入口覆盖 W1 4 表 + W2 8 表 + 2D 7 表 + 环内表；但 `dim_weekly_plan` 须业务侧一起导入，`by_path`/`seg_survival` 特性开关开前须单独跑。=1 的 pred 不依赖学表，但在线帧 `by_vehicle` 显示依赖（N-12）。
2. **切 =0 要不要加 `--only-loop`？** 入口步骤 4 已含（N-01 已补），无需手动。
3. **开特性要不要单独跑 W3？** 要：`PATH_PRIOR=1` 前需 `05_learn_path.py`，`SEG_SURVIVAL=1` 前需 `06_learn_seg_survival.py`（装载接线 2026-11-10 已完成，N-03 关闭；开开关仍须先过 G2 门 + 与 `DSS_REM_P50_CALIB` 配套——codebuddy 2026-11-10 复审 M-1）。

**BM Task Board 已登记月度重训任务**（`paint-dss:` 前缀），每月数据同步后检查并执行。

## 8. 例外/注意

- **数据没同步**：如果月度数据没同步（还是旧数据），不要重训（窗止=旧数据，重训无意义）。先等数据同步。
- **爬坡车型未稳定**：如果 DM833- 等爬坡车型还没稳定（稳定性窗内仍 nonstable），重训后护栏仍挡它们（回退原表）——这是对的，等它们真稳定了（下次重训改判 stable）才放行。
- **P2 重启**：如果将来重启 P2（分段），重训加 `--segmented`（分段表也纳入治理三件套，已实现）。
- **窗长调整**：7 周/12 周是当前拍板值。如果车型成熟速度变化（更快/更慢），可调窗长，但要在 BM 线程笔记记录调整理由。W1 步骤 1 = 16 周（2026-11-10 实测 7 周窗环内表 S3/S4/S6 不过、放宽后过）。
- **自检基准随窗变化会过期（2026-11-10 实测）**：W1 环内表 S3/S4/S6、W2-S3、S4' 等自检的阈值/基准是按旧窗（Phase 3 / rv3pi_04）设的，换窗后基准会失准——环内表样本量随窗变（S3/S4/S6）、comp_excl 豁免集随数据变（W2-S3 21IS565 n=360 不再低样本）、环内事件量随窗变（S4' eff1 上界）。**换窗后自检 FAIL 先查是不是基准过期（非数据问题），是则修订自检基准（用户拍板）而非降数据标准**。本次已修订：W2-S3 删 21IS565 必在条、S4' eff1 上界 81,777→100,000。
- **样本外验证防前视（2026-11-10 用户指出）**：重训学习窗止于最新数据（11-02），若用它验证回放期（如 10-10~10-17）会**学习窗覆盖回放期 = 数据泄漏**（模型在自己训练过的数据上测、G2 乐观偏差）。有效样本外验证须**单独重训、学习窗止于回放期开始前**（如学 07-13~10-09 再回放 10-10~10-17）。生产重训（止于最新数据）与样本外验证（止于回放前）是两回事，不可混用。

## 9. 收尾段 + 上游生存表的周期维护与 regime 卫生（工单B Phase2，2026-11-12）

**范围**：`dss.dim_seg_survival`（38 站收尾段，06 学）+ `dss.dim_upstream_survival`（195 站上游，09 学）两表，值随队列漂移/车型成熟而变 → 属周期维护学表（AGENTS.md 2026-11-04 重训协议同步约定）。**两表均不在 `run_mainline_retrain.py` 入口内**（入口只管主线原表 + 2D + 环内表），是 standalone 学习器，月度数据同步后**单独跑**。

**当前消费状态**：seg 装载接线 2026-11-10 完成（`DSS_SEG_SURVIVAL_ENABLED` 默认 0）；upstream 装载/概率函数 + **predict() 消费接线 2026-11-12 完成**（H-1/p_contrib 统一出口：计数循环按 `v.station` 非 SEG38 路由上游分支算 `p_contrib`，`load_tables` 注入 `upstream_survival` 键，告警 `_split_pool` shift-scope `hit=Σp_contrib`、day_total 保守二值）→ `DSS_UPSTREAM_SURVIVAL_ENABLED` 默认 0 = 逐位零漂移（开关关/表缺失/空均回退二值）；=1 才消费 upstream 表。接线已完成：重训保 G2（开关开时）/ 保"表新鲜"（开关关时）。

**重训命令**（月度同步后，批准人 + 理由必填）：
```
conda run --no-capture-output -n paint-dss python -u spike_w3/09_learn_upstream_survival.py \
  --learn-start <窗起> --learn-end <窗止> --approved-by <批准人> --reason <理由>
```
06 同理（`06_learn_seg_survival.py`）。后台长任务 `python -u`（P29）。

**参数**：`min_n=30`（层级收缩门，先验值不调）；8 gap 桶（0-15m/15-30m/30m-1h/1-2h/2-4h/4-8h/8-24h/24h+）；4 层收缩 (站,班型,gap桶)→(站,ALL,gap桶)→(ALL,ALL,gap桶)→global；右删失哨兵 10^18；gap≥120h 死车剔除。**窗**：样本外验证窗止 < 回放窗起（防前视，§8）；生产维护窗止 = 最新数据。09 的 `--data-end` 缺省 = 事件流上界（learn_end+1d 12:00，数据驱动）。

**regime 卫生（关键，不裸滚动）**：生存表对生产 regime 敏感——停摆/半产段的车 rem 被拉长（停产等待），**裸滚动窗**（如 roll14）会把停摆段混入、污染分布（先例：docs/28 §3 roll14 崩 MAE 37.31）。维护选窗须：
1. **停摆段剔除**——学习窗内剔除停产/半产日（按日产量阈值或计划休班），只用稳定生产段；
2. **稳定窗**——窗长足够覆盖稳定节奏，不盲目缩窗追新鲜（上游全史窗 04-14~10-09 样本充分：95.4% 站专属覆盖、仅 2.2% 全局回退，qoder DP2 实证）；
3. **换窗后自检基准会过期**（§8）——gap 完工率 / 层0 n≥30 占比随窗变，FAIL 先查基准过期（非数据问题），是则修订基准（用户拍板）而非降数据标准。

> 消费接线已完成（2026-11-12，开关默认 0）；停摆剔除阈值 / 稳定窗长**仍待按 G2 门定**（开启消费前的调优项）；当前 09 首建用全史稳定窗（04-14~10-09），未内置自动停摆过滤——选窗时人工遵循上述卫生原则。

**验证（每次重训必做）**：09 退出门 G1–G7（表非空 + n≥30 覆盖 / global 唯一 / 维度值域合法 / rem_s 非空 / max n>1000 / 无 SEG38 站泄漏 / 上游站覆盖≥150）+ 验证摘要（层0 n≥30 占比、样本级站专属覆盖、gap 完工率单调降、全局回退占比，落 `scratch/qoder_phase2_upstream_build.json`）+ 冻结基线 md5 `0e9844477727bad79b9925f250658427` + 生产表指纹不变。

**基线联动**：重训（窗变/覆盖）= 基线变动 → `learn_version_log.md` 登记指纹 before/after + 基线失效范围；消费接线后任何上游分量 MAE/AUC/G2 比较以新指纹重放，旧基线数字不得用于新结论（学表基线联动约定）。
