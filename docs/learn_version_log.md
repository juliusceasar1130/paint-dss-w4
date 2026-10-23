# 学表版本日志（精简版：快照 + 一行）

重训前学习脚本自动快照当前表并追加 before 行；学完追加 after 行。
hash = 全列排序全行 md5 前 12 位；hash 变 = 内容变 = 发生了重训/漂移。
约定：覆盖学表前须用户显式批准，批准人 + 理由记于此。

| 时间戳 | 表 | hash | 行数 | 阶段 | 理由 | 批准人 |
|:--|:--|:--|:--|:--|:--|:--|
| 2026-10-21 14:03 | dim_remaining_time | 2e9df007aa08 | 3767 | initial | initial_baseline_lock（学表版本锁定机制上线，锁定现网基线） | user |
| 2026-10-21 14:03 | dim_loop_remaining | f9dd91d42f7c | 3414 | initial | initial_baseline_lock（学表版本锁定机制上线，锁定现网基线） | user |
| 2026-10-21 14:03 | dim_loop_duration | 111f4e738ec3 | 55 | initial | initial_baseline_lock（学表版本锁定机制上线，锁定现网基线） | user |
| 2026-10-21 14:03 | dim_future_flag | 390bce724360 | 4485 | initial | initial_baseline_lock（学表版本锁定机制上线，锁定现网基线） | user |
| 2026-10-21 14:03 | dim_station_takt | d38db8bd1bd0 | 7303 | initial | initial_baseline_lock（学表版本锁定机制上线，锁定现网基线） | user |
| 2026-10-21 14:03 | dim_learner_meta | ec4174ab4cc2 | 19 | initial | initial_baseline_lock（学表版本锁定机制上线，锁定现网基线） | user |
| 2026-10-21 14:03 | dim_expected_delay | 74b309abefff | 1352 | initial | initial_baseline_lock（学表版本锁定机制上线，锁定现网基线） | user |
| 2026-10-21 14:03 | dim_expected_delay_shift | fcb67b80a408 | 2118 | initial | initial_baseline_lock（学表版本锁定机制上线，锁定现网基线） | user |
| 2026-10-21 14:03 | dim_weekly_plan | 2f96ec7299e3 | 44 | initial | initial_baseline_lock（学表版本锁定机制上线，锁定现网基线） | user |
| 2026-10-21 14:03 | v2_cohort_remaining | a72501308f87 | 3656 | initial | initial_baseline_lock（学表版本锁定机制上线，锁定现网基线） | user |
| 2026-10-21 14:03 | v2_future_flag | d02f7ce97a8c | 24912 | initial | initial_baseline_lock（学表版本锁定机制上线，锁定现网基线） | user |
| 2026-10-21 14:03 | v2_learner_meta | 614a1488c426 | 10 | initial | initial_baseline_lock（学表版本锁定机制上线，锁定现网基线） | user |
| 2026-10-21 14:03 | v2_line_prob | 9f5c6604fee6 | 225 | initial | initial_baseline_lock（学表版本锁定机制上线，锁定现网基线） | user |
| 2026-10-21 14:03 | v2_station_quality | 4c3af19dd214 | 2678 | initial | initial_baseline_lock（学表版本锁定机制上线，锁定现网基线） | user |
| 2026-10-21 14:03 | v2_comp_excl | f1eafaeb8bdc | 134 | initial | initial_baseline_lock（学表版本锁定机制上线，锁定现网基线） | user |
| 2026-10-21 14:03 | dim_remaining_time_by_path | d2a7a5b61b6f | 4256 | initial | initial_baseline_lock（学表版本锁定机制上线，锁定现网基线） | user |
| 2026-10-21 14:06 | dim_remaining_time_by_path | d2a7a5b61b6f | 4256 | baseline_lock | W5重做第三层: 原版产物锁为对比基线(_bak_w5redo_20261021) | user |
| 2026-10-22 14:55 | dim_loop_remaining | f9dd91d42f7c | 3414 | before_retrain | specloop 执行：环内表按 eff 键重学 + 分环窗重训（A 并入 B，spec=paint-dss-环内表按-eff-键重学与分环窗口刷新执行-spec） | user（2026-10-22 执行任务书指示） |
| 2026-10-22 14:55 | dim_loop_duration | 111f4e738ec3 | 55 | before_retrain | specloop 执行：环内表按 eff 键重学 + 分环窗重训（A 并入 B，spec=paint-dss-环内表按-eff-键重学与分环窗口刷新执行-spec） | user（2026-10-22 执行任务书指示） |
| 2026-10-22 14:55 | dim_remaining_time | 2e9df007aa08 | 3767 | before_retrain | specloop 执行：环内表按 eff 键重学 + 分环窗重训（A 并入 B，spec=paint-dss-环内表按-eff-键重学与分环窗口刷新执行-spec） | user（2026-10-22 执行任务书指示） |
| 2026-10-22 15:24 | dim_loop_remaining | f9dd91d42f7c | 3414 | before_retrain | specloop Part A 同窗对照臂：环内表 eff 键重学（旧窗 04-14~08-15，只换键不换窗） | user（2026-10-22 执行任务书指示） |
| 2026-10-22 15:28 | dim_loop_remaining | bd1ba5aa3b6a | 2911 | before_retrain | specloop Part A 同窗对照臂：环内表 eff 键重学（旧窗 04-14~08-15，只换键不换窗） | user（2026-10-22 执行任务书指示） |
| 2026-10-22 15:28 | dim_loop_remaining | bd1ba5aa3b6a | 2911 | after_retrain | specloop Part A 同窗对照臂：环内表 eff 键重学（旧窗 04-14~08-15，只换键不换窗） | user（2026-10-22 执行任务书指示） |
| 2026-10-22 15:38 | dim_loop_remaining | bd1ba5aa3b6a | 2911 | before_retrain | specloop Part A 同窗对照臂：环内表 eff 键重学（旧窗 04-14~08-15，只换键不换窗） | user（2026-10-22 执行任务书指示） |
| 2026-10-22 15:38 | dim_loop_remaining | bd1ba5aa3b6a | 2911 | after_retrain | specloop Part A 同窗对照臂：环内表 eff 键重学（旧窗 04-14~08-15，只换键不换窗）；键语义 flag→eff（值 no-op），后被 16:15 替换覆盖 | user（2026-10-22 执行任务书指示） |
| 2026-10-22 15:45 | dim_loop_remaining_shadow |  | 0 | before_retrain | specloop Part B 影子表：分环窗 eff 键重学（eff=1 新窗 08-22~09-30 / eff=2 旧窗 04-14~08-15） | user（2026-10-22 执行任务书指示） |
| 2026-10-22 15:46 | dim_loop_remaining_shadow | 2e872d92caba | 2540 | after_retrain | specloop Part B 影子表：分环窗 eff 键重学（eff=1 新窗 08-22~09-30 / eff=2 旧窗 04-14~08-15） | user（2026-10-22 执行任务书指示） |
| 2026-10-22 15:51 | dim_loop_remaining_shadow | 2e872d92caba | 2540 | before_retrain | specloop Part B 影子表：分环窗 eff 键重学（eff=1 新窗 08-22~09-30 / eff=2 旧窗 04-14~08-15） | user（2026-10-22 执行任务书指示） |
| 2026-10-22 15:51 | dim_loop_remaining_shadow | 2e872d92caba | 2540 | after_retrain | specloop Part B 影子表：分环窗 eff 键重学（eff=1 新窗 08-22~09-30 / eff=2 旧窗 04-14~08-15） | user（2026-10-22 执行任务书指示） |
| 2026-10-22 16:15 | dim_loop_remaining | bd1ba5aa3b6a | 2911 | before_retrain | specloop 第6步：A/B 全门 PASS，现网环内表替换为分环窗 eff 键表（eff=1 新窗 08-22~09-30 / eff=2 旧窗 04-14~08-15） | user（2026-10-22 执行任务书指示） |
| 2026-10-22 16:15 | dim_loop_remaining | 2e872d92caba | 2540 | after_retrain | specloop 第6步：A/B 全门 PASS，现网环内表替换为分环窗 eff 键表（eff=1 新窗 08-22~09-30 / eff=2 旧窗 04-14~08-15）；【基线失效范围】消费环内表的现行比较基线全部 stale（见文末「基线失效记录」） | user（2026-10-22 执行任务书指示） |

