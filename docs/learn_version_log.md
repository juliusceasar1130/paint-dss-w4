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
| 2026-10-30 21:50 | dim_seg_survival |  | 0 | before_retrain | 票1 首跑：38站收尾段gap生存表(dss.dim_seg_survival)，docs/28 G4-32下游P0落地 | user |
| 2026-10-30 21:50 | dim_seg_survival | 953565332107 | 683 | after_retrain | 票1 首跑：38站收尾段gap生存表(dss.dim_seg_survival)，docs/28 G4-32下游P0落地 | user |

**dim_seg_survival 基线联动注（2026-10-30 票1 首跑）**：新表无旧基线可失效（首跑、无覆盖）。受影响比较 = 票2 predict() 消费接线（尚未落地）——票2 上线后，任何段内分量 MAE/AUC/G2 比较均以本表指纹 953565332107 为基线；重训（窗变/覆盖）后须以新指纹重放票2 比较，旧基线数字不得用于新结论。docs/29 上游宽左带（票3）不消费本表，不受影响。
| 2026-10-30 22:26 | dim_seg_survival | 953565332107 | 683 | before_retrain | 票1重跑：落盘agy复审建议（build_events上界+12h覆盖末日中班跨夜；E3修正31有效站），指纹变更 | user |
| 2026-10-30 22:26 | dim_seg_survival | 0323ee01ef56 | 683 | after_retrain | 票1重跑：落盘agy复审建议（build_events上界+12h覆盖末日中班跨夜；E3修正31有效站），指纹变更 | user |

