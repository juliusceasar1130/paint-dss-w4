# 工单B 一键部署闭合复审（claudecode）

> 复审对象：`deploy/setup_task_scheduler.ps1`（UTF-8 BOM）、`docs/试运行治理与收账SOP.md` §5
> 设计基准：`output/工单B-生产试运行部署方案v2.1_20261114.md` §5
> 关联只读：`spike_w3/01_boot_daemon.py`、`spike_w3/09_eight_hour_weekly_report.py`、`spike_w3/08_p5_freshness_check.py`
> 前序：`output/工单B-一键部署闭合复审_claude_20261114.md`、`...修复复验_claude_...`、`...修复复验2_claude_...`、`...修复复验3_claude_...`
> 日期：2026-11-14（复审启动；第二次 `-File` 干跑跨零点至 2026-11-15，见 §5）｜角色：复审（claudecode）｜性质：最终独立复审（只读）

## 0. 结论摘要

**裁定：需再修。**

| 级别 | 项 | 一句话 |
|:--|:--|:--|
| **P1（唯一阻塞）** | `-TaskObject` 参数不存在 | `script:112` 使用 `Register-ScheduledTask -TaskObject $Task`；本机/PS 5.1 `Register-ScheduledTask` **没有** `-TaskObject`，正确参数是 `-InputObject`。非干跑路径在第一个任务 `DSS.Daemon` 注册处即抛 `ParameterBindingException`，三任务一个也注册不上；两条干跑在 `script:108` `return`，永远执行不到 `:112`——"干跑通过"再次掩盖了注册路径的硬错误。 |
| P2 | 注册/注销/部署完成无结果断言 | `:112-113`、`:143-145`、`:176-181` 无条件打印"已注册/已注销/部署完成"；无 `-ErrorAction Stop`/try-catch/`$?`，注册失败（权限/S4U）时可能假成功。 |
| P2 | SOP 演练第 3 步用错命令 | `SOP:94` 用 `whoami /priv` 确认 `SeBatchLogonRight`；该命令只显示 token privileges，**不显示 logon rights**（本机机验 + Microsoft 文档），演练会得假阴性/假阳性。 |
| P2 | 干跑无法证明 `Daemon=AtStartup` | `script:104-105` 只打印 `StartBoundary/DaysOfWeek`；AtStartup 两者均为空，干跑输出没有任何 `AtStartup` 标识；`MSFT_TaskBootTrigger` 类名未打印，SOP:95-96 的第二人核对项不可执行。 |
| P2 | 月度 p5 未继承 30min 时限等设置 | `script:140`/`SOP:84-86` 用 schtasks 建月任务，未设执行时限/重启/电池策略；schtasks 默认 `Stop Task If Runs X Hours and X Mins: 72:0`，而 P5Daily 干跑为 `PT30M`。 |
| P2 | `run_forever.ps1` 实际不存在 | `SOP:105` 写"保留为手动兜底（交互窗口，docs/24 §4.1 原型）"，但仓库只有 `deploy/setup_task_scheduler.ps1` 与 `scratch/_kill_g1.ps1`；docs/24 §4.1 是内联循环，且 `cd /d` 在 PowerShell 无效、直调解释器与 PITFALLS P01 冲突。 |
| P2 | 09 周报末尾 `print` 未保护（前轮 P2-4 残留） | `09:129-131` 先写 MD 再直接 `print`；S4U 无控制台形态下可能 `sys.stdout=None`/GBK 编码，抛异常 → 任务 exit≠0 → RestartCount 3 重跑。08 已有 `_Tee` 保护，09 未做。 |
| P3 | 04 收账挂调度文案、`-Syntax` 枚举、预检范围、模式回滚、1min 歧义、空格边界 | 见 §3.2；均为文档/硬化项，不单独阻塞。 |

