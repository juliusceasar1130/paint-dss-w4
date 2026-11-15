# 工单B 一键部署闭合 修复复验（claudecode）

> 复验对象（仅本轮改动）：
> - `deploy/setup_task_scheduler.ps1`（P1 `-InputObject` + P2 触发器类型启发式 + P2 三脚本预检 + P2 管理员预检 + P2 注册 `$?` 断言）
> - `spike_w3/09_eight_hour_weekly_report.py`（P2 末尾 print 保护）
> - `docs/试运行治理与收账SOP.md`（P2 whoami→secpol.msc + 月度时限注 + run_forever 指向实际文件）
> - `deploy/run_forever.ps1`（新，P2 手动兜底）
> - `deploy/deploy_drill.ps1`（新，部署演练自清理脚本）
> 前序复审：`output/工单B-一键部署闭合复审_claudecode_20261114.md`（裁定"需再修"，唯一阻塞 P1）
> 日期：2026-11-14（任务书指定；复验跨零点执行，干跑随本地日期更新，见 §3.1）｜角色：复验（claudecode）｜范围：仅 P1 差异 + 同批 P2 落地，不重做全量审核

## 0. 结论摘要

**裁定：通过。**

| 核对项 | 结论 | 证据位置 |
|:--|:--|:--|
| **P1** `-TaskObject` → `-InputObject` | **通过** | `setup:126` AST 参数 `InputObject`、`TaskObject` 参数计数 0；参数面 `InputObject=True / TaskObject=False`；主 agent 证据错误类型由 ParameterBindingException 变 PermissionDenied |
| P2 触发器类型可证 | **通过** | `setup:113-117` 启发式；干跑输出 `AtStartup(MSFT_TaskBootTrigger)`/`Weekly(MSFT_TaskWeeklyTrigger)`/`Daily(MSFT_TaskDailyTrigger)` |
| P2 09 末尾 print 保护 | **通过** | `09:130-136` `try/except Exception: pass`；文件仅此一处 `print`；`compile` 通过 |
| P2 SOP `whoami /priv` | **通过** | `SOP:95` 已改为 `secpol.msc` → User Rights Assignment，并说明 whoami 只显 token privileges |
| P2 `run_forever.ps1` 落地 | **通过** | `deploy/run_forever.ps1` 存在（BOM/解析均正常）；`SOP:106` 指向实际文件 |
| P2 月度时限差异注 | **通过** | `SOP:87` 注明 schtasks 默认 72h stop / 无 RestartCount / 无电池策略，短跑可接受 |
| P3-3 三脚本预检 | **通过** | `setup:65-70` `foreach` 校验 daemon/09/08 三个脚本 |
| P3-6 管理员预检 | **通过** | `setup:71-75` 非干跑 `IsInRole(Administrator)` 检查（软告警，见 §4 O4） |

两条干跑（`-TrialMode -DryRun` / 正式分支 `-DryRun`）均成功返回 0，未注册任何任务；三份 `.ps1` 均为 UTF-8 BOM（`EF BB BF`），Parser 0 错误；冻结基线 md5 未变。P1 修复与同批 P2 均已落地，无阻塞项。

**非阻塞观察（不影响本轮 P1/P2 裁定）**：`deploy/deploy_drill.ps1` 的自清理未包 `try/finally`、未验证子进程退出、`$LASTEXITCODE` 用法不可靠；建议在真正跑管理员演练前加固，详见 §4 O1。

## 1. 方法与证据边界

- **静态核对**：
  - 三份 `.ps1` 首三字节：`efbbbf [239,187,191]`；PowerShell Parser 均 `PARSE_ERRORS=0`。
  - `Get-Command Register-ScheduledTask` 参数面 + `-Syntax` Object 参数集。
  - PowerShell AST 扫描 `Register-ScheduledTask` 命令及全部 `CommandParameterAst`。
  - `New-ScheduledTask` 返回对象 `CimClass.CimClassName` 与 `-InputObject` 语法类型比对。
  - `09` 的 `compile()` 与 `print` 全文检索。
- **干跑取证**（任务书允许，无需提权）：
  - `-TrialMode -DryRun`（三任务）→ `scratch/verify_dryrun_trial.txt`
  - 正式分支 `-DryRun`（两任务 + 月度 p5 命令）→ `scratch/verify_dryrun_formal.txt`
  - 以 `[Console]::OutputEncoding=UTF8` 包装取可读中文；脚本/参数未改。
