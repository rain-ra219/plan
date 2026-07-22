[CmdletBinding()]
param(
    [string]$ProjectName = "plan",
    [string]$OutputDirectory = "",
    [string]$HelperImage = "plan-backend:latest"
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
if ([string]::IsNullOrWhiteSpace($OutputDirectory)) {
    $OutputDirectory = Join-Path $repoRoot ".private_backups"
} elseif (-not [IO.Path]::IsPathRooted($OutputDirectory)) {
    $OutputDirectory = Join-Path $repoRoot $OutputDirectory
}
$OutputDirectory = [IO.Path]::GetFullPath($OutputDirectory)

function Invoke-External {
    param([string]$FilePath, [string[]]$Arguments)
    & $FilePath @Arguments
    if ($LASTEXITCODE -ne 0) {
        throw "$FilePath failed with exit code $LASTEXITCODE"
    }
}

function Ensure-HelperImage {
    & docker image inspect $HelperImage *> $null
    if ($LASTEXITCODE -eq 0) {
        return
    }
    Write-Host "Backend image not found. Building it first..."
    Invoke-External docker @("compose", "-p", $ProjectName, "build", "backend")
}

Set-Location $repoRoot
& docker info *> $null
if ($LASTEXITCODE -ne 0) {
    throw "Docker Desktop is not running."
}
Ensure-HelperImage

$volumeArchives = [ordered]@{
    "${ProjectName}_backend_data"    = "backend_data.tar.gz"
    "${ProjectName}_backend_storage" = "backend_storage.tar.gz"
    "${ProjectName}_backend_uploads" = "backend_uploads.tar.gz"
    "${ProjectName}_qdrant_data"     = "qdrant_data.tar.gz"
}
$existingVolumes = @(docker volume ls --format "{{.Name}}")
foreach ($volumeName in $volumeArchives.Keys) {
    if ($volumeName -notin $existingVolumes) {
        throw "Docker volume does not exist: $volumeName"
    }
}

$timestamp = Get-Date -Format "yyyyMMdd-HHmmss"
$stagingDirectory = Join-Path $OutputDirectory ".staging-$timestamp"
$backupFile = Join-Path $OutputDirectory "plan-migration-$timestamp.zip"
New-Item -ItemType Directory -Force -Path $stagingDirectory | Out-Null

$runningServices = @(docker compose -p $ProjectName ps --services --status running | Where-Object { -not [string]::IsNullOrWhiteSpace($_) })
if ($LASTEXITCODE -ne 0) {
    throw "Unable to read Docker Compose service status."
}
$servicesStopped = $false

try {
    if ($runningServices.Count -gt 0) {
        Write-Host "Stopping running services briefly so SQLite and Qdrant are consistent..."
        Invoke-External docker @("compose", "-p", $ProjectName, "stop")
        $servicesStopped = $true
    }

    foreach ($entry in $volumeArchives.GetEnumerator()) {
        Write-Host "Exporting $($entry.Key)..."
        $python = "import tarfile; archive=tarfile.open('/backup/$($entry.Value)','w:gz'); archive.add('/source',arcname='.'); archive.close()"
        Invoke-External docker @(
            "run", "--rm",
            "--mount", "type=volume,source=$($entry.Key),target=/source,readonly",
            "--mount", "type=bind,source=$stagingDirectory,target=/backup",
            $HelperImage, "python", "-c", $python
        )
    }

    $environmentDirectory = Join-Path $stagingDirectory "environment"
    $environmentFiles = [ordered]@{
        (Join-Path $repoRoot ".env") = "root.env"
        (Join-Path $repoRoot "frontend\.env.local") = "frontend.env.local"
    }
    foreach ($entry in $environmentFiles.GetEnumerator()) {
        if (Test-Path $entry.Key) {
            New-Item -ItemType Directory -Force -Path $environmentDirectory | Out-Null
            Copy-Item -LiteralPath $entry.Key -Destination (Join-Path $environmentDirectory $entry.Value)
        }
    }

    $archiveInfo = foreach ($archiveName in $volumeArchives.Values) {
        $archivePath = Join-Path $stagingDirectory $archiveName
        [ordered]@{
            file = $archiveName
            bytes = (Get-Item $archivePath).Length
            sha256 = (Get-FileHash -Algorithm SHA256 $archivePath).Hash
        }
    }
    $manifest = [ordered]@{
        formatVersion = 2
        createdAt = (Get-Date).ToString("o")
        projectName = $ProjectName
        gitBranch = (git branch --show-current)
        gitCommit = (git rev-parse HEAD)
        archives = $archiveInfo
        containsSecrets = $true
    }
    $manifest | ConvertTo-Json -Depth 5 | Set-Content -Encoding UTF8 (Join-Path $stagingDirectory "manifest.json")

    New-Item -ItemType Directory -Force -Path $OutputDirectory | Out-Null
    Compress-Archive -Path (Join-Path $stagingDirectory "*") -DestinationPath $backupFile -CompressionLevel Optimal
    Write-Host "Backup created successfully:"
    Write-Host $backupFile
    Write-Warning "This package contains API keys and private configuration. Do not upload it to GitHub."
} finally {
    Remove-Item -LiteralPath $stagingDirectory -Recurse -Force -ErrorAction SilentlyContinue
    if ($servicesStopped -and $runningServices.Count -gt 0) {
        Write-Host "Restarting the services that were running before export..."
        Invoke-External docker (@("compose", "-p", $ProjectName, "start") + $runningServices)
    }
}
