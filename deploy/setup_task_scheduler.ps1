#Requires -Version 5.1
<#
工单B 一键部署闭合：Task Scheduler 开机守护 + 调度（v2.1 方案 §5）。
claude 复审修复（P1-1~P1-5 + P2-1/P2-2/P2-7 + P3-3/P3-6）：
- P1-1：-LogonType S4U（非 ServiceAccount）+ UserId="$env:USERDOMAIN\$env:USERNAME"（域限定）。
- P1-2：删 -DisallowStartIfOnBatteries（与 -AllowStartIfOnBatteries 互斥），加 -DontStopIfGoingOnBatteries。
- P1-3：注册后 Start-ScheduledTask DSS.Daemon（先判 State -ne Running 防重复）。
- P1-4：正式分支注销 DSS.P5Daily + 打印月度 p5 精确步骤（New-ScheduledTaskTrigger 无 Monthly，用 schtasks）。
- P1-5：先构造全部对象（Action/Settings/Principal）+ New-ScheduledTask 组合校验，再 Register -Force（消除先注销后构造的失败窗口）。
- P2-1：干跑打印真实对象字段（Execute/Arguments/LogonType/RestartCount/ExecutionTimeLimit/Trigger.StartBoundary/DaysOfWeek）。
- P2-2：非干跑路径校验失败 → throw（不注册坏任务）。
- P2-7：ExecutionTimeLimit 按任务参数化（Daemon=0 长驻；Weekly=1h；P5=30min）。
- P3-3：UserId 域限定。P3-6：校验表列名 StartBoundary（非 NextRun）。

注册任务（幂等：-Force 覆盖）：
1. DSS.Daemon          开机启动 01_boot_daemon.py（守护 01_boot_online.py 主循环）。
   - S4U（run whether user logged on or not，无密码，session 0；DB 走 127.0.0.1 回环，session 0 可达）。
   - 失败重启（RestartCount 3 / 1min 间隔）+ 无执行时限（长驻守护）+ Start in = 仓库根。
   - 动作 = 直调环境 python（-PythonExe，缺省 $RepoRoot\env\python.exe = conda-pack 便携环境；P0-1c 2026-11-16：内网无 conda.exe，conda run 跑不起来；M6 内网实测环境 python 直调连库脚本可用，PITFALLS P01 风险 M6 已实测可接受）。
2. DSS.EightHourWeekly 每周一 08:00 跑 09 8h 周报（报上一完整 ISO 周）。
3. DSS.P5Daily         试运行期每日 07:00 跑 08 p5（-TrialMode）；转正式后注销改月度（P1-4）。

运行（管理员 PowerShell）：
    powershell -ExecutionPolicy Bypass -File deploy\setup_task_scheduler.ps1            # 正式（开机守护+周报；注销 P5Daily）
    powershell -ExecutionPolicy Bypass -File deploy\setup_task_scheduler.ps1 -TrialMode # 试运行期（加 p5 日跑）
    powershell -ExecutionPolicy Bypass -File deploy\setup_task_scheduler.ps1 -DryRun    # 干跑（构造对象+打印真实字段，不注册）

校验：Get-ScheduledTask -TaskName 'DSS.*'
注销：Unregister-ScheduledTask -TaskName 'DSS.Daemon' -Confirm:$false
#>
[CmdletBinding()]
param(
    [string]$RepoRoot   = $(
        # 仓库根 = deploy/ 的父目录。$PSScriptRoot 在某些调用上下文（嵌套 powershell -File）可能为空，
        # 回退链：$PSScriptRoot → $MyInvocation 路径 → 当前目录。
        if ($PSScriptRoot) { Split-Path $PSScriptRoot -Parent }
        elseif ($MyInvocation.MyCommand.Path) { Split-Path (Split-Path $MyInvocation.MyCommand.Path -Parent) -Parent }
        else { (Get-Location).Path }
    ),
    [string]$PythonExe  = $(Join-Path $RepoRoot "env\python.exe"),  # P0-1c：conda-pack 便携环境 python（内网无 conda.exe）；dev 机可 -PythonExe 指定 conda 环境 python
    [switch]$TrialMode,   # 试运行期：加 08 p5 日跑
    [switch]$DryRun       # 干跑：构造对象 + 打印真实字段，不实际注册
)

