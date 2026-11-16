#Requires -Version 5.1
<#
工单B 部署演练（一次性，自清理）：实跑非干跑路径（注册三任务 + 启动守护）→ 验证 → 注销清理。
证明 P1 修复（-InputObject 参数绑定成功，注册路径可用）。提权运行：Start-Process -Verb RunAs。
用法（交互，触发 UAC）：
    powershell -ExecutionPolicy Bypass -File deploy\deploy_drill.ps1
输出重定向到 .scratch/deploy_drill.log（由调用方 nohup 重定向）。
#>
[CmdletBinding()]
param(
    [string]$RepoRoot = (Get-Location).Path,
    [string]$PythonExe = ""   # P0-1c：透传给 setup；空 = setup 用默认 $RepoRoot\env\python.exe（内网 conda-pack）；dev 机演练传 conda 环境 python
)

$isAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $isAdmin) { throw "需管理员运行本演练（Start-Process -Verb RunAs）。" }

Write-Host "=== 部署演练开始 ===" -ForegroundColor Cyan
$regOk = $false
try {
    # 1. 注册（非干跑路径，实跑 Register-ScheduledTask -InputObject）
    if ($PythonExe) {
        & (Join-Path $RepoRoot "deploy\setup_task_scheduler.ps1") -RepoRoot $RepoRoot -TrialMode -PythonExe $PythonExe
    } else {
        & (Join-Path $RepoRoot "deploy\setup_task_scheduler.ps1") -RepoRoot $RepoRoot -TrialMode
    }
    $regOk = $?
    Write-Host "[演练] 注册脚本完成 (regOk=$regOk)"

    # 2. 验证
    Write-Host "=== 验证 ===" -ForegroundColor Cyan
    $daemon = Get-ScheduledTask -TaskName "DSS.Daemon" -ErrorAction SilentlyContinue
    if ($daemon) {
        Write-Host "DSS.Daemon State=$($daemon.State)  LogonType=$($daemon.Principal.LogonType)  UserId=$($daemon.Principal.UserId)"
        $info = Get-ScheduledTaskInfo -TaskName "DSS.Daemon" -ErrorAction SilentlyContinue
        Write-Host "DSS.Daemon LastTaskResult=$($info.LastTaskResult)"
        Write-Host "DSS.Daemon WorkingDirectory=$($daemon.Actions[0].WorkingDirectory)"
    } else { Write-Host "DSS.Daemon 未注册（注册失败）" -ForegroundColor Red }
    foreach ($n in @("DSS.EightHourWeekly","DSS.P5Daily")) {
        $t = Get-ScheduledTask -TaskName $n -ErrorAction SilentlyContinue
        Write-Host "$n 存在=$([bool]$t)  LogonType=$($t.Principal.LogonType)"
    }
} finally {
    # 3. 清理（try/finally 保证必执行：停止守护 + 注销三任务，即使注册/验证抛错也不残留）
    Write-Host "=== 清理 ===" -ForegroundColor Cyan
    try { Stop-ScheduledTask -TaskName "DSS.Daemon" -ErrorAction SilentlyContinue } catch {}
    Start-Sleep -Seconds 2
    foreach ($n in @("DSS.Daemon","DSS.EightHourWeekly","DSS.P5Daily")) {
        if (Get-ScheduledTask -TaskName $n -ErrorAction SilentlyContinue) {
            Unregister-ScheduledTask -TaskName $n -Confirm:$false
            Write-Host "已注销 $n"
        }
    }
    $left = @(Get-ScheduledTask -TaskName "DSS.*" -ErrorAction SilentlyContinue).Count
    Write-Host "=== 演练结束，注册成功=$regOk，残留任务数=$left ===" -ForegroundColor Green
}
