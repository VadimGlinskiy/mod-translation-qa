[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [string]$EngineDir,
    [Parameter(Mandatory = $true)]
    [string]$CoreExe
)

$ErrorActionPreference = "Stop"
$engineRoot = (Resolve-Path -LiteralPath $EngineDir).Path
$corePath = (Resolve-Path -LiteralPath $CoreExe).Path
if ((Split-Path -Leaf $corePath) -ne "bethesda-plugin-core.exe") {
    throw "Expected bethesda-plugin-core.exe, got: $corePath"
}

$coreRoot = $null
$candidateRoot = Split-Path -Parent $corePath
while ($candidateRoot) {
    if ((Test-Path -LiteralPath (Join-Path $candidateRoot "LICENSE") -PathType Leaf) -and
        (Test-Path -LiteralPath (Join-Path $candidateRoot "THIRD_PARTY_NOTICES.md") -PathType Leaf) -and
        (Test-Path -LiteralPath (Join-Path $candidateRoot "third_party_licenses") -PathType Container)) {
        $coreRoot = $candidateRoot
        break
    }
    $parentRoot = Split-Path -Parent $candidateRoot
    if ($parentRoot -eq $candidateRoot) { break }
    $candidateRoot = $parentRoot
}
if (-not $coreRoot) {
    throw "Bethesda Plugin Core license bundle was not found above: $corePath"
}

$workerPath = Join-Path $engineRoot "bethesda-plugin-core.exe"
Copy-Item -LiteralPath $corePath -Destination $workerPath -Force
$licenseRoot = Join-Path $engineRoot "core-licenses"
New-Item -ItemType Directory -Path $licenseRoot -Force | Out-Null
Copy-Item -LiteralPath (Join-Path $coreRoot "LICENSE") -Destination $licenseRoot -Force
Copy-Item -LiteralPath (Join-Path $coreRoot "THIRD_PARTY_NOTICES.md") -Destination $licenseRoot -Force
Copy-Item -LiteralPath (Join-Path $coreRoot "third_party_licenses") -Destination $licenseRoot -Recurse -Force

$request = '{"protocol_version":1,"request_id":"modqa-build-probe","operation":"info","arguments":{}}'
$probeLines = $request | & $workerPath worker
if ($LASTEXITCODE -ne 0) {
    throw "Bundled Bethesda Plugin Core failed its info probe with exit code $LASTEXITCODE"
}
try {
    $probe = ($probeLines | Select-Object -First 1) | ConvertFrom-Json
} catch {
    throw "Bundled Bethesda Plugin Core returned invalid JSON: $probeLines"
}
$requiredGames = @("morrowind", "oblivion", "fallout3", "vegas", "skyrim", "fallout4")
$missingGames = @($requiredGames | Where-Object { $_ -notin $probe.result.games })
if (-not $probe.ok -or $probe.result.protocol_version -ne 1 -or $probe.result.package_schema_version -ne 1 -or $missingGames.Count -gt 0) {
    throw "Bundled Bethesda Plugin Core is incompatible. Missing games: $($missingGames -join ', '). Response: $probeLines"
}

$licenseFileCount = @(Get-ChildItem -LiteralPath (Join-Path $licenseRoot "third_party_licenses") -File -Recurse).Count
$manifest = [ordered]@{
    schema_version = 1
    core_version = $probe.result.core_version
    protocol_version = $probe.result.protocol_version
    package_schema_version = $probe.result.package_schema_version
    games = $probe.result.games
    worker_sha256 = (Get-FileHash -LiteralPath $workerPath -Algorithm SHA256).Hash.ToLowerInvariant()
    third_party_license_file_count = $licenseFileCount
}
$manifestPath = Join-Path $engineRoot "bethesda-plugin-core.json"
[System.IO.File]::WriteAllText(
    $manifestPath,
    (($manifest | ConvertTo-Json -Depth 6) + [Environment]::NewLine),
    [System.Text.UTF8Encoding]::new($false)
)
Write-Output "Bethesda Plugin Core bundled: $workerPath (version $($probe.result.core_version), $licenseFileCount dependency license files)"