$TaskPrefix = "DSS"
# P3-3：UserId 域限定（域/本地同名账号避免解析歧义）。
$TaskUser = "$env:USERDOMAIN\$env:USERNAME"

Write-Host "=== 工单B Task Scheduler 部署 ===" -ForegroundColor Cyan
Write-Host "仓库根: $RepoRoot"
Write-Host "python: $PythonExe"
Write-Host "账号  : $TaskUser (S4U)"
Write-Host "试运行: $($TrialMode.IsPresent)  干跑: $($DryRun.IsPresent)"
Write-Host ""

# P2-2：路径校验失败 → 非干跑 throw（不注册必然失败的任务）；干跑仅告警并继续（退出码 0）。
# P3-3：循环校验三个脚本路径（只查守护会漏掉 09/08，部分 checkout 时注册指向不存在脚本的任务）。
$bad = $false
if (-not (Test-Path $PythonExe)) {
    Write-Warning "python 不存在于 $PythonExe，请用 -PythonExe 指定正确路径（conda-pack 环境解压后为 \$RepoRoot\env\python.exe）。"
    $bad = $true
}
foreach ($rel in @("spike_w3\01_boot_daemon.py", "spike_w3\09_eight_hour_weekly_report.py", "spike_w3\08_p5_freshness_check.py")) {
    if (-not (Test-Path (Join-Path $RepoRoot $rel))) {
        Write-Warning "仓库根 $RepoRoot 下找不到 $rel，请用 -RepoRoot 指定正确仓库根。"
        $bad = $true
    }
}
# P3-6：非干跑前管理员预检（无管理员预检，非管理员实跑会失败）。
if (-not $DryRun) {
    $isAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
    if (-not $isAdmin) { Write-Warning "当前非管理员，Register-ScheduledTask 可能失败（建议管理员运行）。" }
}
if ($bad) {
    if (-not $DryRun) { throw "路径校验失败，中止部署（避免注册坏任务）。" }
    else { Write-Warning "干跑：路径校验失败（仍继续打印构造对象）。" }
}

