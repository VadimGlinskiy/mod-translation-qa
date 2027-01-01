[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [string]$JavaHome,
    [string]$LanguageToolHome = (Join-Path $env:USERPROFILE ".cache\language_tool_python"),
    [string]$HunspellAff,
    [string]$BethesdaPluginCoreExe,
    [switch]$Clean
)

$ErrorActionPreference = "Stop"
$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$pythonPath = Join-Path $repoRoot ".venv\Scripts\python.exe"
$javaHomePath = (Resolve-Path -LiteralPath $JavaHome).Path
$jlinkPath = Join-Path $javaHomePath "bin\jlink.exe"
$languageToolDirectory = Join-Path $LanguageToolHome "LanguageTool-6.8"
if (-not (Test-Path -LiteralPath $languageToolDirectory -PathType Container) -and (Test-Path -LiteralPath $LanguageToolHome -PathType Container)) {
    $candidates = Get-ChildItem -LiteralPath $LanguageToolHome -Directory -Filter "LanguageTool-*" -ErrorAction SilentlyContinue |
        Sort-Object LastWriteTime -Descending
    if ($candidates) {
        $languageToolDirectory = $candidates[0].FullName
        Write-Output "LanguageTool-6.8 not found; auto-selected: $languageToolDirectory"
    }
}
$outputRoot = Join-Path $repoRoot "dist"
$bundleRoot = Join-Path $outputRoot "modqa"
$workRoot = Join-Path $repoRoot "build\pyinstaller"

if (-not (Test-Path -LiteralPath $pythonPath -PathType Leaf)) {
    throw "Project Python environment not found. Run uv sync --locked --extra dev --python 3.12 first."
}
if (-not (Test-Path -LiteralPath $jlinkPath -PathType Leaf)) {
    throw "jlink.exe not found under JavaHome: $javaHomePath (pass a JDK, not a JRE)."
}
if (-not (Test-Path -LiteralPath $languageToolDirectory -PathType Container)) {
    throw "LanguageTool directory not found under: $LanguageToolHome"
}

$hunspellAffPath = $null
$hunspellDicPath = $null
if ($HunspellAff) {
    $hunspellAffPath = (Resolve-Path -LiteralPath $HunspellAff).Path
    $hunspellDicPath = [System.IO.Path]::ChangeExtension($hunspellAffPath, ".dic")
    if (-not (Test-Path -LiteralPath $hunspellDicPath -PathType Leaf)) {
        throw "Matching Hunspell .dic file not found: $hunspellDicPath"
    }
}

