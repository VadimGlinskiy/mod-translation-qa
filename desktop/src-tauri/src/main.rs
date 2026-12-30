#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

mod engine;
mod settings;
mod updater;

use engine::protocol::WorkerResponse;
use engine::EngineClient;
use serde_json::Value;
use settings::DesktopSettings;
use tauri::{AppHandle, State};

#[tauri::command]
fn pick_xml() -> Option<String> {
    rfd::FileDialog::new()
        .add_filter("EET XML", &["xml"])
        .pick_file()
        .map(|p| p.to_string_lossy().into_owned())
}

#[tauri::command]
fn pick_bdd() -> Option<String> {
    rfd::FileDialog::new()
        .add_filter("BDD SQLite", &["sqlite", "db"])
        .pick_file()
        .map(|p| p.to_string_lossy().into_owned())
}

#[tauri::command]
async fn engine_info(app: AppHandle, client: State<'_, EngineClient>) -> Result<WorkerResponse, String> {
    Ok(client.handshake(&app))
}

#[tauri::command]
async fn engine_restart(app: AppHandle, client: State<'_, EngineClient>) -> Result<WorkerResponse, String> {
    Ok(client.restart(&app))
}

#[tauri::command]
fn engine_stop_check(client: State<'_, EngineClient>) -> bool {
    client.force_stop()
}

#[tauri::command]
async fn worker_call(
    app: AppHandle,
    client: State<'_, EngineClient>,
    method: String,
    params: Option<Value>,
) -> Result<WorkerResponse, String> {
    Ok(client.call(&app, &method, params.unwrap_or(Value::Object(Default::default()))))
}

#[tauri::command]
fn load_settings() -> DesktopSettings {
    settings::load()
}

#[tauri::command]
fn save_settings(new_settings: DesktopSettings) -> Result<(), String> {
    settings::save(&new_settings)
}

#[tauri::command]
fn reset_settings() -> Result<DesktopSettings, String> {
    settings::reset()
}

#[tauri::command]
async fn check_for_update() -> Result<updater::UpdateCheckResult, String> {
    Ok(updater::check_github_release())
}

#[tauri::command]
async fn install_update(app: AppHandle, download_url: String) -> Result<String, String> {
    let script = updater::download_and_launch_updater(&download_url)?;
    app.exit(0);
    Ok(script)
}

#[derive(Debug, Clone, serde::Serialize)]
struct StartupArgs {
    xml_path: Option<String>,
    report_json: Option<String>,
    issue_id: Option<String>,
}

#[tauri::command]
fn get_startup_args() -> StartupArgs {
    let args: Vec<String> = std::env::args().skip(1).collect();
    let mut xml_path = None;
    let mut report_json = None;
    let mut issue_id = None;
    let mut i = 0;
    while i < args.len() {
        match args[i].as_str() {
            "--report-json" if i + 1 < args.len() => {
                report_json = Some(args[i + 1].clone());
                i += 2;
            }
            "--issue-id" if i + 1 < args.len() => {
                issue_id = Some(args[i + 1].clone());
                i += 2;
            }
            a if a.to_lowercase().ends_with(".xml") && std::path::Path::new(a).is_file() && xml_path.is_none() => {
                xml_path = Some(a.to_string());
                i += 1;
            }
            _ => {
                i += 1;
            }
        }
    }
    StartupArgs {
        xml_path,
        report_json,
        issue_id,
    }
}

#[tauri::command]
fn get_startup_xml() -> Option<String> {
    get_startup_args().xml_path
}

#[derive(Debug, Clone, serde::Serialize, serde::Deserialize)]
struct CopyManifest {
    source_path: String,
    source_fingerprint: String,
    copy_path: String,
}

fn file_fingerprint(path: &std::path::Path) -> Result<String, String> {
    let bytes = std::fs::read(path).map_err(|e| format!("Не удалось прочитать файл для сверки: {e}"))?;
    let mut hash: u64 = 0xcbf29ce484222325;
    for &b in &bytes {
        hash ^= b as u64;
        hash = hash.wrapping_mul(0x100000001b3);
    }
    Ok(format!("{:016x}:{}", hash, bytes.len()))
}

fn copy_manifest_path(meta_root: &std::path::Path, src: &std::path::Path) -> std::path::PathBuf {
    let key_str = src.to_string_lossy().to_lowercase();
    let mut hash: u64 = 0xcbf29ce484222325;
    for b in key_str.bytes() {
        hash ^= b as u64;
        hash = hash.wrapping_mul(0x100000001b3);
    }
    meta_root.join(format!("{hash:016x}.json"))
}