**dim_seg_survival 基线联动注（2026-10-30 票1 重跑，落盘 agy 复审建议）**：重训（build_events 上界 +12h 覆盖末日中班跨夜完工车，事件 973,890→978,444，cohort 样本不变 52,122/45,578；E3 池内有效站 34→31 文档修正）。当前指纹 **0323ee01ef56**（683 行）为票2 消费基线；旧指纹 953565332107 已快照 dss.dim_seg_survival_bak_9535653321。agy 票1 复审（output/下游38站生存表票1-复审_agy_20261030.md）PASS 结论基于旧指纹，重跑影响 <0.03% 样本、KW42 重放数字本质不变（SEG32 MAE~14.8/AUC~0.877、SEG38 bias~+1.8→-0.7/AUC~0.887），结论沿用。受影响比较 = 票2 predict() 消费接线（尚未落地）。
| 2026-11-02 18:09 | cohort_2d_2d | dd1b67ae3ac7 | 2540 | after_retrain | 工单A 二维门控 6 表学习（v3.2，编排器原子交换） | user |
| 2026-11-02 18:09 | delay_2d_2d | e28bed90ac75 | 513 | after_retrain | 工单A 二维门控 6 表学习（v3.2，编排器原子交换） | user |
| 2026-11-02 18:09 | delay_shift_2d_2d | 534dd0b3b7b2 | 669 | after_retrain | 工单A 二维门控 6 表学习（v3.2，编排器原子交换） | user |
| 2026-11-02 18:09 | future_flag_2d_2d | 3673f7b31f3b | 2177 | after_retrain | 工单A 二维门控 6 表学习（v3.2，编排器原子交换） | user |
| 2026-11-02 18:09 | line_prob_2d_2d | 8ebb04ecdb3d | 24 | after_retrain | 工单A 二维门控 6 表学习（v3.2，编排器原子交换） | user |
| 2026-11-02 18:09 | rem_2d_2d | c10c88172836 | 2251 | after_retrain | 工单A 二维门控 6 表学习（v3.2，编排器原子交换） | user |
| 2026-11-02 21:26 | dim_remaining_time_2d | c10c88172836 | 2251 | before_retrain | 工单A 二维门控 6 表学习（v3.2，编排器原子交换） | julius(继续授权-step2复审修复) |
| 2026-11-02 21:26 | v2_cohort_remaining_2d | dd1b67ae3ac7 | 2540 | before_retrain | 工单A 二维门控 6 表学习（v3.2，编排器原子交换） | julius(继续授权-step2复审修复) |
| 2026-11-02 21:26 | v2_line_prob_2d | 8ebb04ecdb3d | 24 | before_retrain | 工单A 二维门控 6 表学习（v3.2，编排器原子交换） | julius(继续授权-step2复审修复) |
| 2026-11-02 21:26 | v2_future_flag_2d | 3673f7b31f3b | 2177 | before_retrain | 工单A 二维门控 6 表学习（v3.2，编排器原子交换） | julius(继续授权-step2复审修复) |
| 2026-11-02 21:26 | dim_expected_delay_2d | e28bed90ac75 | 513 | before_retrain | 工单A 二维门控 6 表学习（v3.2，编排器原子交换） | julius(继续授权-step2复审修复) |
| 2026-11-02 21:26 | dim_expected_delay_shift_2d | 534dd0b3b7b2 | 669 | before_retrain | 工单A 二维门控 6 表学习（v3.2，编排器原子交换） | julius(继续授权-step2复审修复) |
| 2026-11-02 21:26 | v2_cohort_remaining_2d | 06e7872bb2cd | 3407 | after_retrain | 工单A 二维门控 6 表学习（v3.2，编排器原子交换） | julius(继续授权-step2复审修复) |
| 2026-11-02 21:26 | dim_expected_delay_2d | a4d15630532d | 723 | after_retrain | 工单A 二维门控 6 表学习（v3.2，编排器原子交换） | julius(继续授权-step2复审修复) |
| 2026-11-02 21:26 | dim_expected_delay_shift_2d | 0d09de0829fc | 933 | after_retrain | 工单A 二维门控 6 表学习（v3.2，编排器原子交换） | julius(继续授权-step2复审修复) |
| 2026-11-02 21:26 | v2_future_flag_2d | 0a98a07584c4 | 2177 | after_retrain | 工单A 二维门控 6 表学习（v3.2，编排器原子交换） | julius(继续授权-step2复审修复) |
| 2026-11-02 21:26 | v2_line_prob_2d | ac455dbb2619 | 24 | after_retrain | 工单A 二维门控 6 表学习（v3.2，编排器原子交换） | julius(继续授权-step2复审修复) |
| 2026-11-02 21:26 | dim_remaining_time_2d | e2b4a70ed64b | 3040 | after_retrain | 工单A 二维门控 6 表学习（v3.2，编排器原子交换） | julius(继续授权-step2复审修复) |
| 2026-11-02 21:39 | dim_remaining_time_2d | e2b4a70ed64b | 3040 | before_retrain | 工单A 二维门控 6 表学习（v3.2，编排器原子交换） | julius(继续授权-step2复审修复) |
| 2026-11-02 21:39 | v2_cohort_remaining_2d | 06e7872bb2cd | 3407 | before_retrain | 工单A 二维门控 6 表学习（v3.2，编排器原子交换） | julius(继续授权-step2复审修复) |
| 2026-11-02 21:39 | v2_line_prob_2d | ac455dbb2619 | 24 | before_retrain | 工单A 二维门控 6 表学习（v3.2，编排器原子交换） | julius(继续授权-step2复审修复) |
| 2026-11-02 21:39 | v2_future_flag_2d | 0a98a07584c4 | 2177 | before_retrain | 工单A 二维门控 6 表学习（v3.2，编排器原子交换） | julius(继续授权-step2复审修复) |
| 2026-11-02 21:39 | dim_expected_delay_2d | a4d15630532d | 723 | before_retrain | 工单A 二维门控 6 表学习（v3.2，编排器原子交换） | julius(继续授权-step2复审修复) |
| 2026-11-02 21:39 | dim_expected_delay_shift_2d | 0d09de0829fc | 933 | before_retrain | 工单A 二维门控 6 表学习（v3.2，编排器原子交换） | julius(继续授权-step2复审修复) |
| 2026-11-02 21:39 | v2_cohort_remaining_2d | 06e7872bb2cd | 3407 | after_retrain | 工单A 二维门控 6 表学习（v3.2，编排器原子交换） | julius(继续授权-step2复审修复) |
| 2026-11-02 21:39 | dim_expected_delay_2d | a4d15630532d | 723 | after_retrain | 工单A 二维门控 6 表学习（v3.2，编排器原子交换） | julius(继续授权-step2复审修复) |
| 2026-11-02 21:39 | dim_expected_delay_shift_2d | 0d09de0829fc | 933 | after_retrain | 工单A 二维门控 6 表学习（v3.2，编排器原子交换） | julius(继续授权-step2复审修复) |
| 2026-11-02 21:39 | v2_future_flag_2d | 0a98a07584c4 | 2177 | after_retrain | 工单A 二维门控 6 表学习（v3.2，编排器原子交换） | julius(继续授权-step2复审修复) |
| 2026-11-02 21:39 | v2_line_prob_2d | ac455dbb2619 | 24 | after_retrain | 工单A 二维门控 6 表学习（v3.2，编排器原子交换） | julius(继续授权-step2复审修复) |
| 2026-11-02 21:39 | dim_remaining_time_2d | e2b4a70ed64b | 3040 | after_retrain | 工单A 二维门控 6 表学习（v3.2，编排器原子交换） | julius(继续授权-step2复审修复) |
| 2026-11-02 22:36 | dim_remaining_time_2d | e2b4a70ed64b | 3040 | before_retrain | 工单A 重学窗口实验：对齐回放窗(10-10起)，排除学习窗离回放窗太远变量 | julius(继续-重学窗口实验) |
| 2026-11-02 22:36 | v2_cohort_remaining_2d | 06e7872bb2cd | 3407 | before_retrain | 工单A 重学窗口实验：对齐回放窗(10-10起)，排除学习窗离回放窗太远变量 | julius(继续-重学窗口实验) |
| 2026-11-02 22:36 | v2_line_prob_2d | ac455dbb2619 | 24 | before_retrain | 工单A 重学窗口实验：对齐回放窗(10-10起)，排除学习窗离回放窗太远变量 | julius(继续-重学窗口实验) |
| 2026-11-02 22:36 | v2_future_flag_2d | 0a98a07584c4 | 2177 | before_retrain | 工单A 重学窗口实验：对齐回放窗(10-10起)，排除学习窗离回放窗太远变量 | julius(继续-重学窗口实验) |
| 2026-11-02 22:36 | dim_expected_delay_2d | a4d15630532d | 723 | before_retrain | 工单A 重学窗口实验：对齐回放窗(10-10起)，排除学习窗离回放窗太远变量 | julius(继续-重学窗口实验) |
| 2026-11-02 22:36 | dim_expected_delay_shift_2d | 0d09de0829fc | 933 | before_retrain | 工单A 重学窗口实验：对齐回放窗(10-10起)，排除学习窗离回放窗太远变量 | julius(继续-重学窗口实验) |
| 2026-11-02 22:36 | v2_cohort_remaining_2d | 54375cba322e | 3589 | after_retrain | 工单A 重学窗口实验：对齐回放窗(10-10起)，排除学习窗离回放窗太远变量 | julius(继续-重学窗口实验) |
| 2026-11-02 22:36 | dim_expected_delay_2d | bb3af9c0499f | 739 | after_retrain | 工单A 重学窗口实验：对齐回放窗(10-10起)，排除学习窗离回放窗太远变量 | julius(继续-重学窗口实验) |
| 2026-11-02 22:36 | dim_expected_delay_shift_2d | d35f9eb78232 | 986 | after_retrain | 工单A 重学窗口实验：对齐回放窗(10-10起)，排除学习窗离回放窗太远变量 | julius(继续-重学窗口实验) |
| 2026-11-02 22:36 | v2_future_flag_2d | db59d271c3d4 | 2304 | after_retrain | 工单A 重学窗口实验：对齐回放窗(10-10起)，排除学习窗离回放窗太远变量 | julius(继续-重学窗口实验) |
| 2026-11-02 22:36 | v2_line_prob_2d | f0b5b57ffe2b | 25 | after_retrain | 工单A 重学窗口实验：对齐回放窗(10-10起)，排除学习窗离回放窗太远变量 | julius(继续-重学窗口实验) |
| 2026-11-02 22:36 | dim_remaining_time_2d | ba717816f061 | 3206 | after_retrain | 工单A 重学窗口实验：对齐回放窗(10-10起)，排除学习窗离回放窗太远变量 | julius(继续-重学窗口实验) |
| 2026-11-03 14:21 | dim_remaining_time_2d | ba717816f061 | 3206 | before_retrain | P1缺口①：dim_model_stability 接入指纹门+原子交换（端到端验证） | julius |
| 2026-11-03 14:21 | v2_cohort_remaining_2d | 54375cba322e | 3589 | before_retrain | P1缺口①：dim_model_stability 接入指纹门+原子交换（端到端验证） | julius |
| 2026-11-03 14:21 | v2_line_prob_2d | f0b5b57ffe2b | 25 | before_retrain | P1缺口①：dim_model_stability 接入指纹门+原子交换（端到端验证） | julius |
| 2026-11-03 14:21 | v2_future_flag_2d | db59d271c3d4 | 2304 | before_retrain | P1缺口①：dim_model_stability 接入指纹门+原子交换（端到端验证） | julius |
| 2026-11-03 14:21 | dim_expected_delay_2d | bb3af9c0499f | 739 | before_retrain | P1缺口①：dim_model_stability 接入指纹门+原子交换（端到端验证） | julius |
| 2026-11-03 14:21 | dim_expected_delay_shift_2d | d35f9eb78232 | 986 | before_retrain | P1缺口①：dim_model_stability 接入指纹门+原子交换（端到端验证） | julius |
| 2026-11-03 14:21 | v2_cohort_remaining_2d | 54375cba322e | 3589 | after_retrain | P1缺口①：dim_model_stability 接入指纹门+原子交换（端到端验证） | julius |
| 2026-11-03 14:21 | dim_expected_delay_2d | bb3af9c0499f | 739 | after_retrain | P1缺口①：dim_model_stability 接入指纹门+原子交换（端到端验证） | julius |
| 2026-11-03 14:21 | dim_expected_delay_shift_2d | d35f9eb78232 | 986 | after_retrain | P1缺口①：dim_model_stability 接入指纹门+原子交换（端到端验证） | julius |
| 2026-11-03 14:21 | v2_future_flag_2d | db59d271c3d4 | 2304 | after_retrain | P1缺口①：dim_model_stability 接入指纹门+原子交换（端到端验证） | julius |
| 2026-11-03 14:21 | v2_line_prob_2d | f0b5b57ffe2b | 25 | after_retrain | P1缺口①：dim_model_stability 接入指纹门+原子交换（端到端验证） | julius |
| 2026-11-03 14:21 | dim_remaining_time_2d | ba717816f061 | 3206 | after_retrain | P1缺口①：dim_model_stability 接入指纹门+原子交换（端到端验证） | julius |
| 2026-11-03 16:12 | dim_remaining_time_2d | ba717816f061 | 3206 | before_retrain | P1复审修复：护栏P0-1/P1-1/3/4/5+窗口07-20~10-09+紫象限文档化 | julius |
| 2026-11-03 16:12 | v2_cohort_remaining_2d | 54375cba322e | 3589 | before_retrain | P1复审修复：护栏P0-1/P1-1/3/4/5+窗口07-20~10-09+紫象限文档化 | julius |
| 2026-11-03 16:12 | v2_line_prob_2d | f0b5b57ffe2b | 25 | before_retrain | P1复审修复：护栏P0-1/P1-1/3/4/5+窗口07-20~10-09+紫象限文档化 | julius |
| 2026-11-03 16:12 | v2_future_flag_2d | db59d271c3d4 | 2304 | before_retrain | P1复审修复：护栏P0-1/P1-1/3/4/5+窗口07-20~10-09+紫象限文档化 | julius |
| 2026-11-03 16:12 | dim_expected_delay_2d | bb3af9c0499f | 739 | before_retrain | P1复审修复：护栏P0-1/P1-1/3/4/5+窗口07-20~10-09+紫象限文档化 | julius |
| 2026-11-03 16:12 | dim_expected_delay_shift_2d | d35f9eb78232 | 986 | before_retrain | P1复审修复：护栏P0-1/P1-1/3/4/5+窗口07-20~10-09+紫象限文档化 | julius |
| 2026-11-03 16:12 | dim_model_stability | 8a6e895bfd72 | 12 | before_retrain | P1复审修复：护栏P0-1/P1-1/3/4/5+窗口07-20~10-09+紫象限文档化 | julius |
| 2026-11-03 16:12 | v2_cohort_remaining_2d | 54375cba322e | 3589 | after_retrain | P1复审修复：护栏P0-1/P1-1/3/4/5+窗口07-20~10-09+紫象限文档化 | julius |
| 2026-11-03 16:12 | dim_expected_delay_2d | bb3af9c0499f | 739 | after_retrain | P1复审修复：护栏P0-1/P1-1/3/4/5+窗口07-20~10-09+紫象限文档化 | julius |
| 2026-11-03 16:12 | dim_expected_delay_shift_2d | d35f9eb78232 | 986 | after_retrain | P1复审修复：护栏P0-1/P1-1/3/4/5+窗口07-20~10-09+紫象限文档化 | julius |
| 2026-11-03 16:12 | v2_future_flag_2d | db59d271c3d4 | 2304 | after_retrain | P1复审修复：护栏P0-1/P1-1/3/4/5+窗口07-20~10-09+紫象限文档化 | julius |
| 2026-11-03 16:12 | v2_line_prob_2d | f0b5b57ffe2b | 25 | after_retrain | P1复审修复：护栏P0-1/P1-1/3/4/5+窗口07-20~10-09+紫象限文档化 | julius |
| 2026-11-03 16:12 | dim_remaining_time_2d | ba717816f061 | 3206 | after_retrain | P1复审修复：护栏P0-1/P1-1/3/4/5+窗口07-20~10-09+紫象限文档化 | julius |
| 2026-11-03 16:12 | dim_model_stability | 5ec589b8a0e6 | 12 | after_retrain | P1复审修复：护栏P0-1/P1-1/3/4/5+窗口07-20~10-09+紫象限文档化 | julius |
| 2026-11-03 22:15 | dim_remaining_time_2d | ba717816f061 | 3206 | before_retrain | P2-6：记录稳定性学习窗stab_start/stab_end入meta+全窗协议 | julius |
| 2026-11-03 22:15 | v2_cohort_remaining_2d | 54375cba322e | 3589 | before_retrain | P2-6：记录稳定性学习窗stab_start/stab_end入meta+全窗协议 | julius |
| 2026-11-03 22:15 | v2_line_prob_2d | f0b5b57ffe2b | 25 | before_retrain | P2-6：记录稳定性学习窗stab_start/stab_end入meta+全窗协议 | julius |
| 2026-11-03 22:15 | v2_future_flag_2d | db59d271c3d4 | 2304 | before_retrain | P2-6：记录稳定性学习窗stab_start/stab_end入meta+全窗协议 | julius |
| 2026-11-03 22:15 | dim_expected_delay_2d | bb3af9c0499f | 739 | before_retrain | P2-6：记录稳定性学习窗stab_start/stab_end入meta+全窗协议 | julius |
| 2026-11-03 22:15 | dim_expected_delay_shift_2d | d35f9eb78232 | 986 | before_retrain | P2-6：记录稳定性学习窗stab_start/stab_end入meta+全窗协议 | julius |
| 2026-11-03 22:15 | dim_model_stability | ae38c79836b1 | 12 | before_retrain | P2-6：记录稳定性学习窗stab_start/stab_end入meta+全窗协议 | julius |
| 2026-11-03 22:15 | v2_cohort_remaining_2d | 54375cba322e | 3589 | after_retrain | P2-6：记录稳定性学习窗stab_start/stab_end入meta+全窗协议 | julius |
| 2026-11-03 22:15 | dim_expected_delay_2d | bb3af9c0499f | 739 | after_retrain | P2-6：记录稳定性学习窗stab_start/stab_end入meta+全窗协议 | julius |
| 2026-11-03 22:15 | dim_expected_delay_shift_2d | d35f9eb78232 | 986 | after_retrain | P2-6：记录稳定性学习窗stab_start/stab_end入meta+全窗协议 | julius |
| 2026-11-03 22:15 | v2_future_flag_2d | db59d271c3d4 | 2304 | after_retrain | P2-6：记录稳定性学习窗stab_start/stab_end入meta+全窗协议 | julius |
| 2026-11-03 22:15 | v2_line_prob_2d | f0b5b57ffe2b | 25 | after_retrain | P2-6：记录稳定性学习窗stab_start/stab_end入meta+全窗协议 | julius |
| 2026-11-03 22:15 | dim_remaining_time_2d | ba717816f061 | 3206 | after_retrain | P2-6：记录稳定性学习窗stab_start/stab_end入meta+全窗协议 | julius |
| 2026-11-03 22:15 | dim_model_stability | ae38c79836b1 | 12 | after_retrain | P2-6：记录稳定性学习窗stab_start/stab_end入meta+全窗协议 | julius |
| 2026-11-04 15:57 | dim_remaining_time_2d | ba717816f061 | 3206 | before_retrain | ticketA_P2_segmented_first_publish_post_N1_fix | pi-agent(user-continue-approved-20261103) |
| 2026-11-04 15:57 | v2_cohort_remaining_2d | 54375cba322e | 3589 | before_retrain | ticketA_P2_segmented_first_publish_post_N1_fix | pi-agent(user-continue-approved-20261103) |
| 2026-11-04 15:57 | v2_line_prob_2d | f0b5b57ffe2b | 25 | before_retrain | ticketA_P2_segmented_first_publish_post_N1_fix | pi-agent(user-continue-approved-20261103) |
| 2026-11-04 15:57 | v2_future_flag_2d | db59d271c3d4 | 2304 | before_retrain | ticketA_P2_segmented_first_publish_post_N1_fix | pi-agent(user-continue-approved-20261103) |
| 2026-11-04 15:57 | dim_expected_delay_2d | bb3af9c0499f | 739 | before_retrain | ticketA_P2_segmented_first_publish_post_N1_fix | pi-agent(user-continue-approved-20261103) |
| 2026-11-04 15:57 | dim_expected_delay_shift_2d | d35f9eb78232 | 986 | before_retrain | ticketA_P2_segmented_first_publish_post_N1_fix | pi-agent(user-continue-approved-20261103) |
| 2026-11-04 15:57 | dim_model_stability | ae38c79836b1 | 12 | before_retrain | ticketA_P2_segmented_first_publish_post_N1_fix | pi-agent(user-continue-approved-20261103) |
| 2026-11-04 16:12 | dim_remaining_time_2d | ba717816f061 | 3206 | before_retrain | ticketA_P2_segmented_first_publish_post_N1_fix | pi-agent(user-continue-approved-20261103) |
| 2026-11-04 16:12 | v2_cohort_remaining_2d | 54375cba322e | 3589 | before_retrain | ticketA_P2_segmented_first_publish_post_N1_fix | pi-agent(user-continue-approved-20261103) |
| 2026-11-04 16:12 | v2_line_prob_2d | f0b5b57ffe2b | 25 | before_retrain | ticketA_P2_segmented_first_publish_post_N1_fix | pi-agent(user-continue-approved-20261103) |
| 2026-11-04 16:12 | v2_future_flag_2d | db59d271c3d4 | 2304 | before_retrain | ticketA_P2_segmented_first_publish_post_N1_fix | pi-agent(user-continue-approved-20261103) |
| 2026-11-04 16:12 | dim_expected_delay_2d | bb3af9c0499f | 739 | before_retrain | ticketA_P2_segmented_first_publish_post_N1_fix | pi-agent(user-continue-approved-20261103) |
| 2026-11-04 16:12 | dim_expected_delay_shift_2d | d35f9eb78232 | 986 | before_retrain | ticketA_P2_segmented_first_publish_post_N1_fix | pi-agent(user-continue-approved-20261103) |
| 2026-11-04 16:12 | dim_model_stability | ae38c79836b1 | 12 | before_retrain | ticketA_P2_segmented_first_publish_post_N1_fix | pi-agent(user-continue-approved-20261103) |
| 2026-11-04 16:12 | v2_cohort_remaining_2d | 54375cba322e | 3589 | after_retrain | ticketA_P2_segmented_first_publish_post_N1_fix | pi-agent(user-continue-approved-20261103) |
| 2026-11-04 16:12 | dim_expected_delay_2d | 924fd4a956ef | 739 | after_retrain | ticketA_P2_segmented_first_publish_post_N1_fix | pi-agent(user-continue-approved-20261103) |
| 2026-11-04 16:12 | dim_expected_delay_shift_2d | 962a3df57f39 | 986 | after_retrain | ticketA_P2_segmented_first_publish_post_N1_fix | pi-agent(user-continue-approved-20261103) |
| 2026-11-04 16:12 | v2_future_flag_2d | db59d271c3d4 | 2304 | after_retrain | ticketA_P2_segmented_first_publish_post_N1_fix | pi-agent(user-continue-approved-20261103) |
| 2026-11-04 16:12 | v2_line_prob_2d | f0b5b57ffe2b | 25 | after_retrain | ticketA_P2_segmented_first_publish_post_N1_fix | pi-agent(user-continue-approved-20261103) |
| 2026-11-04 16:12 | dim_remaining_time_2d | ba717816f061 | 3206 | after_retrain | ticketA_P2_segmented_first_publish_post_N1_fix | pi-agent(user-continue-approved-20261103) |
| 2026-11-04 16:12 | dim_model_stability | ae38c79836b1 | 12 | after_retrain | ticketA_P2_segmented_first_publish_post_N1_fix | pi-agent(user-continue-approved-20261103) |
| 2026-11-06 11:28 | dim_remaining_time | 2e9df007aa08 | 3767 | before_retrain | 工单B step3 混合清洗重训（剔封存尾车+双峰拆分），学习窗08-22~09-30 | 用户批准(2026-11-06) |
| 2026-11-10 13:50 | dim_remaining_time | 2e9df007aa08 | 3767 | before_retrain | 老方法启用前重训（7周滚动窗 2026-09-14~11-02，表落后33天，eff2 16周宽窗） | julius |
| 2026-11-10 13:50 | dim_station_takt | d38db8bd1bd0 | 7303 | before_retrain | 老方法启用前重训（7周滚动窗 2026-09-14~11-02，表落后33天，eff2 16周宽窗） | julius |
| 2026-11-10 13:50 | dim_future_flag | 390bce724360 | 4485 | before_retrain | 老方法启用前重训（7周滚动窗 2026-09-14~11-02，表落后33天，eff2 16周宽窗） | julius |
| 2026-11-10 13:50 | dim_loop_duration | 111f4e738ec3 | 55 | before_retrain | 老方法启用前重训（7周滚动窗 2026-09-14~11-02，表落后33天，eff2 16周宽窗） | julius |
| 2026-11-10 13:52 | dim_remaining_time | c8ff0c3e856a | 4158 | after_retrain | 老方法启用前重训（7周滚动窗 2026-09-14~11-02，表落后33天，eff2 16周宽窗） | julius |
| 2026-11-10 13:52 | dim_station_takt | 87d0c5e87377 | 9292 | after_retrain | 老方法启用前重训（7周滚动窗 2026-09-14~11-02，表落后33天，eff2 16周宽窗） | julius |
| 2026-11-10 13:52 | dim_future_flag | ffebc5caf216 | 5034 | after_retrain | 老方法启用前重训（7周滚动窗 2026-09-14~11-02，表落后33天，eff2 16周宽窗） | julius |
| 2026-11-10 13:52 | dim_loop_duration | 64ee8b3b5d30 | 56 | after_retrain | 老方法启用前重训（7周滚动窗 2026-09-14~11-02，表落后33天，eff2 16周宽窗） | julius |
| 2026-11-10 15:06 | dim_remaining_time | 2e9df007aa08 | 3767 | before_retrain | 老方法启用前重训（W1 16周窗 2026-07-13~11-02，W2/2D 7周窗，环内eff1 7周/eff2 16周，表落后33天） | julius |
| 2026-11-10 15:06 | dim_station_takt | d38db8bd1bd0 | 7303 | before_retrain | 老方法启用前重训（W1 16周窗 2026-07-13~11-02，W2/2D 7周窗，环内eff1 7周/eff2 16周，表落后33天） | julius |
| 2026-11-10 15:06 | dim_future_flag | 390bce724360 | 4485 | before_retrain | 老方法启用前重训（W1 16周窗 2026-07-13~11-02，W2/2D 7周窗，环内eff1 7周/eff2 16周，表落后33天） | julius |
| 2026-11-10 15:06 | dim_loop_duration | 111f4e738ec3 | 55 | before_retrain | 老方法启用前重训（W1 16周窗 2026-07-13~11-02，W2/2D 7周窗，环内eff1 7周/eff2 16周，表落后33天） | julius |
| 2026-11-10 15:09 | dim_remaining_time | 7f84a3dfe3f6 | 5403 | after_retrain | 老方法启用前重训（W1 16周窗 2026-07-13~11-02，W2/2D 7周窗，环内eff1 7周/eff2 16周，表落后33天） | julius |
| 2026-11-10 15:09 | dim_station_takt | 956aae9f2be6 | 11870 | after_retrain | 老方法启用前重训（W1 16周窗 2026-07-13~11-02，W2/2D 7周窗，环内eff1 7周/eff2 16周，表落后33天） | julius |
| 2026-11-10 15:09 | dim_future_flag | 0a0825365da6 | 6302 | after_retrain | 老方法启用前重训（W1 16周窗 2026-07-13~11-02，W2/2D 7周窗，环内eff1 7周/eff2 16周，表落后33天） | julius |
| 2026-11-10 15:09 | dim_loop_duration | e8ea875eb229 | 62 | after_retrain | 老方法启用前重训（W1 16周窗 2026-07-13~11-02，W2/2D 7周窗，环内eff1 7周/eff2 16周，表落后33天） | julius |
| 2026-11-10 15:12 | v2_future_flag | d02f7ce97a8c | 24912 | before_retrain | 老方法启用前重训（W1 16周窗 2026-07-13~11-02，W2/2D 7周窗，环内eff1 7周/eff2 16周，表落后33天） | julius |
| 2026-11-10 15:12 | v2_cohort_remaining | a72501308f87 | 3656 | before_retrain | 老方法启用前重训（W1 16周窗 2026-07-13~11-02，W2/2D 7周窗，环内eff1 7周/eff2 16周，表落后33天） | julius |
| 2026-11-10 15:12 | v2_line_prob | 9f5c6604fee6 | 225 | before_retrain | 老方法启用前重训（W1 16周窗 2026-07-13~11-02，W2/2D 7周窗，环内eff1 7周/eff2 16周，表落后33天） | julius |
| 2026-11-10 15:12 | v2_station_quality | 4c3af19dd214 | 2678 | before_retrain | 老方法启用前重训（W1 16周窗 2026-07-13~11-02，W2/2D 7周窗，环内eff1 7周/eff2 16周，表落后33天） | julius |
| 2026-11-10 15:12 | v2_comp_excl | f1eafaeb8bdc | 134 | before_retrain | 老方法启用前重训（W1 16周窗 2026-07-13~11-02，W2/2D 7周窗，环内eff1 7周/eff2 16周，表落后33天） | julius |
| 2026-11-10 15:12 | dim_expected_delay | 74b309abefff | 1352 | before_retrain | 老方法启用前重训（W1 16周窗 2026-07-13~11-02，W2/2D 7周窗，环内eff1 7周/eff2 16周，表落后33天） | julius |
| 2026-11-10 15:12 | dim_expected_delay_shift | fcb67b80a408 | 2118 | before_retrain | 老方法启用前重训（W1 16周窗 2026-07-13~11-02，W2/2D 7周窗，环内eff1 7周/eff2 16周，表落后33天） | julius |
| 2026-11-10 15:12 | v2_learner_meta | 614a1488c426 | 10 | before_retrain | 老方法启用前重训（W1 16周窗 2026-07-13~11-02，W2/2D 7周窗，环内eff1 7周/eff2 16周，表落后33天） | julius |
| 2026-11-10 15:17 | v2_future_flag | 79595a1007fc | 34216 | after_retrain | 老方法启用前重训（W1 16周窗 2026-07-13~11-02，W2/2D 7周窗，环内eff1 7周/eff2 16周，表落后33天） | julius |
| 2026-11-10 15:17 | v2_cohort_remaining | c2ce2787e098 | 4121 | after_retrain | 老方法启用前重训（W1 16周窗 2026-07-13~11-02，W2/2D 7周窗，环内eff1 7周/eff2 16周，表落后33天） | julius |
| 2026-11-10 15:17 | v2_line_prob | c4efe9a07b9d | 306 | after_retrain | 老方法启用前重训（W1 16周窗 2026-07-13~11-02，W2/2D 7周窗，环内eff1 7周/eff2 16周，表落后33天） | julius |
| 2026-11-10 15:17 | v2_station_quality | 2ce501b98b00 | 3824 | after_retrain | 老方法启用前重训（W1 16周窗 2026-07-13~11-02，W2/2D 7周窗，环内eff1 7周/eff2 16周，表落后33天） | julius |
| 2026-11-10 15:17 | v2_comp_excl | 43b9f1368c41 | 267 | after_retrain | 老方法启用前重训（W1 16周窗 2026-07-13~11-02，W2/2D 7周窗，环内eff1 7周/eff2 16周，表落后33天） | julius |
| 2026-11-10 15:17 | dim_expected_delay | 575c8ad1fc09 | 1350 | after_retrain | 老方法启用前重训（W1 16周窗 2026-07-13~11-02，W2/2D 7周窗，环内eff1 7周/eff2 16周，表落后33天） | julius |
| 2026-11-10 15:17 | dim_expected_delay_shift | 6f6c5cd8ca72 | 2043 | after_retrain | 老方法启用前重训（W1 16周窗 2026-07-13~11-02，W2/2D 7周窗，环内eff1 7周/eff2 16周，表落后33天） | julius |
| 2026-11-10 15:17 | v2_learner_meta | 1aab58cd37a4 | 10 | after_retrain | 老方法启用前重训（W1 16周窗 2026-07-13~11-02，W2/2D 7周窗，环内eff1 7周/eff2 16周，表落后33天） | julius |
| 2026-11-10 15:28 | dim_remaining_time | 7f84a3dfe3f6 | 5403 | before_retrain | 老方法启用前重训（W1 16周窗，W2-S3 自检修订后，W2/2D 7周窗，环内eff1 7周/eff2 16周） | julius |
| 2026-11-10 15:28 | dim_station_takt | 956aae9f2be6 | 11870 | before_retrain | 老方法启用前重训（W1 16周窗，W2-S3 自检修订后，W2/2D 7周窗，环内eff1 7周/eff2 16周） | julius |
| 2026-11-10 15:28 | dim_future_flag | 0a0825365da6 | 6302 | before_retrain | 老方法启用前重训（W1 16周窗，W2-S3 自检修订后，W2/2D 7周窗，环内eff1 7周/eff2 16周） | julius |
| 2026-11-10 15:28 | dim_loop_duration | e8ea875eb229 | 62 | before_retrain | 老方法启用前重训（W1 16周窗，W2-S3 自检修订后，W2/2D 7周窗，环内eff1 7周/eff2 16周） | julius |
| 2026-11-10 16:14 | dim_remaining_time | 7f84a3dfe3f6 | 5403 | after_retrain | 老方法启用前重训（W1 16周窗，W2-S3 自检修订后，W2/2D 7周窗，环内eff1 7周/eff2 16周） | julius |
| 2026-11-10 16:14 | dim_station_takt | 956aae9f2be6 | 11870 | after_retrain | 老方法启用前重训（W1 16周窗，W2-S3 自检修订后，W2/2D 7周窗，环内eff1 7周/eff2 16周） | julius |
| 2026-11-10 16:14 | dim_future_flag | 0a0825365da6 | 6302 | after_retrain | 老方法启用前重训（W1 16周窗，W2-S3 自检修订后，W2/2D 7周窗，环内eff1 7周/eff2 16周） | julius |
| 2026-11-10 16:14 | dim_loop_duration | e8ea875eb229 | 62 | after_retrain | 老方法启用前重训（W1 16周窗，W2-S3 自检修订后，W2/2D 7周窗，环内eff1 7周/eff2 16周） | julius |
| 2026-11-10 16:17 | v2_future_flag | 79595a1007fc | 34216 | before_retrain | 老方法启用前重训（W1 16周窗，W2-S3 自检修订后，W2/2D 7周窗，环内eff1 7周/eff2 16周） | julius |
| 2026-11-10 16:17 | v2_cohort_remaining | c2ce2787e098 | 4121 | before_retrain | 老方法启用前重训（W1 16周窗，W2-S3 自检修订后，W2/2D 7周窗，环内eff1 7周/eff2 16周） | julius |
| 2026-11-10 16:17 | v2_line_prob | c4efe9a07b9d | 306 | before_retrain | 老方法启用前重训（W1 16周窗，W2-S3 自检修订后，W2/2D 7周窗，环内eff1 7周/eff2 16周） | julius |
| 2026-11-10 16:17 | v2_station_quality | 2ce501b98b00 | 3824 | before_retrain | 老方法启用前重训（W1 16周窗，W2-S3 自检修订后，W2/2D 7周窗，环内eff1 7周/eff2 16周） | julius |
| 2026-11-10 16:17 | v2_comp_excl | 43b9f1368c41 | 267 | before_retrain | 老方法启用前重训（W1 16周窗，W2-S3 自检修订后，W2/2D 7周窗，环内eff1 7周/eff2 16周） | julius |
| 2026-11-10 16:17 | dim_expected_delay | 575c8ad1fc09 | 1350 | before_retrain | 老方法启用前重训（W1 16周窗，W2-S3 自检修订后，W2/2D 7周窗，环内eff1 7周/eff2 16周） | julius |
| 2026-11-10 16:17 | dim_expected_delay_shift | 6f6c5cd8ca72 | 2043 | before_retrain | 老方法启用前重训（W1 16周窗，W2-S3 自检修订后，W2/2D 7周窗，环内eff1 7周/eff2 16周） | julius |
| 2026-11-10 16:17 | v2_learner_meta | 1aab58cd37a4 | 10 | before_retrain | 老方法启用前重训（W1 16周窗，W2-S3 自检修订后，W2/2D 7周窗，环内eff1 7周/eff2 16周） | julius |
| 2026-11-10 16:26 | v2_future_flag | 79595a1007fc | 34216 | after_retrain | 老方法启用前重训（W1 16周窗，W2-S3 自检修订后，W2/2D 7周窗，环内eff1 7周/eff2 16周） | julius |
| 2026-11-10 16:26 | v2_cohort_remaining | c2ce2787e098 | 4121 | after_retrain | 老方法启用前重训（W1 16周窗，W2-S3 自检修订后，W2/2D 7周窗，环内eff1 7周/eff2 16周） | julius |
| 2026-11-10 16:26 | v2_line_prob | c4efe9a07b9d | 306 | after_retrain | 老方法启用前重训（W1 16周窗，W2-S3 自检修订后，W2/2D 7周窗，环内eff1 7周/eff2 16周） | julius |
| 2026-11-10 16:26 | v2_station_quality | 2ce501b98b00 | 3824 | after_retrain | 老方法启用前重训（W1 16周窗，W2-S3 自检修订后，W2/2D 7周窗，环内eff1 7周/eff2 16周） | julius |
| 2026-11-10 16:26 | v2_comp_excl | 43b9f1368c41 | 267 | after_retrain | 老方法启用前重训（W1 16周窗，W2-S3 自检修订后，W2/2D 7周窗，环内eff1 7周/eff2 16周） | julius |
| 2026-11-10 16:26 | dim_expected_delay | 575c8ad1fc09 | 1350 | after_retrain | 老方法启用前重训（W1 16周窗，W2-S3 自检修订后，W2/2D 7周窗，环内eff1 7周/eff2 16周） | julius |
| 2026-11-10 16:26 | dim_expected_delay_shift | 6f6c5cd8ca72 | 2043 | after_retrain | 老方法启用前重训（W1 16周窗，W2-S3 自检修订后，W2/2D 7周窗，环内eff1 7周/eff2 16周） | julius |
| 2026-11-10 16:26 | v2_learner_meta | 97157ce829a9 | 10 | after_retrain | 老方法启用前重训（W1 16周窗，W2-S3 自检修订后，W2/2D 7周窗，环内eff1 7周/eff2 16周） | julius |
| 2026-11-10 16:28 | dim_remaining_time_2d | ba717816f061 | 3206 | before_retrain | 老方法启用前重训（W1 16周窗，W2-S3 自检修订后，W2/2D 7周窗，环内eff1 7周/eff2 16周） | julius |
| 2026-11-10 16:28 | v2_cohort_remaining_2d | 54375cba322e | 3589 | before_retrain | 老方法启用前重训（W1 16周窗，W2-S3 自检修订后，W2/2D 7周窗，环内eff1 7周/eff2 16周） | julius |
| 2026-11-10 16:28 | v2_line_prob_2d | f0b5b57ffe2b | 25 | before_retrain | 老方法启用前重训（W1 16周窗，W2-S3 自检修订后，W2/2D 7周窗，环内eff1 7周/eff2 16周） | julius |
| 2026-11-10 16:28 | v2_future_flag_2d | db59d271c3d4 | 2304 | before_retrain | 老方法启用前重训（W1 16周窗，W2-S3 自检修订后，W2/2D 7周窗，环内eff1 7周/eff2 16周） | julius |
| 2026-11-10 16:28 | dim_expected_delay_2d | 924fd4a956ef | 739 | before_retrain | 老方法启用前重训（W1 16周窗，W2-S3 自检修订后，W2/2D 7周窗，环内eff1 7周/eff2 16周） | julius |
| 2026-11-10 16:28 | dim_expected_delay_shift_2d | 962a3df57f39 | 986 | before_retrain | 老方法启用前重训（W1 16周窗，W2-S3 自检修订后，W2/2D 7周窗，环内eff1 7周/eff2 16周） | julius |
| 2026-11-10 16:28 | dim_model_stability | ae38c79836b1 | 12 | before_retrain | 老方法启用前重训（W1 16周窗，W2-S3 自检修订后，W2/2D 7周窗，环内eff1 7周/eff2 16周） | julius |
| 2026-11-10 16:28 | v2_cohort_remaining_2d | 4370b75a9807 | 4283 | after_retrain | 老方法启用前重训（W1 16周窗，W2-S3 自检修订后，W2/2D 7周窗，环内eff1 7周/eff2 16周） | julius |
| 2026-11-10 16:28 | dim_expected_delay_2d | 85086e773203 | 772 | after_retrain | 老方法启用前重训（W1 16周窗，W2-S3 自检修订后，W2/2D 7周窗，环内eff1 7周/eff2 16周） | julius |
| 2026-11-10 16:28 | dim_expected_delay_shift_2d | 9cbf588e469e | 938 | after_retrain | 老方法启用前重训（W1 16周窗，W2-S3 自检修订后，W2/2D 7周窗，环内eff1 7周/eff2 16周） | julius |
| 2026-11-10 16:28 | v2_future_flag_2d | 1c0daf9c1544 | 2786 | after_retrain | 老方法启用前重训（W1 16周窗，W2-S3 自检修订后，W2/2D 7周窗，环内eff1 7周/eff2 16周） | julius |
| 2026-11-10 16:28 | v2_line_prob_2d | 97c784dbb79c | 29 | after_retrain | 老方法启用前重训（W1 16周窗，W2-S3 自检修订后，W2/2D 7周窗，环内eff1 7周/eff2 16周） | julius |
| 2026-11-10 16:28 | dim_remaining_time_2d | 7b088b68470d | 3721 | after_retrain | 老方法启用前重训（W1 16周窗，W2-S3 自检修订后，W2/2D 7周窗，环内eff1 7周/eff2 16周） | julius |
| 2026-11-10 16:28 | dim_model_stability | 345860dc4ec2 | 15 | after_retrain | 老方法启用前重训（W1 16周窗，W2-S3 自检修订后，W2/2D 7周窗，环内eff1 7周/eff2 16周） | julius |
| 2026-11-10 16:34 | dim_loop_remaining | 2e872d92caba | 2540 | before_retrain | 老方法启用前重训（W1 16周窗，W2-S3 自检修订后，W2/2D 7周窗，环内eff1 7周/eff2 16周） | julius |
| 2026-11-10 16:34 | dim_loop_remaining | 4187017c28eb | 2782 | after_retrain | 老方法启用前重训（W1 16周窗，W2-S3 自检修订后，W2/2D 7周窗，环内eff1 7周/eff2 16周） | julius |
| 2026-11-10 16:45 | dim_loop_remaining | 4187017c28eb | 2782 | before_retrain | 老方法启用前重训 Step4 环内表（S4' 上界修订后 100,000） | julius |
| 2026-11-10 16:45 | dim_loop_remaining | 4187017c28eb | 2782 | after_retrain | 老方法启用前重训 Step4 环内表（S4' 上界修订后 100,000） | julius |

