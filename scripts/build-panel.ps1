# AKASH AUTH - build the Next.js panel for a static Netlify deploy (Windows, no bash).
#   powershell -ExecutionPolicy Bypass -File scripts\build-panel.ps1
param(
  [string]$OutDir = "",
  [switch]$SkipBump
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
Set-Location $Root

# --- toolchain -------------------------------------------------------------
$NodeRoot = "$env:LOCALAPPDATA\akash-tools\node-v26.15.1-win-x64"
if (Test-Path $NodeRoot) { $env:Path = "$NodeRoot;$env:APPDATA\npm;$env:Path" }
if (-not (Get-Command node -ErrorAction SilentlyContinue)) {
  throw "node not found. Install it or set NODE_ROOT."
}

# --- config ----------------------------------------------------------------
$envFile = Join-Path $Root "newserver.env"
$cfg = @{}
if (Test-Path $envFile) {
  foreach ($line in Get-Content $envFile) {
    $t = $line.Trim()
    if ($t -eq "" -or $t.StartsWith("#")) { continue }
    $i = $t.IndexOf("=")
    if ($i -lt 1) { continue }
    $k = $t.Substring(0, $i).Trim()
    $v = $t.Substring($i + 1).Trim().Trim('"').Trim("'")
    if (-not $cfg.ContainsKey($k)) { $cfg[$k] = $v }
  }
}
$apiUrl = if ($cfg["API_URL"]) { $cfg["API_URL"].TrimEnd("/") } else { "https://akash-auth-api.onrender.com" }
$share  = if ($cfg["API_SHARE_CODE"]) { $cfg["API_SHARE_CODE"] } else { "" }
if (-not $OutDir) { $OutDir = Join-Path $Root "deploy-static" }

# --- version bump ----------------------------------------------------------
function Read-Version {
  $p = Join-Path $Root "backend\app\version.py"
  $m = [regex]::Match((Get-Content $p -Raw), '(\d+\.\d+\.\d+)')
  return $m.Value
}
function Bump-Version {
  $front = Join-Path $Root "frontend\src\lib\site-version.ts"
  $back  = Join-Path $Root "backend\app\version.py"
  $m = [regex]::Match((Get-Content $front -Raw), '(\d+)\.(\d+)\.(\d+)')
  $new = "{0}.{1}.{2}" -f [int]$m.Groups[1].Value, [int]$m.Groups[2].Value, ([int]$m.Groups[3].Value + 1)
  (Get-Content $front -Raw) -replace '\d+\.\d+\.\d+', $new | Set-Content $front -NoNewline -Encoding UTF8
  (Get-Content $back  -Raw) -replace '\d+\.\d+\.\d+', $new | Set-Content $back  -NoNewline -Encoding UTF8
  return $new
}

$prev = Read-Version
if ($SkipBump) { $version = $prev } else { $version = Bump-Version }
Write-Host "build-panel: v$prev -> v$version  (API $apiUrl)"

# --- deploy status ---------------------------------------------------------
# Bake a snapshot of the three services into the panel. It is the fallback the
# dashboard shows when the API is cold, and the only source for Netlify.
# The panel overlays the live reading from GET /api/status on top of it, which
# is what fixes the "GitHub and Render are one version behind" drift: this
# function runs before the push and before Render rebuilds, so its own numbers
# can never describe the release that is about to land.
#   GitHub  -> last commit on the branch (REST API, token from deploy.env)
#   Netlify -> last published deploy (REST API, token from deploy.env)
#   Render  -> /api/health version + the deploy time from this run
function Get-DeployStatus {
  param([string]$Ver, [string]$Api)
  $dCfg = @{}
  $dPath = Join-Path $Root "scripts\deploy.env"
  if (Test-Path $dPath) {
    foreach ($line in Get-Content $dPath) {
      $t = $line.Trim()
      if ($t -eq "" -or $t.StartsWith("#")) { continue }
      $i = $t.IndexOf("=")
      if ($i -lt 1) { continue }
      $dCfg[$t.Substring(0, $i).Trim()] = $t.Substring($i + 1).Trim().Trim('"').Trim("'")
    }
  }
  $nowUtc = (Get-Date).ToUniversalTime().ToString("o")

  # GitHub
  $ghVer = $null; $ghAt = $null; $ghSha = $null; $ghMsg = $null
  try {
    $ghHeaders = @{ "User-Agent" = "akash-auth-build"; Accept = "application/vnd.github+json" }
    if ($dCfg["GITHUB_TOKEN"]) { $ghHeaders["Authorization"] = "Bearer $($dCfg['GITHUB_TOKEN'])" }
    $owner = if ($dCfg["GITHUB_OWNER"]) { $dCfg["GITHUB_OWNER"] } else { "roastervai8-boop" }
    $repo = if ($dCfg["GITHUB_REPO"]) { $dCfg["GITHUB_REPO"] } else { "akash-auth" }
    $branch = if ($dCfg["GITHUB_BRANCH"]) { $dCfg["GITHUB_BRANCH"] } else { "main" }
    $c = Invoke-RestMethod "https://api.github.com/repos/$owner/$repo/commits/$branch" -Headers $ghHeaders -TimeoutSec 30
    $ghAt = $c.commit.committer.date
    $ghSha = $c.sha.Substring(0, 7)
    $ghMsg = ($c.commit.message -split "`n")[0]
    $m = [regex]::Match($ghMsg, 'v?(\d+\.\d+\.\d+)')
    if ($m.Success) { $ghVer = $m.Groups[1].Value }
  } catch { Write-Host "   !! github status: $($_.Exception.Message)" }

  # Netlify
  $nfVer = $null; $nfAt = $null; $nfId = $null
  try {
    $siteId = $dCfg["NETLIFY_SITE_ID"]
    if ($siteId -and $dCfg["NETLIFY_AUTH_TOKEN"]) {
      $nfHeaders = @{ Authorization = "Bearer $($dCfg['NETLIFY_AUTH_TOKEN'])" }
      $deploys = Invoke-RestMethod "https://api.netlify.com/api/v1/sites/$siteId/deploys?per_page=1" -Headers $nfHeaders -TimeoutSec 30
      if ($deploys -and $deploys.Count -gt 0) {
        $nfId = $deploys[0].id
        $nfAt = if ($deploys[0].published_at) { $deploys[0].published_at } else { $deploys[0].created_at }
      }
    }
  } catch { Write-Host "   !! netlify status: $($_.Exception.Message)" }

  # Render (live API version + reachability)
  $rnVer = $null; $rnOk = $false
  try {
    $h = Invoke-RestMethod "$Api/api/health" -TimeoutSec 20
    $rnVer = "$($h.version)"
    $rnOk = $true
  } catch { }

  # Netlify serves the build we just produced, so its version is $Ver.
  if (-not $nfVer) { $nfVer = $Ver }
  if (-not $ghVer) { $ghVer = $Ver }
  if (-not $rnVer) { $rnVer = $Ver }

  return [ordered]@{
    generated_at = $nowUtc
    github  = [ordered]@{ version = $ghVer; deployed_at = $ghAt;  sha = $ghSha; message = $ghMsg }
    netlify = [ordered]@{ version = $nfVer; deployed_at = $nfAt;  deploy_id = $nfId }
    render  = [ordered]@{ version = $rnVer; deployed_at = $nowUtc; online = $rnOk; url = $Api }
  }
}

$statusObj = Get-DeployStatus -Ver $version -Api $apiUrl
$statusFile = Join-Path $Root "frontend\src\lib\deploy-status.json"
$statusObj | ConvertTo-Json -Depth 5 | Set-Content $statusFile -Encoding UTF8
Write-Host "build-panel: deploy status -> github v$($statusObj.github.version) / netlify v$($statusObj.netlify.version) / render v$($statusObj.render.version)"

# --- build -----------------------------------------------------------------
$env:NEXT_PUBLIC_API_URL        = $apiUrl
$env:NEXT_PUBLIC_API_SHARE_CODE = $share
$env:NEXT_TELEMETRY_DISABLED    = "1"
$env:NEXT_NO_BUILD_WORKER       = "1"
$env:NODE_OPTIONS               = ""
$buildDir = ".next-auto"

Set-Location (Join-Path $Root "frontend")
Remove-Item $buildDir -Recurse -Force -ErrorAction SilentlyContinue
$env:NEXT_DIST_DIR = $buildDir
& node "node_modules/next/dist/bin/next" build
if ($LASTEXITCODE -ne 0) { throw "next build failed" }

# --- collect static output -------------------------------------------------
$out = $OutDir
Remove-Item $out -Recurse -Force -ErrorAction SilentlyContinue
New-Item -ItemType Directory -Force -Path $out | Out-Null

$src = Join-Path $buildDir "server\app"
foreach ($page in @("index.html", "reseller.html")) {
  $f = Join-Path $src $page
  if (Test-Path $f) { Copy-Item $f (Join-Path $out $page) -Force }
}
$nf = Join-Path $buildDir "server\pages\404.html"
if (Test-Path $nf) { Copy-Item $nf (Join-Path $out "404.html") -Force }

# static assets: create destination first, then copy contents (avoids
# "Container cannot be copied onto existing leaf item")
$staticSrc = Join-Path $buildDir "static"
$staticDst = Join-Path $out "_next\static"
if (Test-Path $staticSrc) {
  New-Item -ItemType Directory -Force -Path $staticDst | Out-Null
  Copy-Item -Path (Join-Path $staticSrc "*") -Destination $staticDst -Recurse -Force
}

if (Test-Path "public") {
  New-Item -ItemType Directory -Force -Path $out | Out-Null
  Copy-Item -Path "public\*" -Destination $out -Recurse -Force
}

if (-not (Test-Path (Join-Path $Root "logs"))) { New-Item -ItemType Directory -Force -Path (Join-Path $Root "logs") | Out-Null }

Set-Location $Root
@{ version = $version; api = $apiUrl; out = $out } | ConvertTo-Json | Set-Content (Join-Path $Root "logs\build-panel.state.json") -Encoding UTF8
Write-Host "build-panel: ok -> $out (v$version)"