两条授权干跑均成功返回 0，`BOM=EF BB BF`，Parser `PARSE_OK`；P1-1（S4U）/P1-2（电池互斥）/P1-4（注销+月度）/P1-5（先构造后注册的**顺序**）已落地，P1-3 的注册后启动代码在位但被 P1 阻塞不可达、P1-5 的 Register 行本身错误（P1）。P1 说明**注册路径从未被干跑覆盖**，与第一轮复审 §0 的警告完全同型。

## 1. 方法与证据边界

- **机跑两条任务书原文干跑**（均不注册）：
  - `powershell -ExecutionPolicy Bypass -File deploy/setup_task_scheduler.ps1 -RepoRoot "F:\000_dev\Python\workplace\paint-dss-w5-3" -TrialMode -DryRun`
  - `powershell -ExecutionPolicy Bypass -File deploy/setup_task_scheduler.ps1 -RepoRoot "F:\000_dev\Python\workplace\paint-dss-w5-3" -DryRun`
  - 另用 `[Console]::OutputEncoding=UTF8` 包装同一脚本重跑以取可读中文；参数、脚本未改。原始输出留 `scratch/deploy_reaudit_dryrun_*.txt`。
- **机验**：
  - `python -c "open(...).read(3)"` → `efbbbf [239,187,191]`。
  - `[System.Management.Automation.Language.Parser]::ParseFile(...)` → `PARSE_OK`。
  - `Get-Command Register-ScheduledTask -Syntax` / `.Parameters.Keys` / 模块目录 `Select-String TaskObject`。
  - `Get-Command New-ScheduledTaskSettingsSet/Principal -Syntax`；`LogonType` 枚举名；`New-ScheduledTaskTrigger -AtStartup/-Weekly/-Daily` 的 CimClass 名；`DaysOfWeek` 名字→位掩码映射。
  - `whoami /priv`；Microsoft Learn `whoami` 与 "Log on as a batch job" 文档。
  - `.scratch/replay_m5_w5.json` md5 = `0e9844477727bad79b9925f250658427`（未改动）。
- **未做**：未实际注册/启动/注销任何 Task Scheduler 任务；未重跑法定回放；未写冻结基线。本会话 `Elevated: False`，故未做 `secedit /export`（whoami 机验已足够，见 R2）。
- 被审文件全程只读；本会话写入仅为报告与本目录 `scratch/` 取证文件。

## 2. 阻塞项 P1（必改）：`Register-ScheduledTask -TaskObject` 参数不存在

### 2.1 位置与现状

`deploy/setup_task_scheduler.ps1:112`：

```powershell
    Register-ScheduledTask -TaskName $Name -TaskObject $Task -Force | Out-Null
```

`$Task = New-ScheduledTask -Action ... -Trigger ... -Settings ... -Principal ... -Description ...`（`script:92-93`）。干跑块 `script:95-108` 打印字段后 `return`，因此 `:112` 在两条干跑中**不可达**。

### 2.2 证据（本机 PS 5.1，Windows 11）

1. `(Get-Command Register-ScheduledTask).Parameters`：
   ```
   TaskObject=False
   InputObject=True
   ```
   参数表里没有 `TaskObject`；`InputObject` 存在。
2. `Get-Command Register-ScheduledTask -Syntax` 的 Object 参数集：
   ```
   Register-ScheduledTask [[-TaskName] <string>] [[-TaskPath] <string>] [-InputObject] <CimInstance#MSFT_ScheduledTask> [[-User] <string>] [[-Password] <string>] [-Force] ...
   ```
3. ScheduledTasks 模块目录递归 `Select-String -Pattern 'TaskObject'` → **0 命中**（模块版本 1.0.0.0）。
4. Microsoft Learn `Register-ScheduledTask` 页面参数只有 `InputObject`，无 `TaskObject`。
5. `New-ScheduledTask` 返回对象 `CimClass.CimClassName = MSFT_ScheduledTask`，与 `-InputObject` 的类型 `CimInstance#MSFT_ScheduledTask` 匹配。
6. `Register-ScheduledTask` 没有 `-WhatIf` 参数（`-Syntax` 未列），因此无法用 `-WhatIf` 做无副作用绑定验证；本审计按红线未调用任何 `Register`。