function Register-DssTask {
    param(
        [string]$Name,
        [string]$ScriptRel,   # 相对仓库根的脚本路径
        [object]$Trigger,
        [string]$Desc,
        [TimeSpan]$ExecLimit  # P2-7：执行时限（Daemon=0 长驻；Weekly=1h；P5=30min）
    )
    $pyArgs = "-u $ScriptRel"   # P0-1c：直调环境 python（-PythonExe），conda-pack 便携环境无 conda.exe

    # P1-5：先构造全部对象 + New-ScheduledTask 组合校验（不注册），最后 Register -Force（幂等覆盖）。
    $Action = New-ScheduledTaskAction -Execute $PythonExe -Argument $pyArgs -WorkingDirectory $RepoRoot
    # P1-2：只保留 -AllowStartIfOnBatteries（删互斥的 -DisallowStartIfOnBatteries），加 -DontStopIfGoingOnBatteries。
    $Settings = New-ScheduledTaskSettingsSet `
        -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
        -StartWhenAvailable -ExecutionTimeLimit $ExecLimit `
        -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1)
    # P1-1：-LogonType S4U（非 ServiceAccount）+ P3-3 UserId 域限定。
    $Principal = New-ScheduledTaskPrincipal -UserId $TaskUser -LogonType S4U -RunLevel Limited
    $Task = New-ScheduledTask -Action $Action -Trigger $Trigger -Settings $Settings `
        -Principal $Principal -Description $Desc

    if ($DryRun) {
        # P2-1：打印真实对象字段（非拼接字符串），支撑注册路径证据。
        Write-Host "[干跑] 将注册 $Name"
        Write-Host "         Execute : $($Task.Actions[0].Execute)"
        Write-Host "         Arguments: $($Task.Actions[0].Arguments)"
        Write-Host "         WorkingDirectory: $($Task.Actions[0].WorkingDirectory)"
        Write-Host "         LogonType: $($Task.Principal.LogonType)   UserId: $($Task.Principal.UserId)"
        Write-Host "         RestartCount: $($Task.Settings.RestartCount)   RestartInterval: $($Task.Settings.RestartInterval)"
        Write-Host "         ExecutionTimeLimit: $($Task.Settings.ExecutionTimeLimit)"
        $t0 = $Task.Triggers[0]
        # P2 修复：打印触发器类型。内存 CimInstance 的 CimClass.CimName 为空，用可靠启发式判别
        # （DaysOfWeek 非空=Weekly、StartBoundary 非空且 DaysOfWeek 空=Daily、均空=AtStartup/Boot）。
        $sw = [string]$t0.DaysOfWeek; $sb = [string]$t0.StartBoundary
        if ($sw) { $tKind = "Weekly(MSFT_TaskWeeklyTrigger)" } elseif ($sb) { $tKind = "Daily(MSFT_TaskDailyTrigger)" } else { $tKind = "AtStartup(MSFT_TaskBootTrigger)" }
        Write-Host "         Trigger Type: $tKind   StartBoundary: $sb   DaysOfWeek: $sw"
        Write-Host "         Description: $Desc"
        Write-Host ""
        return
    }

    # P1-5：-Force 幂等覆盖（无需先注销；消除"先注销后构造失败"的断服窗口）。
    # P1 修复：PS 5.1 Register-ScheduledTask 无 -TaskObject 参数，正确是 -InputObject（前 3 轮干跑在 :108 return 永远执行不到这行，掩盖了硬错误）。
    # P2 修复：-ErrorAction Stop + $? 断言（注册失败权限/S4U 不假成功）。
    Register-ScheduledTask -TaskName $Name -InputObject $Task -Force -ErrorAction Stop | Out-Null
    if (-not $?) { throw "Register-ScheduledTask $Name 失败（权限/S4U/CIM 运行期错误），中止部署。" }
    Write-Host "已注册 $Name  ($Desc)" -ForegroundColor Green
}

# 1. 开机守护（01_boot_daemon.py）——长驻，ExecutionTimeLimit=0。
Register-DssTask -Name "$TaskPrefix.Daemon" -ScriptRel "spike_w3\01_boot_daemon.py" `
    -Trigger (New-ScheduledTaskTrigger -AtStartup) `
    -Desc "开机启动 DSS 守护（01_boot_daemon.py，守护 01_boot_online.py 主循环）" `
    -ExecLimit (New-TimeSpan -Seconds 0)

