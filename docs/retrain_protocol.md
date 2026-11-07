# 2D 表月度重训练运维手册

> 工单A 的 2D 学习表（双色/紫色专用剩余时间）随车型成熟度、队列漂移而变，**必须定期重训**，否则表里的值是历史窗口学的、代表不了当前状态（DM833- 爬坡期 +45h 离谱值就是这么来的）。本手册是部署/运维时重训的操作依据，**防止忘记重训**。
>
> 决策来源：2026-11-04 用户拍板"月度重训作为日后运营重点任务"。依据 cc 复审（P2 不泛化、P3-A 频繁重学跟随模型成熟）+ DM833- 成熟度爬坡领域事实。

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

**原表不动**：`dss.dim_remaining_time`/`dss.v2_cohort_remaining`（W1/W2 原表）**不属于 2D 重训范围**（它们是主线车的，由 W1/W2 学习器管）。2D 重训只碰 `*_2d`/`dim_model_stability`，原表指纹前后必须不变（N9 红线）。

**架构变更注记（2026-11-06，工单 B Phase2，已打开）**：predict() 新增“计划量锚 + 条件门控”分支（`DSS_PLAN_ANCHOR_ENABLED`，**已打开 =1**）。计划量锚是 G2 主预测器，**rem 表（主线 + 2D）降为“无计划/计划不可靠日的回退臂”**——重训仍可做（回退臂仍消费 rem），但优先级下降（不再是 G2 主预测器）。重训对象不变（2D 六表 + 稳定性表），只是消费场景从“主预测”变“回退”。

**计划量锚参数动态/静态（2026-11-06 codebuddy 复审）**：
- **p5（A(5h)/act 中位）= 动态**：因果 **56d** 滚动中位（窗长 `DSS_P5_WINDOW_DAYS=56`，定死；值天天重算跟数据走）。p5 是**门控的判别参照**（要慢变），28d 会被近期慢段吸收进基线、稀释判别力（掉班根因）；56d 覆盖两个完整月度节奏、中位稳健且抗漂移。样本：同 kind、act≥50（排停产/半产离群）、a5>0、缺样本<5 回退 env 默认 0.472/0.556。**调用方预计算 tables[“p5”]（同 day_share），不做学表、不进重训清单**——28→56d 窗与样本规则记此处作口径文档。
- **day_share = 动态**：因果 28d 滚动（水平量，跟月度漂移）。
- **gate_thr/floor = 静态**（策略参数，拍一次）：gate_thr 需月度触发率监控、floor 需敏感性表。

## 2. 实现（怎么跑）

**唯一入口**：`spike_w3/run_2d_learn_pipeline.py`（编排器：学 2D 六表 + 稳定性 + 指纹门 + 原子交换 + set_id 发布 + 治理三件套）。

**命令模板**（Windows，专用 conda 环境）：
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
| `--win-start` | 最新数据 − **7 周** | 2026-11-03 |
| `--stab-start` | 最新数据 − **12 周** | 2026-09-14 |

- **2D 表窗 = 7 周**（新鲜，跟上漂移；和现行 08-22~10-09 一致）。
- **稳定性窗 = 12 周**（宽，保证分类器有 ≥3 个有效稳定周才能判 stable；和现行 07-20~10-09 一致）。
- 窗止必须 = 最新数据（不能含未来，防前视）。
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

**红线**：原表 `dss.dim_remaining_time`/`dss.v2_cohort_remaining` 指纹前后必须不变（N9）；冻结基线 `.scratch/replay_m5_w5.json` md5 不动。

## 6. 重训后验证（必做）

1. **稳定性分类**：查 `dim_model_stability`，看目标车型（如 DM833-）是否改判（爬坡→stable 后护栏才放行）。
   ```sql
   SELECT quadrant, body_type, cls FROM dss.dim_model_stability WHERE body_type='DM833-';
   ```
2. **7 表 set_id 一致性**：全表 set_id 单值 = 新 active_set_id。
3. **原表指纹不变**：`dim_remaining_time`/`v2_cohort_remaining` 指纹 = 重训前（N9）。
4. **冻结基线 md5**：`.scratch/replay_m5_w5.json` = `0e9844477727bad79b9925f250658427`。
5. **sanity 全 PASS**：S1-S7（编排器打印）。
6. **（可选）回放验证**：跑 `replay_m5_w5.py`（gate on）看 G2 是否不劣化（±10% 门）。

## 7. 部署时重训（防遗忘）

**部署/上线时**，如果数据已同步到新窗口，**先重训 2D 表再上线**（否则现网用的是历史窗的表，爬坡车型会估离谱值）。步骤：
1. 查最新数据日期。
2. 算滚动窗（7 周/12 周）。
3. 跑 `run_2d_learn_pipeline.py`（带治理参数）。
4. 验证（§6）。
5. 登记 `learn_version_log.md`。
6. 上线。

**BM Task Board 已登记月度重训任务**（`paint-dss:` 前缀），每月数据同步后检查并执行。

## 8. 例外/注意

- **数据没同步**：如果月度数据没同步（还是旧数据），不要重训（窗止=旧数据，重训无意义）。先等数据同步。
- **爬坡车型未稳定**：如果 DM833- 等爬坡车型还没稳定（稳定性窗内仍 nonstable），重训后护栏仍挡它们（回退原表）——这是对的，等它们真稳定了（下次重训改判 stable）才放行。
- **P2 重启**：如果将来重启 P2（分段），重训加 `--segmented`（分段表也纳入治理三件套，已实现）。
- **窗长调整**：7 周/12 周是当前拍板值。如果车型成熟速度变化（更快/更慢），可调窗长，但要在 BM 线程笔记记录调整理由。
