use std::io::{BufRead, BufReader, Write};
use std::process::{Command, Stdio};

#[test]
fn subprocess_jsonl_ipc_roundtrip_and_clean_eof() {
    let manifest_dir = std::path::PathBuf::from(env!("CARGO_MANIFEST_DIR"));
    let py = manifest_dir
        .join("..")
        .join("..")
        .join(".venv")
        .join("Scripts")
        .join("python.exe");
    assert!(py.is_file(), "repo venv python not found at {}", py.display());
    let script = r#"
import json, sys
for line in sys.stdin:
    line = line.strip()
    if not line:
        continue
    msg = json.loads(line)
    print(json.dumps({"request_id": msg["request_id"], "ok": True, "result": {"echo": msg["method"]}}, ensure_ascii=False), flush=True)
"#;
    let mut child = Command::new(py)
        .args(["-u", "-c", script])
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .expect("spawn mock worker");

    {
        let mut stdin = child.stdin.take().expect("stdin");
        writeln!(stdin, r#"{{"request_id":"1","method":"engine.info","params":{{}}}}"#).unwrap();
        stdin.flush().unwrap();
        // Dropping stdin sends EOF so the child exits cleanly.
    }

    let stdout = child.stdout.take().expect("stdout");
    let mut line = String::new();
    BufReader::new(stdout).read_line(&mut line).expect("read response");
    assert!(line.contains(r#""ok": true"#) || line.contains(r#""ok":true"#), "unexpected: {line}");
    assert!(line.contains("engine.info"));

    let status = child.wait().expect("wait child");
    assert!(status.success(), "child did not exit cleanly on EOF: {status}");
}
