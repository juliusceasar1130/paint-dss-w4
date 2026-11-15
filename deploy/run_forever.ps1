#Requires -Version 5.1
<#
工单B 手动兜底（交互窗口，docs/24 §4.1 原型）：前台跑 01_boot_daemon.py，退出后 30s 拉起，循环。
与 Task Scheduler 主路径（deploy/setup_task_scheduler.ps1）互补——本脚本用于交互窗口手动运维/演练。
conda run 纪律（PITFALLS P01：环境解释器直调 psycopg2 可能崩，用 conda run 最稳）+ PYTHONIOENCODING=utf-8。
运行（仓库根，交互窗口）：powershell -ExecutionPolicy Bypass -File deploy\run_forever.ps1
退出：Ctrl+C。
#>
[CmdletBinding()]
param(
    [string]$RepoRoot = (Get-Location).Path,
    [string]$CondaExe = "D:\000_software_install\miniconda3\Scripts\conda.exe",
    [string]$EnvName  = "paint-dss",
    [int]$RestartDelaySec = 30
)

$env:PYTHONIOENCODING = "utf-8"
$env:PYTHONUTF8 = "1"
$cmd = "$CondaExe run --no-capture-output -n $EnvName python -u spike_w3\01_boot_daemon.py"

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