### 2.3 影响

- 非干跑路径第一个调用 `Register-DssTask -Name DSS.Daemon` 在参数绑定阶段即抛
  `ParameterBindingException: A parameter cannot be found that matches parameter name 'TaskObject'`；
  尚未接触 Task Scheduler，**0 个任务注册**，脚本非 0 退出。
- 后续 `DSS.EightHourWeekly`、`DSS.P5Daily`、正式分支注销/月度提示、`Start-ScheduledTask` 全部不可达。
- 这不是"降级"而是"一键部署完全不可用"；复验3 的"通过"只覆盖 R6/静态差异，且其报告明确"本会话无 shell/PowerShell、未跑非干跑路径"，注册路径从未被任何一轮实跑。

### 2.4 正确值

```powershell
    Register-ScheduledTask -TaskName $Name -InputObject $Task -Force | Out-Null
```

- `-TaskName` 与 `-InputObject` 同属 Object 参数集，`-Force` 也在该集；`$Task` 内的 S4U Principal 随对象注册，无需 `-User/-Password`。
- 修复后**必须**在管理员部署演练中实跑非干跑路径（本审计红线不能代跑）；干跑仍只验证对象字段，不验证 Register 绑定，不能作为注册成功的证据。

## 3. 残留 / 新坑

### 3.1 P2（建议与 P1 同批修或在部署演练前处理）

#### R1 注册/注销/部署完成无结果断言（新发现）

- **位置**：`script:112-113`（Register 后无条件 `Write-Host "已注册..."`）、`:141-145`（Unregister 后无条件 `Write-Host "已注销..."`）、`:172-181`（无条件 `Write-Host "部署完成..."` + 仅打印表）。
- **现状**：全文件无 `$ErrorActionPreference`、`-ErrorAction Stop`、`try/catch`、`$?` 或 `exit 1`（Grep 仅命中 `-ErrorAction SilentlyContinue`）。最终表用 `Get-ScheduledTask ... -ErrorAction SilentlyContinue`，不校验三任务是否存在/字段是否正确。
- **正确值**：脚本顶部 `$ErrorActionPreference='Stop'`（或对 Register/Unregister/Start 逐个加 `-ErrorAction Stop`）+ `try/catch` + 注册后断言 `Get-ScheduledTask -TaskName $Name` 非空且关键字段匹配；Unregister 后断言任务不存在再打印；失败 `throw`/`exit 1`。非干跑加管理员预检（`WindowsPrincipal.IsInRole(Administrator)`；不要用 `#Requires -RunAsAdministrator`，否则非管理员干跑被一起禁掉）。
- **证据/理由**：P1 的参数绑定错误是 terminating，当前会响；但修复为 `-InputObject` 后，`Register-ScheduledTask` 的权限/S4U/CIM 运行期错误按 PowerShell 默认 `Continue` 可能是 non-terminating，脚本会继续打印"已注册/部署完成"并退出 0。现在没有任何机器可判的成功断言，最终表只是人眼看。

#### R2 SOP 演练第 3 步命令错误：`whoami /priv` 不能确认 `SeBatchLogonRight`（新发现）

- **位置**：`docs/试运行治理与收账SOP.md:94`：
  ```
  3. **登录权**：`whoami /priv` → 确认 `SeBatchLogonRight`（S4U 依赖）；`whoami` 确认账号。
  ```
