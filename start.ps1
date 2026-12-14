param([string]$Source = (Join-Path (Split-Path $PSScriptRoot -Parent) 'portrait-sticker-qa'),
      [string]$Runtime = $env:STICKER_RUNTIME, [int]$Port = 8792)
$ErrorActionPreference = 'Stop'
if (-not $Runtime) {
    $hostSettings = Get-Content -Raw -LiteralPath (Join-Path $Source '.work/host.json') | ConvertFrom-Json
    $Runtime = $hostSettings.runtime
}
$env:LAB_SOURCE = (Resolve-Path -LiteralPath $Source).Path
$env:STICKER_RUNTIME = (Resolve-Path -LiteralPath $Runtime).Path
$env:LAB_PORT = $Port
$env:PYTHONUTF8 = '1'
$python = Join-Path $Runtime '.venv/Scripts/python.exe'
$lab = Join-Path $PSScriptRoot '.lab'
New-Item -ItemType Directory -Path $lab -Force | Out-Null
if (-not (Get-Command codex -ErrorAction SilentlyContinue)) { throw 'Codex CLI is required' }
if (Test-Path -LiteralPath "$lab/stop-worker") { Remove-Item -LiteralPath "$lab/stop-worker" }
$base = "http://127.0.0.1:$Port"
function Get-LabState {
    try { Invoke-RestMethod -Uri "$base/state" -TimeoutSec 4 -NoProxy }
    catch { $null }
}
$state = Get-LabState
if (-not $state) {
    Start-Process -FilePath $python -WindowStyle Hidden -WorkingDirectory $PSScriptRoot -ArgumentList '-u server.py' -RedirectStandardError "$lab/web-start.log"
    for ($i=0; $i -lt 20 -and -not $state; $i++) { Start-Sleep -Milliseconds 500; $state = Get-LabState }
}
if (-not $state.labels.neutral) { throw "Cannot access lab on $base" }
if (-not $state.info.heartbeat -or $state.now - [long]$state.info.heartbeat -gt 30) {
    Start-Process -FilePath $python -WindowStyle Hidden -WorkingDirectory $PSScriptRoot -ArgumentList '-u worker.py' -RedirectStandardError "$lab/worker-start.log"
}
Write-Output "$base/"
try { $null = Invoke-RestMethod -Uri 'http://127.0.0.1:8188/system_stats' -NoProxy -TimeoutSec 4 }
catch { Write-Warning 'ComfyUI at 127.0.0.1:8188 is unavailable. Jobs will retry automatically.' }