- **P1 实跑证据**：采信主 agent 在非管理员会话的非干跑证据（本会话按红线未复跑；见 §2.3）。
- **未做**：未实际注册/启动/注销任何 Task Scheduler 任务；未重跑法定回放；未读写冻结基线。本会话 `Elevated: False`。
- 被审文件全程只读；本会话唯一写入为本报告与 `scratch/verify_dryrun_*.txt` 取证输出。

## 2. 阻塞项 P1 复验

### 2.1 位置与现状

`deploy/setup_task_scheduler.ps1:126`：

```powershell
    Register-ScheduledTask -TaskName $Name -InputObject $Task -Force -ErrorAction Stop | Out-Null
    if (-not $?) { throw "Register-ScheduledTask $Name 失败（权限/S4U/CIM 运行期错误），中止部署。" }
```

原 `-TaskObject` 已不存在于任何可执行命令；仅 `setup:124` 的说明性注释保留历史参数名（不是参数 AST，见 §2.2）。

### 2.2 静态证据

1. **AST 命令扫描**（`Parser` + `CommandAst`）：
   ```
   Line=126
   Text=Register-ScheduledTask -TaskName $Name -InputObject $Task -Force -ErrorAction Stop
     Param=TaskName
     Arg=Name
     Param=InputObject
     Arg=Task
     Param=Force
     Param=ErrorAction
   TaskObject ParameterAst count = 0
   InputObject ParameterAst count = 1 (Line=126)
   ```
   结论：唯一注册调用使用 `-InputObject`；`-TaskObject` 作为**参数**零残留。注：裸 `grep 'TaskObject'` 会命中 `setup:124` 的解释性注释（"无 -TaskObject 参数，正确是 -InputObject"），若验收用裸 grep，建议改为 AST 扫描或 `Register-ScheduledTask.*-TaskObject` 限定；这不是可执行残留。
2. **参数面**：
   ```
   InputObject=True
   TaskObject=False
   ErrorAction=True
   Force=True
   TaskName=True
   ```
   `Get-Command Register-ScheduledTask -Syntax` 的 Object 参数集：
   ```
   Register-ScheduledTask [[-TaskName] <string>] [[-TaskPath] <string>] [-InputObject] <CimInstance#MSFT_ScheduledTask> ... [-Force] ...
   ```
3. **类型匹配**：`New-ScheduledTask` 返回对象 `CimClass.CimClassName = MSFT_ScheduledTask`；`-InputObject` 的语法类型约束为 `CimInstance#MSFT_ScheduledTask`，匹配。
4. **修复动作**：`-ErrorAction Stop` 已加；`$?` 断言已在 `:127`。注：`-ErrorAction Stop` 已把非终止错误转为终止错误，`$?` 分支在失败时通常不可达（冗余但无害）；更强的后置断言应查 `Get-ScheduledTask`（见 §4 O4）。

### 2.3 P1 实跑证据（主 agent，采信）

主 agent 在**非管理员**会话实跑非干跑路径，错误类型变化：

```
（修复前）Register-ScheduledTask : 参数绑定异常 ... -TaskObject ... ParameterBindingException
（修复后）Register-ScheduledTask : 拒绝访问。 ... -InputObject ... PermissionDenied, HRESULT 0x80070005
```

- `ParameterBindingException` → `PermissionDenied` 的转变证明：`-InputObject` 参数绑定成功、命令已进入 Task Scheduler 调用阶段，唯一残余是管理员权限（环境问题，非脚本参数 bug）。
- 本会话按红线**未复跑非干跑路径**（未实际注册/启动/注销任务）；静态参数面 + AST + 类型匹配与主 agent 证据一致，采信。
- 完整注册→验证→注销需交互式管理员 PowerShell 实跑 `deploy/deploy_drill.ps1`（UAC），归部署演练；该脚本的自清理健壮性见 §4 O1。

## 3. 同批 P2 逐项复验

### 3.1 P2 触发器类型可证（AtStartup/Weekly/Daily）

`setup:113-117` 启发式：

```powershell
$sw = [string]$t0.DaysOfWeek; $sb = [string]$t0.StartBoundary
if ($sw) { $tKind = "Weekly(MSFT_TaskWeeklyTrigger)" } elseif ($sb) { $tKind = "Daily(MSFT_TaskDailyTrigger)" } else { $tKind = "AtStartup(MSFT_TaskBootTrigger)" }
Write-Host "         Trigger Type: $tKind   StartBoundary: $sb   DaysOfWeek: $sw"
```

