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
fn pick_report_json() -> Option<String> {
    rfd::FileDialog::new()
        .add_filter("JSON report", &["json"])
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
    parse_startup_args(&args)
}

fn parse_startup_args(args: &[String]) -> StartupArgs {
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
            a if a.to_lowercase().ends_with(".xml") && xml_path.is_none() =>
            {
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

#[derive(Debug, Clone, serde::Serialize)]
struct WorkingCopyResolution {
    status: String,
    source_path: String,
    target_path: Option<String>,
    existing_copy_path: Option<String>,
    message: Option<String>,
}

fn path_for_ui(path: &std::path::Path) -> String {
    let value = path.to_string_lossy();
    if let Some(unc) = value.strip_prefix("\\\\?\\UNC\\") {
        format!("\\\\{unc}")
    } else if let Some(local) = value.strip_prefix("\\\\?\\") {
        local.to_string()
    } else {
        value.into_owned()
    }
}

impl WorkingCopyResolution {
    fn ready(source_path: &std::path::Path, target_path: &std::path::Path) -> Self {
        Self {
            status: "ready".to_string(),
            source_path: path_for_ui(source_path),
            target_path: Some(path_for_ui(target_path)),
            existing_copy_path: None,
            message: None,
        }
    }

    fn choice_required(
        source_path: &std::path::Path,
        existing_copy_path: &std::path::Path,
        message: impl Into<String>,
    ) -> Self {
        Self {
            status: "choice_required".to_string(),
            source_path: path_for_ui(source_path),
            target_path: None,
            existing_copy_path: Some(path_for_ui(existing_copy_path)),
            message: Some(message.into()),
        }
    }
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

fn copy_manifest_path(meta_root: &std::path::Path, copy: &std::path::Path) -> std::path::PathBuf {
    let key_str = copy.to_string_lossy().to_lowercase();
    let mut hash: u64 = 0xcbf29ce484222325;
    for b in key_str.bytes() {
        hash ^= b as u64;
        hash = hash.wrapping_mul(0x100000001b3);
    }
    meta_root.join(format!("{hash:016x}.json"))
}

fn verified_copy_manifest(
    copy_path: &std::path::Path,
    source_path: &std::path::Path,
    source_fingerprint: &str,
    meta_root: &std::path::Path,
) -> Result<(), String> {
    let manifest_path = copy_manifest_path(meta_root, copy_path);
    let raw = std::fs::read_to_string(&manifest_path)
        .map_err(|e| format!("Не удалось прочитать метаданные рабочей копии: {e}"))?;
    let manifest: CopyManifest = serde_json::from_str(&raw)
        .map_err(|e| format!("Метаданные рабочей копии повреждены: {e}"))?;
    let recorded_source = std::fs::canonicalize(&manifest.source_path)
        .map_err(|e| format!("Исходный путь в метаданных недоступен: {e}"))?;
    let recorded_copy = std::fs::canonicalize(&manifest.copy_path)
        .map_err(|e| format!("Путь копии в метаданных недоступен: {e}"))?;
    let actual_copy = std::fs::canonicalize(copy_path)
        .map_err(|e| format!("Не удалось проверить путь рабочей копии: {e}"))?;
    if recorded_source != source_path {
        return Err("Метаданные относятся к другому исходному файлу.".to_string());
    }
    if recorded_copy != actual_copy {
        return Err("Путь копии не совпадает с метаданными.".to_string());
    }
    if manifest.source_fingerprint != source_fingerprint {
        return Err("Исходный файл изменился после создания рабочей копии.".to_string());
    }
    std::fs::File::open(copy_path)
        .map_err(|e| format!("Не удалось открыть рабочую копию для чтения: {e}"))?;
    Ok(())
}

fn verified_direct_copy_manifest(
    copy_path: &std::path::Path,
    meta_root: &std::path::Path,
) -> Result<(), String> {
    let manifest_path = copy_manifest_path(meta_root, copy_path);
    let raw = std::fs::read_to_string(&manifest_path)
        .map_err(|e| format!("Не удалось прочитать метаданные рабочей копии: {e}"))?;
    let manifest: CopyManifest = serde_json::from_str(&raw)
        .map_err(|e| format!("Метаданные рабочей копии повреждены: {e}"))?;
    let recorded_source = std::fs::canonicalize(&manifest.source_path)
        .map_err(|e| format!("Исходный путь в метаданных недоступен: {e}"))?;
    let recorded_copy = std::fs::canonicalize(&manifest.copy_path)
        .map_err(|e| format!("Путь копии в метаданных недоступен: {e}"))?;
    let actual_copy = std::fs::canonicalize(copy_path)
        .map_err(|e| format!("Не удалось проверить путь рабочей копии: {e}"))?;
    if recorded_copy != actual_copy {
        return Err("Путь копии не совпадает с метаданными.".to_string());
    }
    if file_fingerprint(&recorded_source)? != manifest.source_fingerprint {
        return Err("Исходный файл изменился после создания рабочей копии.".to_string());
    }
    std::fs::File::open(copy_path)
        .map_err(|e| format!("Не удалось открыть рабочую копию для чтения: {e}"))?;
    Ok(())
}

fn copy_file_without_overwrite(
    src: &std::path::Path,
    target: &std::path::Path,
) -> Result<bool, String> {
    use std::io::Write;
    let mut input =
        std::fs::File::open(src).map_err(|e| format!("Не удалось прочитать исходный XML: {e}"))?;
    let mut output = match std::fs::OpenOptions::new()
        .write(true)
        .create_new(true)
        .open(target)
    {
        Ok(file) => file,
        Err(e) if e.kind() == std::io::ErrorKind::AlreadyExists => return Ok(false),
        Err(e) => return Err(format!("Не удалось создать рабочую копию: {e}")),
    };
    if let Err(e) = std::io::copy(&mut input, &mut output).and_then(|_| output.flush()) {
        let _ = std::fs::remove_file(target);
        return Err(format!("Не удалось записать рабочую копию: {e}"));
    }
    Ok(true)
}

fn write_copy_manifest(
    source_path: &std::path::Path,
    source_fingerprint: &str,
    copy_path: &std::path::Path,
    meta_root: &std::path::Path,
) -> Result<(), String> {
    use std::io::Write;
    std::fs::create_dir_all(meta_root)
        .map_err(|e| format!("Не удалось создать каталог метаданных: {e}"))?;
    let manifest_path = copy_manifest_path(meta_root, copy_path);
    let manifest = CopyManifest {
        source_path: source_path.to_string_lossy().into_owned(),
        source_fingerprint: source_fingerprint.to_string(),
        copy_path: copy_path.to_string_lossy().into_owned(),
    };
    let body = serde_json::to_vec_pretty(&manifest)
        .map_err(|e| format!("Не удалось подготовить метаданные рабочей копии: {e}"))?;
    let mut file = std::fs::OpenOptions::new()
        .write(true)
        .create_new(true)
        .open(&manifest_path)
        .map_err(|e| format!("Не удалось сохранить метаданные рабочей копии: {e}"))?;
    if let Err(e) = file.write_all(&body).and_then(|_| file.sync_all()) {
        let _ = std::fs::remove_file(manifest_path);
        return Err(format!(
            "Не удалось сохранить метаданные рабочей копии: {e}"
        ));
    }
    Ok(())
}

fn unique_copy_path(src: &std::path::Path, index: usize) -> std::path::PathBuf {
    let parent = src.parent().unwrap_or_else(|| std::path::Path::new("."));
    let stem = src.file_stem().and_then(|s| s.to_str()).unwrap_or("mod");
    let base = stem.strip_suffix("_qa_copy").unwrap_or(stem);
    let base = base
        .rsplit_once("_qa_copy_")
        .filter(|(_, suffix)| suffix.parse::<usize>().is_ok())
        .map(|(head, _)| head)
        .unwrap_or(base);
    let ext = src.extension().and_then(|s| s.to_str()).unwrap_or("xml");
    parent.join(format!("{base}_qa_copy_{index}.{ext}"))
}

fn create_target_copy(
    src: &std::path::Path,
    target: &std::path::Path,
    meta_root: &std::path::Path,
) -> Result<WorkingCopyResolution, String> {
    let source_before = file_fingerprint(src)?;
    if !copy_file_without_overwrite(src, target)? {
        return Ok(WorkingCopyResolution::choice_required(
            src,
            target,
            "Файл копии появился одновременно. Выберите, открыть его или создать отдельную копию.",
        ));
    }
    let source_after = file_fingerprint(src)?;
    let copy_fingerprint = file_fingerprint(target)?;
    if source_before != source_after || source_after != copy_fingerprint {
        let _ = std::fs::remove_file(target);
        return Err("Исходный XML изменился во время копирования. Повторите открытие.".to_string());
    }
    match write_copy_manifest(src, &source_after, target, meta_root) {
        Ok(()) => Ok(WorkingCopyResolution::ready(src, target)),
        Err(error) => Ok(WorkingCopyResolution::choice_required(
            src,
            target,
            format!("Копия создана, но метаданные не сохранены. Она не будет открыта автоматически. {error}"),
        )),
    }
}

fn resolve_working_copy(
    src_xml: &str,
    meta_root: &std::path::Path,
    choice: Option<&str>,
    choice_copy_path: Option<&str>,
) -> Result<WorkingCopyResolution, String> {
    let requested = std::path::Path::new(src_xml);
    let src = std::fs::canonicalize(requested)
        .map_err(|e| format!("Не удалось открыть исходный XML {src_xml}: {e}"))?;
    if !src.is_file() {
        return Err(format!(
            "Исходный XML не является файлом: {}",
            src.display()
        ));
    }
    let src_fp = file_fingerprint(&src)?;
    let stem = src.file_stem().and_then(|s| s.to_str()).unwrap_or("mod");
    let is_copy_name = stem.ends_with("_qa_copy")
        || stem
            .rsplit_once("_qa_copy_")
            .is_some_and(|(_, suffix)| suffix.parse::<usize>().is_ok());

    if let Some(choice) = choice {
        match choice {
            "open_existing" => {
                let requested_target = choice_copy_path
                    .map(std::path::PathBuf::from)
                    .unwrap_or_else(|| src.clone());
                let target = std::fs::canonicalize(&requested_target)
                    .map_err(|e| format!("Существующая копия недоступна: {e}"))?;
                std::fs::File::open(&target)
                    .map_err(|e| format!("Не удалось открыть существующий XML: {e}"))?;
                return Ok(WorkingCopyResolution::ready(&src, &requested_target));
            }
            "create_unique" => {
                for index in 2..=1000 {
                    let target = unique_copy_path(&src, index);
                    let result = create_target_copy(&src, &target, meta_root)?;
                    if result.status == "ready" || result.status == "choice_required" {
                        if result.status == "ready"
                            || result.existing_copy_path.as_deref()
                                == Some(target.to_string_lossy().as_ref())
                        {
                            return Ok(result);
                        }
                    }
                }
                return Err("Не удалось подобрать свободное имя для рабочей копии.".to_string());
            }
            _ => return Err("Неизвестный вариант разрешения рабочей копии.".to_string()),
        }
    }

    if is_copy_name {
        match verified_direct_copy_manifest(&src, meta_root) {
            Ok(()) => return Ok(WorkingCopyResolution::ready(&src, &src)),
            Err(reason) => {
                return Ok(WorkingCopyResolution::choice_required(
                    &src,
                    &src,
                    format!("Имя файла не подтверждает, что это рабочая копия. {reason}"),
                ));
            }
        }
    }

    let parent = src.parent().unwrap_or_else(|| std::path::Path::new("."));
    let stem = src.file_stem().and_then(|s| s.to_str()).unwrap_or("mod");
    let extension = src.extension().and_then(|s| s.to_str()).unwrap_or("xml");
    let candidate = parent.join(format!("{stem}_qa_copy.{extension}"));
    if candidate.exists() {
        match verified_copy_manifest(&candidate, &src, &src_fp, meta_root) {
            Ok(()) => return Ok(WorkingCopyResolution::ready(&src, &candidate)),
            Err(reason) => {
                return Ok(WorkingCopyResolution::choice_required(
                    &src, &candidate, reason,
                ));
            }
        }
    }
    create_target_copy(&src, &candidate, meta_root)
}

#[tauri::command]
fn create_working_copy(
    src_xml: String,
    choice: Option<String>,
    choice_copy_path: Option<String>,
) -> Result<WorkingCopyResolution, String> {
    let base = std::env::var_os("LOCALAPPDATA")
        .map(std::path::PathBuf::from)
        .unwrap_or_else(|| std::path::PathBuf::from("."));
    let meta_root = base.join("ModQA").join("copies");
    resolve_working_copy(
        &src_xml,
        &meta_root,
        choice.as_deref(),
        choice_copy_path.as_deref(),
    )
}

#[cfg(test)]
mod copy_tests {
    use super::*;
    use std::sync::atomic::{AtomicU64, Ordering};

    static NEXT_TEMP_ID: AtomicU64 = AtomicU64::new(1);

    struct TempDirectory(std::path::PathBuf);

    impl TempDirectory {
        fn new() -> Self {
            let id = NEXT_TEMP_ID.fetch_add(1, Ordering::Relaxed);
            let tmp =
                std::env::temp_dir().join(format!("modqa_copy_test_{}_{}", std::process::id(), id));
            std::fs::create_dir(&tmp).expect("create unique temp directory");
            Self(tmp)
        }
    }

    impl Drop for TempDirectory {
        fn drop(&mut self) {
            let _ = std::fs::remove_dir_all(&self.0);
        }
    }

    fn ready_target(result: WorkingCopyResolution) -> String {
        assert_eq!(
            result.status, "ready",
            "unexpected resolution message: {:?}",
            result.message
        );
        result.target_path.expect("ready resolution has target")
    }

    fn assert_same_path(actual: &str, expected: &std::path::Path) {
        assert_eq!(
            std::fs::canonicalize(actual).unwrap(),
            std::fs::canonicalize(expected).unwrap()
        );
    }

    #[test]
    fn verified_copy_reopens_and_direct_copy_never_chains_suffix() {
        let tmp = TempDirectory::new();
        let meta = tmp.0.join("meta");
        let src = tmp.0.join("mod.xml");
        std::fs::write(&src, "<r>v1</r>").unwrap();

        let c1 =
            ready_target(resolve_working_copy(src.to_str().unwrap(), &meta, None, None).unwrap());
        assert!(c1.ends_with("mod_qa_copy.xml"));
        let c2 =
            ready_target(resolve_working_copy(src.to_str().unwrap(), &meta, None, None).unwrap());
        assert_eq!(c1, c2);
        let c3 = ready_target(resolve_working_copy(&c1, &meta, None, None).unwrap());
        assert_eq!(c1, c3);
        assert!(!c3.contains("_qa_copy_qa_copy"));
    }

    #[test]
    fn stale_source_requires_choice_and_preserves_existing_copy() {
        let tmp = TempDirectory::new();
        let meta = tmp.0.join("meta");
        let src = tmp.0.join("mod.xml");
        std::fs::write(&src, "<r>v1</r>").unwrap();
        let copy =
            ready_target(resolve_working_copy(src.to_str().unwrap(), &meta, None, None).unwrap());
        std::fs::write(&src, "<r>v2_updated</r>").unwrap();
        let result = resolve_working_copy(src.to_str().unwrap(), &meta, None, None).unwrap();
        assert_eq!(result.status, "choice_required");
        assert_eq!(result.existing_copy_path.as_deref(), Some(copy.as_str()));
        let opened = resolve_working_copy(
            src.to_str().unwrap(),
            &meta,
            Some("open_existing"),
            result.existing_copy_path.as_deref(),
        )
        .unwrap();
        assert_eq!(ready_target(opened), copy);
        assert_eq!(std::fs::read_to_string(&copy).unwrap(), "<r>v1</r>");
        assert_eq!(std::fs::read_to_string(&src).unwrap(), "<r>v2_updated</r>");
    }

    #[test]
    fn missing_corrupt_and_foreign_manifests_require_explicit_choice_without_overwrite() {
        for manifest_kind in ["missing", "corrupt", "foreign"] {
            let tmp = TempDirectory::new();
            let meta = tmp.0.join("meta");
            std::fs::create_dir_all(&meta).unwrap();
            let src = tmp.0.join("mod.xml");
            let candidate = tmp.0.join("mod_qa_copy.xml");
            std::fs::write(&src, "<r>source</r>").unwrap();
            std::fs::write(&candidate, "<r>user data</r>").unwrap();
            let manifest_path = copy_manifest_path(&meta, &candidate);
            match manifest_kind {
                "missing" => {}
                "corrupt" => std::fs::write(&manifest_path, "{broken json").unwrap(),
                "foreign" => {
                    let foreign = tmp.0.join("foreign.xml");
                    std::fs::write(&foreign, "<r>foreign</r>").unwrap();
                    let manifest = CopyManifest {
                        source_path: foreign.to_string_lossy().into_owned(),
                        source_fingerprint: file_fingerprint(&foreign).unwrap(),
                        copy_path: candidate.to_string_lossy().into_owned(),
                    };
                    std::fs::write(&manifest_path, serde_json::to_vec(&manifest).unwrap()).unwrap();
                }
                _ => unreachable!(),
            }
            let result = resolve_working_copy(src.to_str().unwrap(), &meta, None, None).unwrap();
            assert_eq!(result.status, "choice_required", "{manifest_kind}");
            let opened = resolve_working_copy(
                src.to_str().unwrap(),
                &meta,
                Some("open_existing"),
                result.existing_copy_path.as_deref(),
            )
            .unwrap();
            assert_same_path(&ready_target(opened), &candidate);
            assert_eq!(
                std::fs::read_to_string(&candidate).unwrap(),
                "<r>user data</r>"
            );
        }
    }

    #[test]
    fn direct_unverified_copy_can_create_unique_copy_without_suffix_chaining() {
        let tmp = TempDirectory::new();
        let meta = tmp.0.join("meta");
        let copy = tmp.0.join("mod_qa_copy.xml");
        std::fs::write(&copy, "<r>content</r>").unwrap();
        let unresolved = resolve_working_copy(copy.to_str().unwrap(), &meta, None, None).unwrap();
        assert_eq!(unresolved.status, "choice_required");
        let created = resolve_working_copy(
            copy.to_str().unwrap(),
            &meta,
            Some("create_unique"),
            unresolved.existing_copy_path.as_deref(),
        )
        .unwrap();
        let target = ready_target(created);
        assert!(target.ends_with("mod_qa_copy_2.xml"));
        assert!(!target.contains("_qa_copy_qa_copy"));
        assert_eq!(std::fs::read_to_string(&copy).unwrap(), "<r>content</r>");
        assert_eq!(
            ready_target(resolve_working_copy(&target, &meta, None, None).unwrap()),
            target
        );
    }

    #[test]
    fn metadata_failure_does_not_silently_open_new_copy_and_create_new_never_overwrites() {
        let tmp = TempDirectory::new();
        let source = tmp.0.join("mod.xml");
        let target = tmp.0.join("mod_qa_copy.xml");
        let meta_file = tmp.0.join("meta-file");
        std::fs::write(&source, "<r>new</r>").unwrap();
        std::fs::write(&meta_file, "not a directory").unwrap();
        let unresolved = create_target_copy(&source, &target, &meta_file).unwrap();
        assert_eq!(unresolved.status, "choice_required");
        assert!(unresolved
            .message
            .unwrap()
            .contains("метаданные не сохранены"));
        assert_eq!(std::fs::read_to_string(&target).unwrap(), "<r>new</r>");
        assert!(!copy_file_without_overwrite(&source, &target).unwrap());
        assert_eq!(std::fs::read_to_string(&target).unwrap(), "<r>new</r>");

        let opened = resolve_working_copy(
            source.to_str().unwrap(),
            &meta_file,
            Some("open_existing"),
            Some(target.to_str().unwrap()),
        )
        .unwrap();
        assert_eq!(ready_target(opened), target.to_string_lossy());
    }

    #[test]
    fn startup_args_preserve_report_path_and_exact_issue_id() {
        let tmp = TempDirectory::new();
        let xml = tmp.0.join("mod.xml");
        std::fs::write(&xml, "<r />").unwrap();
        let args = vec![
            xml.to_string_lossy().into_owned(),
            "--report-json".to_string(),
            "D:\\reports\\run.json".to_string(),
            "--issue-id".to_string(),
            "qai_exact-id".to_string(),
        ];
        let parsed = parse_startup_args(&args);
        assert_eq!(parsed.xml_path, Some(xml.to_string_lossy().into_owned()));
        assert_eq!(parsed.report_json.as_deref(), Some("D:\\reports\\run.json"));
        assert_eq!(parsed.issue_id.as_deref(), Some("qai_exact-id"));
    }

    #[test]
    fn startup_args_preserve_missing_xml_path_for_actionable_error() {
        let args = vec![
            "D:\\mods\\missing.xml".to_string(),
            "--report-json".to_string(),
            "D:\\reports\\run.json".to_string(),
        ];
        let parsed = parse_startup_args(&args);
        assert_eq!(parsed.xml_path.as_deref(), Some("D:\\mods\\missing.xml"));
        assert_eq!(parsed.report_json.as_deref(), Some("D:\\reports\\run.json"));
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
            pick_report_json,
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
