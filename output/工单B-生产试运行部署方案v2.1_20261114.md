# 工单B 生产试运行部署方案 v2.1（闭合第二轮审核）

> 日期：2026-11-14 ｜ 依据：`output/工单B-生产试运行部署方案v2-审核_cc_20261114.md`（cc 第二轮审核，探针实测）
> 变更：L0 改方案 A、L5 影子口径修正、L6 守护重启、L3 owner 拍板、L1 退出标准量化、守护升级 Task Scheduler、补 N1-N8 fail-safe、运维闭环 + 试运行特有项。技术选型零新依赖。

## 0. 技术选型（零新依赖，符合主流）
| 项 | 选型 | 说明 |
|---|---|---|
| 日志 | Python 标准库 `logging` + **单 sink 策略**（文件日志为准，stdout 重定向同文件，帧渲染不重复写） | 无新依赖；解决"文件+stdout+帧渲染三份重复" |
| 文件监控 | **轮询**（每 5min 查 plan_inbox 文件哈希，对齐主循环网格） | 计划周更、零新依赖；**不上 watchdog**（切换条件：更新要求<5min/网络共享/审计/文件量激增，当前都不满足） |
| upsert | 已有 `plan_loader`（psycopg2） | 既定 |
| 报告 | psycopg2 + 新写 8h 周报脚本（stdlib + Markdown，复用 04 `--out-md` 风格） | 零新依赖 |
| 守护 | **Windows Task Scheduler 开机任务**（run whether user logged on or not + 失败重启）+ `run_forever.ps1` 保留手动兜底 | 零新依赖，解决注销/重启/崩溃；**不服务化**（NSSM 留转正式期） |
| 调度 | Windows Task Scheduler（8h 周报周度、p5 月度） | Windows 原生 |
| log 轮转 | `TimedRotatingFileHandler`（按天，保留 14-30 天）或按天文件名+清理任务 | 量级 ~0.1MB/天，试运行可先不做但写明 |

## 1. 工作项1：在线日志/报警 + F1 在线接线（L0 方案 A）+ 影子臂（L5 修正）+ 降噪（L8）

### L0（方案 A，改动最小，闭合 N1）
- **保留 `plan_anchor_predict` 直连**（0.003s，字段全：dprog/mprog/dprog8/mprog8/p8/e_day/gated/source 都在）。
- **仅当 `source=="plan_anchor_fallback"` 时按需算 F1 二值和**：把 `predict()` 704-717 的二值和循环抽成小函数 `_fallback_binary_eta(pool, shift, t, alpha)`，回退帧调它算 `fallback_rem`，注入 `_pa_frame` 返回。
- **8h 影子指标零变化**：直连 `plan_anchor_predict` 返回的 `dprog8/mprog8/source` 完整，`log_8h_gate` 准入判据（`dprog8/mprog8 None → return`）不会误跳过。
- **帧标注零变化**：`plan_source`/`gated` 仍从 `plan_anchor_predict` 返回取，不被覆盖 None。
- **加回归测试**：回退帧 8h log 仍记录 + 帧标注 plan_source/fallback_rem 正确。

### L5（影子口径修正，闭合 N2）
- **影子 = 帧自己的 by-vehicle 轨**（零新增查询）：`build_frame_ctx` 在覆盖头之前已算出 `pred = A + completable`（含 M1 停工钳制/M2 Cap/W5-P4 有效工时，`dashboard.py:194-205`）——这就是真老方法口径。**新增透传字段 `pred_by_vehicle`**，在头部覆盖后仍保留该值。
- **log 三列分开**：`pred`（帧 headline）、`plan_anchor_pred`（计划量锚）、`shadow_old_pred`（=pred_by_vehicle，老方法影子）。**禁止混用**。
- **影子不参与告警/快照 headline**（仅观察对照）。
- 弃用"predict() 二值和=老方法"（实测 205≠171，偏 +20%）。