干跑输出（`scratch/verify_dryrun_trial.txt`）：

```text
DSS.Daemon           Trigger Type: AtStartup(MSFT_TaskBootTrigger)   StartBoundary:    DaysOfWeek:
DSS.EightHourWeekly  Trigger Type: Weekly(MSFT_TaskWeeklyTrigger)    StartBoundary: 2026-11-15T00:00:00Z   DaysOfWeek: 2
DSS.P5Daily          Trigger Type: Daily(MSFT_TaskDailyTrigger)      StartBoundary: 2026-11-14T23:00:00Z   DaysOfWeek:
```

- 独立机验 `New-ScheduledTaskTrigger` 的 `CimClassName`：`AtStartup=MSFT_TaskBootTrigger`、`Weekly=MSFT_TaskWeeklyTrigger`、`Daily=MSFT_TaskDailyTrigger`；启发式输出与真实类名一致。
- 说明：对象 `CimClass.CimName` 确实为空，但 `CimClass.CimClassName` 可用（本会话机验非空）；当前启发式按任务书要求实现、结果正确。未来若换 `AtLogOn` 等同样"两字段皆空"的触发器，启发式会误标为 AtStartup（当前脚本只用 `-AtStartup`，非现实缺陷）。
- Weekly 输出需解码：`StartBoundary=2026-11-15T00:00:00Z` 是本地（UTC+8）**周日 08:00**，`DaysOfWeek=2` 才是**周一**；首次运行 **2026-11-16（周一）08:00**。SOP:96 的"Weekly=Monday 08:00"需配合此解码（见 §4 O3）。

### 3.2 P2 09 周报末尾 print 保护

`spike_w3/09_eight_hour_weekly_report.py:129-136`：

```python
out.write_text(md, encoding="utf-8")
# P2 修复：末尾 print 保护（S4U 无控制台形态 sys.stdout=None / GBK 编码 → 抛异常 → exit≠0 → RestartCount 重跑；
# MD 已写盘，print 失败不重跑、不影响产物）。
try:
    print(f"[8h周报] 已评估班=... "
          f"→ {out}")
except Exception:
    pass
```

- 全文仅此一处 `print`；`compile(..., 'exec')` → `09_COMPILE_OK`。
- `except Exception` 覆盖 `UnicodeEncodeError`（GBK 下 `→`/中文）、`AttributeError`/`RuntimeError`（`sys.stdout=None` 形态）；MD 已在 `:129` 写盘，print 失败不影响产物。
- **结论：落地。**

### 3.3 P2 SOP whoami /priv

`docs/试运行治理与收账SOP.md:95`：

```text
3. **登录权**：S4U 依赖“Log on as a batch job”（SeBatchLogonRight）——`whoami /priv` 只显 token privileges、**不显 logon rights**（本机机验 + MS 文档），会假阴/假阳；正确核对走 Local Security Policy（`secpol.msc` → Local Policies → User Rights Assignment → “Log on as a batch job”）看账号是否在内，或直接 `Start-ScheduledTask` 后看 `LastTaskResult`（0=成功）。`whoami` 确认账号。
```

- 已从错误的 `whoami /priv` 断言改为 `secpol.msc`/User Rights Assignment；另给 `Start-ScheduledTask` + `LastTaskResult` 的运行期实证路径。**结论：落地。**
- 备注：SOP 未给 `secedit /export` 命令，但 `secpol.msc` 是任务书认可的正确值；不阻塞。

### 3.4 P2 run_forever.ps1 落地

- `deploy/run_forever.ps1` 存在；首三字节 `efbbbf`；Parser `PARSE_ERRORS=0`。
- 关键实现（`:17-19`、`:27-38`）：
  ```powershell
  $env:PYTHONIOENCODING = "utf-8"
  $env:PYTHONUTF8 = "1"
  $cmd = "$CondaExe run --no-capture-output -n $EnvName python -u spike_w3\01_boot_daemon.py"
  while ($true) {
      Push-Location $RepoRoot
      try { & cmd /c $cmd } finally { Pop-Location }
      ...
      Start-Sleep -Seconds $RestartDelaySec
  }
  ```
