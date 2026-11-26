$ErrorActionPreference = 'Stop'
if (-not $env:DSS_DB_PASSWORD) {
    $dbSource = Get-Content -Raw -LiteralPath (Join-Path $PSScriptRoot '../spike_w1/common.py')
    if ($dbSource -notmatch 'password=os\.environ\.get\("DSS_DB_PASSWORD", "([^"]*)"\)') {
        throw 'Set DSS_DB_PASSWORD before starting analytics-db MCP.'
    }
    $env:DSS_DB_PASSWORD = $Matches[1]
}
$env:PGPASSWORD = $env:DSS_DB_PASSWORD
$connection = 'postgresql://root@127.0.0.1:5432/analytics_db?options=-c%20timezone%3DAsia%2FShanghai%20-c%20default_transaction_read_only%3Don'
& npx.cmd --yes '@modelcontextprotocol/server-postgres@0.6.2' $connection
exit $LASTEXITCODE
