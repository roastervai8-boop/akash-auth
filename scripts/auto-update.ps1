# AKASH AUTH - ONE COMMAND auto-update (Windows native, no bash).
#   powershell -ExecutionPolicy Bypass -File scripts\auto-update.ps1
#   powershell -ExecutionPolicy Bypass -File scripts\auto-update.ps1 -SkipPush
#   powershell -ExecutionPolicy Bypass -File scripts\auto-update.ps1 -SkipBump
#
# Pipeline:  bump version -> build panel -> deploy to Netlify -> git push -> verify
param(
  [switch]$SkipBump,
  [switch]$SkipPush,
  [switch]$SkipDeploy,
  [string]$Alias = ""
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
Set-Location $Root

# --- toolchain -------------------------------------------------------------
$NodeRoot = "$env:LOCALAPPDATA\akash-tools\node-v26.15.1-win-x64"
if (Test-Path $NodeRoot) { $env:Path = "$NodeRoot;$env:APPDATA\npm;$env:Path" }
$GitBash = "$env:LOCALAPPDATA\Programs\WorkBuddyAI\versions\5.12.5\resources\vendor\PortableGit\bin\bash.exe"
if (-not (Test-Path $GitBash)) {
  $found = Get-ChildItem "$env:LOCALAPPDATA\Programs\WorkBuddyAI\versions" -Directory -ErrorAction SilentlyContinue |
    Sort-Object Name -Descending |
    ForEach-Object { Join-Path $_.FullName "resources\vendor\PortableGit\bin\bash.exe" } |
    Where-Object { Test-Path $_ } | Select-Object -First 1
  if ($found) { $GitBash = $found }
}
# Windows has no git on PATH by default in this session: the desktop shipping
# with git (or Git for Windows) provides it.
if (-not (Get-Command git -ErrorAction SilentlyContinue)) {
  foreach ($candidate in @(
      "$env:LOCALAPPDATA\Programs\WorkBuddyAI\versions\5.13.4\resources\vendor\PortableGit\cmd",
      "$env:LOCALAPPDATA\Programs\WorkBuddyAI\versions\5.13.4\resources\vendor\PortableGit\bin",
      "C:\Program Files\Git\cmd",
      "C:\Program Files\Git\bin")) {
    if (Test-Path (Join-Path $candidate "git.exe")) { $env:Path = "$candidate;$env:Path"; break }
  }
}

# --- load scripts\deploy.env ----------------------------------------------
$cfg = @{}
$envPath = Join-Path $Root "scripts\deploy.env"
if (Test-Path $envPath) {
  foreach ($line in Get-Content $envPath) {
    $t = $line.Trim()
    if ($t -eq "" -or $t.StartsWith("#")) { continue }
    $i = $t.IndexOf("=")
    if ($i -lt 1) { continue }
    $cfg[$t.Substring(0, $i).Trim()] = $t.Substring($i + 1).Trim().Trim('"').Trim("'")
  }
}
$netlifyToken = $cfg["NETLIFY_AUTH_TOKEN"]
$siteId       = $cfg["NETLIFY_SITE_ID"]
$siteUrl      = $cfg["NETLIFY_SITE_URL"]
$ghToken      = $cfg["GITHUB_TOKEN"]
$ghOwner      = $cfg["GITHUB_OWNER"]
$ghRepo       = $cfg["GITHUB_REPO"]
$ghBranch     = if ($cfg["GITHUB_BRANCH"]) { $cfg["GITHUB_BRANCH"] } else { "main" }

# --- api url from newserver.env -------------------------------------------
$apiUrl = "https://akash-auth-api.onrender.com"
$nsPath = Join-Path $Root "newserver.env"
if (Test-Path $nsPath) {
  foreach ($line in Get-Content $nsPath) {
    if ($line -match '^\s*API_URL\s*=\s*(.+)$') { $apiUrl = $Matches[1].Trim().TrimEnd("/") }
  }
}

function Step($msg) { Write-Host ""; Write-Host "== $msg" -ForegroundColor Cyan }
function Ok($msg)   { Write-Host "   ok: $msg" -ForegroundColor Green }
function Warn($msg) { Write-Host "   !! $msg" -ForegroundColor Yellow }

$started = Get-Date
$report = [ordered]@{ started = $started.ToString("s"); steps = [ordered]@{} }

# == 0. backend gate ========================================================
# The watcher fires this pipeline twenty seconds after ANY change under
# backend/, so a file caught mid-save used to be bumped, built, pushed and
# deployed to Render as-is. A syntax error or a missing import then crashes the
# container at startup and every client sits on "connecting" until the next
# good push - which is downtime the owner never asked for.
#
# Nothing ships until the backend both compiles and imports. Cheap enough to
# pay on every run (about a second), and it fails before the version bump, so a
# rejected run leaves no trace in git.
Step "0/5 backend gate (compile + import)"
$gatePy = Join-Path $Root "backend\.venv\Scripts\python.exe"
if (-not (Test-Path $gatePy)) { $gatePy = "python" }

$gateSrc = @'
import compileall, os, sys
sys.path.insert(0, os.getcwd())  # run from backend/, so "app" is importable
ok = bool(compileall.compile_dir("app", quiet=2, force=True))
for name in ("init_db.py", "prepare_db.py", "bootstrap_admin.py"):
    ok = bool(compileall.compile_file(name, quiet=2, force=True)) and ok
if not ok:
    print("BACKEND GATE: python will not compile", file=sys.stderr)
    raise SystemExit(1)
import app.main
from app.version import API_VERSION
print("BACKEND GATE: ok v" + API_VERSION)
'@

# Passed as a file, never as -c: PowerShell 5.1 strips the embedded double
# quotes when it builds a native command line, which breaks any multi-line
# python that contains string literals.
$gateFile = Join-Path $env:TEMP "akash_gate_$PID.py"
Set-Content -Path $gateFile -Value $gateSrc -Encoding UTF8

# Development settings: importing the app must not touch the production
# database, and the production secret checks are irrelevant to this question.
$gateKeys = @("ENVIRONMENT", "DATABASE_URL", "JWT_SECRET", "APP_SECRET_MASTER_KEY")
$gateSaved = @{}
foreach ($k in $gateKeys) { $gateSaved[$k] = (Get-Item -LiteralPath "Env:$k" -ErrorAction SilentlyContinue).Value }
Set-Item -LiteralPath "Env:ENVIRONMENT" -Value "development"
Set-Item -LiteralPath "Env:DATABASE_URL" -Value "sqlite+aiosqlite:///:memory:"
Set-Item -LiteralPath "Env:JWT_SECRET" -Value "gate-jwt-secret-0123456789-abcdefghijklmnop"
Set-Item -LiteralPath "Env:APP_SECRET_MASTER_KEY" -Value "gate-master-key-0123456789-abcdefghijklmnop"
try {
  # A traceback on stderr is the whole point of a failing gate. Under
  # ErrorActionPreference=Stop, 2>&1 turns that stderr into a terminating
  # ErrorRecord and we lose both the message and the exit code.
  $ErrorActionPreference = "Continue"
  Push-Location (Join-Path $Root "backend")
  $gateOut = & $gatePy -B $gateFile 2>&1
  $gateCode = $LASTEXITCODE
} finally {
  Pop-Location
  $ErrorActionPreference = "Stop"
  Remove-Item $gateFile -Force -ErrorAction SilentlyContinue
  foreach ($k in $gateKeys) {
    if ($null -eq $gateSaved[$k]) { Remove-Item -LiteralPath "Env:$k" -ErrorAction SilentlyContinue }
    else { Set-Item -LiteralPath "Env:$k" -Value $gateSaved[$k] }
  }
}
if ($gateCode -ne 0) {
  $gateOut | ForEach-Object { Write-Host "   $_" -ForegroundColor Yellow }
  throw "backend gate rejected this build - nothing was bumped, pushed or deployed"
}
Ok ($gateOut | Select-Object -Last 1)
$report.steps.gate = "ok"

# == 1. build ==============================================================
Step "1/5 build panel"
$buildArgs = @("-ExecutionPolicy", "Bypass", "-File", (Join-Path $Root "scripts\build-panel.ps1"))
if ($SkipBump) { $buildArgs += "-SkipBump" }
& powershell @buildArgs
if ($LASTEXITCODE -ne 0) { throw "build failed" }

$statePath = Join-Path $Root "logs\build-panel.state.json"
$buildState = Get-Content $statePath -Raw | ConvertFrom-Json
$version = $buildState.version
Ok "built v$version"

# keep a raw copy of the frontend scope for Netlify base=frontend deploys
$deployDir = Join-Path $Root "deploy-static"
if (-not (Test-Path $deployDir)) { throw "deploy-static missing after build" }
$report.steps.build = "v$version"

# == 2. deploy to Netlify ==================================================
if (-not $SkipDeploy) {
  Step "2/5 netlify deploy"
  if (-not $netlifyToken) { throw "NETLIFY_AUTH_TOKEN missing in scripts\deploy.env" }
  if (-not $siteId)       { throw "NETLIFY_SITE_ID missing in scripts\deploy.env" }
  $env:NETLIFY_AUTH_TOKEN = $netlifyToken

  $aliasArg = if ($Alias) { $Alias } else { "" }
  $deployJsonPath = Join-Path $env:TEMP "akash_netlify_deploy_$PID.json"
  & netlify deploy --dir $deployDir --no-build --site $siteId --json 2>&1 | Set-Content -Path $deployJsonPath -Encoding UTF8
  $rawOut = Get-Content $deployJsonPath -Raw
  Remove-Item $deployJsonPath -Force -ErrorAction SilentlyContinue
  if ($LASTEXITCODE -ne 0) {
    Write-Host $rawOut
    throw "netlify deploy failed"
  }
  $deployInfo = $null
  try {
    $m = [regex]::Match($rawOut, '(?s)\{.*\}')
    if ($m.Success) { $deployInfo = $m.Value | ConvertFrom-Json }
  } catch { }
  if ($deployInfo -and $deployInfo.deploy_id) {
    Ok "draft deploy $($deployInfo.deploy_id) -> $($deployInfo.deploy_url)"
    # Promote via the REST API directly: `netlify api` mangles the JSON body
    # under PowerShell, which silently left the site on the old deploy.
    $promoteHeaders = @{
      Authorization  = "Bearer $netlifyToken"
      "Content-Type" = "application/json"
    }
    $promoteBody = "{`"deploy_id`":`"$($deployInfo.deploy_id)`"}"
    try {
      Invoke-RestMethod -Uri "https://api.netlify.com/api/v1/sites/$siteId/deploys/$($deployInfo.deploy_id)/restore" -Method Post -Headers $promoteHeaders -Body $promoteBody -TimeoutSec 90 | Out-Null
      Ok "production unlocked"
    } catch {
      Warn "promote failed: $($_.Exception.Message)"
    }
    $report.steps.deploy = $deployInfo.deploy_url
  } else {
    Warn "deploy ran but no deploy_id parsed"
    $report.steps.deploy = "unknown"
  }
} else {
  Step "2/5 netlify deploy (skipped)"
}