- 符合任务书：`conda run`（P01 纪律）、`01_boot_daemon.py`（非旧的 01_boot_online 直跑）、`PYTHONIOENCODING/UTF8`、退出 30s 拉起。
- `SOP:106` 已改为指向实际文件，不再说"保留"一个不存在的文件。**结论：落地。**
- 小注：默认 `$RepoRoot=(Get-Location).Path`，须在仓库根运行（脚本头/SOP 均如此写）；若希望从任意目录可跑，可仿 `setup_task_scheduler.ps1` 用 `$PSScriptRoot` 父目录兜底（见 §4 O7）。

### 3.5 P2 月度 p5 时限差异注

`SOP:87`：

```text
- **时限/重启差异（P2 注）**：schtasks 月任务用默认设置（Stop Task If Runs 72:0、无 RestartCount、无电池策略），与 P5Daily 的 PT30M/Restart3 不同——对每月一次、<30min 完成的短跑可接受（不会常驻挂起）；若需严格时限用 `Set-ScheduledTask` 补。
```

- 已明确默认 72h stop / 无 RestartCount / 无电池策略，并说明短跑可接受、严格时用 `Set-ScheduledTask`。**结论：落地（按任务书的口径）。**
- 残余风险：若月度 p5 的 DB 查询挂起，仍可能跑至 72h；SOP 已注明"短跑可接受"，属风险接受而非隐藏缺陷。

### 3.6 P3-3 三脚本预检

`setup:65-70`：

```powershell
foreach ($rel in @("spike_w3\01_boot_daemon.py", "spike_w3\09_eight_hour_weekly_report.py", "spike_w3\08_p5_freshness_check.py")) {
    if (-not (Test-Path (Join-Path $RepoRoot $rel))) {
        Write-Warning "仓库根 $RepoRoot 下找不到 $rel，请用 -RepoRoot 指定正确仓库根。"
        $bad = $true
    }
}
```

- 三个调度脚本均在预检范围；缺失时 `$bad=$true`，非干跑 `throw`，干跑仅告警。**结论：落地。**
- `01_boot_online.py`（daemon 子进程）未单列；daemon 存在性已查，子脚本缺失会在运行期暴露（可选加固，不阻塞）。

### 3.7 P3-6 管理员预检

`setup:71-75`：

```powershell
if (-not $DryRun) {
    $isAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
    if (-not $isAdmin) { Write-Warning "当前非管理员，Register-ScheduledTask 可能失败（建议管理员运行）。" }
}
```

- 非干跑前已做 `IsInRole(Administrator)` 检查；干跑不触发（不需要提权）。**结论：落地（软告警，不硬中止——与主 agent 非管理员 P1 证据路径一致）。**
- 备注：若希望非管理员**不进入**注册流程，可把 `Write-Warning` 改为 `throw`；但这样主 agent 用于证明 P1 的"非管理员实跑到 PermissionDenied"证据路径会被提前截断。当前软告警是任务书证据链的合理选择，不阻塞。

### 3.8 两条干跑结果

- `-TrialMode -DryRun`：三任务字段正确（Execute=conda.exe、Arguments=conda run...、WorkingDirectory=仓库根、LogonType=S4U、RestartCount=3/PT1M、ExecutionTimeLimit=PT0S/PT1H/PT30M、Trigger Type 如上）；`[干跑] 完成，未实际注册/启动。`
- 正式分支 `-DryRun`：仅 Daemon + Weekly；打印 `DSS.P5Daily` 注销提示与月度 p5 命令（含 `cmd /c cd /d <仓库根> && ...`）；`[干跑] 完成，未实际注册/启动。`
- 两条干跑仍不执行 `setup:126`（`if ($DryRun) { ... return }` 在 `:120`），所以**干跑不能证明注册成功**；P1 的证明来自主 agent 非管理员实跑错误类型变化 + 本会话静态参数面。这一点与首轮复审的警告一致，已在本轮明确记录。

## 4. 非阻塞观察（不影响本轮 P1/P2 裁定）

### O1 `deploy/deploy_drill.ps1` 自清理健壮性（建议管理员演练前加固）