- **证据**：本机 `whoami /priv` 只列 `SeShutdownPrivilege / SeChangeNotifyPrivilege / SeUndockPrivilege / SeIncreaseWorkingSetPrivilege / SeTimeZonePrivilege`，**没有** `SeBatchLogonRight`；Microsoft Learn `whoami` 文档说 `/priv` 显示 "security privileges"，`/all` 显示 "privileges, and groups"；"Log on as a batch job" 文档明确 `SeBatchLogonRight` 是 **user right**，且 "Task Scheduler automatically grants this right when a user schedules a task"。
- **正确值**（管理员）：
  ```powershell
  secedit /export /cfg "$env:TEMP\secpol.cfg" | Out-Null
  Select-String -Path "$env:TEMP\secpol.cfg" -Pattern 'SeBatchLogonRight'
  ```
  或 `secpol.msc` → Local Policies → User Rights Assignment → "Log on as a batch job"；并注明 Task Scheduler 注册通常自动授予、`Deny log on as a batch job` 可覆盖。
- **影响**：演练前检查可能给出假阴性（误以为缺权）或假阳性（以为已验证）；不直接阻塞脚本，但使"部署演练必做"清单失真。

#### R3 干跑无法证明 `Daemon=AtStartup`；Weekly 需解码 UTC/位掩码（新发现；附前轮证据勘误）

- **位置**：`script:104-105`（只打印 `StartBoundary`/`DaysOfWeek`）；`SOP:95-96`（要求第二人核对 `Daemon=AtStartup/S4U/Restart3/无时限、Weekly=Monday 08:00、P5Daily=Daily 07:00`）。
- **现状与证据**：干跑 Daemon 的两字段均为空：
  ```
  Trigger StartBoundary:    DaysOfWeek:
  ```
  无法从输出判断是 AtStartup、Daily 还是空触发器。机验 `New-ScheduledTaskTrigger` 的 `CimClass.CimClassName`：
  ```
  AtStartup: MSFT_TaskBootTrigger
  Weekly   : MSFT_TaskWeeklyTrigger
  Daily    : MSFT_TaskDailyTrigger
  ```
  `SOP:95-96` 的核对项因此不可执行。
- **附：Weekly 的日期/位掩码**。干跑 `StartBoundary=2026-11-14T00:00:00Z`、`DaysOfWeek=2`；本机 `China Standard Time`（UTC+8），**2026-11-14 是周六**（Python `strftime('%A')=Saturday`，ISO week 46），`00:00Z = 本地周六 08:00`；`DaysOfWeek` 映射机验为 `Sunday=1, Monday=2, ..., Saturday=64`，故 `2=Monday`，首次运行是 **2026-11-16（周一）08:00**。前轮复验2 §3.2 的 "本地 11-14 周一 08:00" 是事实错误（不影响脚本逻辑，但会误导第二人核对）。第二次 `-File` 干跑跨零点后 `StartBoundary` 变为 `2026-11-15T00:00:00Z`（本地周日 08:00），`DaysOfWeek` 仍为 `2`——这正说明该字段是"今天 08:00 + 周一重复"，不是"本周一"。
- **正确值**：干跑块增打印 `$t0.CimClass.CimClassName`（或 `$t0.PSObject.TypeNames`），并把 `DaysOfWeek` 位掩码映射为名称、把 `StartBoundary` 转成本地时间打印；SOP 第二人核对项改为按类名 + 本地时间 + `DaysOfWeek` 名称核对，不再要求从空字段推断 AtStartup。

#### R4 月度 p5 由 schtasks 创建，未继承 30min 执行时限/重启/电池策略（新发现）