if (Test-Path -LiteralPath $bundleRoot) {
    $rootPrefix = [System.IO.Path]::GetFullPath($repoRoot).TrimEnd("\") + "\"
    $resolvedBundleRoot = [System.IO.Path]::GetFullPath($bundleRoot)
    if (-not $resolvedBundleRoot.StartsWith($rootPrefix, [System.StringComparison]::OrdinalIgnoreCase)) {
        throw "Refusing to remove a build output outside the repository: $resolvedBundleRoot"
    }
    Remove-Item -LiteralPath $resolvedBundleRoot -Recurse -Force
}

New-Item -ItemType Directory -Path $workRoot -Force | Out-Null
$arguments = @(
    "-m", "PyInstaller",
    "--noconfirm",
    "--onedir",
    "--console",
    "--name", "modqa",
    "--paths", (Join-Path $repoRoot "src"),
    "--collect-all", "mod_translation_qa",
    "--collect-all", "language_tool_python",
    "--collect-all", "pymorphy3",
    "--collect-all", "pymorphy3_dicts_ru",
    "--copy-metadata", "mod-translation-qa",
    "--copy-metadata", "language_tool_python",
    "--add-data", ((Join-Path $repoRoot "src\mod_translation_qa\profiles") + ";mod_translation_qa\profiles"),
    "--add-data", ((Join-Path $repoRoot "src\mod_translation_qa\storage\migrations") + ";mod_translation_qa\storage\migrations"),
    "--distpath", $outputRoot,
    "--workpath", $workRoot,
    "--specpath", $workRoot,
    (Join-Path $PSScriptRoot "launcher.py")
)
if ($Clean) {
    $arguments = @("-m", "PyInstaller", "--noconfirm", "--clean") + $arguments[3..($arguments.Length - 1)]
}

& $pythonPath @arguments
if ($LASTEXITCODE -ne 0) {
    throw "PyInstaller failed with exit code $LASTEXITCODE"
}

# Bundle the shared Bethesda plugin worker when its release build is available.
# It is a sibling sidecar so frozen ModQA can discover it without PATH or Rust.
if (-not $BethesdaPluginCoreExe) {
    $coreRepo = Join-Path (Split-Path -Parent $repoRoot) "bethesda-plugin-core"
    $coreCandidate = Join-Path $coreRepo "target\release\bethesda-plugin-core.exe"
    if (Test-Path -LiteralPath $coreCandidate -PathType Leaf) {
        $BethesdaPluginCoreExe = $coreCandidate
    }
}
if ($BethesdaPluginCoreExe) {
    & (Join-Path $PSScriptRoot "bundle_plugin_core.ps1") -EngineDir $bundleRoot -CoreExe $BethesdaPluginCoreExe
    if ($LASTEXITCODE -ne 0) {
        throw "Bethesda Plugin Core bundling failed with exit code $LASTEXITCODE"
    }
} else {
    Write-Warning "Bethesda Plugin Core was not found. The portable engine can run XML checks, but check-plugin needs --core or BETHESDA_PLUGIN_CORE_EXE."
}

$runtimeRoot = Join-Path $bundleRoot "runtime"
$javaRuntime = Join-Path $runtimeRoot "java"
New-Item -ItemType Directory -Path $runtimeRoot -Force | Out-Null

$jmodsPath = Join-Path $javaHomePath "jmods"
$javaExePath = Join-Path $javaHomePath "bin\java.exe"
$jdkVersion = "unknown"
$jdkMajor = 0
$releaseFile = Join-Path $javaHomePath "release"
if (Test-Path -LiteralPath $releaseFile -PathType Leaf) {
    $versionLine = Get-Content -LiteralPath $releaseFile | Where-Object { $_ -match '^JAVA_VERSION=' } | Select-Object -First 1
    if ($versionLine -match '^JAVA_VERSION="?([^"]+)"?') {
        $jdkVersion = $matches[1]
    }
}
if ($jdkVersion -eq "unknown" -and (Test-Path -LiteralPath $javaExePath -PathType Leaf)) {
    $versionOutput = (& $javaExePath -version 2>&1 | Out-String)
    if ($versionOutput -match 'version\s+"([^"]+)"') {
        $jdkVersion = $matches[1]
    }
}
if ($jdkVersion -match '^1\.(\d+)') {
    $jdkMajor = [int]$matches[1]
} elseif ($jdkVersion -match '^(\d+)') {
    $jdkMajor = [int]$matches[1]
}
$compressFlag = if ($jdkMajor -ge 21) { "--compress=zip-6" } else { "--compress=2" }
$jlinkFlags = @(
    "--module-path", $jmodsPath,
    "--add-modules", "ALL-MODULE-PATH",
    "--strip-debug",
    "--no-header-files",
    "--no-man-pages",
    $compressFlag
)

# Cache jlink output keyed by JavaHome path, JDK version, and jlink flags so repeated builds skip jlink completely.
$runtimeCacheRoot = Join-Path $repoRoot "build\runtime-cache"
$cachedJava = Join-Path $runtimeCacheRoot "java"
$cacheMarker = Join-Path $runtimeCacheRoot "java.source"
$sourceKey = "{0}|jdk={1}|flags={2}" -f $javaHomePath.Trim().ToLowerInvariant(), $jdkVersion, ($jlinkFlags -join " ")
$useCache = (Test-Path -LiteralPath (Join-Path $cachedJava "bin\java.exe") -PathType Leaf) `
    -and (Test-Path -LiteralPath $cacheMarker -PathType Leaf) `
    -and ((Get-Content -LiteralPath $cacheMarker -Raw).Trim() -eq $sourceKey)

if (-not $useCache) {
    if (Test-Path -LiteralPath $cachedJava) {
        Remove-Item -LiteralPath $cachedJava -Recurse -Force
    }
    New-Item -ItemType Directory -Path $runtimeCacheRoot -Force | Out-Null
    & $jlinkPath @jlinkFlags --output $cachedJava
    if ($LASTEXITCODE -ne 0) {
        throw "jlink failed with exit code $LASTEXITCODE"
    }
    Set-Content -LiteralPath $cacheMarker -Value $sourceKey -Encoding UTF8
} else {
    Write-Output "Reusing cached jlink runtime: $cachedJava"
}
Copy-Item -LiteralPath $cachedJava -Destination $javaRuntime -Recurse

$languageToolParent = Join-Path $runtimeRoot "languagetool"
New-Item -ItemType Directory -Path $languageToolParent -Force | Out-Null
Copy-Item -LiteralPath $languageToolDirectory -Destination $languageToolParent -Recurse

if ($hunspellAffPath) {
    $dictionaryDirectory = Join-Path $bundleRoot "data\dictionaries"
    New-Item -ItemType Directory -Path $dictionaryDirectory -Force | Out-Null
    Copy-Item -LiteralPath $hunspellAffPath -Destination (Join-Path $dictionaryDirectory "ru_RU.aff")
    Copy-Item -LiteralPath $hunspellDicPath -Destination (Join-Path $dictionaryDirectory "ru_RU.dic")
}

$bddSourceRoot = Join-Path $repoRoot "data"
if (Test-Path -LiteralPath $bddSourceRoot -PathType Container) {
    $bddDestRoot = Join-Path $bundleRoot "data"
    New-Item -ItemType Directory -Path $bddDestRoot -Force | Out-Null
    Get-ChildItem -LiteralPath $bddSourceRoot -Directory | ForEach-Object {
        $gzFiles = Get-ChildItem -LiteralPath $_.FullName -Filter "*.xml.gz" -File -ErrorAction SilentlyContinue
        if ($gzFiles) {
            $gameDest = Join-Path $bddDestRoot $_.Name
            New-Item -ItemType Directory -Path $gameDest -Force | Out-Null
            $gzFiles | Copy-Item -Destination $gameDest -Force
        }
    }
}

Write-Output "Portable CLI created: $(Join-Path $bundleRoot 'modqa.exe')"