### L8（报警降噪 on-change，闭合 N8）
- 5 类报警按**状态转换**触发（首次进入/等级变化/恢复），同状态不重复。
- `[ALARM]` 事件行与每帧状态行**分离**（事件行去重）。
- **fail-safe**：日志/报警/计划轮询全部 try/except 包裹，绝不崩主循环（`run_wall_clock` 无 try，参照 `log_8h_gate` 的回滚保护 `dashboard.py:670-676`）。
- `logs/` 目录启动时 mkdir。
- 状态机 key：`shift:<sid>`、`f1:<date>_<kind>`、`stale`、`p5_drift`、`plan_gap:<date>`；重启后重复告警**接受**（记注释，不持久化）。

### 每帧状态 log 字段（落 `logs/dss_online.log`）
时间/班次（日期/班型/工时）/plan_source/pred/plan_anchor_pred/shadow_old_pred/A/H_plan/gated/dprog/mprog/dprog8/mprog8/p5/p8/plan_reliable。

## 2. 工作项2：作息计划自动摄取 + 中途更新生效（L6 守护重启）

### L6（hash 变化 → 守护重启，闭合 N3）
- **首选：文件哈希变化 → 守护脚本重启进程**（实测重启成本 ~30s，丢 1 帧，最稳，一次性刷新 plan/engine/cache/帧全部状态）。
- 重启代价说明：丢内存态 debounce（重启后可能重复一条 [ALARM]）、日志断档 1 帧；若变更落在班中，SOP 允许。
- **冲突→None 告警**：`load_plan` 同日期不同值抛 ValueError → `load_week_plan` 返回 None → 全班回退。必须显式告警"plan 从有变无" + "行数下降"。
- **SOP**：修订计划 = **原地覆盖同名文件**，不新增副本（覆盖同名 `load_plan` 只合并单文件无冲突；新增副本会冲突→None）。
- **原子写**：连续两轮哈希一致才应用，或临时文件+rename（防写入中读取半截）。
- **部署检查单**：写入"11-16 起 KW47 未投放 → 每天全班回退"，试运行启动前必须 KW47 计划就位 + 覆盖到试运行结束。

## 3. 工作项3：定期报告 + 收账（L1+L4+L7）

### L7（试运行隔离配置，闭合 N7）
- `DSS_RUN_TAG=trial-w6`（显式设置，否则每次重启新建目录 -rN 递增，收账要拼多目录）。
- `DSS_SNAPSHOT_DIR` 指向试运行目录。
- 收账用 `04_m5_acceptance.py --snap-dir <dir> --dates …`。
- 巡检引用 `docs/24` §5 + **§6**（预期 STALE 停产 vs 真 STALE）。

### L4（8h 影子周报阈值 + 横幅语义，闭合 N6）
- **横幅改"已触发（待班末核对）"**：8h 误触发需班末 actual，在线只能显示"已触发"，误触发率进周报。
- **周报阈值**：分母=已评估班（非生产班）；样本 <14 只报数不定阈值，≥14 再定（对齐 ① 振幅指标攒样）。
- **新写 8h 周报脚本**：psycopg2 SELECT `work_8h_gate_log` + Markdown 输出（复用 04 `--out-md` 风格），输出 `output/<主题>-研究报告_<日期>.md`。

### L1（退出标准量化，闭合 N5）
- **退出标准**：逐班 `|Δ|≤10%` **全 PASS**（STALE/休日剔门，即法定门口径=100% PASS，非"率"）+ **2 周观察延展**。
- **与 M6 5 天收账关系**：试运行 = M6 5 天法定收账（D5，04 逐班门判）+ 观察延展至 2 周后转正式。
- **试运行起止/拍板人/记录位置**：起止日期、拍板人=用户、记录进 BM 线程笔记 + CHANGELOG。
- **试运行 G2 证据只走 04 收账，不等于法定对外结论**：法定 G2 唯一来源仍是 `replay_m5_w5.py`（`replay_registry.md`）。试运行结论引用 04 报告，对外 G2 仍以法定回放为准。
- **p5 日报替代**：5-14 天试运行窗内月度检查可能不触发，日报挂"当日 p5 vs M28 偏离"（08 已能算）替代。
- **STALE 按生产日判**：退出标准"无持续 STALE"必须按生产日判定，周末停产不算失败。