## 基线失效记录（2026-11-10 老方法启用前重训）

**变动**：主线原表重训（W1 16 周窗 07-13~11-02 / W2 7 周窗 09-14~11-02 / 2D 7 周窗 + 12 周稳定 / 环内表 eff1 7 周·eff2 16 周）。指纹变更：
- `dim_remaining_time` 2e9df007aa08(3767)→7f84a3dfe3f6(5403)
- `dim_station_takt` d38db8bd1bd0(7303)→956aae9f2be6(11870)
- `dim_future_flag` 390bce724360(4485)→0a0825365da6(6302)
- `dim_loop_duration` 111f4e738ec3(55)→e8ea875eb229(62)
- `v2_future_flag` d02f7ce97a8c(24912)→79595a1007fc(34216)
- `v2_line_prob` 9f5c6604fee6(225)→c4efe9a07b9d(306)
- `v2_cohort_remaining` a72501308f87(3656)→c2ce2787e098(4121)
- `dim_loop_remaining` 2e872d92caba(2540)→4187017c28eb(2782)
- 2D 7 表 + 净延误 2 表全变（set_id 单值、前缀层恢复）

**基线失效范围**：凡消费上述任一的**现行比较**，旧基线全部 stale——
- 老方法 G2 门判（逐车 ETA 班次产量）：用新表重放（本次法定回放 DSS_PLAN_ANCHOR_ENABLED=0 即此重放）；
- 新老方法对打（计划锚 vs 逐车 ETA）：老方法臂改用新表后重放；
- 2D 门控开启后的老方法 G2：用新 2D 表重放。

