"""End-to-end verification against the BUILT ModQA Desktop bundle (AUD2-16).

Runs two real suites with zero user-data access (isolated temp XML + temp LOCALAPPDATA):
  1. Full JSONL worker lifecycle against `dist/ModQA-Desktop-light-win-x64/engine/modqa.exe`.
  2. Real GUI process lifecycle against `dist/ModQA-Desktop-light-win-x64/ModQA.exe`
     verifying clean startup and zero orphaned child processes on close.

Run:
    .\\.venv\\Scripts\\python.exe desktop\\tests\\e2e_built_bundle.py
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
from contextlib import ExitStack
from pathlib import Path
from typing import Any

import psutil

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_BUNDLE_DIR = REPO_ROOT / "dist" / "ModQA-Desktop-light-win-x64"
FAILURE_ARTIFACT = REPO_ROOT / "work" / "e2e_built_bundle_failure.json"

_THREE_ERRORS_XML = (
    '<?xml version="1.0" encoding="utf-8"?>\n'
    "<DocumentElement>\n"
    "  <ESP><GRUP>INFO</GRUP><ID>00000001</ID><EDID>E1</EDID><CHAMP>NAM1</CHAMP><INDEX>0</INDEX><STATUS>50</STATUS>"
    "<ORIGINAL>Hello %PCName</ORIGINAL><TRADUIT>Привет</TRADUIT></ESP>\n"
    "  <ESP><GRUP>INFO</GRUP><ID>00000002</ID><EDID>E2</EDID><CHAMP>NAM1</CHAMP><INDEX>0</INDEX><STATUS>50</STATUS>"
    "<ORIGINAL>Bye %PCName</ORIGINAL><TRADUIT>Пока</TRADUIT></ESP>\n"
    "  <ESP><GRUP>INFO</GRUP><ID>00000003</ID><EDID>E3</EDID><CHAMP>NAM1</CHAMP><INDEX>0</INDEX><STATUS>50</STATUS>"
    "<ORIGINAL>Wait %PCName</ORIGINAL><TRADUIT>Стой</TRADUIT></ESP>\n"
    "</DocumentElement>\n"
)


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run_plugin_core_probe(bundle_dir: Path, *, required: bool = False) -> dict[str, Any]:
    engine_dir = bundle_dir / "engine"
    core_exe = engine_dir / "bethesda-plugin-core.exe"
    manifest_path = engine_dir / "bethesda-plugin-core.json"
    if not core_exe.is_file():
        if required:
            raise AssertionError(f"Bundled Bethesda Plugin Core not found at {core_exe}")
        return {"plugin_core_status": "not_bundled"}

    request = {
        "protocol_version": 1,
        "request_id": "modqa-bundle-core-probe",
        "operation": "info",
        "arguments": {},
    }
    completed = subprocess.run(
        [str(core_exe), "worker"],
        input=json.dumps(request, separators=(",", ":")) + "\n",
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=20,
        check=False,
    )
    if completed.returncode != 0:
        raise AssertionError(f"Bundled core probe failed ({completed.returncode}): {completed.stderr[-2000:]}")
    try:
        response = json.loads(completed.stdout.splitlines()[0])
    except (IndexError, ValueError) as exc:
        raise AssertionError(f"Bundled core returned invalid JSON: {completed.stdout[-2000:]}") from exc
    result = response.get("result") or {}
    required_games = {"morrowind", "oblivion", "fallout3", "vegas", "skyrim", "fallout4"}
    games = set(result.get("games") or [])
    if not response.get("ok") or result.get("protocol_version") != 1 or result.get("package_schema_version") != 1:
        raise AssertionError(f"Bundled core protocol is incompatible: {response}")
    if not required_games.issubset(games):
        raise AssertionError(f"Bundled core does not advertise all six games: {sorted(games)}")
    if not manifest_path.is_file():
        raise AssertionError(f"Bundled core manifest not found at {manifest_path}")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if manifest.get("worker_sha256") != _sha256(core_exe):
        raise AssertionError("Bundled core manifest hash does not match the worker executable")
    if manifest.get("core_version") != result.get("core_version"):
        raise AssertionError("Bundled core manifest version does not match worker info")
    return {
        "plugin_core_status": "ready",
        "core_version": result.get("core_version"),
        "protocol_version": result.get("protocol_version"),
        "package_schema_version": result.get("package_schema_version"),
        "games": sorted(games),
        "worker_sha256": manifest["worker_sha256"],
        "third_party_license_file_count": manifest.get("third_party_license_file_count"),
    }


class BuiltWorkerClient:
    def __init__(self, engine_exe: Path, localappdata: Path) -> None:
        self.engine_exe = engine_exe
        env = os.environ.copy()
        env["LOCALAPPDATA"] = str(localappdata)
        env["PYTHONUTF8"] = "1"
        env["PYTHONIOENCODING"] = "utf-8"
        self.proc = subprocess.Popen(
            [str(engine_exe), "worker", "--stdio"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=env,
        )
        self.stderr_lines: list[str] = []
        self._stderr_thread = threading.Thread(target=self._drain_stderr, daemon=True)
        self._stderr_thread.start()
        self.events: list[dict[str, Any]] = []
        self._seq = 0

    def _drain_stderr(self) -> None:
        assert self.proc.stderr is not None
        for line in self.proc.stderr:
            self.stderr_lines.append(line.rstrip("\r\n"))

    def call(self, method: str, params: dict[str, Any] | None = None, timeout: float = 30.0) -> dict[str, Any]:
        assert self.proc.stdin is not None and self.proc.stdout is not None
        self._seq += 1
        req_id = f"e2e-{self._seq}"
        payload = json.dumps({"request_id": req_id, "method": method, "params": params or {}}, ensure_ascii=False)
        self.proc.stdin.write(payload + "\n")
        self.proc.stdin.flush()

        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            line = self.proc.stdout.readline()
            if not line:
                raise RuntimeError(
                    f"Worker closed stdout while waiting for {method} ({req_id}). "
                    f"stderr={self.stderr_lines[-20:]}"
                )
            line = line.strip()
            if not line:
                continue
            msg = json.loads(line)
            if msg.get("request_id") == req_id:
                return msg
            if "event" in msg:
                self.events.append(msg)
        raise TimeoutError(f"Timed out waiting for {method} ({req_id})")

    def close(self, timeout: float = 15.0) -> int:
        if self.proc.stdin is not None and not self.proc.stdin.closed:
            self.proc.stdin.close()
        rc = self.proc.wait(timeout=timeout)
        self._stderr_thread.join(timeout=2.0)
        return rc

    def abort(self) -> None:
        if self.proc.poll() is None:
            self.proc.kill()
        try:
            self.proc.wait(timeout=5.0)
        except subprocess.TimeoutExpired:
            pass
        for stream in (self.proc.stdin, self.proc.stdout, self.proc.stderr):
            if stream is not None and not stream.closed:
                stream.close()
        self._stderr_thread.join(timeout=2.0)


def _save_failure(step: str, error: str, worker: BuiltWorkerClient | None = None) -> None:
    FAILURE_ARTIFACT.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "step": step,
        "error": error,
        "stderr_tail": (worker.stderr_lines[-40:] if worker else []),
        "events_count": (len(worker.events) if worker else 0),
    }
    FAILURE_ARTIFACT.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def run_worker_e2e(engine_exe: Path) -> dict[str, Any]:
    results: dict[str, Any] = {}
    current_step = "init"
    worker: BuiltWorkerClient | None = None
    try:
        with ExitStack() as stack:
            tmp = Path(stack.enter_context(tempfile.TemporaryDirectory(prefix="modqa_aud2_16_")))
            localappdata = tmp / "localappdata"
            localappdata.mkdir(parents=True, exist_ok=True)
            xml = tmp / "journey.xml"
            xml.write_text(_THREE_ERRORS_XML, encoding="utf-8")
            source_xml = tmp / "source.xml"
            source_xml.write_bytes(xml.read_bytes())
            source_sha = _sha256(source_xml)

            current_step = "engine.info"
            worker = BuiltWorkerClient(engine_exe, localappdata / "handshake")
            stack.callback(worker.abort)
            info = worker.call("engine.info", {"protocol_version": "1.0"})
            assert info.get("ok") is True, f"engine.info failed: {info}"
            proto = info["result"].get("protocol_version")
            eng_ver = info["result"].get("engine_version")
            assert proto == "1.0", f"unexpected protocol_version: {proto}"
            results["engine_info"] = {"protocol_version": proto, "engine_version": eng_ver}
            assert worker.close() == 0
            worker = None

            current_step = "project.open_all_six_profiles"
            profile_ids = ["fallout4", "fallout3", "vegas", "oblivion", "morrowind", "skyrim"]
            for profile_id in profile_ids:
                profile_worker = BuiltWorkerClient(engine_exe, localappdata / "profiles" / profile_id)
                stack.callback(profile_worker.abort)
                try:
                    opened_profile = profile_worker.call("project.open", {"xml_path": str(xml), "profile_id": profile_id})
                    assert opened_profile.get("ok") is True, f"project.open failed for {profile_id}: {opened_profile}"
                finally:
                    profile_worker.close()
            results["profiles_checked"] = profile_ids

            worker = BuiltWorkerClient(engine_exe, localappdata / "main")
            stack.callback(worker.abort)
            opened = worker.call("project.open", {"xml_path": str(xml), "profile_id": "skyrim"})
            assert opened.get("ok") is True, f"project.open failed for skyrim: {opened}"
            proj = opened["result"].get("project", {})
            assert proj.get("profile_id") == "skyrim", f"unexpected project info: {proj}"
            rec_count = (proj.get("file") or {}).get("total_records", proj.get("total_records"))
            if rec_count is not None:
                assert rec_count == 3, f"expected 3 records, got {rec_count}"

            current_step = "check.start_empty_rejected"
            empty_chk = worker.call("check.start", {"analyzers": []})
            assert empty_chk.get("ok") is False, f"empty analyzers should fail: {empty_chk}"

            current_step = "check.start_streaming"
            worker.events.clear()
            chk = worker.call("check.start", {"analyzers": ["technical"], "language_tool": False}, timeout=60.0)
            assert chk.get("ok") is True, f"check.start failed: {chk}"
            stream_events = [e.get("event") for e in worker.events]
            assert "issues.added" in stream_events or "check.progress" in stream_events, (
                f"expected streaming events, got: {set(stream_events)}"
            )
            lst1 = worker.call("issues.list", {"severity": "error", "group_by_record": True})
            assert lst1.get("ok") is True and lst1["result"]["total"] == 3, f"expected 3 errors, got {lst1}"
            rec_ids = [item["record_id"] for item in lst1["result"]["issues"]]
            assert len(rec_ids) == 3, f"expected 3 record_ids, got {rec_ids}"
            results["streaming_events"] = sorted(set(stream_events))

            current_step = "cli_report_import_without_reanalysis"
            cli_report = tmp / "cli_report.json"
            exported_cli = worker.call(
                "report.export",
                {"format": "json", "output_path": str(cli_report), "require_fresh": True},
            )
            assert exported_cli.get("ok") is True and cli_report.is_file(), f"JSON report export failed: {exported_cli}"
            imported_cli = worker.call("report.import_json", {"report_path": str(cli_report)})
            assert imported_cli.get("ok") is True, f"JSON report import failed: {imported_cli}"
            imported_preflight = worker.call("release.preflight", {"mandatory_analyzers": ["technical"]})
            assert imported_preflight.get("ok") is True, f"preflight after report import failed: {imported_preflight}"
            assert imported_preflight["result"].get("records_total") == 3
            assert imported_preflight["result"].get("records_checked") == 3
            assert _sha256(source_xml) == source_sha, "JSON report import changed the source XML"

            current_step = "check.pause_and_cancel_rpc"
            pause_res = worker.call("check.pause", {})
            cancel_res = worker.call("check.cancel", {})
            assert isinstance(pause_res.get("ok"), bool) and isinstance(cancel_res.get("ok"), bool)

            current_step = "patch.apply_unchanged"
            sha0 = _sha256(xml)
            r0 = worker.call("record.get", {"record_id": rec_ids[0]})
            assert r0.get("ok") is True, f"record.get failed: {r0}"
            orig_t0 = r0["result"]["translation"]
            u0 = worker.call("patch.apply", {"record_id": rec_ids[0], "after_text": orig_t0})
            assert u0.get("ok") is True and u0["result"].get("unchanged") is True, f"unchanged check failed: {u0}"
            assert _sha256(xml) == sha0, "unchanged patch must not modify XML"

            current_step = "patch.apply_partial_fix"
            p1 = worker.call(
                "patch.apply",
                {"record_id": rec_ids[0], "after_text": "Привет %PCName", "expected_text": orig_t0},
            )
            assert p1.get("ok") is True and p1["result"].get("saved") is True, f"patch.apply failed: {p1}"
            assert _sha256(source_xml) == source_sha, "single-record edit changed the source XML instead of its working copy"
            op1 = p1["result"]["op_id"]
            lst2 = worker.call("issues.list", {"severity": "error", "group_by_record": True})
            assert lst2.get("ok") is True and lst2["result"]["total"] == 2, f"expected 2 errors left, got {lst2}"

            current_step = "patch.bulk_replace_preview_and_apply"
            br_prev = worker.call(
                "patch.bulk_replace",
                {"find": "Стой", "replace": "Подожди", "dry_run": True, "scope": "all"},
            )
            assert br_prev.get("ok") is True and br_prev["result"].get("matched_records", 0) >= 1, (
                f"bulk_replace dry_run failed: {br_prev}"
            )
            br_app = worker.call(
                "patch.bulk_replace",
                {
                    "find": "Стой",
                    "replace": "Подожди",
                    "dry_run": False,
                    "scope": "all",
                    "preview_sha256": br_prev["result"].get("preview_sha256", ""),
                    "preview_id": br_prev["result"].get("preview_id", ""),
                },
            )
            assert br_app.get("ok") is True and br_app["result"].get("applied_records", 0) == 1, (
                f"bulk_replace apply failed: {br_app}"
            )
            assert _sha256(source_xml) == source_sha, "bulk edit changed the source XML instead of its working copy"
            op_bulk = br_app["result"]["op_id"]

            current_step = "draft.save_and_restart"
            ds = worker.call(
                "draft.save",
                {"record_id": rec_ids[1], "base_text": "Пока", "draft_text": "Пока %PCName", "revision": 1},
            )
            assert ds.get("ok") is True, f"draft.save failed: {ds}"
            drafts_before_restart = worker.call("draft.list", {})
            assert drafts_before_restart.get("ok") is True and len(drafts_before_restart["result"]["drafts"]) == 1, (
                f"draft unavailable in saving worker: {drafts_before_restart}"
            )
            rc1 = worker.close()
            assert rc1 == 0, f"first worker exited with non-zero rc={rc1}"
            worker = None

            current_step = "worker_restart_restore_draft"
            worker = BuiltWorkerClient(engine_exe, localappdata / "main")
            stack.callback(worker.abort)
            assert worker.call("project.open", {"xml_path": str(xml), "profile_id": "skyrim"}).get("ok") is True
            dl = worker.call("draft.list", {})
            assert dl.get("ok") is True and len(dl["result"]["drafts"]) == 1, f"draft lost after restart: {dl}"
            assert dl["result"]["drafts"][0]["draft_text"] == "Пока %PCName"

            current_step = "history.undo_across_restart"
            assert worker.call("history.undo", {"op_id": op_bulk}).get("ok") is True
            assert worker.call("history.undo", {"op_id": op1}).get("ok") is True
            r0_after = worker.call("record.get", {"record_id": rec_ids[0]})
            assert r0_after["result"]["translation"] == orig_t0, f"undo failed: {r0_after}"
            assert _sha256(source_xml) == source_sha, "undo changed the source XML"

            current_step = "external_edit_staleness_and_preflight"
            assert worker.call("check.start", {"analyzers": ["technical"], "language_tool": False, "force": True}).get("ok") is True
            pf_with_draft = worker.call("release.preflight", {"mandatory_analyzers": ["technical"]})
            assert pf_with_draft.get("ok") is True and pf_with_draft["result"]["ready"] is False, (
                f"preflight should block while draft/errors exist: {pf_with_draft}"
            )

            # Simulate external edit on disk
            xml.write_text(xml.read_text(encoding="utf-8").replace("Привет", "Приветик", 1), encoding="utf-8")
            stale_export = worker.call(
                "report.export",
                {"format": "json", "output_path": str(tmp / "stale.json"), "require_fresh": True},
            )
            assert stale_export.get("ok") is False, f"expected conflict on stale export, got: {stale_export}"
            pf_stale = worker.call("release.preflight", {"mandatory_analyzers": ["technical"]})
            assert pf_stale.get("ok") is True and pf_stale["result"].get("stale") is True, (
                f"preflight did not detect external edit: {pf_stale}"
            )

            current_step = "recheck_and_export"
            assert worker.call("check.start", {"analyzers": ["technical"], "language_tool": False, "force": True}).get("ok") is True
            for fmt in ("html", "json", "csv"):
                out_path = tmp / f"report.{fmt}"
                exp = worker.call(
                    "report.export",
                    {"format": fmt, "output_path": str(out_path), "require_fresh": True},
                )
                assert exp.get("ok") is True and out_path.is_file() and out_path.stat().st_size > 0, (
                    f"export {fmt} failed: {exp}"
                )

            current_step = "clean_eof_shutdown"
            rc2 = worker.close()
            assert rc2 == 0, f"second worker exited with non-zero rc={rc2}"
            worker = None
            results["worker_e2e"] = "PASS"
            results["source_xml_unchanged"] = True
            results["report_import_without_reanalysis"] = True
            return results
    except Exception as exc:
        _save_failure(current_step, repr(exc), worker)
        if worker is not None:
            try:
                worker.abort()
            except Exception:
                pass
        raise


def _bundle_processes(bundle_dir: Path) -> list[dict[str, Any]]:
    prefix = str(bundle_dir.resolve()).lower().rstrip("\\/") + os.sep
    found: list[dict[str, Any]] = []
    for process in psutil.process_iter(["pid", "name", "exe"]):
        try:
            executable = str(process.info.get("exe") or "")
        except (psutil.AccessDenied, psutil.NoSuchProcess, psutil.ZombieProcess):
            continue
        if executable.lower().startswith(prefix):
            found.append({
                "ProcessId": int(process.info["pid"]),
                "Name": str(process.info.get("name") or Path(executable).name),
                "ExecutablePath": executable,
            })
    return found


def run_gui_lifecycle(bundle_dir: Path, startup_args: list[str] | None = None) -> dict[str, Any]:
    gui_exe = bundle_dir / "ModQA.exe"
    if not gui_exe.is_file():
        raise FileNotFoundError(f"Built GUI executable not found: {gui_exe}")

    before = _bundle_processes(bundle_dir)
    if before:
        raise RuntimeError(f"Bundle processes already running before test: {before}")

    webview_profile = tempfile.TemporaryDirectory(prefix="modqa_desktop_e2e_webview_")
    localappdata_profile = tempfile.TemporaryDirectory(prefix="modqa_desktop_e2e_localappdata_")
    env = os.environ.copy()
    env["WEBVIEW2_USER_DATA_FOLDER"] = webview_profile.name
    env["LOCALAPPDATA"] = localappdata_profile.name
    proc = subprocess.Popen([str(gui_exe), *(startup_args or [])], cwd=str(bundle_dir), env=env)
    try:
        running_names: set[str] = set()
        deadline = time.monotonic() + 12.0
        while time.monotonic() < deadline:
            procs = _bundle_processes(bundle_dir)
            running_names = {p["Name"].lower() for p in procs}
            if "modqa.exe" in running_names and len(procs) >= 2:
                break
            time.sleep(0.5)
        if proc.poll() is not None:
            raise RuntimeError(f"ModQA.exe exited prematurely with code {proc.returncode}")
        alive_during = _bundle_processes(bundle_dir)
        assert any(p["Name"].lower() == "modqa.exe" for p in alive_during), f"ModQA.exe not running: {alive_during}"

        # Request graceful window close
        close_ps = f"$p = Get-Process -Id {proc.pid} -ErrorAction SilentlyContinue; if ($p) {{ [void]$p.CloseMainWindow() }}"
        subprocess.run(["powershell", "-NoProfile", "-Command", close_ps], check=False)
        try:
            proc.wait(timeout=10.0)
        except subprocess.TimeoutExpired:
            proc.terminate()
            proc.wait(timeout=5.0)

        # Wait for tree shutdown
        end_wait = time.monotonic() + 8.0
        orphans: list[dict[str, Any]] = []
        while time.monotonic() < end_wait:
            orphans = _bundle_processes(bundle_dir)
            if not orphans:
                break
            time.sleep(0.4)
        if orphans:
            for item in orphans:
                subprocess.run(["taskkill", "/PID", str(item["ProcessId"]), "/T", "/F"], check=False)
            raise RuntimeError(f"Orphaned processes remained after ModQA.exe closed: {orphans}")

        return {"gui_lifecycle": "PASS", "seen_processes": sorted(running_names), "orphans_after_close": 0}
    except Exception:
        if proc.poll() is None:
            subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], check=False)
        raise
    finally:
        webview_profile.cleanup()
        localappdata_profile.cleanup()


def run_gui_cli_report_startup(bundle_dir: Path, engine_exe: Path) -> dict[str, Any]:
    """Launch the built Desktop with a real XML, JSON report, and exact issue ID."""
    with tempfile.TemporaryDirectory(prefix="modqa_desktop_cli_startup_") as temp_dir:
        tmp = Path(temp_dir)
        source_xml = tmp / "cli_startup.xml"
        report_json = tmp / "cli_report.json"
        source_xml.write_text(_THREE_ERRORS_XML, encoding="utf-8")
        source_sha = _sha256(source_xml)

        worker = BuiltWorkerClient(engine_exe, tmp / "localappdata")
        try:
            opened = worker.call("project.open", {"xml_path": str(source_xml), "profile_id": "skyrim"})
            assert opened.get("ok") is True, f"CLI startup fixture project.open failed: {opened}"
            checked = worker.call("check.start", {"analyzers": ["technical"], "language_tool": False}, timeout=60.0)
            assert checked.get("ok") is True, f"CLI startup fixture check.start failed: {checked}"
            issues = worker.call("issues.list", {"limit": 1})
            assert issues.get("ok") is True and issues["result"].get("issues"), f"CLI startup fixture has no issue: {issues}"
            issue_id = str(issues["result"]["issues"][0].get("issue_id") or "")
            assert issue_id, f"CLI startup fixture issue has no exact ID: {issues}"
            exported = worker.call(
                "report.export",
                {"format": "json", "output_path": str(report_json), "require_fresh": True},
            )
            assert exported.get("ok") is True and report_json.is_file(), f"CLI startup fixture export failed: {exported}"
        finally:
            worker.close()

        result = run_gui_lifecycle(
            bundle_dir,
            [str(source_xml), "--report-json", str(report_json), "--issue-id", issue_id],
        )
        assert _sha256(source_xml) == source_sha, "Desktop CLI report startup changed its source XML"
        return {
            "gui_cli_report_startup": "PASS",
            "issue_id": issue_id,
            "source_xml_unchanged": True,
            "report_exists": report_json.is_file(),
            "gui_lifecycle": result["gui_lifecycle"],
            "orphans_after_close": result["orphans_after_close"],
        }


def main() -> int:
    parser = argparse.ArgumentParser(description="E2E verification of built ModQA Desktop bundle")
    parser.add_argument("--bundle-dir", type=Path, default=DEFAULT_BUNDLE_DIR)
    parser.add_argument("--skip-gui", action="store_true", help="Run only built engine worker E2E")
    parser.add_argument("--require-plugin-core", action="store_true", help="Fail if the shared plugin worker is not bundled")
    args = parser.parse_args()

    bundle_dir = args.bundle_dir.resolve()
    engine_exe = bundle_dir / "engine" / "modqa.exe"
    if not engine_exe.is_file():
        print(f"ERROR: Built worker not found at {engine_exe}", file=sys.stderr)
        return 2

    summary: dict[str, Any] = {"bundle_dir": str(bundle_dir)}
    summary.update(run_plugin_core_probe(bundle_dir, required=args.require_plugin_core))
    summary.update(run_worker_e2e(engine_exe))
    if not args.skip_gui:
        summary.update(run_gui_lifecycle(bundle_dir))
        summary.update(run_gui_cli_report_startup(bundle_dir, engine_exe))

    print(json.dumps(summary, ensure_ascii=False))
    print("AUD2_16_BUILT_BUNDLE_E2E_OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