# == 3. git push ===========================================================
if (-not $SkipPush) {
  Step "3/5 git push -> triggers Netlify build"
  if ($ghToken) {
    $remote = "https://$ghToken@github.com/$ghOwner/$ghRepo.git"
    try {
      $env:GIT_ASKPASS = "echo"
      $env:GIT_TERMINAL_PROMPT = "0"
      git -c core.quotepath=false add -A
      git -c core.quotepath=false commit -m "auto: v$version" -q 2>$null
      if ($LASTEXITCODE -ne 0) { Warn "nothing new to commit (or commit failed)" }
      $pushOut = & git push $remote $ghBranch 2>&1 | Out-String
      if ($LASTEXITCODE -eq 0) {
        Ok "pushed to $ghOwner/$ghRepo`:$ghBranch"
        $report.steps.push = "ok"
      } else {
        Warn "git push failed: $($pushOut.Trim())"
        $report.steps.push = "failed"
      }
    } catch {
      Warn "git push failed: $($_.Exception.Message)"
      $report.steps.push = "failed"
    }
  } elseif (-not (Test-Path $GitBash)) {
    Warn "GITHUB_TOKEN missing and portable bash not found; skipping push"
  } else {
    $remote = "https://$ghToken@github.com/$ghOwner/$ghRepo.git"
    $script = @"
cd '$($Root -replace '\\','/')' 2>/dev/null || cd '/c/Users/AKASH/Desktop/keyauth by akash'
git config user.name 'Roaster Vai'
git config user.email 'roastervai8@gmail.com'
git add -A
git -c core.quotepath=false commit -m "auto: v$version" -q || echo 'nothing to commit'
git push '$remote' $ghBranch 2>&1 | tail -5
"@
    $tmp = Join-Path $env:TEMP "akash_push_$PID.sh"
    Set-Content -Path $tmp -Value $script -Encoding UTF8
    & $GitBash -lc "bash '$($tmp -replace '\\','/')'"
    Remove-Item $tmp -Force -ErrorAction SilentlyContinue
    Ok "pushed to $ghOwner/$ghRepo`:$ghBranch"
    $report.steps.push = "ok"
  }
} else {
  Step "3/5 git push (skipped)"
}

