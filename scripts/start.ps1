param([switch]$ProductionBuild)
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
Set-Location $root
$python = (Resolve-Path .\.venv\Scripts\python.exe).Path
$env:BACKEND_URL = 'http://127.0.0.1:5000'
$env:NEXT_TELEMETRY_DISABLED = '1'
if ($ProductionBuild) {
    npm.cmd --prefix frontend run build
    if ($LASTEXITCODE) { throw 'Frontend build failed' }
}
$api = Start-Job -ArgumentList $root,$python -ScriptBlock {
    param($folder,$exe)
    Set-Location $folder
    & $exe app.py
}
try {
    $ready = $false
    for ($i=0; $i -lt 90; $i++) {
        if ($api.State -ne 'Running') { break }
        try {
            $ready = (Invoke-RestMethod "$env:BACKEND_URL/ready" -TimeoutSec 3).status -eq 'ready'
            if ($ready) { break }
        } catch { Write-Verbose $_.Exception.Message }
        Start-Sleep -Seconds 1
    }
    if (!$ready) { throw 'Backend readiness failed' }
    $mode = if ($ProductionBuild) { 'start' } else { 'dev' }
    npm.cmd --prefix frontend run $mode -- -H 127.0.0.1 -p 3000
} finally {
    Stop-Job $api
    Receive-Job $api -ErrorAction Continue
    Remove-Job $api
}