- 位置：`deploy/deploy_drill.ps1:15-47`（注册→验证→清理全程无 `try/finally`）。
- 现状与风险：
  - 若 `setup_task_scheduler.ps1` 在注册中途 `throw`（权限/路径/S4U），drill 直接终止，**清理段不执行**；可能残留已注册的 `DSS.Daemon`/`DSS.EightHourWeekly` 任务（通常未启动，但会干扰后续演练）。
  - `Stop-ScheduledTask` 后仅 `Start-Sleep 2` 即注销；未验证 `01_boot_daemon.py` / `01_boot_online.py` 子进程是否退出。`01_boot_daemon.py` 用 `subprocess.Popen` 启动子进程，Task Scheduler 强制停止不保证其 `finally` 执行；drill 的 `$left` 只统计**任务数**，不统计**进程数**（`deploy_drill.ps1:46-47`）。
  - `:18-19` 的 `$regOk = $LASTEXITCODE -eq 0` 在 PowerShell **in-process** 调用 `.ps1` 后不可靠：脚本未 `exit` 时 `$LASTEXITCODE` 不保证被设为 0；`regOk` 仅打印、未用于判断。
  - `:46-47` 的 `$left` 只打印，不 `throw`/`exit 1`；残留任务/进程时 drill 仍以 0 结束。
- 建议（演练前）：
  ```powershell
  try {
      & (Join-Path $RepoRoot "deploy\setup_task_scheduler.ps1") -RepoRoot $RepoRoot -TrialMode
      # 验证...
  } finally {
      Stop-ScheduledTask -TaskName "DSS.Daemon" -ErrorAction SilentlyContinue
      Start-Sleep -Seconds 2
      foreach ($n in @("DSS.Daemon","DSS.EightHourWeekly","DSS.P5Daily")) { ... }
      # 进程核查：Get-CimInstance Win32_Process 匹配 01_boot_daemon.py / 01_boot_online.py，残留则 Stop-Process
      $left = @(Get-ScheduledTask -TaskName "DSS.*" -ErrorAction SilentlyContinue).Count
      if ($left -ne 0) { throw "演练残留任务 $left 个" }
  }
  ```
- **定级**：演练工具健壮性（P3/观察），不影响 `setup_task_scheduler.ps1` 的 P1 修复与生产部署路径；但**建议在真正跑管理员演练前修**，否则"自清理"名不副实。

### O2 `setup:124` 注释行号过期

- `setup:124` 注释写"前 3 轮干跑在 **:108** return 永远执行不到这行"；当前干跑 `return` 在 `:120`（`:103 if ($DryRun)`，`:120 return`）。`:108` 已因新增预检/触发器打印行而下移。
- 建议改为 `:120` 或"干跑 return 处"，避免读者按旧行号核对。纯注释，不影响执行。

### O3 Weekly 时间解码未进 SOP 字段清单

- `SOP:96` 字段清单仍为 `Execute/Arguments/LogonType/RestartCount/ExecutionTimeLimit/Trigger.StartBoundary/DaysOfWeek`，未列新增的 `Trigger Type`；第二人核对"Daemon=AtStartup/Weekly=Monday 08:00"时需自己知道：
  - `StartBoundary=2026-11-15T00:00:00Z` = 本地（UTC+8）周日 08:00；
  - `DaysOfWeek=2` = 周一（位掩码 Sunday=1, Monday=2, ... Saturday=64）；
  - 首次运行 = 2026-11-16（周一）08:00。
- 建议 SOP 增一句"`Trigger Type` 直接看类名；`StartBoundary` 为 UTC，`00:00Z`=本地 08:00；`DaysOfWeek=2`=周一"，或脚本直接打印本地时间/星期名。前轮 R3 的第二半（本地时间/位掩码可读化）仍属文档缺口，不阻塞。

### O4 注册/启动/注销的断言范围

- 本轮已给 `Register-ScheduledTask` 加 `-ErrorAction Stop` + `$?`（`:126-127`）；但 `Start-ScheduledTask`（`:182`）、正式分支 `Unregister-ScheduledTask`（`:158`）和最终"部署完成"（`:191`）仍无 `-ErrorAction Stop`/`$?`/后置 `Get-ScheduledTask` 断言。若 Start 失败，脚本仍可能打印"已启动/部署完成"。
- 这不属于任务书本轮列出的 P2 项（任务书只列"注册 `$?` 断言"），且 SOP 第 5 步已要求实跑后人工核 `State=Running`/`LastTaskResult`；因此不阻塞，但建议下一轮补 `Start-ScheduledTask -ErrorAction Stop` 与 `Get-ScheduledTask` 断言，形成机器可判的闭环。
- `$?` 本身在 `-ErrorAction Stop` 下不是强后置条件；`Get-ScheduledTask -TaskName $Name` 非空 + 关键字段匹配更可靠。

