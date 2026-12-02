param([string]$ProjectPath = $env:QIANFAN_ERP_DIR)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
if (-not $ProjectPath) { $ProjectPath = Join-Path (Split-Path -Parent $root) 'xiaohs\qianfan-erp' }
$url = 'http://127.0.0.1:4318'
function Test-Qianfan {
    try {
        $page = Invoke-WebRequest -UseBasicParsing -Uri $url -TimeoutSec 2
        return $page.Content.Contains('搬家台 · 商品搬家 ERP')
    } catch { return $false }
}
if (Test-Qianfan) { Write-Output "$url/#migrate"; return }
if (Get-NetTCPConnection -State Listen -LocalPort 4318 -ErrorAction SilentlyContinue) { throw '4318 已被其他服务占用。' }
if ((Get-Content (Join-Path $ProjectPath 'package.json') -Raw | ConvertFrom-Json).name -ne 'qianfan-migration-erp') { throw '请选择原搬家台项目目录。' }
$before = $env:PORT
try {
    $env:PORT = '4318'
    $proc = Start-Process -FilePath (Get-Command node.exe).Source -ArgumentList '--env-file-if-exists=.env','server.mjs' -WorkingDirectory $ProjectPath -WindowStyle Hidden -PassThru
} finally { $env:PORT = $before }
for ($i = 0; $i -lt 20; $i++) {
    if (Test-Qianfan) { Write-Output "$url/#migrate"; return }
    if ($proc.HasExited) { break }
    Start-Sleep -Milliseconds 300
}
throw '搬家台启动失败，请在原项目目录运行 npm.cmd start 查看错误。'