# == 4. API health (Render rebuilds from the push above) ===================
Step "4/5 backend health (waiting for render deploy)"
$apiOk = $false
$apiVersion = ""
for ($i = 0; $i -lt 40; $i++) {
  try {
    $h = Invoke-RestMethod -Uri "$apiUrl/api/health" -TimeoutSec 45 -ErrorAction Stop
    $apiVersion = "$($h.version)"
    if ($apiVersion -eq $version) {
      Ok "api alive at v$apiVersion"
      $apiOk = $true
      break
    }
    Warn "api at v$apiVersion, waiting for v$version ($($i+1)/40)"
  } catch {
    Warn "api not up yet ($($i+1)/40): $($_.Exception.Message.Split([char]10)[0])"
  }
  Start-Sleep -Seconds 15
}
if ($apiOk) {
  $report.steps.api = "ok v$apiVersion"
} else {
  Warn "api still at v$apiVersion after ~10 min (Render free tier can be slow)"
  $report.steps.api = "stale: v$apiVersion"
}

# == 5. site verify ========================================================
Step "5/5 site verify"
try {
  $r = Invoke-WebRequest -Uri $siteUrl -TimeoutSec 45 -UseBasicParsing -ErrorAction Stop
  $hasVersion = ($r.Content -match [regex]::Escape($version))
  Ok "site $($r.StatusCode), v$version in html: $hasVersion"
  $report.steps.site = "http $($r.StatusCode) v$hasVersion"
} catch {
  Warn "site check failed: $($_.Exception.Message)"
  $report.steps.site = "fail"
}

# == report ================================================================
$report.finished = (Get-Date).ToString("s")
$report.duration_s = [int]((Get-Date) - $started).TotalSeconds
$report.version = $version
$report.api = $apiUrl
$report.site = $siteUrl
$report.status = "complete"

if (-not (Test-Path (Join-Path $Root "logs"))) { New-Item -ItemType Directory -Force -Path (Join-Path $Root "logs") | Out-Null }
$report | ConvertTo-Json -Depth 5 | Set-Content (Join-Path $Root "logs\auto_update.state.json") -Encoding UTF8

Write-Host ""
Write-Host "DONE v$version in $($report.duration_s)s" -ForegroundColor Green
Write-Host "  panel : $siteUrl"
Write-Host "  api   : $apiUrl"
Write-Host "  state : logs\auto_update.state.json"