### O5 范围外前序残留（仅记录，不重开）

- `SOP:93-94` 仍用 `New-ScheduledTaskPrincipal -Syntax` 确认 `-LogonType` 枚举含 S4U；`-Syntax` 只显示 `<LogonTypeEnum>`，看不到枚举值（前轮 P3-2）。正确可用 `[Enum]::GetNames((Get-Command New-ScheduledTaskPrincipal).Parameters['LogonType'].ParameterType)`。
- `SOP:101` 仍说收账 `04_m5_acceptance.py` "挂 Task Scheduler"，但本部署脚本无 04 任务（前轮 P3-1）；`SOP:11` 又写手动命令。建议改为"按需手动"或新增任务。
- `SOP:99` "结束守护进程 → 1min 内重启"仍未区分外层 `01_boot_daemon.py`（Task Scheduler RestartCount/1min）与内层 `01_boot_online.py`（`DSS_PLAN_POLL_SEC` 缺省 300s）（前轮 P3-5）。
- 以上均为前轮 P3、非本任务书 P1/P2 范围，不影响本轮通过；建议随下次文档维护一并处理。

### O6 裸 grep 的 `TaskObject` 命中

- `grep 'TaskObject' deploy/setup_task_scheduler.ps1` → 1 命中（`:124` 解释性注释）；AST `CommandParameterAst` `TaskObject` 计数 0。验收若用裸 grep，应限定为 `Register-ScheduledTask.*-TaskObject` 或用 AST；当前不是缺陷，只是证据口径问题。

### O7 `run_forever.ps1` 默认仓库根

- `run_forever.ps1:11` `$RepoRoot = (Get-Location).Path`；脚本头与 SOP 都要求"仓库根运行"，按此执行正确。若从 `deploy\` 或其他目录启动，`spike_w3\01_boot_daemon.py` 相对路径找不到。
- 建议仿 `setup_task_scheduler.ps1` 用 `$PSScriptRoot` 父目录兜底（P3 可用性，不阻塞）。

## 5. 红线核对

| 项 | 结果 |
|:--|:--|
| 复验只读（被审文件不改） | **遵守**：`setup`/`09`/`SOP`/`run_forever`/`deploy_drill` 未改；唯一写入为本报告与 `scratch/verify_dryrun_*.txt` |
| 不实际注册/启动/注销 Task Scheduler 任务 | **遵守**：只跑两条 `-DryRun` + 只读 `Get-Command`/AST/对象构造；未调用 `Register-ScheduledTask`/`Start-ScheduledTask`/`Unregister-ScheduledTask` |
| 不动冻结基线（md5 `0e9844477727bad79b9925f250658427`） | **遵守**：md5 复核一致；未运行回放、未读写 `.scratch/replay_m5_w5.json` |
| 零新第三方依赖 | **遵守**：仅内置 PowerShell/Python/文件工具 |
| 报告命名 | **遵守**：`output/工单B-一键部署闭合修复复验_claudecode_20261114.md`（任务书指定） |

## 6. 裁定

**裁定：通过。**

- **P1**：`setup:126` 已改为 `-InputObject`，AST `TaskObject` 参数 0 残留；`-ErrorAction Stop` + `$?` 在位；参数面/类型匹配；主 agent 的 `ParameterBindingException → PermissionDenied` 证据与静态核对一致，证明参数绑定成功、仅余管理员权限（环境问题）。
- **同批 P2**：触发器类型、09 print、SOP whoami、`run_forever.ps1`、月度时限注、三脚本预检、管理员预检均已落地（§3）。
- **干跑**：两条均通过，三任务字段与月度命令符合设计；干跑不执行 Register 行，故不作为注册成功的证据（首轮复审的盲区已在 §3.8 明确）。
- **非阻塞观察**：`deploy_drill.ps1` 自清理健壮性（O1）建议管理员演练前加固；其余为注释行号、SOP 字段/前序 P3 残留等文档项（O2-O7），不影响本轮 P1/P2 通过。
- **下一步**：在管理员 PowerShell 实跑 `deploy/deploy_drill.ps1`（UAC），留存 `Get-ScheduledTask 'DSS.*'`（三任务/State/Principal.LogonType）、`Get-ScheduledTaskInfo`（LastTaskResult）与日志/快照证据；演练前按 O1 加固清理段，避免残留任务/进程。

---

**复验完成，裁定：通过。**