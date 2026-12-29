use serde::{Deserialize, Serialize};
use std::path::PathBuf;
use std::process::Command;

#[cfg(target_os = "windows")]
use std::os::windows::process::CommandExt;

#[cfg(target_os = "windows")]
const CREATE_NO_WINDOW: u32 = 0x08000000;

const REPO: &str = "VadimGlinskiy/mod-translation-qa";
const ASSET_PREFIX: &str = "ModQA-Desktop-light-win-x64.zip";

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct UpdateCheckResult {
    pub ok: bool,
    pub current_version: String,
    pub latest_version: Option<String>,
    pub update_available: bool,
    pub release_url: Option<String>,
    pub download_url: Option<String>,
    pub asset_name: Option<String>,
    pub error: Option<String>,
}

pub fn parse_semver(raw: &str) -> Option<(u64, u64, u64)> {
    let cleaned = raw.trim().trim_start_matches(['v', 'V']);
    let core = cleaned.split(['-', '+']).next()?;
    let mut parts = core.split('.');
    let major = parts.next()?.parse().ok()?;
    let minor = parts.next().unwrap_or("0").parse().ok()?;
    let patch = parts.next().unwrap_or("0").parse().ok()?;
    Some((major, minor, patch))
}

pub fn is_newer(latest: &str, current: &str) -> bool {
    match (parse_semver(latest), parse_semver(current)) {
        (Some(l), Some(c)) => l > c,
        _ => false,
    }
}

pub fn check_github_release() -> UpdateCheckResult {
    let current = env!("CARGO_PKG_VERSION").to_string();
    let atom_url = format!("https://github.com/{REPO}/releases.atom");
    // Use releases.atom instead of api.github.com to avoid the 60 req/hr unauthenticated rate limit
    // while still detecting pre-releases.
    let ps = format!(
        "$ProgressPreference='SilentlyContinue'; \
         [Net.ServicePointManager]::SecurityProtocol=[Net.SecurityProtocolType]::Tls12; \
         $feed=Invoke-WebRequest -Uri '{atom_url}' -Headers @{{'User-Agent'='ModQA-Desktop/{current}'}} -UseBasicParsing -TimeoutSec 15; \
         $m=[regex]::Match($feed.Content, '/releases/tag/([^\"''<>\\s]+)'); \
         if (-not $m.Success) {{ \
           @{{ empty=$true }} | ConvertTo-Json -Compress \
         }} else {{ \
           $tag=$m.Groups[1].Value; \
           $html='https://github.com/{REPO}/releases/tag/' + $tag; \
           $dl='https://github.com/{REPO}/releases/download/' + $tag + '/{ASSET_PREFIX}'; \
           $hasAsset=$false; \
           try {{ \
             $h=Invoke-WebRequest -Uri $dl -Method Head -MaximumRedirection 5 -UseBasicParsing -TimeoutSec 10; \
             if ($h.StatusCode -eq 200) {{ $hasAsset=$true }} \
           }} catch {{ $hasAsset=$false }} \
           @{{ tag_name=$tag; html_url=$html; download_url=if($hasAsset){{$dl}}else{{$null}}; asset_name=if($hasAsset){{'{ASSET_PREFIX}'}}else{{$null}} }} | ConvertTo-Json -Compress \
         }}"
    );

    let mut cmd = Command::new("powershell.exe");
    cmd.args(["-NoProfile", "-Command", &ps]);
    #[cfg(target_os = "windows")]
    cmd.creation_flags(CREATE_NO_WINDOW);

    let output = match cmd.output() {
        Ok(o) => o,
        Err(e) => {
            return UpdateCheckResult {
                ok: false,
                current_version: current,
                latest_version: None,
                update_available: false,
                release_url: None,
                download_url: None,
                asset_name: None,
                error: Some(format!("Не удалось запустить PowerShell: {e}")),
            }
        }
    };

    if !output.status.success() {
        let stderr = String::from_utf8_lossy(&output.stderr).trim().to_string();
        return UpdateCheckResult {
            ok: false,
            current_version: current,
            latest_version: None,
            update_available: false,
            release_url: None,
            download_url: None,
            asset_name: None,
            error: Some(if stderr.is_empty() {
                "Не удалось связаться с GitHub".to_string()
            } else {
                stderr
            }),
        };
    }

    let raw = String::from_utf8_lossy(&output.stdout).trim().to_string();
    let parsed: serde_json::Value = match serde_json::from_str(&raw) {
        Ok(v) => v,
        Err(e) => {
            return UpdateCheckResult {
                ok: false,
                current_version: current,
                latest_version: None,
                update_available: false,
                release_url: None,
                download_url: None,
                asset_name: None,
                error: Some(format!("Некорректный ответ GitHub API: {e}")),
            }
        }
    };

    if parsed.get("empty").and_then(|v| v.as_bool()) == Some(true) {
        return UpdateCheckResult {
            ok: true,
            current_version: current,
            latest_version: None,
            update_available: false,
            release_url: Some(format!("https://github.com/{REPO}/releases")),
            download_url: None,
            asset_name: None,
            error: None,
        };
    }

    let tag = parsed.get("tag_name").and_then(|v| v.as_str()).map(|s| s.to_string());
    let release_url = parsed.get("html_url").and_then(|v| v.as_str()).map(|s| s.to_string());
    let download_url = parsed.get("download_url").and_then(|v| v.as_str()).map(|s| s.to_string());
    let asset_name = parsed.get("asset_name").and_then(|v| v.as_str()).map(|s| s.to_string());
    let newer = tag.as_deref().map(|t| is_newer(t, &current)).unwrap_or(false);

    UpdateCheckResult {
        ok: true,
        current_version: current,
        latest_version: tag,
        update_available: newer,
        release_url,
        download_url,
        asset_name,
        error: None,
    }
}

