[CmdletBinding()]
param(
    [ValidateSet("light", "offline")]
    [string]$Mode = "light",
    [ValidateSet("dev", "portable", "release")]
    [string]$BuildProfile = "portable",
    [string]$FixedRuntimePath = "",
    [string]$EngineDir = "",
    [switch]$SkipCargoBuild
)

$ErrorActionPreference = "Stop"
$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$tauriDir = Join-Path $repoRoot "desktop\src-tauri"
$distRoot = Join-Path $repoRoot "dist"
$outName = "ModQA-Desktop-$Mode-win-x64"
$stageDir = Join-Path $distRoot $outName
$zipPath = Join-Path $distRoot "$outName.zip"
$sumsPath = Join-Path $distRoot "$outName.SHA256SUMS.txt"

if ($Mode -eq "offline") {
    if (-not $FixedRuntimePath -or -not (Test-Path -LiteralPath $FixedRuntimePath -PathType Container)) {
        throw "Offline mode requires -FixedRuntimePath pointing to an extracted WebView2 Fixed Runtime directory."
    }
}

if (-not $SkipCargoBuild) {
    $env:Path = "$env:USERPROFILE\.cargo\bin;$env:Path"
    Push-Location $tauriDir
    try {
        cargo build --release
        if ($LASTEXITCODE -ne 0) {
            throw "cargo build --release failed with exit code $LASTEXITCODE"
        }
    } finally {
        Pop-Location
    }
}

$exeSrc = Join-Path $tauriDir "target\release\modqa-desktop.exe"
if (-not (Test-Path -LiteralPath $exeSrc -PathType Leaf)) {
    throw "Desktop binary not found: $exeSrc"
}

if (-not $EngineDir) {
    $EngineDir = Join-Path $distRoot "modqa"
}

