[CmdletBinding()]
param(
    [ValidateRange(1, 65535)]
    [int]$Port = 8065,
    [switch]$LogToFile
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$python = Join-Path $root 'env/python.exe'
$env:DSS_W5_DASHBOARD_CONFIG = Join-Path $root 'w5-dashboard.json'
$env:PYTHONUTF8 = '1'
$env:PYTHONIOENCODING = 'utf-8'

foreach ($path in @($python, $env:DSS_W5_DASHBOARD_CONFIG)) {
    if (-not (Test-Path -LiteralPath $path -PathType Leaf)) {
        throw "Required file is missing: $path"
    }
}

Set-Location -LiteralPath $root
$serverArgs = @('-u', '-m', 'uvicorn', 'w5_dashboard.app:create_app', '--factory',
    '--host', '127.0.0.1', '--port', $Port)
if ($LogToFile) {
    $logDir = (New-Item -ItemType Directory -Force -Path (Join-Path $root 'logs')).FullName
    $stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
    $process = Start-Process -FilePath $python -ArgumentList $serverArgs -WorkingDirectory $root `
        -WindowStyle Hidden -Wait -PassThru `
        -RedirectStandardOutput (Join-Path $logDir "w5-web-$stamp.out.log") `
        -RedirectStandardError (Join-Path $logDir "w5-web-$stamp.err.log")
    exit $process.ExitCode
}

& $python @serverArgs
exit $LASTEXITCODE