- **位置**：`script:140` `$monthlyCmd`；`SOP:84-86`。
- **现状**：P5Daily 由 PowerShell 注册，干跑 `ExecutionTimeLimit: PT30M`、`RestartCount: 3/PT1M`、允许电池；月度 p5 命令只有 `schtasks /create ... /sc MONTHLY /d 1 /st 07:00`，没有任何 settings。
- **证据**：Microsoft Learn `schtasks /create` 的 `/v` 输出示例明确默认 `Stop Task If Runs X Hours and X Mins: 72:0`；`/rl` 默认 `Limited`（已确认），但执行时限/重启/电池策略由 Task Scheduler 默认决定。SOP:86 只说明了 `/ru` 无 `/rp` 的 `LogonType=Password` 语义，没有说明这些差异。
- **正确值**：保留 schtasks 时，创建后追加
  ```powershell
  Set-ScheduledTask -TaskName 'DSS.P5Monthly' -Settings (
      New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
        -StartWhenAvailable -ExecutionTimeLimit (New-TimeSpan -Minutes 30) `
        -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1))
  ```
  （或直接改用 XML/PowerShell 注册月触发，复用与 P5Daily 相同的 Settings/S4U）；并在 SOP 里核对 `Get-ScheduledTask 'DSS.P5Monthly'` 的 Settings 与 `LastTaskResult`。
- **影响**：月度 p5 若 DB 查询挂起，默认可跑 72h（P5Daily 是 30min）；电池/重启语义也与试运行期日跑不一致。不是正常路径阻塞，但属"转正式"闭合缺口。

#### R5 `run_forever.ps1` 实际不存在，SOP "保留" 及 docs/24 原型会误导（前轮 P2-3 残留，任务书 §6 点名）

- **位置**：`SOP:105`：
  ```
  - **run_forever.ps1 保留**为手动兜底（交互窗口，`docs/24` §4.1 原型）。
  ```
- **证据**：`find . -name '*.ps1'` → 仅 `./deploy/setup_task_scheduler.ps1`、`./scratch/_kill_g1.ps1`；无 `run_forever.ps1`。`docs/24:198-201` 的内联原型：
  ```
  cd /d D:\dss
  ...
  while ($true) { cmd /c "D:\dss\env\python.exe -u spike_w3\01_boot_online.py > ..." ; Start-Sleep 30 }
  ```
  - `cd /d` 是 cmd 语法，在 PowerShell 下 `Set-Location` 不接受 `/d`；
  - `D:\dss\env\python.exe` 直调解释器与 PITFALLS P01 的 `conda run` 纪律冲突；
  - 硬编码 `D:\dss` 不是本仓库路径；
  - 它跑 `01_boot_online.py`，不是本轮新增的 `01_boot_daemon.py`（后者才有 plan 变更/崩溃重启逻辑）。
- **正确值（二选一）**：
  1. 交付 `deploy/run_forever.ps1`：`while ($true) { conda run --no-capture-output -n paint-dss python -u spike_w3\01_boot_daemon.py >> logs\dss_forever.log 2>&1; Start-Sleep 30 }`（并用 `Set-Location` 切仓库根）；
  2. 或把 SOP 改为"无独立 run_forever.ps1；手动兜底按 docs/24 §4.1 的内联循环，但需把 `cd /d` 改为 `Set-Location`、直调解释器改为 `conda run`，并改跑 `01_boot_daemon.py`"。
- **影响**：部署人按 SOP 找不到文件；按 docs/24 照抄会失败或违反 P01。旁路不影响 Task Scheduler 主路径，但"保留"是虚假陈述。

#### R6 09 周报末尾 `print` 未保护（前轮 P2-4 残留）

- **位置**：`spike_w3/09_eight_hour_weekly_report.py:129-131`：
  ```python
  out.write_text(md, encoding="utf-8")
  print(f"[8h周报] 已评估班=... → {out}")
  ```
- **现状**：08 已用 `_Tee` 把 stdout 写包在 try/except（`08:34-45`），09 没有。Task Scheduler S4U 无控制台时 `sys.stdout` 可能为 `None` 或 GBK 编码；`print` 可能在 MD 已写后抛异常，任务 exit≠0 → RestartCount 3 重跑（同内容重复覆盖），`LastTaskResult` 非 0。
- **正确值**：把 09 末尾 `print` 包进 `try/except Exception: pass`（或复用 08 的 `_Tee`/安全 print）；或在调度动作里把 stdout/stderr 重定向到日志。SOP:101-104 目前只拿 08 的「✓」举例，实际上 08 已自愈、09 才是未保护的那个，建议同步改文案。
- **影响**：周报文件仍会生成（`:129` 在 `:130` 前），但任务被判失败，与 SOP 第 5 步"LastTaskResult=0"验收冲突；需部署演练以任务身份实跑确认。

### 3.2 P3（文档/硬化；不单独阻塞）

| ID | 位置 | 现状 | 正确值 / 证据 |
|:--|:--|:--|:--|
| P3-1 | `SOP:100` | "收账（每日/按需 `04_m5_acceptance.py`）挂 Task Scheduler"；但 `deploy/setup_task_scheduler.ps1` 无 04 任务（Grep 0），SOP:11 又把它写成手动命令。 | 改为"收账按需手动执行（§1），不注册任务"，或新增 04 任务并给出 `--snap-dir/--dates` 策略。前轮 P3-1 残留。 |
| P3-2 | `SOP:92-93` | `Get-Command New-ScheduledTaskPrincipal -Syntax` → "确认 `-LogonType` 枚举含 S4U"；实际 `-Syntax` 只显示 `<LogonTypeEnum>`，看不到枚举值。 | 用 `[Enum]::GetNames((Get-Command New-ScheduledTaskPrincipal).Parameters['LogonType'].ParameterType)`；本机结果含 `S4U`。第一半句"`-DisallowStartIfOnBatteries` 不存在"与机验一致（本机 PS 5.1 确无该参数）。 |
| P3-3 | `script:64-67` | 路径预检只查 `spike_w3\01_boot_daemon.py`，不查 09/08；部分 checkout 时会把指向不存在脚本的周报/p5 任务注册上去。 | 对三个脚本路径统一循环校验（并建议把 `.env` 存在性一并纳入）。 |
| P3-4 | `script:129-134` | `-TrialMode` 分支只注册 P5Daily，不清理已存在的 P5Monthly；正式→试运行回退时两者并存，p5 会日跑+月跑重复。 | 在 `-TrialMode` 分支声明式注销 `DSS.P5Monthly`（若存在），或明确写出"trial→formal 单向，不支持回退"。观察项。 |
| P3-5 | `SOP:99` | "结束守护进程 → 观察 1min 内重启"；若结束的是 `01_boot_online.py`，外层 `01_boot_daemon.py` 每 `DSS_PLAN_POLL_SEC`（缺省 300s，`01_boot_daemon.py:47`）才检测；1min 只适用于结束 `01_boot_daemon.py` 后 Task Scheduler 的 RestartCount。 | 区分两个演练目标：结束外层守护 → Task Scheduler 1min 重启；结束主循环子进程 → ≤300s 守护拉起。 |
| P3-6 | `script:23`、`SOP:67` | 注释/SOP 说管理员运行，但脚本无管理员预检；非管理员实跑会失败（修复 P1 后可能 non-terminating）。 | 非干跑前检查 `WindowsPrincipal.IsInRole(Administrator)`；干跑可保留非管理员。 |
| P3-7 | `script:140`、`SOP:84` | `$monthlyCmd` 的 `cd /d $RepoRoot && "$CondaExe"` 未对含空格路径加保护；默认路径无空格，前轮 R7 未变。 | 路径不得含空格（SOP 注明），或改用 `Set-ScheduledTask -WorkingDirectory`/XML 方式。 |
| P3-8 | 前轮复验2 §3.2 | 把 2026-11-14 称为"周一"。实际为周六（Python `datetime.date(2026,11,14).strftime('%A')=Saturday`）；`StartBoundary 00:00Z` 是本地周六 08:00，`DaysOfWeek=2` 才是周一。 | 证据勘误，不影响脚本逻辑；R3 已展开。 |

## 4. 前三轮修复落地核对（差异）

| 前轮项 | 本轮结论 | 证据 |
|:--|:--|:--|
| P1-1 S4U + UserId 域限定 | **已落地** | 干跑 `LogonType: S4U   UserId: JULIUS-LAPTOP\julius`；`script:48,91` |
| P1-2 删除 `-DisallowStartIfOnBatteries` | **已落地** | `script:86-89` 仅 `-AllowStartIfOnBatteries -DontStopIfGoingOnBatteries`；本机 `New-ScheduledTaskSettingsSet -Syntax` 确无 `-DisallowStartIfOnBatteries` |
| P1-3 注册后 `Start-ScheduledTask` | **代码到位，但被 P1 阻塞不可达** | `script:164-170`；`Register` 在 `:112` 先失败 |
| P1-4 正式分支注销 P5Daily + 月度 p5 | **代码/文案到位；月度设置另有 R4** | `script:141-152`、`SOP:80-87`；干跑正式分支打印月度命令 |
| P1-5 先构造对象再注册 | **顺序到位；Register 行本身错误（P1）** | `script:83-93` 构造，`:112` 注册 |
| P2-1 干跑打印真实字段 | **大部分到位；AtStartup 类型缺失（R3）** | `script:97-107`；Daemon 两字段为空 |
| P2-2 路径校验失败非干跑 throw | **已落地** | `script:58-71` |
| P2-5 BOM | **已落地** | 首三字节 `efbbbf`（239,187,191） |
| P2-7 执行时限参数化 | **PowerShell 任务已落地；月度 p5 缺（R4）** | 干跑 `PT0S/PT1H/PT30M`；`script:140` 月度无 settings |
| B1 月度命令 `cmd /c cd /d` | **已落地** | `script:140`、`SOP:84`；干跑输出含 `cmd /c cd /d ... && ...` |
| R2 两分支打印月度命令 | **已落地** | `script:148,156` |
| R3 `/ru` 无 `/rp` 密码语义 | **已落地** | `script:149`、`SOP:86` |
| R4 SOP 幂等文案 | **已落地** | `SOP:66` 与 `script:83-112` 的构造→Register 一致（但 Register 参数错误） |
| R5 干跑退出码 0 注释 | **已落地** | `script:58` 与 `:68-71` 一致 |
| R6 月度校验改核 `Arguments` | **已落地** | `script:151,157`、`SOP:87`；旧 `WorkingDirectory 应` 断言 0 命中 |
| P2-3/P2-4/P3-1（run_forever/09 print/04 调度） | **未修** | 见 R5/R6/P3-1 |
| 路径空格边界（前轮 R7） | **未变** | 见 P3-7 |

## 5. 干跑证据（任务书授权）

### 5.1 `-TrialMode -DryRun`（三任务）

关键字段（UTF-8 控制台包装输出，`scratch/deploy_reaudit_dryrun_trial.txt`）：

```text
[干跑] 将注册 DSS.Daemon
         Execute : D:\000_software_install\miniconda3\Scripts\conda.exe
         Arguments: run --no-capture-output -n paint-dss python -u spike_w3\01_boot_daemon.py
         WorkingDirectory: F:\000_dev\Python\workplace\paint-dss-w5-3
         LogonType: S4U   UserId: JULIUS-LAPTOP\julius
         RestartCount: 3   RestartInterval: PT1M
         ExecutionTimeLimit: PT0S
         Trigger StartBoundary:    DaysOfWeek:
