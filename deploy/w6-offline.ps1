#Requires -Version 5.1
[CmdletBinding()]
param(
    [Parameter(Mandatory)]
    [ValidateSet('Init', 'Check', 'Once', 'Collector', 'Web')]
    [string]$Mode,
    [string]$BindAddress = '127.0.0.1',
    [ValidateRange(1, 65535)]
    [int]$Port = 8066
)

$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$runtime = Join-Path $root 'runtime'
$python = Join-Path $runtime 'python.exe'
$runtimeReady = Join-Path $runtime '.w6-initialized'
$app = Join-Path $root 'app'
$settings = Join-Path $app '.env'

if ($Mode -eq 'Init' -and -not (Test-Path -LiteralPath $runtimeReady)) {
    if (Test-Path -LiteralPath $runtime) {
        throw 'Runtime directory exists without an initialization marker. Extract this release into a fresh directory.'
    }
    $archive = Join-Path $root 'python-runtime-win-x64.zip'
    New-Item -ItemType Directory -Path $runtime | Out-Null
    & tar.exe -xf $archive -C $runtime
    if ($LASTEXITCODE -ne 0) { throw 'Could not extract the offline Python runtime.' }
}

$runtimePath = @(
    $runtime
    (Join-Path $runtime 'Library\mingw-w64\bin')
    (Join-Path $runtime 'Library\usr\bin')
    (Join-Path $runtime 'Library\bin')
    (Join-Path $runtime 'Scripts')
)
$env:PATH = ($runtimePath -join ';') + ';' + $env:PATH
$env:PYTHONPATH = Join-Path $root 'vendor'
$env:PYTHONNOUSERSITE = '1'
$env:PYTHONUTF8 = '1'
$env:PYTHONIOENCODING = 'utf-8'
Remove-Item Env:PYTHONHOME -ErrorAction SilentlyContinue

if ($Mode -eq 'Init') {
    if (-not (Test-Path -LiteralPath $runtimeReady)) {
        & (Join-Path $runtime 'Scripts\conda-unpack.exe')
        if ($LASTEXITCODE -ne 0) { throw 'Offline Python runtime initialization failed.' }
        New-Item -ItemType File -Path $runtimeReady | Out-Null
    }
    if (-not (Test-Path -LiteralPath $settings)) {
        Copy-Item -LiteralPath (Join-Path $app 'deploy\w6-monitor.env.example') -Destination $settings
    }
    Write-Output "W6 initialized. Fill database and SQLite settings in $settings"
    exit 0
}

if (-not (Test-Path -LiteralPath $runtimeReady)) { throw 'Run Init first.' }
if (-not (Test-Path -LiteralPath $settings)) { throw 'W6 configuration app\.env is missing.' }

Push-Location -LiteralPath $app
try {
    if ($Mode -in @('Once', 'Collector')) {
        @'
import os
import sys
from dotenv import dotenv_values

settings = {**dotenv_values(".env"), **os.environ}
keys = ("HOST", "PORT", "NAME", "USER", "PASSWORD")
missing = []
for suffix in keys:
    key = f"DSS_DB_{suffix}"
    value = settings.get(key)
    if not value or value.startswith("REPLACE_WITH_"):
        missing.append(key)
if missing:
    sys.exit("Fill these settings: " + ", ".join(missing))
'@ | & $python -
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    }
    switch ($Mode) {
        'Check' {
            & $python -c 'import fastapi, psycopg2, uvicorn; from spike_w6.monitor_web import create_app; app = create_app(); print(app.title); print(fastapi.__version__, uvicorn.__version__, psycopg2.__version__)'
        }
        'Once' { & $python -u -m spike_w6.monitor_collector --once }
        'Collector' { & $python -u -m spike_w6.monitor_collector }
        'Web' { & $python -u -m uvicorn spike_w6.monitor_web:create_app --factory --host $BindAddress --port $Port }
    }
    $result = $LASTEXITCODE
}
finally {
    Pop-Location
}
exit $result