# 2. 周度 8h 周报（09，每周一 08:00 报上一完整 ISO 周）——短时，ExecutionTimeLimit=1h。
Register-DssTask -Name "$TaskPrefix.EightHourWeekly" -ScriptRel "spike_w3\09_eight_hour_weekly_report.py" `
    -Trigger (New-ScheduledTaskTrigger -Weekly -DaysOfWeek Monday -At "08:00") `
    -Desc "每周一 08:00 跑 8h 影子门控周报（报上一完整 ISO 周）" `
    -ExecLimit (New-TimeSpan -Hours 1)

# 3. p5（P1-4）：试运行期 = 每日 07:00（-TrialMode）；正式 = 注销 P5Daily + 月度 p5 步骤。
if ($TrialMode) {
    Register-DssTask -Name "$TaskPrefix.P5Daily" -ScriptRel "spike_w3\08_p5_freshness_check.py" `
        -Trigger (New-ScheduledTaskTrigger -Daily -At "07:00") `
        -Desc "试运行期每日 07:00 跑 p5 新鲜度（部署脚本 -TrialMode 开关；转正式后注销改月度）" `
        -ExecLimit (New-TimeSpan -Minutes 30)
} else {
    # P1-4：正式分支声明式清理——注销遗留的 DSS.P5Daily（试运行期注册的）。
    # B1 修复：月度 p5 schtasks 命令用 `cmd /c cd /d <仓库根> && <环境python> -u ...`（补 WorkingDirectory，
    # 08 依赖 cwd=仓库根；Task Scheduler 无 Start in 时默认 cwd=System32 → 相对路径/导入失败）。P0-1c：弃 conda run。
    # R3：schtasks /ru 不带 /rp 会提示输密码并以存储密码运行（LogonType=Password，非 S4U）；
    #   无密码 S4U 需改 PowerShell New-ScheduledTaskPrincipal -LogonType S4U 注册。
    $monthlyCmd = "schtasks /create /tn `"$TaskPrefix.P5Monthly`" /f /tr `"cmd /c cd /d $RepoRoot && `"$PythonExe`" -u spike_w3\08_p5_freshness_check.py`" /sc MONTHLY /d 1 /st 07:00 /ru `"$TaskUser`""
    if (-not $DryRun) {
        if (Get-ScheduledTask -TaskName "$TaskPrefix.P5Daily" -ErrorAction SilentlyContinue) {
            Unregister-ScheduledTask -TaskName "$TaskPrefix.P5Daily" -Confirm:$false
            Write-Host "已注销遗留 $TaskPrefix.P5Daily（转正式）" -ForegroundColor Yellow
        }
        Write-Host ""
        Write-Host "【月度 p5 步骤（转正式后执行一次）】" -ForegroundColor Cyan
        Write-Host "  $monthlyCmd"
        Write-Host "  注：/ru 不带 /rp 会提示输运行密码（存储密码运行，LogonType=Password）；无密码 S4U 改用 PowerShell 注册。"
        Write-Host "  校验：Get-ScheduledTask -TaskName '$TaskPrefix.P5*'"
        Write-Host "  校验目录：(Get-ScheduledTask -TaskName '$TaskPrefix.P5Monthly').Actions[0].Arguments 含 'cd /d $RepoRoot'（schtasks 无 Start in，WorkingDirectory 恒空，核 Arguments）"
        Write-Host "  实跑校验：月跑后 LastTaskResult=0 + logs/p5_freshness_YYYYMM.log 有内容"
    } else {
        # R2 修复：正式分支干跑也打印实际月度命令（两分支共用 $monthlyCmd）。
        Write-Host "[干跑] 正式分支：将注销遗留 $TaskPrefix.P5Daily（若存在）+ 月度 p5 命令："
        Write-Host "  $monthlyCmd"
        Write-Host "  校验目录：(Get-ScheduledTask -TaskName '$TaskPrefix.P5Monthly').Actions[0].Arguments 含 'cd /d $RepoRoot'"
        Write-Host "  实跑校验：月跑后 LastTaskResult=0 + logs/p5_freshness_YYYYMM.log 有内容"
        Write-Host ""
    }
}

# P1-3：注册后启动守护（先判 State -ne Running 防重复启动报错）。
if (-not $DryRun) {
    $d = Get-ScheduledTask -TaskName "$TaskPrefix.Daemon" -ErrorAction SilentlyContinue
    if ($d -and $d.State -ne "Running") {
        Start-ScheduledTask -TaskName "$TaskPrefix.Daemon"
        Write-Host "已启动 $TaskPrefix.Daemon" -ForegroundColor Green
    }
}

if ($DryRun) {
    Write-Host "[干跑] 完成，未实际注册/启动。" -ForegroundColor Cyan
} else {
    Write-Host ""
    Write-Host "部署完成。校验：Get-ScheduledTask -TaskName 'DSS.*'" -ForegroundColor Cyan
    Get-ScheduledTask -TaskName "$TaskPrefix.*" -ErrorAction SilentlyContinue |
        Select-Object TaskName, State, @{n='LogonType';e={$_.Principal.LogonType}}, `
            @{n='StartBoundary';e={$_.Triggers[0].StartBoundary}} |   # P3-6：列名 StartBoundary（非 NextRun）
        Format-Table -AutoSize
    Write-Host "守护状态：$((Get-ScheduledTask -TaskName "$TaskPrefix.Daemon" -ErrorAction SilentlyContinue).State)"
}