## 4. 试运行治理（L2+L3 + 运维闭环）

### L3（p5 月度生产侧 owner 拍板，闭合 N4）
- **owner = 生产机 Task Scheduler 月跑** `08_p5_freshness_check.py`，输出 `logs/p5_freshness_YYYYMM.log` + 漂移行 `[ALARM] p5_drift`，巡检 SOP 读。
- 明确"谁看、超阈谁处理"（试运行期=用户/现场）。

### L2（报警→回滚联动 runbook，闭合）
- **联动表**：哪类报警→观察/回滚→谁拍板→回滚步骤。
- **回滚命令**：`DSS_PLAN_ANCHOR_ENABLED=0` + 重启。
- **回滚后验证**：看 `plan_source` 消失/日志走老方法路径。
- **回滚后老方法表 11-02 陈旧**：回滚即评估是否重训（`run_mainline_retrain.py`）或明确接受陈旧（G2 会劣化）。
- **再入新方法条件**：重训完成 + 法定回放 PASS + 重启。
- **报警应答责任/时限**：谁看 `[ALARM]`、多久内响应、升级路径（试运行期=用户/现场）。
- **回滚演练**：试运行前在演练环境跑一次 `DSS_PLAN_ANCHOR_ENABLED=0`，验证老方法路径与表陈旧影响。

### 运维闭环补齐
- **版本冻结/变更控制**：试运行中若改代码或重训学表，前后指标不可比，须登记（`learn_version_log.md`/CHANGELOG）并重新起算。
- **试运行起止 + run_tag 记录**：起止日期、tag、代码版本（git sha）、配置快照（`.env` 脱敏副本）。
- **数据保留 + 转正式步骤**：快照只读保留、报告归档、关账后更新 docs/24/BM/CHANGELOG、解除试运行 tag。
- **周报/月报读者与节奏**：产出物给谁、哪次会议看。
- **时钟同步**：部署检查单加 w32time/NTP 校时（wall_clock + 5min 网格 + 班次边界全依赖机器时钟，04 容差仅 ±3min）。
- **DB 连接健壮性**：主循环无断线重连，DB 断→异常→进程退出→崩溃由下一轮轮询检测（≤ `DSS_PLAN_POLL_SEC`，缺省 300s）后自动拉起（含启动约 30s）；DB 断流影响窗 ≈5~6min，期间由 B3 STALE 冻结兜底；若要 30s 级恢复需下调 POLL_SEC 并评估轮询开销。（SOP 写明“重启即重跑 bootstrap 属正常”。）
- **快照保留**：~288 帧/天，试运行 5 天 ~1440 JSON，只读保留、结束后按目录归档。

## 5. 一键部署闭合
- **在线路径一键**：`01_boot_online.py` + Task Scheduler 开机任务（run whether user logged on or not + 失败重启）。
- **运维闭环靠调度**：8h 周报（周度）、p5 月度、收账（每日/按需）挂 Task Scheduler。
- **run_forever.ps1 保留**为手动兜底（交互窗口，docs/24 §4.1 原型）。

## 6. 落地顺序
1. **工作项1**（L0 方案 A + L5 影子口径 + L8 降噪 + N8 fail-safe）——最大硬缺口。
2. **工作项2**（L6 守护重启 + 冲突告警 + 原子写 SOP + 部署检查单 KW47）。
3. **工作项3 + 治理**（L7 隔离配置 + L4 周报/横幅 + L1 退出标准 + L3 owner + L2 runbook + 运维闭环）。
4. **一键闭合**（Task Scheduler 开机任务 + 调度）。
5. **回滚演练**（试运行前）。

## 7. 红线
- DB 只读（SELECT），学表覆盖须批准 + version_lock + learn_version_log；冻结基线 md5 `0e9844477727bad79b9925f250658427` 不动。
- 零新第三方依赖（logging/psycopg2/PowerShell/Task Scheduler 全标准库/原生）。
- 试运行 G2 证据走 04 收账，对外 G2 仍以法定回放为准。
