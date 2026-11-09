# 学表月度重训练运维手册（2D 表 + 主线车原表）

> 老方法（逐车 ETA）消费的学表随车型成熟度、队列漂移而变，**必须定期重训**，否则表里的值是历史窗口学的、代表不了当前状态（DM833- 爬坡期 +45h 离谱值、主线车 rem 表落后 33 天导致漂移周 G2 19.30% 就是这么来的）。本手册是部署/运维时重训的操作依据，**防止忘记重训**。
>
> 决策来源：2026-11-04 用户拍板"月度重训作为日后运营重点任务"（2D 表）；2026-11-09 用户拍板把**主线车原表**也纳入月度重训（此前原表一次性学 08-22~09-30 后再没重训、无固定周期、落后 33 天，是老方法漂移周失败的根因）。
>
> **范围扩记（2026-11-09）**：本手册从"只 2D 表"扩为"2D 表 + 主线车原表"。主线车原表（`dim_remaining_time` 等）此前明说"不属于 2D 重训范围、由 W1/W2 管"，但 W1/W2 侧无等价定期机制 → 原表成无周期孤儿。现统一纳入月度重训。

## 0. 一句话

**每月数据同步后，用滚动窗重训 2D 六表 + 稳定性表（走 `run_2d_learn_pipeline.py` + 学表版本锁定治理），让表跟随车型成熟/队列漂移。DM833- 这类爬坡车型稳定后，重训自动把它改判 stable + 用稳定期数据更新 rem_2d，护栏自动放行。**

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

**主线车原表（2026-11-09 纳入月度重训）**：老方法（逐车 ETA）消费的主线车学表，此前无固定重训周期（一次性学 08-22~09-30），现纳入月度重训：

| 表 | 作用 | 学习器 | 备注 |
|:--|:--|:--|:--|
| `dss.dim_remaining_time` | **主线车逐车剩余（老方法核心）** | W1 `01_learn_takt.py` | vlock 已接线（F3，2026-11-09） |
| `dss.v2_cohort_remaining` | 主线车线别 cohort 剩余 | W2 `01_learn_v2.py` | vlock 已接线（F3，2026-11-09） |
| `dss.dim_station_takt` | 主线车节拍 | W1 | |
| `dss.dim_remaining_time_by_path` | 主线车路径剩余 | **W3 `05_learn_path.py`**（非 W1/W2） | vlock 自带 |
| `dss.v2_future_flag` | 主线车未来 flag | W2 | |
| `dss.v2_line_prob` | 主线车线别概率 | W2 | |
| `dss.v2_station_quality` | 主线车质量 | W2 | |
| `dss.dim_expected_delay`/`_shift` | 主线车延误 | W2 | |
| `dss.dim_loop_remaining` | 主线车环内剩余 | W1（仅 `--only-loop`/`--include-loop`） | **默认全量不重训** |
| `dss.dim_loop_duration`（loop_dur） | 环内时长分布 | W1 全量跑 DROP+重建 | **学表**（非静态） |
| `dss.v2_comp_excl` | 组件排除 | W2 | 补录 |
| `dss.dim_seg_survival` | 段生存 | W3 `06_learn_seg_survival.py` | vlock 自带 |

**静态表不重训**：`purple_whitelist`/`active_set_id`/`gateway_station`/`seg_map`（配置/白名单，不漂）。**注**：`loop_dur`=`dim_loop_duration` 是学表（W1 全量跑每次重建），非静态（codebuddy F7 订正）。

**窗长：7 周滚动**（F4 拍板 2026-11-09——对齐 2D 协议、更新鲜、跟上漂移、不落后 33 天）。重训入口脚本 `spike_w3/run_mainline_retrain.py`（算 7 周滚动窗 + 按 W1→W2→2D 顺序调，每步自带 vlock 治理）。

**重训方式**：主线原表重训入口 `spike_w3/run_mainline_retrain.py`（F4 2026-11-09——算 7 周滚动窗 + W1→W2→2D 顺序，每步自带 vlock 治理：审批硬闸 + 快照 + before/after 日志，F3 2026-11-09）。

