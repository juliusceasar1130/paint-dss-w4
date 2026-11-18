# 试运行治理与收账 SOP（工单B 工作项3，2026-11-14）

> 来源：`output/工单B-生产试运行部署方案v2.1_20261114.md` §3-§4（L1+L2+L4+L7+运维闭环）。
> 性质：运维/治理 SOP（代码交付见 `09_eight_hour_weekly_report.py`、`08_p5_freshness_check.py`、`01_boot_daemon.py`）。
> 拍板人：用户。记录位置：本文件 + BM 线程笔记 + CHANGELOG。

## 1. L7 试运行隔离配置（闭合 N7）

- `DSS_RUN_TAG=trial-w6`（**显式设置**，否则每次重启新建目录 `-rN` 递增，收账要拼多目录）。
- `DSS_SNAPSHOT_DIR` 指向试运行目录（缺省 `output/snapshots`，试运行建议 `output/snapshots-trial-w6`）。
- **收账**：`04_m5_acceptance.py --snap-dir <dir> --dates …`（逐班门判）。
- **巡检引用**：`docs/24` §5 + **§6**（预期 STALE 停产 vs 真 STALE 区分）。
- **试运行 G2 证据只走 04 收账，不等于法定对外结论**：法定 G2 唯一来源仍是 `replay_m5_w5.py`（`docs/replay_registry.md`）。试运行结论引用 04 报告，对外 G2 仍以法定回放为准。

## 2. L1 退出标准（量化，闭合 N5）

- **退出标准**：逐班 `|Δ|≤10%` **全 PASS**（STALE/休日剔门，即法定门口径 = 100% PASS，非"率"）+ **2 周观察延展**。
- **与 M6 5 天收账关系**：试运行 = M6 5 天法定收账（D5，04 逐班门判）+ 观察延展至 2 周后转正式。
- **STALE 按生产日判**：退出标准"无持续 STALE"必须按生产日判定，周末停产不算失败。
- **p5 日报替代**：5-14 天试运行窗内月度检查可能不触发，日报挂"当日 p5 vs M28 偏离"（`08_p5_freshness_check.py` 已能算）替代。
- **试运行起止/拍板人/记录**：起止日期、拍板人=用户、记录进 BM 线程笔记 + CHANGELOG。

## 3. L2 报警→回滚联动 runbook（闭合）

### 联动表（哪类报警 → 观察/回滚 → 谁拍板 → 回滚步骤）

| 报警 | 含义 | 动作 | 拍板人（试运行期） | 回滚步骤 |
|:--|:--|:--|:--|:--|
| `[ALARM] F1回退` | plan-anchor 回退（无计划/计划不可靠） | 观察（回退臂自动接管，逐车二值和） | 用户/现场 | 无需回滚（回退臂已兜底）；持续回退 → 查计划文件（工作项2 守护报警） |
| `[ALARM] STALE数据断流` | 数据陈旧冻结（B3 熔断） | 观察（冻结告警 + 横幅） | 用户/现场 | **先跟车间确认是停产还是数据断**：确认停产→记时段、剔 G2、不修 ETL；确认非停产→数据恢复后自动解除，持续断流才查 ETL/数据源 |
| `[ALARM] 8h门触发` | 8h 门控下调（影子，待班末核对） | 观察（班末 actual 核实是否误触发） | 用户/现场 | 误触发率高 → 进 8h 周报（`09_eight_hour_weekly_report.py`）调阈值 |
| `[ALARM] plan_gap计划量缺失` | 生产日排班但计划量=0 | 补计划量（工作项2 守护报警） | 用户/现场 | 补计划文件 → 守护重启生效 |
| `[ALARM] p5_drift` | p5 月度漂移 >5% | 知悉（不重训、不改窗） | 用户/现场 | 持续漂移 → 评估产线节奏变化 |

### 回滚命令（新方法 → 老方法）
```
DSS_PLAN_ANCHOR_ENABLED=0   # .env 改 + 重启（守护自动重启或手动）
```
- **回滚后验证**：看 `plan_source` 消失（不再出现 `plan_anchor`/`plan_anchor_gated`）/ 日志走老方法路径（逐车 rem 计数）。
- **回滚后老方法表 11-02 陈旧**：回滚即评估是否重训（`run_mainline_retrain.py`，F3 审批闸）或明确接受陈旧（G2 会劣化）。
- **再入新方法条件**：重训完成 + 法定回放 PASS + 重启。

### 报警应答责任/时限（试运行期）
- 谁看 `[ALARM]`：用户/现场（读 `logs/dss_online.log`）。
- 响应时限：当日班内（F1/STALE 影响当班预测）；8h/plan_gap/p5_drift 可次日。
- 升级路径：用户 → 现场负责人。

