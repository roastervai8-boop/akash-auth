# AKASH AUTH - AUTO UPDATE watcher (Netlify + GitHub + Render, one loop).
#
#   powershell -ExecutionPolicy Bypass -File scripts\watch-update.ps1
#   powershell -ExecutionPolicy Bypass -File scripts\watch-update.ps1 -Once
#
# Watches backend/ frontend/ render.yaml newserver.env and, on change,
# runs scripts\auto-update.ps1 which does:
#     bump -> build panel -> Netlify deploy -> git push -> Render deploy -> verify
#
# Netlify + Render both rebuild from the same GitHub push, so one push
# updates the panel (Netlify) and the API (Render) together.
param(
  [int]$IntervalSec = 20,
  [switch]$Once
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
Set-Location $Root

$watched = @("backend", "frontend\src", "frontend\package.json", "render.yaml", "newserver.env")
$stateFile = Join-Path $Root "logs\watch.state.json"

function Get-Fingerprint {
  $sb = New-Object System.Text.StringBuilder
  foreach ($rel in $watched) {
    $p = Join-Path $Root $rel
    if (-not (Test-Path $p)) { continue }
    $items = Get-ChildItem $p -Recurse -File -ErrorAction SilentlyContinue |
      Where-Object { $_.FullName -notmatch "node_modules|\.next|__pycache__|\.venv|deploy-static|\.git" } |
      Sort-Object FullName
    foreach ($f in $items) {
      [void]$sb.Append($f.FullName).Append("|").Append($f.Length).Append("|").Append($f.LastWriteTimeUtc.Ticks).Append("`n")
    }
  }
  return (Get-FileHash -InputStream ([IO.MemoryStream]::new([Text.Encoding]::UTF8.GetBytes($sb.ToString()))) -Algorithm SHA256).Hash
}

if (-not (Test-Path (Join-Path $Root "logs"))) { New-Item -ItemType Directory -Force -Path (Join-Path $Root "logs") | Out-Null }

$last = Get-Fingerprint
@{ fingerprint = $last; at = (Get-Date).ToString("s") } | ConvertTo-Json | Set-Content $stateFile -Encoding UTF8
Write-Host "watch-update: armed, fp=$($last.Substring(0,12)) every ${IntervalSec}s"

if ($Once) {
  Write-Host "watch-update: -Once given, nothing to compare yet"
  exit 0
}

while ($true) {
  Start-Sleep -Seconds $IntervalSec
  $now = Get-Fingerprint
  if ($now -ne $last) {
    Write-Host ""
    Write-Host "watch-update: change detected, running pipeline" -ForegroundColor Cyan
    $last = $now
    @{ fingerprint = $now; at = (Get-Date).ToString("s"); ran = $true } | ConvertTo-Json | Set-Content $stateFile -Encoding UTF8
    try {
      & powershell -ExecutionPolicy Bypass -File (Join-Path $Root "scripts\auto-update.ps1")
    } catch {
      Write-Host "watch-update: pipeline failed: $($_.Exception.Message)" -ForegroundColor Red
    }
    # re-baseline after the pipeline itself touched files (version bump, deploy-static)
    $last = Get-Fingerprint
    @{ fingerprint = $last; at = (Get-Date).ToString("s") } | ConvertTo-Json | Set-Content $stateFile -Encoding UTF8
  }
}