**不受影响（不重放、标注漂移）**：冻结历史验收——法定 11 计门班既往回放快照（冻结基线 md5 0e9844477727bad79b9925f250658427，计划锚臂）是当时冻结事实，不重放，标注「其老方法臂对应旧表指纹 2e984447 世代，现网已漂移至 7f84a3dfe3 世代」。纯计划锚臂（不消费老方法学表）不受影响。

**自检修订留痕**：W2-S3（21IS565 必在豁免名单）与 S4'（eff1 上界 81,777）两处自检基准过期，2026-11-10 用户拍板修订（W2-S3 删 21IS565 必在条、S4' 上界放宽至 100,000），非数据问题、是窗口变化致基准过期。
| 2026-11-12 12:49 | dim_remaining_time_16w_cleaned |  | 0 | before_retrain | p05_step3_ablation_armB_16w_cleaned_firstbuild | qoder-p05-ablation(20261112) |
| 2026-11-12 12:49 | dim_remaining_time_16w_cleaned | 1f04fb3b54e2 | 5403 | after_retrain | p05_step3_ablation_armB_16w_cleaned | qoder-p05-ablation(20261112) |
| 2026-11-12 13:18 | dim_upstream_survival |  | 0 | before_retrain | phase2_upstream_survival_firstbuild | user |
| 2026-11-12 13:18 | dim_upstream_survival | a735117d65cc | 3167 | after_retrain | phase2_upstream_survival_firstbuild | user |

**dim_upstream_survival 基线联动注（2026-11-12 工单B Phase2 首建）**：**加性新表建立**（非既有臂覆盖）——首建无旧基线可失效（表不存在 → fingerprint 空 → 跳过快照）。当前 predict() **不消费**本表（hit 判定未接线，H-1/p_contrib 后续任务）→ **现行比较臂全部零漂移、无 stale**（计划锚臂 / 老方法臂 / 段生存臂均不读本表）。受影响比较 = 后续上游生存消费接线：接线后任何上游分量 MAE/AUC/G2 比较以本表指纹 **a735117d65cc**（3167 行）为基线；重训（窗变/覆盖）后须以新指纹重放，旧基线数字不得用于新结论（学表基线联动约定）。生产表 `dim_remaining_time`（7f84a3dfe3f6/5403）/ `dim_seg_survival`（0323ee01ef56/683）零漂移；冻结基线 md5 `0e9844477727bad79b9925f250658427` 不动。schema 沿用 dim_seg_survival（gap_bucket TEXT / rem_s BIGINT[]，非任务书字面 INT/JSONB——保 'ALL' 字符串回退链与 seg_survival_p 同构，详见研究报告）。
