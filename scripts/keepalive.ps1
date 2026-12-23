# AKASH AUTH - keep the free API instance awake.
#
#   powershell -ExecutionPolicy Bypass -File scripts\keepalive.ps1
#
# Render's free plan sleeps the API after a stretch without incoming requests,
# and the free Postgres sleeps with it. A sleeping service answers the next call
# with a 502 while the container boots, so the first user of the hour sees
# "connecting" and calls it downtime. Nothing else in the project prevents that;
# this does.
#
# Two URLs on purpose: /api/health proves the process is up, /api/health/db
# forces a real "select 1" so the database stays warm too.
#
# scripts/keepalive.workflow.yml does the same job from GitHub's runners 24/7
# once the deploy PAT gets the workflow scope. Until then this runs from here.

$ErrorActionPreference = "Continue"
$Root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)

$api = "https://akash-auth-api.onrender.com"
foreach ($file in @((Join-Path $Root "newserver.env"), (Join-Path $Root "scripts\deploy.env"))) {
  if (-not (Test-Path $file)) { continue }
  foreach ($line in Get-Content $file) {
    if ($line -match '^\s*API_URL\s*=\s*(.+)$') { $api = $Matches[1].Trim().Trim('"').TrimEnd("/") }
  }
}

$logDir = Join-Path $Root "logs"
if (-not (Test-Path $logDir)) { New-Item -ItemType Directory -Path $logDir | Out-Null }
$log = Join-Path $logDir "keepalive.log"

function Probe($path, $secs) {
  try {
    $r = Invoke-WebRequest -Uri "$api$path" -UseBasicParsing -TimeoutSec $secs
    return @{ code = [int]$r.StatusCode; body = $r.Content.Trim() }
  } catch {
    $code = 0
    if ($_.Exception.Response) { $code = [int]$_.Exception.Response.StatusCode }
    return @{ code = $code; body = $_.Exception.Message }
  }
}

# A sleeping instance fails the first call by design - that call is what wakes
# it. Retry before declaring anything wrong, or the log fills with false alarms.
$result = $null
$tries = 0
while ($tries -lt 3) {
  $tries++
  $h = Probe "/api/health" 75
  if ($h.code -eq 200) {
    $d = Probe "/api/health/db" 30
    $result = @{ api = $h; db = $d; tries = $tries }
    break
  }
  $result = @{ api = $h; db = $null; tries = $tries }
  if ($tries -lt 3) { Start-Sleep -Seconds 20 }
}

$stamp = (Get-Date).ToString("s")
$dbState = if ($result.db) { "$($result.db.code) $($result.db.body)" } else { "-" }
$line = "$stamp  api=$($result.api.code) $($result.api.body)  db=$dbState  tries=$($result.tries)"
Add-Content -Path $log -Value $line

# Keep the log bounded; it is a heartbeat, not an archive.
if ((Get-Item $log).Length -gt 200kb) {
  Get-Content $log -Tail 2000 | Set-Content $log -Encoding UTF8
}

Write-Host $line
if ($result.api.code -ne 200) { exit 1 }
