use serde::{Deserialize, Serialize};
use std::path::PathBuf;

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct RecentProject {
    pub xml_path: String,
    pub profile_id: String,
    pub issues_left: u32,
    pub last_opened: String,
    #[serde(default)]
    pub exists: bool,
    #[serde(default)]
    pub record_count: u32,
    #[serde(default)]
    pub coverage_pct: u8,
    #[serde(default)]
    pub last_status: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct DesktopSettings {
    pub theme: String,
    pub default_profile: String,
    pub last_bdd_path: String,
    #[serde(default)]
    pub bdd_paths_by_profile: std::collections::HashMap<String, String>,
    #[serde(default)]
    pub recent_projects: Vec<RecentProject>,
}

impl Default for DesktopSettings {
    fn default() -> Self {
        Self {
            theme: "dark".to_string(),
            default_profile: "skyrim".to_string(),
            last_bdd_path: String::new(),
            bdd_paths_by_profile: std::collections::HashMap::new(),
            recent_projects: Vec::new(),
        }
    }
}

pub fn settings_path() -> PathBuf {
    let base = std::env::var_os("LOCALAPPDATA")
        .map(PathBuf::from)
        .unwrap_or_else(|| PathBuf::from("."));
    base.join("ModQA").join("desktop_settings.json")
}

pub fn load() -> DesktopSettings {
    let path = settings_path();
    let mut s: DesktopSettings = std::fs::read_to_string(&path)
        .ok()
        .and_then(|raw| serde_json::from_str(&raw).ok())
        .unwrap_or_default();
    for item in &mut s.recent_projects {
        item.exists = PathBuf::from(&item.xml_path).is_file();
    }
    s
}

pub fn save(settings: &DesktopSettings) -> Result<(), String> {
    let path = settings_path();
    if let Some(parent) = path.parent() {
        std::fs::create_dir_all(parent).map_err(|e| e.to_string())?;
    }
    let body = serde_json::to_string_pretty(settings).map_err(|e| e.to_string())?;
    std::fs::write(&path, body).map_err(|e| e.to_string())
}

pub fn reset() -> Result<DesktopSettings, String> {
    let def = DesktopSettings::default();
    save(&def)?;
    Ok(def)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_default_settings_roundtrip() {
        let mut s = DesktopSettings::default();
        assert_eq!(s.theme, "dark");
        assert_eq!(s.default_profile, "skyrim");
        s.recent_projects.push(RecentProject {
            xml_path: r"C:\Mods\Ксельзар\test mod.xml".to_string(),
            profile_id: "skyrim".to_string(),
            issues_left: 42,
            last_opened: "2026-12-29T00:00:00Z".to_string(),
            exists: false,
            record_count: 11784,
            coverage_pct: 100,
            last_status: "ready".to_string(),
        });
        let raw = serde_json::to_string(&s).expect("serialize");
        let parsed: DesktopSettings = serde_json::from_str(&raw).expect("deserialize");
        assert_eq!(parsed.recent_projects.len(), 1);
        assert_eq!(parsed.recent_projects[0].xml_path, r"C:\Mods\Ксельзар\test mod.xml");
        assert_eq!(parsed.recent_projects[0].issues_left, 42);
    }
}
