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
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct DesktopSettings {
    pub theme: String,
    pub default_profile: String,
    pub last_bdd_path: String,
    #[serde(default)]
    pub recent_projects: Vec<RecentProject>,
}

impl Default for DesktopSettings {
    fn default() -> Self {
        Self {
            theme: "dark".to_string(),
            default_profile: "skyrim".to_string(),
            last_bdd_path: String::new(),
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
