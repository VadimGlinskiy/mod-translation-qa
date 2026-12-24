[CmdletBinding()]
param(
    [ValidateSet("User", "Project")]
    [string]$Scope = "User",
    [string]$ProjectRoot,
    [string]$TargetRoot
)

$ErrorActionPreference = "Stop"
$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$source = Join-Path $repoRoot "skills\mod-translation-qa"
if (-not (Test-Path -LiteralPath (Join-Path $source "SKILL.md") -PathType Leaf)) {
    throw "Canonical Skill not found: $source"
}

if ($TargetRoot) {
    $skillsRoot = [System.IO.Path]::GetFullPath($TargetRoot)
} elseif ($Scope -eq "User") {
    if (-not $env:USERPROFILE) {
        throw "USERPROFILE is not set; pass -TargetRoot explicitly."
    }
    $skillsRoot = Join-Path $env:USERPROFILE ".agents\skills"
} else {
    if (-not $ProjectRoot) {
        throw "-ProjectRoot is required when -Scope Project is selected."
    }
    $projectPath = (Resolve-Path -LiteralPath $ProjectRoot).Path
    $skillsRoot = Join-Path $projectPath ".agents\skills"
}

$destination = Join-Path $skillsRoot "mod-translation-qa"
if (Test-Path -LiteralPath $destination) {
    throw "Skill already exists at $destination. Remove that copy before installing an update."
}

New-Item -ItemType Directory -Path $skillsRoot -Force | Out-Null
Copy-Item -LiteralPath $source -Destination $destination -Recurse
Write-Output "Installed mod-translation-qa to $destination"
