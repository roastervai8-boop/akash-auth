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
$apiUrl = if ($cfg["API_URL"]) { $cfg["API_URL"].TrimEnd("/") } else { "https://wbapp-8kvqt7yeqgcvpsxx7ihuzr.apps.workbuddy.host" }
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
