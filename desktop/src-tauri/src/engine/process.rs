use std::path::PathBuf;
use std::process::{Child, ChildStdin, ChildStdout, Command, Stdio};

#[cfg(target_os = "windows")]
use std::os::windows::process::CommandExt;

#[cfg(target_os = "windows")]
const CREATE_NO_WINDOW: u32 = 0x08000000;

pub fn locate_modqa_bin() -> PathBuf {
    // 1. Portable layout: <app_dir>/engine/modqa.exe
    if let Ok(exe) = std::env::current_exe() {
        if let Some(dir) = exe.parent() {
            let portable = dir.join("engine").join("modqa.exe");
            if portable.is_file() {
                return portable;
            }
        }
    }
    // 2. Repo dev layout: <repo>/desktop/src-tauri -> <repo>/.venv/Scripts/modqa.exe
    let repo = PathBuf::from(env!("CARGO_MANIFEST_DIR"))
        .parent()
        .and_then(|p| p.parent())
        .map(|p| p.to_path_buf())
        .unwrap_or_else(|| PathBuf::from("."));
    let venv = repo.join(".venv").join("Scripts").join("modqa.exe");
    if venv.is_file() {
        return venv;
    }
    PathBuf::from("modqa")
}

pub struct WorkerProcess {
    pub child: Child,
    pub stdin: Option<ChildStdin>,
    pub stdout: Option<ChildStdout>,
}

const MAX_LOG_BYTES: u64 = 1024 * 1024; // 1 MiB (+ 1 rotated backup <= 2 MiB)

fn open_worker_stderr() -> Stdio {
    let base = std::env::var_os("LOCALAPPDATA")
        .map(PathBuf::from)
        .unwrap_or_else(|| PathBuf::from("."));
    let log_dir = base.join("ModQA").join("logs");
    if std::fs::create_dir_all(&log_dir).is_err() {
        return Stdio::null();
    }
    let log_path = log_dir.join("worker.log");
    if let Ok(meta) = std::fs::metadata(&log_path) {
        if meta.len() >= MAX_LOG_BYTES {
            let rotated = log_dir.join("worker.log.1");
            let _ = std::fs::rename(&log_path, rotated);
        }
    }
    std::fs::OpenOptions::new()
        .create(true)
        .append(true)
        .open(&log_path)
        .map(Stdio::from)
        .unwrap_or_else(|_| Stdio::null())
}

impl WorkerProcess {
    pub fn spawn() -> Result<Self, String> {
        let bin = locate_modqa_bin();
        let mut cmd = Command::new(&bin);
        cmd.arg("worker")
            .arg("--stdio")
            .env("PYTHONUTF8", "1")
            .env("PYTHONIOENCODING", "utf-8")
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(open_worker_stderr());
        #[cfg(target_os = "windows")]
        cmd.creation_flags(CREATE_NO_WINDOW);

        let mut child = cmd
            .spawn()
            .map_err(|e| format!("Не удалось запустить движок ({}): {}", bin.display(), e))?;
        let stdin = child
            .stdin
            .take()
            .ok_or_else(|| "Не удалось открыть stdin движка".to_string())?;
        let stdout = child
            .stdout
            .take()
            .ok_or_else(|| "Не удалось открыть stdout движка".to_string())?;
        Ok(Self {
            child,
            stdin: Some(stdin),
            stdout: Some(stdout),
        })
    }

    pub fn kill(&mut self) {
        let pid = self.child.id();
        #[cfg(target_os = "windows")]
        {
            // Terminate the whole process tree so LanguageTool's java.exe never orphans.
            let _ = Command::new("taskkill")
                .args(["/PID", &pid.to_string(), "/T", "/F"])
                .creation_flags(CREATE_NO_WINDOW)
                .status();
        }
        let _ = self.child.kill();
        let _ = self.child.wait();
    }
}

impl Drop for WorkerProcess {
    fn drop(&mut self) {
        self.kill();
    }
}
