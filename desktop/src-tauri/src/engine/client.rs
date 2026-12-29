use crate::engine::process::WorkerProcess;
use crate::engine::protocol::{WorkerRequest, WorkerResponse, PROTOCOL_VERSION};
use serde_json::{json, Value};
use std::io::{BufRead, BufReader, Write};
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::Mutex;
use tauri::{AppHandle, Emitter};

pub struct EngineClient {
    proc: Mutex<Option<WorkerProcess>>,
    active_pid: Mutex<Option<u32>>,
    next_id: AtomicU64,
}

impl Default for EngineClient {
    fn default() -> Self {
        Self {
            proc: Mutex::new(None),
            active_pid: Mutex::new(None),
            next_id: AtomicU64::new(1),
        }
    }
}

impl EngineClient {
    fn ensure_started<'a>(&self, guard: &'a mut Option<WorkerProcess>) -> Result<&'a mut WorkerProcess, String> {
        if guard.is_none() {
            let wp = WorkerProcess::spawn()?;
            let pid = wp.child.id();
            if let Ok(mut pg) = self.active_pid.lock() {
                *pg = Some(pid);
            }
            *guard = Some(wp);
        }
        Ok(guard.as_mut().unwrap())
    }

    pub fn force_stop(&self) -> bool {
        let pid_opt = self.active_pid.lock().ok().and_then(|mut g| g.take());
        if let Some(pid) = pid_opt {
            #[cfg(target_os = "windows")]
            {
                use std::os::windows::process::CommandExt;
                let _ = std::process::Command::new("taskkill")
                    .args(["/PID", &pid.to_string(), "/T", "/F"])
                    .creation_flags(0x08000000)
                    .status();
            }
            #[cfg(not(target_os = "windows"))]
            {
                let _ = std::process::Command::new("kill")
                    .args(["-9", &pid.to_string()])
                    .status();
            }
            return true;
        }
        false
    }

    pub fn call(&self, app: &AppHandle, method: &str, params: Value) -> WorkerResponse {
        let req_id = format!("r{}", self.next_id.fetch_add(1, Ordering::Relaxed));
        let req = WorkerRequest {
            request_id: req_id.clone(),
            method: method.to_string(),
            params,
        };
        let line = match serde_json::to_string(&req) {
            Ok(s) => format!("{s}\n"),
            Err(e) => return WorkerResponse::err("bad_request", format!("serialize error: {e}")),
        };

        let mut guard = match self.proc.lock() {
            Ok(g) => g,
            Err(_) => return WorkerResponse::err("internal_error", "engine mutex poisoned"),
        };

        let wp = match self.ensure_started(&mut guard) {
            Ok(p) => p,
            Err(e) => return WorkerResponse::err("engine_unavailable", e),
        };

        if let Err(e) = wp.stdin.write_all(line.as_bytes()).and_then(|_| wp.stdin.flush()) {
            *guard = None;
            return WorkerResponse::err("engine_io", format!("Ошибка отправки в движок: {e}"));
        }

        let mut reader = BufReader::new(&mut wp.stdout);
        loop {
            let mut buf = String::new();
            match reader.read_line(&mut buf) {
                Ok(0) => {
                    *guard = None;
                    return WorkerResponse::err("engine_eof", "Процесс движка неожиданно завершился");
                }
                Ok(_) => {
                    let parsed: Value = match serde_json::from_str(buf.trim()) {
                        Ok(v) => v,
                        Err(_) => continue,
                    };
                    // Forward async worker events directly to frontend
                    if parsed.get("event").is_some() {
                        let _ = app.emit("worker-event", parsed);
                        continue;
                    }
                    let resp_id = parsed.get("request_id").and_then(|v| v.as_str()).unwrap_or("");
                    if resp_id != req_id {
                        continue;
                    }
                    match serde_json::from_value::<WorkerResponse>(parsed) {
                        Ok(resp) => return resp,
                        Err(e) => return WorkerResponse::err("bad_response", e.to_string()),
                    }
                }
                Err(e) => {
                    *guard = None;
                    return WorkerResponse::err("engine_io", format!("Ошибка чтения от движка: {e}"));
                }
            }
        }
    }

    pub fn handshake(&self, app: &AppHandle) -> WorkerResponse {
        self.call(
            app,
            "engine.info",
            json!({ "protocol_version": PROTOCOL_VERSION }),
        )
    }

    pub fn restart(&self, app: &AppHandle) -> WorkerResponse {
        if let Ok(mut guard) = self.proc.lock() {
            if let Some(mut wp) = guard.take() {
                wp.kill();
            }
        }
        self.handshake(app)
    }
}
