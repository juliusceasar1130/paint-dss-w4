#Requires -Version 5.1
<#
工单B 手动兜底（交互窗口，docs/24 §4.1 原型）：前台跑 01_boot_daemon.py，退出后 30s 拉起，循环。
与 Task Scheduler 主路径（deploy/setup_task_scheduler.ps1）互补——本脚本用于交互窗口手动运维/演练。
直调环境 python 纪律（P0-1c 2026-11-16：conda-pack 便携环境无 conda.exe，conda run 跑不起来；M6 内网实测环境 python 直调连库脚本可用）+ PYTHONIOENCODING=utf-8。
运行（仓库根，交互窗口）：powershell -ExecutionPolicy Bypass -File deploy\run_forever.ps1
退出：Ctrl+C。
#>
[CmdletBinding()]
param(
    [string]$RepoRoot = (Get-Location).Path,
    [string]$PythonExe = $(Join-Path $RepoRoot "env\python.exe"),  # P0-1c：conda-pack 便携环境 python
    [int]$RestartDelaySec = 30
)

$env:PYTHONIOENCODING = "utf-8"
$env:PYTHONUTF8 = "1"
$cmd = "\"$PythonExe\" -u spike_w3\01_boot_daemon.py"

Write-Host "=== DSS 手动兜底循环（前台跑守护，退出后 ${RestartDelaySec}s 拉起）===" -ForegroundColor Cyan
Write-Host "仓库根: $RepoRoot"
Write-Host "命令  : $cmd"
Write-Host "退出  : Ctrl+C"
Write-Host ""

while ($true) {
    Write-Host "[$(Get-Date -Format 'HH:mm:ss')] 启动守护..." -ForegroundColor Green
    Push-Location $RepoRoot
    try {
        & cmd /c $cmd
    } finally {
        Pop-Location
    }
    $code = $LASTEXITCODE
    Write-Host "[$(Get-Date -Format 'HH:mm:ss')] 守护退出 exit=$code，${RestartDelaySec}s 后重启..." -ForegroundColor Yellow
    Start-Sleep -Seconds $RestartDelaySec
}