### 回滚演练（试运行前必做）
- 在演练环境跑一次 `DSS_PLAN_ANCHOR_ENABLED=0`，验证老方法路径与表陈旧影响。
- 确认回退臂/老方法路径正常、G2 劣化幅度可接受。

## 4. 运维闭环补齐

- **版本冻结/变更控制**：试运行中若改代码或重训学表，前后指标不可比，须登记（`docs/learn_version_log.md`/CHANGELOG）并重新起算。
- **试运行起止 + run_tag 记录**：起止日期、tag（`trial-w6`）、代码版本（git sha）、配置快照（`.env` 脱敏副本）。
- **数据保留 + 转正式步骤**：快照只读保留、报告归档、关账后更新 `docs/24`/BM/CHANGELOG、解除试运行 tag（`DSS_RUN_TAG` 清空或改正式值）。
- **周报/月报读者与节奏**：8h 周报（周度，每周一 08:00 报上一完整 ISO 周，Task Scheduler）、p5 月度（月度，Task Scheduler）、收账（每日/按需）——产出物给用户/现场，试运行评审会看。
  - **P2-4 修复**：试运行 14 天内 **08 每日跑一次**（当日 p5 vs M28，日频替代，防月度检查不触发整窗无人看），转正式后恢复月度。
- **时钟同步**：部署检查单加 `w32time/NTP` 校时（wall_clock + 5min 网格 + 班次边界全依赖机器时钟，`04` 容差仅 ±3min）。
- **DB 连接健壮性**：主循环无断线重连，DB 断→异常→进程退出→**崩溃由下一轮轮询检测（≤ `DSS_PLAN_POLL_SEC`，缺省 300s）后自动拉起（含启动约 30s）**（P2-3 修复：非“守护 30s 拉起”）；DB 断流影响窗 ≈5~6min，期间由 B3 STALE 冻结兜底；若要 30s 级恢复需下调 POLL_SEC 并评估轮询开销。SOP 写明“重启即重跑 bootstrap 属正常”。
- **快照保留**：~288 帧/天，试运行 5 天 ~1440 JSON，只读保留、结束后按目录归档。

## 5. 一键部署闭合（Task Scheduler）

- **在线路径一键**：`01_boot_daemon.py`（守护 01_boot_online.py）+ Task Scheduler 开机任务（run whether user logged on or not + 失败重启）。
- **部署脚本**：`deploy/setup_task_scheduler.ps1`（幂等：构造 Action/Settings/Principal + `New-ScheduledTask` → `Register-ScheduledTask -Force` 覆盖；正式分支另注销遗留 `DSS.P5Daily`）。
  - 管理员 PowerShell 运行：
    ```
    powershell -ExecutionPolicy Bypass -File deploy\setup_task_scheduler.ps1            # 正式（开机守护 + 周度 8h 周报）
    powershell -ExecutionPolicy Bypass -File deploy\setup_task_scheduler.ps1 -TrialMode # 试运行期（加 p5 日跑）
    powershell -ExecutionPolicy Bypass -File deploy\setup_task_scheduler.ps1 -DryRun    # 干跑（只打印不注册）
    ```
  - 注册：`DSS.Daemon`（开机，**S4U** 无密码 session 0，失败重启 3 次，无执行时限，Start in=仓库根）、
    `DSS.EightHourWeekly`（每周一 08:00 报上一完整 ISO 周，执行时限 1h）、`DSS.P5Daily`（试运行期每日 07:00，时限 30min）。
  - 脚本注册后自动 `Start-ScheduledTask DSS.Daemon`（先判 State≠Running）；校验输出含 LogonType/StartBoundary。
  - 动作 = `conda run --no-capture-output -n paint-dss python -u <脚本>`（PITFALLS P01：环境解释器直调
    psycopg2 可能崩，用 conda run 最稳）；`-CondaExe`/`-RepoRoot` 可改路径；路径校验失败非干跑 throw。
  - 校验：`Get-ScheduledTask -TaskName 'DSS.*'`；注销：`Unregister-ScheduledTask -TaskName 'DSS.Daemon' -Confirm:$false`。

