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

pub fn build_update_script(
    download_url: &str,
    zip_path: &str,
    extract_dir: &str,
    pid: u32,
    app_dir: &str,
    exe_path: &str,
) -> String {
    let engine_dir = PathBuf::from(app_dir).join("engine");
    let engine_prefix = engine_dir.to_string_lossy().to_string();
    format!(
        "$ErrorActionPreference='Stop'\n\
         $ProgressPreference='SilentlyContinue'\n\
         [Net.ServicePointManager]::SecurityProtocol=[Net.SecurityProtocolType]::Tls12\n\
         Invoke-WebRequest -Uri '{url}' -OutFile '{zip}' -UseBasicParsing\n\
         if (Test-Path -LiteralPath '{ext}') {{ Remove-Item -LiteralPath '{ext}' -Recurse -Force }}\n\
         Expand-Archive -Path '{zip}' -DestinationPath '{ext}' -Force\n\
         while (Get-Process -Id {pid} -ErrorAction SilentlyContinue) {{ Start-Sleep -Milliseconds 300 }}\n\
         $enginePrefix = '{eng}'\n\
         Get-CimInstance Win32_Process -Filter \"Name='modqa.exe'\" -ErrorAction SilentlyContinue | \
           Where-Object {{ $_.ExecutablePath -and $_.ExecutablePath.StartsWith($enginePrefix, [System.StringComparison]::OrdinalIgnoreCase) }} | \
           ForEach-Object {{ Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }}\n\
         Start-Sleep -Milliseconds 300\n\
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
         if (-not $copied) {{ throw 'Не удалось скопировать файлы обновления (папка приложения занята)' }}\n\
         Start-Process -FilePath '{exe}'\n",
        url = download_url.replace('\'', "''"),
        zip = zip_path.replace('\'', "''"),
        ext = extract_dir.replace('\'', "''"),
        pid = pid,
        eng = engine_prefix.replace('\'', "''"),
        app = app_dir.replace('\'', "''"),
        exe = exe_path.replace('\'', "''"),
    )
}

pub fn download_and_launch_updater(download_url: &str) -> Result<String, String> {
    if !download_url.starts_with("https://github.com/") {
        return Err("Разрешено скачивание обновлений только с https://github.com/".to_string());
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
    }
}