fn resolve_working_copy(src_xml: &str, meta_root: &std::path::Path) -> Result<String, String> {
    let src = std::path::Path::new(src_xml);
    if !src.is_file() {
        return Err(format!("Исходный файл не найден: {src_xml}"));
    }
    let parent = src.parent().unwrap_or_else(|| std::path::Path::new("."));
    let stem = src.file_stem().and_then(|s| s.to_str()).unwrap_or("mod");
    // Already working on a copy -> reuse it without chaining _qa_copy_qa_copy.xml.
    if stem.ends_with("_qa_copy") {
        return Ok(src.to_string_lossy().into_owned());
    }
    let candidate = parent.join(format!("{stem}_qa_copy.xml"));
    let src_fp = file_fingerprint(src)?;
    let manifest_path = copy_manifest_path(meta_root, src);

    if candidate.is_file() {
        if let Ok(raw) = std::fs::read_to_string(&manifest_path) {
            if let Ok(manifest) = serde_json::from_str::<CopyManifest>(&raw) {
                if manifest.source_fingerprint != src_fp {
                    return Err(format!(
                        "Исходный файл изменился после создания рабочей копии ({}). Оба файла сохранены; откройте копию напрямую или переименуйте её перед созданием новой.",
                        candidate.display()
                    ));
                }
            }
        }
        return Ok(candidate.to_string_lossy().into_owned());
    }

    std::fs::copy(src, &candidate).map_err(|e| format!("Не удалось создать копию: {e}"))?;
    let _ = std::fs::create_dir_all(meta_root);
    let manifest = CopyManifest {
        source_path: src.to_string_lossy().into_owned(),
        source_fingerprint: src_fp,
        copy_path: candidate.to_string_lossy().into_owned(),
    };
    if let Ok(body) = serde_json::to_string_pretty(&manifest) {
        let _ = std::fs::write(&manifest_path, body);
    }
    Ok(candidate.to_string_lossy().into_owned())
}

#[tauri::command]
fn create_working_copy(src_xml: String) -> Result<String, String> {
    let base = std::env::var_os("LOCALAPPDATA")
        .map(std::path::PathBuf::from)
        .unwrap_or_else(|| std::path::PathBuf::from("."));
    let meta_root = base.join("ModQA").join("copies");
    resolve_working_copy(&src_xml, &meta_root)
}

#[cfg(test)]
mod copy_tests {
    use super::*;

    #[test]
    fn test_resolve_working_copy_reuses_same_and_detects_source_change() {
        let tmp = std::env::temp_dir().join(format!("modqa_copy_test_{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&tmp);
        std::fs::create_dir_all(&tmp).unwrap();
        let meta = tmp.join("meta");
        let src = tmp.join("mod.xml");
        std::fs::write(&src, "<r>v1</r>").unwrap();

        let c1 = resolve_working_copy(src.to_str().unwrap(), &meta).expect("create copy");
        assert!(c1.ends_with("mod_qa_copy.xml"));

        // Reopening unchanged source reuses copy without error or chaining
        let c2 = resolve_working_copy(src.to_str().unwrap(), &meta).expect("reuse copy");
        assert_eq!(c1, c2);
        let c3 = resolve_working_copy(&c1, &meta).expect("direct copy open");
        assert_eq!(c1, c3);

        // Updating source after copy creation refuses overwriting/silently reusing stale copy
        std::fs::write(&src, "<r>v2_updated</r>").unwrap();
        let err = resolve_working_copy(src.to_str().unwrap(), &meta).expect_err("must detect source change");
        assert!(err.contains("Исходный файл изменился"));
        assert_eq!(std::fs::read_to_string(&c1).unwrap(), "<r>v1</r>");
        assert_eq!(std::fs::read_to_string(&src).unwrap(), "<r>v2_updated</r>");

        let _ = std::fs::remove_dir_all(&tmp);
    }
}

#[tauri::command]
fn add_recent_project(
    xml_path: String,
    profile_id: String,
    issues_left: u32,
    record_count: Option<u32>,
    coverage_pct: Option<u8>,
    last_status: Option<String>,
) -> Result<DesktopSettings, String> {
    let mut s = settings::load();
    s.recent_projects.retain(|r| r.xml_path.to_lowercase() != xml_path.to_lowercase());
    s.recent_projects.insert(
        0,
        settings::RecentProject {
            xml_path,
            profile_id,
            issues_left,
            last_opened: "сегодня".to_string(),
            exists: true,
            record_count: record_count.unwrap_or(0),
            coverage_pct: coverage_pct.unwrap_or(0),
            last_status: last_status.unwrap_or_default(),
        },
    );
    s.recent_projects.truncate(12);
    settings::save(&s)?;
    Ok(settings::load())
}

fn main() {
    tauri::Builder::default()
        .manage(EngineClient::default())
        .invoke_handler(tauri::generate_handler![
            pick_xml,
            pick_bdd,
            get_startup_args,
            get_startup_xml,
            create_working_copy,
            add_recent_project,
            engine_info,
            engine_restart,
            engine_stop_check,
            worker_call,
            load_settings,
            save_settings,
            reset_settings,
            check_for_update,
            install_update
        ])
        .run(tauri::generate_context!())
        .expect("error while running ModQA desktop");
}