### 转正式：注销 P5Daily + 月度 p5（P1-4）
- 正式分支（不带 `-TrialMode`）自动注销遗留 `DSS.P5Daily`。
- **月度 p5**（`New-ScheduledTaskTrigger` 无 Monthly 参数，用 schtasks；**B1 修复：`/tr` 内 `cmd /c cd /d <仓库根> &&` 补 WorkingDirectory**，08 依赖 cwd=仓库根）：
  ```
  schtasks /create /tn "DSS.P5Monthly" /f /tr "cmd /c cd /d F:\000_dev\Python\workplace\paint-dss-w5-3 && D:\000_software_install\miniconda3\Scripts\conda.exe run --no-capture-output -n paint-dss python -u spike_w3\08_p5_freshness_check.py" /sc MONTHLY /d 1 /st 07:00 /ru "<域>\<用户>"
  ```
  - **R3：`/ru` 不带 `/rp` 会提示输运行密码**（存储密码运行，LogonType=Password，非 S4U）；无密码 S4U 改用 PowerShell `New-ScheduledTaskPrincipal -LogonType S4U` 注册（月触发用 XML/`Set-ScheduledTask`）。
  - **时限/重启差异（P2 注）**：schtasks 月任务用默认设置（Stop Task If Runs 72:0、无 RestartCount、无电池策略），与 P5Daily 的 PT30M/Restart3 不同——对每月一次、<30min 完成的短跑可接受（不会常驻挂起）；若需严格时限用 `Set-ScheduledTask` 补。
  - 校验：`Get-ScheduledTask -TaskName 'DSS.P5*'`；**目录校验**：`(Get-ScheduledTask -TaskName 'DSS.P5Monthly').Actions[0].Arguments` 含 `cd /d <仓库根>`（schtasks 无 Start in，WorkingDirectory 恒空，核 Arguments 而非 WorkingDirectory）；**实跑校验**：月跑后 `LastTaskResult=0` + `logs/p5_freshness_YYYYMM.log` 有内容。

### 部署演练前必做（claude 复审 §7）
1. **BOM 机验**：`[System.IO.File]::ReadAllBytes('deploy\setup_task_scheduler.ps1')[0..2]` → 应为 `239,187,191`（EF BB BF）；
   否则 `[IO.File]::WriteAllText($p,(Get-Content -Raw $p),[Text.UTF8Encoding]::new($true))` 重存后重跑干跑。
2. **参数机验**：`Get-Command New-ScheduledTaskSettingsSet -Syntax` / `Get-Command New-ScheduledTaskPrincipal -Syntax`
   → 确认 `-DisallowStartIfOnBatteries` 不存在、`-LogonType` 枚举含 S4U。
3. **登录权**：S4U 依赖“Log on as a batch job”（SeBatchLogonRight）——`whoami /priv` 只显 token privileges、**不显 logon rights**（本机机验 + MS 文档），会假阴/假阳；正确核对走 Local Security Policy（`secpol.msc` → Local Policies → User Rights Assignment → “Log on as a batch job”）看账号是否在内，或直接 `Start-ScheduledTask` 后看 `LastTaskResult`（0=成功）。`whoami` 确认账号。
4. **干跑看真实字段**：`-DryRun` 打印 Execute/Arguments/LogonType/RestartCount/ExecutionTimeLimit/Trigger.StartBoundary/DaysOfWeek，
   第二人核对 Daemon=AtStartup/S4U/Restart3/无时限、Weekly=Monday 08:00、P5Daily=Daily 07:00。
5. **实跑后**：`Get-ScheduledTask DSS.Daemon` 核对 State=Running、Principal.LogonType=S4U；`Get-ScheduledTaskInfo` 核对 LastTaskResult。
6. **以任务身份验证**：DB 回环连接、`conda run` 解析、`logs/dss_online.log` 有帧、快照目录增长。
7. **故障演练**：结束守护进程 → 观察 1min 内重启；验证 3 次耗尽后的运维发现路径（LastTaskResult 告警）。
- **运维闭环靠调度**：8h 周报（周度 `09_eight_hour_weekly_report.py`，每周一 08:00 报上一周）、p5（试运行期 `08_p5_freshness_check.py` 日跑、转正式后月跑）、收账（每日/按需 `04_m5_acceptance.py`）挂 Task Scheduler。
- **P2-1 修复（Task Scheduler 动作钉死，与 README 守护检查单同款）**：08/09 的调度动作必须用
  `conda run --no-capture-output -n paint-dss python -u spike_w3/08_p5_freshness_check.py`（或 09 同理），
  或环境解释器 + `PYTHONIOENCODING=utf-8 PYTHONUTF8=1`——否则“无论用户是否登录”启动时 stdout 无控制台
  （sys.stdout=None 或 GBK 编码），08 的「✓ 正常」非 GBK 字符会在第一处「✓」前崩溃、日志只留半截。
- **run_forever.ps1 手动兜底**：`deploy/run_forever.ps1`（交互窗口，前台跑守护 + 退出 30s 拉起 + conda run 纪律 + PYTHONIOENCODING=utf-8；`docs/24` §4.1 原型已落地为可执行脚本，非仅内联命令）。