if (Test-Path -LiteralPath $stageDir) {
    $rootPrefix = [System.IO.Path]::GetFullPath($distRoot).TrimEnd("\") + "\"
    $resolved = [System.IO.Path]::GetFullPath($stageDir)
    if (-not $resolved.StartsWith($rootPrefix, [System.StringComparison]::OrdinalIgnoreCase)) {
        throw "Refusing to remove directory outside dist/: $resolved"
    }
    Remove-Item -LiteralPath $stageDir -Recurse -Force
}

New-Item -ItemType Directory -Path $stageDir -Force | Out-Null
Copy-Item -LiteralPath $exeSrc -Destination (Join-Path $stageDir "ModQA.exe")

# Copy README / licenses if present
foreach ($doc in @("README.md", "LICENSE")) {
    $p = Join-Path $repoRoot $doc
    if (Test-Path -LiteralPath $p -PathType Leaf) {
        Copy-Item -LiteralPath $p -Destination (Join-Path $stageDir $doc)
    }
}

# Bundle standalone Python QA engine (built by packaging/build_windows.ps1)
$engineExe = Join-Path $EngineDir "modqa.exe"
$pluginCoreExe = Join-Path $EngineDir "bethesda-plugin-core.exe"
if (Test-Path -LiteralPath $engineExe -PathType Leaf) {
    if ($BuildProfile -in @("portable", "release") -and -not (Test-Path -LiteralPath $pluginCoreExe -PathType Leaf)) {
        throw "[$BuildProfile] Bethesda Plugin Core is missing at $pluginCoreExe. Build the core and rebuild the engine with packaging/build_windows.ps1."
    }
    $engineDst = Join-Path $stageDir "engine"
    Copy-Item -LiteralPath $EngineDir -Destination $engineDst -Recurse
    $stagedJava = Join-Path $engineDst "runtime\java\bin\java.exe"
    if ($BuildProfile -in @("portable", "release") -and -not (Test-Path -LiteralPath $stagedJava -PathType Leaf)) {
        throw "[$BuildProfile] Embedded Java runtime not found at $stagedJava. Rebuild engine with packaging/build_windows.ps1."
    }
} elseif ($BuildProfile -in @("portable", "release")) {
    throw "[$BuildProfile] Engine bundle not found at $engineExe. Run packaging/build_windows.ps1 first (or pass -BuildProfile dev)."
} else {
    Write-Warning "[dev] Engine bundle not found at $engineExe. Continuing without embedded engine."
}

if ($BuildProfile -eq "release") {
    $stagedEngine = Join-Path $stageDir "engine\modqa.exe"
    $probe = '{"request_id":"rel1","method":"engine.info","params":{"protocol_version":"1.0"}}' | & $stagedEngine worker --stdio
    if ($LASTEXITCODE -ne 0) {
        throw "[release] Staged engine failed worker handshake probe (exit $LASTEXITCODE): $probe"
    }
    try {
        $probeJson = ($probe | Select-Object -First 1) | ConvertFrom-Json
    } catch {
        throw "[release] Staged engine returned invalid probe JSON: $probe"
    }
    if (-not $probeJson.ok -or -not $probeJson.result.engine_version) {
        throw "[release] Staged engine probe missing ok=true or engine_version: $probe"
    }
}

# Bundle WebView2 Fixed Runtime for 100% offline/LTSC mode
if ($Mode -eq "offline") {
    $wvDst = Join-Path $stageDir "WebView2Runtime"
    Copy-Item -LiteralPath $FixedRuntimePath -Destination $wvDst -Recurse
}

# Sanity check: ensure no user projects or temporary QA artifacts leaked into bundle
$forbidden = Get-ChildItem -Path $stageDir -Recurse -Force | Where-Object {
    $_.Name -in @(".qa_backups", ".qa_journal", ".qa_decisions.json", ".qa_review_state.json", "desktop_settings.json") -or
    $_.Name -like "*.sqlite*"
}
if ($forbidden) {
    throw "Forbidden user/temporary files detected in bundle: $($forbidden.FullName -join ', ')"
}

if (Test-Path -LiteralPath $zipPath) {
    Remove-Item -LiteralPath $zipPath -Force
}

$sevenZip = (Get-Command "7z.exe" -ErrorAction SilentlyContinue | Select-Object -ExpandProperty Source -First 1)
if (-not $sevenZip -and (Test-Path -LiteralPath "C:\Program Files\7-Zip\7z.exe" -PathType Leaf)) {
    $sevenZip = "C:\Program Files\7-Zip\7z.exe"
}
$tarExe = (Get-Command "tar.exe" -ErrorAction SilentlyContinue | Select-Object -ExpandProperty Source -First 1)

if ($sevenZip) {
    Write-Output "Compressing with 7z (multi-threaded)..."
    Push-Location $stageDir
    try {
        & $sevenZip a -tzip -mx=5 -mmt=on $zipPath "*" | Out-Null
        if ($LASTEXITCODE -ne 0) {
            throw "7z compression failed with exit code $LASTEXITCODE"
        }
    } finally {
        Pop-Location
    }
} elseif ($tarExe) {
    Write-Output "Compressing with tar.exe (libarchive)..."
    Push-Location $stageDir
    try {
        & $tarExe -a -cf $zipPath *
        if ($LASTEXITCODE -ne 0) {
            throw "tar.exe compression failed with exit code $LASTEXITCODE"
        }
    } finally {
        Pop-Location
    }
} else {
    Write-Output "Compressing with Compress-Archive (fallback)..."
    Compress-Archive -Path (Join-Path $stageDir "*") -DestinationPath $zipPath -CompressionLevel Optimal
}

$exeHash = (Get-FileHash -LiteralPath (Join-Path $stageDir "ModQA.exe") -Algorithm SHA256).Hash
$zipHash = (Get-FileHash -LiteralPath $zipPath -Algorithm SHA256).Hash
$zipSizeMB = [math]::Round((Get-Item -LiteralPath $zipPath).Length / 1MB, 2)

@(
    "$exeHash  ModQA.exe"
    "$zipHash  $(Split-Path -Leaf $zipPath)"
) | Set-Content -Path $sumsPath -Encoding UTF8

Write-Output "Built archive: $zipPath ($zipSizeMB MB)"
Write-Output "Checksums: $sumsPath"