pub fn is_allowed_download_url(url: &str) -> bool {
    let expected_prefix = format!("https://github.com/{REPO}/releases/download/");
    url.starts_with(&expected_prefix) && url.ends_with(ASSET_PREFIX)
}

/// Build the portable self-update script.
/// Decision (AUD-06): keep portable ZIP distribution (no MSI/NSIS auto-updater) and verify
/// the downloaded archive against the sibling SHA256SUMS file from the same official GitHub
/// release BEFORE extracting, stopping the running app/engine, or touching the install dir.
pub fn build_update_script(
    download_url: &str,
    zip_path: &str,
    extract_dir: &str,
    pid: u32,
    app_dir: &str,
    exe_path: &str,
) -> String {
    let sums_url = download_url.replace(ASSET_PREFIX, "ModQA-Desktop-light-win-x64.SHA256SUMS.txt");
    let sums_path = PathBuf::from(zip_path)
        .parent()
        .map(|p| p.join("SHA256SUMS.txt"))
        .unwrap_or_else(|| PathBuf::from(format!("{zip_path}.SHA256SUMS.txt")))
        .to_string_lossy()
        .to_string();
    let engine_dir = PathBuf::from(app_dir).join("engine");
    let engine_prefix = engine_dir.to_string_lossy().to_string();
    let backup_dir = PathBuf::from(extract_dir)
        .parent()
        .map(|p| p.join("backup"))
        .unwrap_or_else(|| PathBuf::from(format!("{extract_dir}_backup")));
    let backup_str = backup_dir.to_string_lossy().to_string();
    format!(
        "$ErrorActionPreference='Stop'\n\
         $ProgressPreference='SilentlyContinue'\n\
         [Net.ServicePointManager]::SecurityProtocol=[Net.SecurityProtocolType]::Tls12\n\
         Invoke-WebRequest -Uri '{sums_url}' -OutFile '{sums}' -UseBasicParsing\n\
         Invoke-WebRequest -Uri '{url}' -OutFile '{zip}' -UseBasicParsing\n\
         $expectedLine = Get-Content -LiteralPath '{sums}' | Where-Object {{ $_ -match 'ModQA-Desktop-light-win-x64\\.zip' }} | Select-Object -First 1\n\
         if (-not $expectedLine) {{ throw 'В файле SHA256SUMS.txt не найдена контрольная сумма архива' }}\n\
         $expectedHash = ($expectedLine.Trim() -split '\\s+')[0].ToUpperInvariant()\n\
         $actualHash = (Get-FileHash -LiteralPath '{zip}' -Algorithm SHA256).Hash.ToUpperInvariant()\n\
         if ($expectedHash -ne $actualHash) {{ throw ('Контрольная сумма архива не совпала: ожидалась ' + $expectedHash + ', получена ' + $actualHash) }}\n\
         Add-Type -AssemblyName System.IO.Compression.FileSystem\n\
         $arch = [System.IO.Compression.ZipFile]::OpenRead('{zip}')\n\
         try {{\n\
           foreach ($e in $arch.Entries) {{\n\
             if ($e.FullName -match '(^|[\\\\/])\\.\\.([\\\\/]|$)' -or [System.IO.Path]::IsPathRooted($e.FullName)) {{\n\
               throw ('Опасный путь в архиве обновления: ' + $e.FullName)\n\
             }}\n\
           }}\n\
         }} finally {{ $arch.Dispose() }}\n\
         if (Test-Path -LiteralPath '{ext}') {{ Remove-Item -LiteralPath '{ext}' -Recurse -Force }}\n\
         Expand-Archive -Path '{zip}' -DestinationPath '{ext}' -Force\n\
         if (-not (Test-Path -LiteralPath (Join-Path '{ext}' 'ModQA.exe')) -or -not (Test-Path -LiteralPath (Join-Path '{ext}' 'engine\\modqa.exe'))) {{\n\
           throw 'Архив обновления неполный (отсутствует ModQA.exe или engine\\modqa.exe)'\n\
         }}\n\
         while (Get-Process -Id {pid} -ErrorAction SilentlyContinue) {{ Start-Sleep -Milliseconds 300 }}\n\
         $enginePrefix = '{eng}'\n\
         Get-CimInstance Win32_Process -Filter \"Name='modqa.exe'\" -ErrorAction SilentlyContinue | \
           Where-Object {{ $_.ExecutablePath -and $_.ExecutablePath.StartsWith($enginePrefix, [System.StringComparison]::OrdinalIgnoreCase) }} | \
           ForEach-Object {{ Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }}\n\
         Start-Sleep -Milliseconds 300\n\
         if (Test-Path -LiteralPath '{bak}') {{ Remove-Item -LiteralPath '{bak}' -Recurse -Force }}\n\
         New-Item -ItemType Directory -Path '{bak}' -Force | Out-Null\n\
         # Full-bundle backup (ModQA.exe + engine/) for atomic rollback (AUD2-09)\n\
         if (Test-Path -LiteralPath (Join-Path '{app}' 'ModQA.exe')) {{ Copy-Item -LiteralPath (Join-Path '{app}' 'ModQA.exe') -Destination (Join-Path '{bak}' 'ModQA.exe') -Force }}\n\
         if (Test-Path -LiteralPath '{eng}') {{ Copy-Item -LiteralPath '{eng}' -Destination (Join-Path '{bak}' 'engine') -Recurse -Force }}\n\
         function Restore-FullBackup {{\n\
           if (Test-Path -LiteralPath (Join-Path '{bak}' 'ModQA.exe')) {{ Copy-Item -LiteralPath (Join-Path '{bak}' 'ModQA.exe') -Destination (Join-Path '{app}' 'ModQA.exe') -Force -ErrorAction SilentlyContinue }}\n\
           if (Test-Path -LiteralPath (Join-Path '{bak}' 'engine')) {{\n\
             if (Test-Path -LiteralPath '{eng}') {{ Remove-Item -LiteralPath '{eng}' -Recurse -Force -ErrorAction SilentlyContinue }}\n\
             Copy-Item -LiteralPath (Join-Path '{bak}' 'engine') -Destination '{eng}' -Recurse -Force -ErrorAction SilentlyContinue\n\
           }}\n\
         }}\n\
         $copied = $false\n\
         for ($i = 0; $i -lt 5; $i++) {{\n\
           try {{\n\
             Copy-Item -Path (Join-Path '{ext}' '*') -Destination '{app}' -Recurse -Force\n\
             $copied = $true\n\
             break\n\
           }} catch {{\n\
             Start-Sleep -Milliseconds 500\n\
           }}\n\
         }}\n\
         if (-not $copied) {{\n\
           Restore-FullBackup\n\
           throw 'Не удалось скопировать файлы обновления (папка приложения занята)'\n\
         }}\n\
         # Post-install worker handshake check before declaring update successful (AUD2-09)\n\
         $newEngine = Join-Path '{app}' 'engine\\modqa.exe'\n\
         $probe = '{{\"request_id\":\"upd1\",\"method\":\"engine.info\",\"params\":{{\"protocol_version\":\"1.0\"}}}}' | & $newEngine worker --stdio\n\
         if ($LASTEXITCODE -ne 0 -or -not ($probe -match '\"ok\"\\s*:\\s*true')) {{\n\
           Restore-FullBackup\n\
           throw 'Новый движок не прошёл handshake — выполнен полный откат комплекта'\n\
         }}\n\
         try {{\n\
           Start-Process -FilePath '{exe}'\n\
         }} catch {{\n\
           Restore-FullBackup\n\
           throw\n\
         }}\n\
         Remove-Item -LiteralPath '{bak}' -Recurse -Force -ErrorAction SilentlyContinue\n",
        sums_url = sums_url.replace('\'', "''"),
        sums = sums_path.replace('\'', "''"),
        url = download_url.replace('\'', "''"),
        zip = zip_path.replace('\'', "''"),
        ext = extract_dir.replace('\'', "''"),
        bak = backup_str.replace('\'', "''"),
        pid = pid,
        eng = engine_prefix.replace('\'', "''"),
        app = app_dir.replace('\'', "''"),
        exe = exe_path.replace('\'', "''"),
    )
}