## 基线失效记录（学表基线联动约定，2026-10-22 追溯补记）

> 本节按「学表基线联动约定」补记 2026-10-22 环内表执行的比较基线失效范围（该执行在约定立前完成，原行只有表指纹）。

**变动**：`dss.dim_loop_remaining` 由 flag 键旧窗（f9dd91d42f7c / 3,414 行）替换为 eff 键分环窗（2e872d92caba / 2,540 行）；`dim_learner_meta` 增分环窗键（key_semantics=eff）。主线表 `dim_remaining_time`、兜底表 `dim_loop_duration` 零漂移。

**基线失效范围**：凡「现网臂」消费 `dim_loop_remaining` 的**现行比较**，其旧基线全部 stale——
- B 域前瞻 / A-lite 改善机制对打（22060 前瞻码、缺口预警）：现网臂改用新表后重放；
- W5 第三层环内臂比较（用环内表的路径先验 A/B）：现网臂改用新表后重放；
- 任何 G2 门判复验若现网臂吃环内表：用新表重放。

**不受影响（不重放、标注漂移）**：冻结历史验收——W5 第三层 Phase 1~4 的 G2 5.59%→3.48% 等既往回放快照，是当时冻结事实，不重放，但标注「其现网臂对应旧表指纹 f9dd91d42f7c，现网已漂移至 2e872d92caba」。纯主线 eff=0 比较（不消费环内表）不受影响。

**纪律**：未用新基线重放前，上述现行比较的旧基线数字不得用于新结论。