...
[干跑] 将注册 DSS.EightHourWeekly
         Arguments: ... spike_w3\09_eight_hour_weekly_report.py
         ExecutionTimeLimit: PT1H
         Trigger StartBoundary: 2026-11-14T00:00:00Z   DaysOfWeek: 2
...
[干跑] 将注册 DSS.P5Daily
         Arguments: ... spike_w3\08_p5_freshness_check.py
         ExecutionTimeLimit: PT30M
         Trigger StartBoundary: 2026-11-13T23:00:00Z   DaysOfWeek:
...
[干跑] 完成，未实际注册/启动。
```

### 5.2 正式分支 `-DryRun`

```text
[干跑] 正式分支：将注销遗留 DSS.P5Daily（若存在）+ 月度 p5 命令：
  schtasks /create /tn "DSS.P5Monthly" /f /tr "cmd /c cd /d F:\000_dev\Python\workplace\paint-dss-w5-3 && "D:\000_software_install\miniconda3\Scripts\conda.exe" run --no-capture-output -n paint-dss python -u spike_w3\08_p5_freshness_check.py" /sc MONTHLY /d 1 /st 07:00 /ru "JULIUS-LAPTOP\julius"
  校验目录：(Get-ScheduledTask -TaskName 'DSS.P5Monthly').Actions[0].Arguments 含 'cd /d F:\000_dev\Python\workplace\paint-dss-w5-3'
  实跑校验：月跑后 LastTaskResult=0 + logs/p5_freshness_YYYYMM.log 有内容
