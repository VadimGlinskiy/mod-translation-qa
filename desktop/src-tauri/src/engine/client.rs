use crate::engine::process::WorkerProcess;
use crate::engine::protocol::{WorkerRequest, WorkerResponse, PROTOCOL_VERSION};
use serde_json::{json, Value};
use std::collections::HashMap;
use std::io::{BufRead, BufReader, Write};
use std::process::ChildStdin;
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::mpsc::{self, Sender};
use std::sync::{Arc, Mutex};
use std::thread;
use tauri::{AppHandle, Emitter};

type PendingMap = Arc<Mutex<HashMap<String, Sender<WorkerResponse>>>>;

struct ActiveWorker {
    pid: u32,
    _proc: WorkerProcess,
    stdin: Arc<Mutex<ChildStdin>>,
    pending: PendingMap,
}

pub struct EngineClient {
    worker: Mutex<Option<ActiveWorker>>,
    next_id: AtomicU64,
}

impl Default for EngineClient {
    fn default() -> Self {
        Self {
            worker: Mutex::new(None),
            next_id: AtomicU64::new(1),
        }
    }
}

impl EngineClient {
    fn start_worker(&self, app: &AppHandle) -> Result<ActiveWorker, String> {
        let mut wp = WorkerProcess::spawn()?;
        let pid = wp.child.id();
        let stdin = Arc::new(Mutex::new(wp.stdin.take().ok_or_else(|| "stdin unavailable".to_string())?));
        let stdout = wp.stdout.take().ok_or_else(|| "stdout unavailable".to_string())?;
        let pending: PendingMap = Arc::new(Mutex::new(HashMap::new()));
        let pending_reader = Arc::clone(&pending);
        let app_reader = app.clone();

        // Dedicated reader thread decouples stdin writes from stdout reads so
        // check.pause / check.resume / check.cancel can be dispatched mid-check (AUD-10).
        thread::spawn(move || {
            let mut reader = BufReader::new(stdout);
            loop {
                let mut buf = String::new();
                match reader.read_line(&mut buf) {
                    Ok(0) => {
                        Self::fail_all_pending(
                            &pending_reader,
                            "engine_eof",
                            "Процесс движка неожиданно завершился",
                        );
                        break;
                    }
                    Ok(_) => {
                        let parsed: Value = match serde_json::from_str(buf.trim()) {
                            Ok(v) => v,
                            Err(_) => continue,
                        };
                        if parsed.get("event").is_some() {
                            let _ = app_reader.emit("worker-event", parsed);
                            continue;
                        }
                        let resp_id = parsed
                            .get("request_id")
                            .and_then(|v| v.as_str())
                            .unwrap_or("")
                            .to_string();
                        if resp_id.is_empty() {
                            continue;
                        }
                        let tx = pending_reader
                            .lock()
                            .ok()
                            .and_then(|mut map| map.remove(&resp_id));
                        if let Some(sender) = tx {
                            let resp = serde_json::from_value::<WorkerResponse>(parsed)
                                .unwrap_or_else(|e| WorkerResponse::err("bad_response", e.to_string()));
                            let _ = sender.send(resp);
                        }
                    }
                    Err(e) => {
                        Self::fail_all_pending(
                            &pending_reader,
                            "engine_io",
                            &format!("Ошибка чтения от движка: {e}"),
                        );
                        break;
                    }
                }
            }
        });

        Ok(ActiveWorker { pid, _proc: wp, stdin, pending })
    }

    fn fail_all_pending(pending: &PendingMap, code: &str, message: &str) {
        if let Ok(mut map) = pending.lock() {
            for (_id, tx) in map.drain() {
                let _ = tx.send(WorkerResponse::err(code, message));
            }
        }
    }

    fn get_or_spawn(&self, app: &AppHandle) -> Result<(Arc<Mutex<ChildStdin>>, PendingMap), String> {
        let mut guard = self.worker.lock().map_err(|_| "engine mutex poisoned".to_string())?;
        if guard.is_none() {
            let aw = self.start_worker(app)?;
            *guard = Some(aw);
        }
        let aw = guard.as_ref().unwrap();
        Ok((Arc::clone(&aw.stdin), Arc::clone(&aw.pending)))
    }

    pub fn force_stop(&self) -> bool {
        let pid_opt = self.worker.lock().ok().and_then(|mut g| g.take().map(|w| {
            Self::fail_all_pending(&w.pending, "cancelled", "Проверка остановлена пользователем");
            w.pid
        }));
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

        let (stdin_arc, pending_arc) = match self.get_or_spawn(app) {
            Ok(pair) => pair,
            Err(e) => return WorkerResponse::err("engine_unavailable", e),
        };

        let (tx, rx) = mpsc::channel::<WorkerResponse>();
        if let Ok(mut map) = pending_arc.lock() {
            map.insert(req_id.clone(), tx);
        } else {
            return WorkerResponse::err("internal_error", "pending mutex poisoned");
        }

        let write_res = stdin_arc
            .lock()
            .map_err(|_| std::io::Error::new(std::io::ErrorKind::Other, "stdin mutex poisoned"))
            .and_then(|mut s| s.write_all(line.as_bytes()).and_then(|_| s.flush()));

        if let Err(e) = write_res {
            if let Ok(mut map) = pending_arc.lock() {
                map.remove(&req_id);
            }
            if let Ok(mut g) = self.worker.lock() {
                *g = None;
            }
            return WorkerResponse::err("engine_io", format!("Ошибка отправки в движок: {e}"));
        }

        match rx.recv() {
            Ok(resp) => resp,
            Err(_) => WorkerResponse::err("engine_eof", "Канал ответа от движка закрыт"),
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
        self.force_stop();
        self.handshake(app)
    }
}