**新老方法开关与重训优先级（2026-11-06 架构变更 + 2026-11-09 原表纳入）**：predict() 有两条路径，`DSS_PLAN_ANCHOR_ENABLED` 开关切换：
- **=1（现行生产）**：走**新方法（计划量锚，自上而下）**——用实时 `A(t)` + 业务计划量 + p5/p8（动态、非学表），**不消费 rem/cohort/takt 等学表** → 抗漂移（漂移周 G2 3.40%）。**学表此时不参与预测**。无计划/计划不可靠日返回 `pred=A`（`plan_anchor_fallback`、不可靠、告警层跳过该 scope）——**“回退臂”未接线、不消费 rem**（旧“回退臂消费 rem”句是错的，codebuddy F1；接线回退臂走后续工单）。
- **=0**：走**老方法（逐车 ETA，自下而上）**——`pred = A(t) + Σ[t+rem_v/α≤stop_cut]`，**直接消费 rem/cohort/takt 等全套学表** → 漂敏感（学表落后时漂移周 G2 19.30%）。此时**学表重训是 G2 主预测器的命脉**，优先级最高。

**所以重训优先级随开关定**：=1 时学表不参与预测（重训保“表新鲜”，供 =0 或回退臂接线时用）；=0 时学表是主预测器（重训保 G2、优先级最高）。**无论开关，学表都要月度重训**（避免落后 33 天）。

**计划量锚参数动态/静态（2026-11-06 codebuddy 复审）**：
- **p5（A(5h)/act 中位）= 动态**：因果 **56d** 滚动中位（窗长 `DSS_P5_WINDOW_DAYS=56`，定死；值天天重算跟数据走）。p5 是**门控的判别参照**（要慢变），28d 会被近期慢段吸收进基线、稀释判别力（掉班根因）；56d 覆盖两个完整月度节奏、中位稳健且抗漂移。样本：同 kind、act≥50（排停产/半产离群）、a5>0、缺样本<5 回退 env 默认 0.472/0.556。**调用方预计算 tables[“p5”]（同 day_share），不做学表、不进重训清单**——28→56d 窗与样本规则记此处作口径文档。
- **day_share = 动态**：因果 28d 滚动（水平量，跟月度漂移）。
- **gate_thr/floor = 静态**（策略参数，拍一次）：gate_thr 需月度触发率监控、floor 需敏感性表。

## 2. 实现（怎么跑）

**月度重训入口（主线原表 + 2D，先原表后 2D）**：`spike_w3/run_mainline_retrain.py`（F4 2026-11-09——自动算 7 周滚动窗 + 按 W1→W2→2D 顺序调，每步自带 vlock 治理）。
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
| `--win-start` | 最新数据 − **7 周（49 天）** | 2026-10-27 |
| `--stab-start` | 最新数据 − **12 周（84 天）** | 2026-09-22 |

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

## 7. 部署时重训（防遗忘）

**部署/上线时**，如果数据已同步到新窗口，**跑入口 `run_mainline_retrain.py`（内部先原表后 2D、再上线）**（2D 由原表派生——`01_learn_2d.py` 读 `dim_remaining_time` 作 base 回退链，入口第 3 步已含 2D，否则 2D 用落后原表当底座，codebuddy F8）。步骤（F4-03 收敛，原步骤 3/4 的单独 2D 重训与入口重复）：
1. 查最新数据日期。
2. **跑入口 `run_mainline_retrain.py --approved-by <批准人>`**（内部：7 周滚动窗 + W1→W2→2D 顺序、各步自带治理、2D 已含在第 3 步）。
3. 验证（§6）。
4. 登记 `learn_version_log.md`。
5. 上线。

> 只重训 2D 表（不碰原表）的场景用 §2 的 2D 单独入口 `run_2d_learn_pipeline.py`。

**BM Task Board 已登记月度重训任务**（`paint-dss:` 前缀），每月数据同步后检查并执行。

## 8. 例外/注意

- **数据没同步**：如果月度数据没同步（还是旧数据），不要重训（窗止=旧数据，重训无意义）。先等数据同步。
- **爬坡车型未稳定**：如果 DM833- 等爬坡车型还没稳定（稳定性窗内仍 nonstable），重训后护栏仍挡它们（回退原表）——这是对的，等它们真稳定了（下次重训改判 stable）才放行。
- **P2 重启**：如果将来重启 P2（分段），重训加 `--segmented`（分段表也纳入治理三件套，已实现）。
- **窗长调整**：7 周/12 周是当前拍板值。如果车型成熟速度变化（更快/更慢），可调窗长，但要在 BM 线程笔记记录调整理由。
