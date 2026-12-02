$ErrorActionPreference = 'Stop'
$taskRoot = Split-Path -Parent $PSScriptRoot
$taskLogs = Join-Path $taskRoot 'test_outputs\personal-shop-preview-logs'
New-Item -ItemType Directory -Force -Path $taskLogs | Out-Null

function Test-PreviewPort([int]$Port) {
    return [bool](Get-NetTCPConnection -State Listen -LocalPort $Port -ErrorAction SilentlyContinue)
}

function Wait-PreviewUrl([string]$Url) {
    $taskDeadline = [DateTime]::UtcNow.AddSeconds(45)
    do {
        try {
            $taskResponse = Invoke-WebRequest -Uri $Url -UseBasicParsing -TimeoutSec 3
            if ($taskResponse.StatusCode -eq 200) { return }
        } catch { }
        Start-Sleep -Milliseconds 300
    } while ([DateTime]::UtcNow -lt $taskDeadline)
    throw "Preview did not start: $Url. Check logs in $taskLogs"
}

if (-not (Test-PreviewPort 18100)) {
    Start-Process -FilePath (Join-Path $taskRoot '.venv\Scripts\python.exe') -ArgumentList @('scripts\serve_personal_shop_preview.py') -WorkingDirectory $taskRoot -WindowStyle Hidden -RedirectStandardOutput (Join-Path $taskLogs 'backend.out.log') -RedirectStandardError (Join-Path $taskLogs 'backend.err.log') | Out-Null
}
if (-not (Test-PreviewPort 3110)) {
    $env:BACKEND_INTERNAL_URL = 'http://127.0.0.1:18100'
    $env:NEXT_DIST_DIR = '.next-personal-shop'
    $env:NEXT_PUBLIC_LEGACY_PREVIEW = 'personalShop'
    Start-Process -FilePath (Get-Command node).Source -ArgumentList @('node_modules\next\dist\bin\next', 'dev', '--hostname', '127.0.0.1', '--port', '3110') -WorkingDirectory (Join-Path $taskRoot 'frontend') -WindowStyle Hidden -RedirectStandardOutput (Join-Path $taskLogs 'frontend.out.log') -RedirectStandardError (Join-Path $taskLogs 'frontend.err.log') | Out-Null
}
Wait-PreviewUrl 'http://127.0.0.1:18100/api/health'
Wait-PreviewUrl 'http://127.0.0.1:3110/admin?view=personalShop'
Write-Output 'Personal shop: http://127.0.0.1:3110/admin?view=personalShop'
Write-Output 'First load compiles the page. Data: test_outputs/personal-shop-local.'