pub fn download_and_launch_updater(download_url: &str) -> Result<String, String> {
    if !is_allowed_download_url(download_url) {
        return Err("Разрешено скачивание обновлений только из официального релиза ModQA на GitHub".to_string());
    }
    let current_exe = std::env::current_exe().map_err(|e| e.to_string())?;
    let app_dir = current_exe
        .parent()
        .ok_or_else(|| "Не удалось определить папку приложения".to_string())?
        .to_path_buf();
    let pid = std::process::id();
    let tmp_dir = std::env::temp_dir().join("modqa_update");
    std::fs::create_dir_all(&tmp_dir).map_err(|e| e.to_string())?;
    let zip_path = tmp_dir.join("update.zip");
    let extract_dir = tmp_dir.join("extracted");
    let script_path = tmp_dir.join("apply_update.ps1");

    let script = build_update_script(
        download_url,
        &zip_path.to_string_lossy(),
        &extract_dir.to_string_lossy(),
        pid,
        &app_dir.to_string_lossy(),
        &current_exe.to_string_lossy(),
    );
    std::fs::write(&script_path, script).map_err(|e| e.to_string())?;

    let mut cmd = Command::new("powershell.exe");
    cmd.args(["-NoProfile", "-ExecutionPolicy", "Bypass", "-File", &script_path.to_string_lossy()]);
    #[cfg(target_os = "windows")]
    cmd.creation_flags(CREATE_NO_WINDOW);
    cmd.spawn().map_err(|e| format!("Не удалось запустить установщик: {e}"))?;

    Ok(PathBuf::from(script_path).to_string_lossy().into_owned())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_semver_compare() {
        assert_eq!(parse_semver("v0.2.1"), Some((0, 2, 1)));
        assert_eq!(parse_semver("1.0.0-beta.1"), Some((1, 0, 0)));
        assert!(is_newer("v0.2.0", "0.1.0"));
        assert!(is_newer("1.0.0", "0.9.9"));
        assert!(!is_newer("v0.1.0", "0.1.0"));
        assert!(!is_newer("v0.0.9", "0.1.0"));
    }

    #[test]
    fn test_build_update_script_stops_engine() {
        let s = build_update_script(
            "https://github.com/VadimGlinskiy/mod-translation-qa/releases/download/v0.2.0/ModQA-Desktop-light-win-x64.zip",
            r"C:\Temp\update.zip",
            r"C:\Temp\extracted",
            1234,
            r"C:\Apps\ModQA",
            r"C:\Apps\ModQA\ModQA.exe",
        );
        assert!(s.contains("Name='modqa.exe'"));
        assert!(s.contains(r"C:\Apps\ModQA\engine"));
        assert!(s.contains("Stop-Process"));
        assert!(s.contains("Expand-Archive"));
        assert!(s.contains("ZipFile"));
        assert!(s.contains("SHA256SUMS.txt"));
        assert!(s.contains("Get-FileHash"));
        assert!(s.contains("Restore-FullBackup"));
        assert!(s.contains("engine.info"));
        assert!(is_allowed_download_url(
            "https://github.com/VadimGlinskiy/mod-translation-qa/releases/download/v0.2.0/ModQA-Desktop-light-win-x64.zip"
        ));
        assert!(!is_allowed_download_url("https://github.com/evil/repo/releases/download/v0.2.0/ModQA-Desktop-light-win-x64.zip"));
    }
}
