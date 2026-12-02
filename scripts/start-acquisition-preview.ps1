$ErrorActionPreference = 'Stop'
$acqRoot = Split-Path -Parent $PSScriptRoot
$acqLogs = Join-Path $acqRoot 'test_outputs\acquisition-preview-logs'
New-Item -ItemType Directory -Force -Path $acqLogs | Out-Null

function Test-AcquisitionPort([int]$Port) {
    return [bool](Get-NetTCPConnection -State Listen -LocalPort $Port -ErrorAction SilentlyContinue)
}

function Wait-AcquisitionUrl([string]$Url) {
    $acqDeadline = [DateTime]::UtcNow.AddSeconds(45)
    do {
        try {
            $acqResponse = Invoke-WebRequest -Uri $Url -UseBasicParsing -TimeoutSec 3
            if ($acqResponse.StatusCode -eq 200) { return }
        } catch { }
        Start-Sleep -Milliseconds 300
    } while ([DateTime]::UtcNow -lt $acqDeadline)
    throw "Preview did not start: $Url. Check logs in $acqLogs"
}

if (Test-AcquisitionPort 18120) {
    try { $acqExisting = Invoke-RestMethod -Uri 'http://127.0.0.1:18120/api/acquisition-preview' -TimeoutSec 3 }
    catch { throw 'Port 18120 is occupied by another service. No process was stopped.' }
    if ($acqExisting.preview -ne 'acquisition-synthetic') { throw 'Port 18120 is not the acquisition preview.' }
} else {
    $acqBackend = Start-Process -FilePath (Join-Path $acqRoot '.venv\Scripts\python.exe') -ArgumentList @('-X', 'utf8', 'scripts\serve_acquisition_preview.py') -WorkingDirectory $acqRoot -WindowStyle Hidden -RedirectStandardOutput (Join-Path $acqLogs 'backend.out.log') -RedirectStandardError (Join-Path $acqLogs 'backend.err.log') -PassThru
    $acqBackend.Id | Set-Content -LiteralPath (Join-Path $acqLogs 'backend.pid')
}
Wait-AcquisitionUrl 'http://127.0.0.1:18120/api/acquisition-preview'
if (Test-AcquisitionPort 3112) {
    try { $acqExistingFrontend = Invoke-RestMethod -Uri 'http://127.0.0.1:3112/api/acquisition-preview' -TimeoutSec 3 }
    catch { throw 'Port 3112 is occupied by another service. No process was stopped.' }
    if ($acqExistingFrontend.preview -ne 'acquisition-synthetic') { throw 'Port 3112 does not point to the acquisition preview.' }
} else {
    $acqOldBackend = $env:BACKEND_INTERNAL_URL
    $acqOldPreview = $env:NEXT_PUBLIC_LEGACY_PREVIEW
    $acqOldDist = $env:NEXT_DIST_DIR
    try {
        $env:BACKEND_INTERNAL_URL = 'http://127.0.0.1:18120'
        $env:NEXT_DIST_DIR = '.next-acquisition-preview'
        $env:NEXT_PUBLIC_LEGACY_PREVIEW = 'acquisition'
        $acqFrontend = Start-Process -FilePath (Get-Command node).Source -ArgumentList @('node_modules\next\dist\bin\next', 'dev', '--hostname', '127.0.0.1', '--port', '3112') -WorkingDirectory (Join-Path $acqRoot 'frontend') -WindowStyle Hidden -RedirectStandardOutput (Join-Path $acqLogs 'frontend.out.log') -RedirectStandardError (Join-Path $acqLogs 'frontend.err.log') -PassThru
        $acqFrontend.Id | Set-Content -LiteralPath (Join-Path $acqLogs 'frontend.pid')
    } finally {
        $env:BACKEND_INTERNAL_URL = $acqOldBackend
        $env:NEXT_DIST_DIR = $acqOldDist
        $env:NEXT_PUBLIC_LEGACY_PREVIEW = $acqOldPreview
    }
}
Wait-AcquisitionUrl 'http://127.0.0.1:3112/admin?view=acquisition'
Write-Output 'Acquisition preview: http://127.0.0.1:3112/admin?view=acquisition'
Write-Output 'Synthetic data persists in test_outputs/acquisition-local. This preview sends no messages and calls no models.'
