# Unified pre-release verification gate (AUD2-18)
[CmdletBinding()]
param(
    [switch]$IncludeBundleE2E
)

$ErrorActionPreference = "Stop"
$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$env:Path = "$env:USERPROFILE\.cargo\bin;$env:Path"

function Invoke-Stage {
    param([string]$Name, [scriptblock]$Action)
    Write-Output "=== [$Name] ==="
    & $Action
    if ($LASTEXITCODE -ne 0) {
        throw "Verification stage FAILED: $Name (exit=$LASTEXITCODE)"
    }
    Write-Output "PASS: $Name"
}

Push-Location $repoRoot
try {
    Invoke-Stage "Python pytest (full suite)" {
        .\.venv\Scripts\pytest.exe -q
    }
    Invoke-Stage "Rust cargo test --locked" {
        Push-Location "desktop\src-tauri"
        try { cargo test --locked } finally { Pop-Location }
    }
    Invoke-Stage "JS syntax & IPC smoke" {
        node --check "desktop\src\core\state.js"
        node --check "desktop\src\core\format.js"
        node --check "desktop\src\core\engine.js"
        node --check "desktop\src\features\prefs.js"
        node --check "desktop\src\features\recent.js"
        node --check "desktop\src\features\terms.js"
        node --check "desktop\src\features\bdd.js"
        node --check "desktop\src\app.js"
        node "desktop\tests\smoke_ipc_scenarios.js"
    }
    if ($IncludeBundleE2E) {
        Invoke-Stage "Built bundle E2E (AUD2-16)" {
            .\.venv\Scripts\python.exe "desktop\tests\e2e_built_bundle.py" --require-plugin-core
        }
    }
    Write-Output "ALL VERIFICATION STAGES PASSED"
} finally {
    Pop-Location
}
