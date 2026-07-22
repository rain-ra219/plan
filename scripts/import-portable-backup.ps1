[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [string]$BackupFile,
    [string]$ProjectName = "plan",
    [string]$HelperImage = "plan-backend:latest",
    [switch]$Force,
    [switch]$SkipStart
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$BackupFile = (Resolve-Path $BackupFile).Path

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

if (-not $Force) {
    Write-Warning "Importing will replace this project's SQLite data, stored files, uploads, and Qdrant data."
    $confirmation = Read-Host "Type RESTORE to continue"
    if ($confirmation -ne "RESTORE") {
        Write-Host "Import cancelled."
        exit 0
    }
}

Set-Location $repoRoot
& docker info *> $null
if ($LASTEXITCODE -ne 0) {
    throw "Docker Desktop is not running."
}
Ensure-HelperImage

$temporaryDirectory = Join-Path ([IO.Path]::GetTempPath()) ("plan-migration-" + [Guid]::NewGuid().ToString("N"))
New-Item -ItemType Directory -Force -Path $temporaryDirectory | Out-Null

$archiveTargets = [ordered]@{
    "backend_data.tar.gz"    = "${ProjectName}_backend_data"
    "backend_uploads.tar.gz" = "${ProjectName}_backend_uploads"
    "qdrant_data.tar.gz"     = "${ProjectName}_qdrant_data"
}

try {
    Expand-Archive -LiteralPath $BackupFile -DestinationPath $temporaryDirectory
    $manifestPath = Join-Path $temporaryDirectory "manifest.json"
    if (-not (Test-Path $manifestPath)) {
        throw "Invalid migration package: manifest.json is missing."
    }
    $manifest = Get-Content -Raw $manifestPath | ConvertFrom-Json
    if ($manifest.formatVersion -notin @(1, 2)) {
        throw "Unsupported migration package version: $($manifest.formatVersion)"
    }

    if ($manifest.formatVersion -eq 2) {
        $archiveTargets["backend_storage.tar.gz"] = "${ProjectName}_backend_storage"
    }

    foreach ($archive in $manifest.archives) {
        $archivePath = Join-Path $temporaryDirectory $archive.file
        if (-not (Test-Path $archivePath)) {
            throw "Invalid migration package: $($archive.file) is missing."
        }
        $actualHash = (Get-FileHash -Algorithm SHA256 $archivePath).Hash
        if ($actualHash -ne $archive.sha256) {
            throw "Migration package checksum failed: $($archive.file)"
        }
    }

    $runningServices = @(docker compose -p $ProjectName ps --services --status running | Where-Object { -not [string]::IsNullOrWhiteSpace($_) })
    if ($LASTEXITCODE -ne 0) {
        throw "Unable to read Docker Compose service status."
    }
    if ($runningServices.Count -gt 0) {
        Write-Host "Stopping running services before restore..."
        Invoke-External docker @("compose", "-p", $ProjectName, "stop")
    }

    if ($manifest.formatVersion -eq 1) {
        $storageVolume = "${ProjectName}_backend_storage"
        Invoke-External docker @("volume", "create", $storageVolume)
        Write-Host "Legacy backup has no persistent knowledge or generated-asset files; clearing $storageVolume..."
        $clearStorage = "import os,shutil; root='/target'; [shutil.rmtree(os.path.join(root,n)) if os.path.isdir(os.path.join(root,n)) and not os.path.islink(os.path.join(root,n)) else os.unlink(os.path.join(root,n)) for n in os.listdir(root)]"
        Invoke-External docker @(
            "run", "--rm",
            "--mount", "type=volume,source=$storageVolume,target=/target",
            $HelperImage, "python", "-c", $clearStorage
        )
    }

    foreach ($entry in $archiveTargets.GetEnumerator()) {
        $archivePath = Join-Path $temporaryDirectory $entry.Key
        if (-not (Test-Path $archivePath)) {
            throw "Invalid migration package: $($entry.Key) is missing."
        }
        Invoke-External docker @("volume", "create", $entry.Value)
        Write-Host "Restoring $($entry.Value)..."
        $python = "import os,shutil,tarfile; root='/target'; [shutil.rmtree(os.path.join(root,n)) if os.path.isdir(os.path.join(root,n)) and not os.path.islink(os.path.join(root,n)) else os.unlink(os.path.join(root,n)) for n in os.listdir(root)]; tarfile.open('/backup/$($entry.Key)','r:gz').extractall(root,filter='data')"
        Invoke-External docker @(
            "run", "--rm",
            "--mount", "type=volume,source=$($entry.Value),target=/target",
            "--mount", "type=bind,source=$temporaryDirectory,target=/backup,readonly",
            $HelperImage, "python", "-c", $python
        )
    }

    $rootEnvironment = Join-Path $temporaryDirectory "environment\root.env"
    if (Test-Path $rootEnvironment) {
        Copy-Item -LiteralPath $rootEnvironment -Destination (Join-Path $repoRoot ".env") -Force
    }
    $frontendEnvironment = Join-Path $temporaryDirectory "environment\frontend.env.local"
    if (Test-Path $frontendEnvironment) {
        Copy-Item -LiteralPath $frontendEnvironment -Destination (Join-Path $repoRoot "frontend\.env.local") -Force
    }

    if (-not $SkipStart) {
        Write-Host "Starting the restored project..."
        Invoke-External docker @("compose", "-p", $ProjectName, "up", "-d", "--build")
        Invoke-External docker @("compose", "-p", $ProjectName, "ps")
    }
    Write-Host "Migration package imported successfully."
} finally {
    Remove-Item -LiteralPath $temporaryDirectory -Recurse -Force -ErrorAction SilentlyContinue
}
