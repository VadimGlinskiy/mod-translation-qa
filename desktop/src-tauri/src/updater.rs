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
    let api_url = format!("https://api.github.com/repos/{REPO}/releases?per_page=5");
    let ps = format!(
        "$ProgressPreference='SilentlyContinue'; \
         [Net.ServicePointManager]::SecurityProtocol=[Net.SecurityProtocolType]::Tls12; \
         $r=Invoke-RestMethod -Uri '{api_url}' -Headers @{{'User-Agent'='ModQA-Desktop/{current}'}} -TimeoutSec 15; \
         if (-not $r -or $r.Count -eq 0) {{ '{{\"empty\":true}}' }} else {{ \
           $rel = $r[0]; \
           $asset = $rel.assets | Where-Object {{ $_.name -eq '{ASSET_PREFIX}' }} | Select-Object -First 1; \
           @{{ tag_name=$rel.tag_name; html_url=$rel.html_url; download_url=if($asset){{$asset.browser_download_url}}else{{$null}}; asset_name=if($asset){{$asset.name}}else{{$null}} }} | ConvertTo-Json -Compress \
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

    let script = format!(
        "$ErrorActionPreference='Stop'\n\
         $ProgressPreference='SilentlyContinue'\n\
         [Net.ServicePointManager]::SecurityProtocol=[Net.SecurityProtocolType]::Tls12\n\
         Invoke-WebRequest -Uri '{url}' -OutFile '{zip}' -UseBasicParsing\n\
         if (Test-Path '{ext}') {{ Remove-Item -LiteralPath '{ext}' -Recurse -Force }}\n\
         Expand-Archive -Path '{zip}' -DestinationPath '{ext}' -Force\n\
         while (Get-Process -Id {pid} -ErrorAction SilentlyContinue) {{ Start-Sleep -Milliseconds 300 }}\n\
         Copy-Item -Path (Join-Path '{ext}' '*') -Destination '{app}' -Recurse -Force\n\
         Start-Process -FilePath '{exe}'\n",
        url = download_url.replace('\'', "''"),
        zip = zip_path.display().to_string().replace('\'', "''"),
        ext = extract_dir.display().to_string().replace('\'', "''"),
        pid = pid,
        app = app_dir.display().to_string().replace('\'', "''"),
        exe = current_exe.display().to_string().replace('\'', "''"),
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
}
