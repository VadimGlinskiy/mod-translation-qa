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

#[tauri::command]
fn create_working_copy(src_xml: String) -> Result<String, String> {
    let src = std::path::Path::new(&src_xml);
    if !src.is_file() {
        return Err(format!("Исходный файл не найден: {src_xml}"));
    }
    let parent = src.parent().unwrap_or_else(|| std::path::Path::new("."));
    let stem = src.file_stem().and_then(|s| s.to_str()).unwrap_or("mod");
    // Already working on a copy -> reuse it without spawning _qa_copy_2.xml, _3.xml, ...
    if stem.ends_with("_qa_copy") {
        return Ok(src.to_string_lossy().into_owned());
    }
    let candidate = parent.join(format!("{stem}_qa_copy.xml"));
    if candidate.is_file() {
        return Ok(candidate.to_string_lossy().into_owned());
    }
    std::fs::copy(src, &candidate).map_err(|e| format!("Не удалось создать копию: {e}"))?;
    Ok(candidate.to_string_lossy().into_owned())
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