[干跑] 完成，未实际注册/启动。
```

### 5.3 证据边界说明

- 两条**任务书原文 `-File` 命令**均成功返回 0；原始控制台中文因 Git Bash 管道编码显示为 GBK 乱码（ASCII 字段一致），另用 `[Console]::OutputEncoding=UTF8` 包装同脚本重跑取可读输出，脚本/参数未改。
- 第一次干跑（11-14 周六）Weekly `StartBoundary=2026-11-14T00:00:00Z`；第二次 `-File` 干跑跨零点（11-15 周日）变为 `2026-11-15T00:00:00Z`，`DaysOfWeek=2` 不变。该字段是"当天 08:00 + 按 DaysOfWeek 重复"，不是"本周一"，见 R3。
- **两条干跑都不执行 `script:112`**（`:108 return`），因此不能证明注册成功；P1 正是该盲区。

## 6. 红线核对

| 项 | 结果 |
|:--|:--|
| 复审只读（被审文件/主 agent 产物不改） | **遵守**：script/SOP/09/08 未改；唯一写入为本报告与 `scratch/` 取证输出 |
| 不实际注册/启动/注销 Task Scheduler 任务 | **遵守**：只跑两条 `-DryRun` + 只读 `Get-Command`/对象构造/`whoami`；未调用 `Register-ScheduledTask`/`Start-ScheduledTask`/`Unregister-ScheduledTask` |
| 不重跑法定回放、不动冻结基线 | **遵守**：未运行回放；`.scratch/replay_m5_w5.json` md5 复核为 `0e9844477727bad79b9925f250658427`，与任务书一致 |
| 零新第三方依赖 | **遵守**：仅内置 PowerShell/Python/curl/文件工具 |
| 报告命名 | **遵守**：`output/工单B-一键部署闭合复审_claudecode_20261114.md`（任务书指定） |

## 7. 裁定与复审条件

**裁定：需再修。**

- **唯一阻塞 P1**：`deploy/setup_task_scheduler.ps1:112` 的 `-TaskObject` → `-InputObject`。这是一行修复；修复前非干跑路径 0 任务注册。
- **建议同批修（P2）**：R1 注册结果断言/`-ErrorAction Stop`、R2 SOP:94 改用 `secedit`/`secpol.msc`、R3 干跑打印 `CimClass`+本地时间（并修正 Weekly 的日期解释）、R4 月度 p5 settings、R5 `run_forever.ps1` 交付或改写、R6 09 末尾 `print` 保护。
- **文档/硬化（P3）**：P3-1 04 收账文案、P3-2 `-Syntax` 枚举命令、P3-3 预检覆盖三脚本、P3-4 `-TrialMode` 清理 P5Monthly、P3-5 1min 演练歧义、P3-6 管理员预检、P3-7 空格边界。
- **复审条件**：修 P1 后重跑两条干跑（仍只能证明对象字段），并由部署人按 SOP 在管理员 PowerShell 实跑非干跑路径；留存 `Get-ScheduledTask -TaskName 'DSS.*'`（三任务/State/Principal.LogonType）、`Get-ScheduledTaskInfo`（LastTaskResult）与 `Start-ScheduledTask` 后守护日志/快照证据。干跑通过不再单独作为注册路径通过的证据。

---

**复审完成，裁定：需再修（阻塞 P1：`Register-ScheduledTask -TaskObject` 参数不存在，正确为 `-InputObject`）。**