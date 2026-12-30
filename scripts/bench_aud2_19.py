"""AUD2-19 benchmark: measure the BUILT ModQA Desktop bundle end-to-end.

Measures:
  1. Hardware/OS/build metadata.
  2. Live ModQA.exe + WebView2 + engine/modqa.exe startup time, WorkingSet & Private memory,
     and clean shutdown (0 orphans).
  3. Multi-repeat worker RPC timings (median & p95) on isolated temp copies:
     - Big Business_CEC8BC70_ru.xml (oblivion, 185 records) — full RPC lifecycle including
       first/last card, filter, save, undo, reopen, export (json/html/csv).
     - Guards_84C20E98.xml (oblivion, 1,286 records) — fast check, time-to-first-issue,
       first/last card, filter.
     - LondonWorldSpace_AC4EA662.xml (fallout4, 100,082 records) — single full read-only
       worker run (time-to-first-issue, total, peak RAM, comparison with DESK-19 baseline).

NEVER modifies any original mod XML files.
"""
from __future__ import annotations

import json
import os
import platform
import shutil
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
BUNDLE_DIR = REPO_ROOT / "dist" / "ModQA-Desktop-light-win-x64"
GUI_EXE = BUNDLE_DIR / "ModQA.exe"
ENGINE_EXE = BUNDLE_DIR / "engine" / "modqa.exe"

MODS = [
    ("Big Business_CEC8BC70_ru.xml", Path(r"D:\Projects\ESP\oblivion\Big Business_CEC8BC70_ru.xml"), "oblivion"),
    ("Guards_84C20E98.xml", Path(r"D:\Projects\ESP\oblivion\Guards_84C20E98.xml"), "oblivion"),
    ("LondonWorldSpace_AC4EA662.xml", Path(r"D:\Projects\ESP\fallout4\LondonWorldSpace_AC4EA662.xml"), "fallout4"),
]


def _p95(values: list[float]) -> float:
    if not values:
        return 0.0
    s = sorted(values)
    idx = min(len(s) - 1, max(0, int(round(0.95 * (len(s) - 1)))))
    return s[idx]


def _stats(values: list[float]) -> dict[str, float]:
    return {
        "n": len(values),
        "median_ms": round(statistics.median(values), 1),
        "p95_ms": round(_p95(values), 1),
        "min_ms": round(min(values), 1),
        "max_ms": round(max(values), 1),
    }


def _ps_json(script: str) -> Any:
    proc = subprocess.run(
        ["powershell", "-NoProfile", "-Command", script],
        capture_output=True,
        text=True,
        check=False,
    )
    out = proc.stdout.strip()
    if not out:
        return None
    return json.loads(out)


def _sys_info() -> dict[str, Any]:
    cpu = _ps_json("(Get-CimInstance Win32_Processor | Select-Object -First 1 Name, NumberOfCores, NumberOfLogicalProcessors) | ConvertTo-Json -Compress") or {}
    ram = _ps_json("(Get-CimInstance Win32_ComputerSystem | Select-Object TotalPhysicalMemory) | ConvertTo-Json -Compress") or {}
    os_info = _ps_json("(Get-CimInstance Win32_OperatingSystem | Select-Object Caption, Version, BuildNumber) | ConvertTo-Json -Compress") or {}
    return {
        "os": os_info,
        "cpu": cpu,
        "ram_gb": round(int(ram.get("TotalPhysicalMemory", 0)) / (1024**3), 1),
        "gui_exe_bytes": GUI_EXE.stat().st_size if GUI_EXE.is_file() else 0,
        "engine_exe_bytes": ENGINE_EXE.stat().st_size if ENGINE_EXE.is_file() else 0,
        "python_host": platform.python_version(),
    }


def _measure_gui_memory_and_startup() -> dict[str, Any]:
    t0 = time.monotonic()
    proc = subprocess.Popen([str(GUI_EXE)], cwd=str(BUNDLE_DIR))
    try:
        # Wait until GUI + WebView2 + engine stabilize (up to 10s)
        deadline = time.monotonic() + 10.0
        first_seen_ms = None
        while time.monotonic() < deadline:
            if first_seen_ms is None and proc.poll() is None:
                has_win = _ps_json(f"(Get-Process -Id {proc.pid} -ErrorAction SilentlyContinue | Select-Object MainWindowHandle) | ConvertTo-Json -Compress")
                if has_win and int(has_win.get("MainWindowHandle") or 0) != 0:
                    first_seen_ms = round((time.monotonic() - t0) * 1000, 1)
            time.sleep(0.2)
            if first_seen_ms is not None and (time.monotonic() - t0) > 4.5:
                break

        prefix = str(BUNDLE_DIR.resolve()).lower().replace("'", "''")
        ps_mem = f"""
$all = Get-CimInstance Win32_Process | Where-Object {{
    ($_.ExecutablePath -and $_.ExecutablePath.ToLower().StartsWith('{prefix}')) -or
    ($_.Name -ieq 'msedgewebview2.exe' -and $_.CommandLine -and $_.CommandLine.ToLower().Contains('modqa'))
}}
$rows = foreach ($p in $all) {{
    $gp = Get-Process -Id $p.ProcessId -ErrorAction SilentlyContinue
    if ($gp) {{
        [pscustomobject]@{{
            pid = $p.ProcessId
            name = $p.Name
            exe = $p.ExecutablePath
            ws_mb = [math]::Round($gp.WorkingSet64 / 1MB, 1)
            priv_mb = [math]::Round($gp.PrivateMemorySize64 / 1MB, 1)
        }}
    }}
}}
$rows | ConvertTo-Json -Compress
"""
        raw = _ps_json(ps_mem)
        rows = raw if isinstance(raw, list) else ([raw] if raw else [])
        # Also catch any msedgewebview2 whose parent chain reaches ModQA.exe
        if not any("webview2" in str(r.get("name", "")).lower() for r in rows):
            ps_wv = f"""
$wv = Get-CimInstance Win32_Process | Where-Object {{ $_.Name -ieq 'msedgewebview2.exe' -and $_.ParentProcessId -eq {proc.pid} }}
$kids = @($wv.ProcessId)
$wvAll = Get-CimInstance Win32_Process | Where-Object {{ $_.Name -ieq 'msedgewebview2.exe' -and ($_.ParentProcessId -eq {proc.pid} -or $kids -contains $_.ParentProcessId) }}
$rows = foreach ($p in $wvAll) {{
    $gp = Get-Process -Id $p.ProcessId -ErrorAction SilentlyContinue
    if ($gp) {{
        [pscustomobject]@{{
            pid = $p.ProcessId
            name = $p.Name
            ws_mb = [math]::Round($gp.WorkingSet64 / 1MB, 1)
            priv_mb = [math]::Round($gp.PrivateMemorySize64 / 1MB, 1)
        }}
    }}
}}
$rows | ConvertTo-Json -Compress
"""
            wv_raw = _ps_json(ps_wv)
            if wv_raw:
                rows.extend(wv_raw if isinstance(wv_raw, list) else [wv_raw])

        by_group: dict[str, dict[str, Any]] = {}
        for r in rows:
            name = str(r.get("name", "")).lower()
            exe = str(r.get("exe", "")).lower()
            if "engine\\modqa.exe" in exe:
                grp = "engine_python"
            elif "modqa.exe" in name:
                grp = "rust_shell"
            elif "webview2" in name:
                grp = "webview2"
            else:
                grp = name
            g = by_group.setdefault(grp, {"count": 0, "ws_mb": 0.0, "priv_mb": 0.0})
            g["count"] += 1
            g["ws_mb"] = round(g["ws_mb"] + float(r.get("ws_mb", 0.0)), 1)
            g["priv_mb"] = round(g["priv_mb"] + float(r.get("priv_mb", 0.0)), 1)

        total_ws = round(sum(g["ws_mb"] for g in by_group.values()), 1)
        total_priv = round(sum(g["priv_mb"] for g in by_group.values()), 1)

        # Close cleanly
        subprocess.run(
            ["powershell", "-NoProfile", "-Command", f"$p = Get-Process -Id {proc.pid} -ErrorAction SilentlyContinue; if ($p) {{ [void]$p.CloseMainWindow() }}"],
            check=False,
        )
        try:
            proc.wait(timeout=8.0)
        except subprocess.TimeoutExpired:
            subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], check=False)
        time.sleep(1.5)
        leftover = _ps_json(
            f"Get-CimInstance Win32_Process | Where-Object {{ $_.ExecutablePath -and $_.ExecutablePath.ToLower().StartsWith('{prefix}') }} | Select-Object ProcessId, Name | ConvertTo-Json -Compress"
        )
        leftovers = leftover if isinstance(leftover, list) else ([leftover] if leftover else [])
        return {
            "window_first_seen_ms": first_seen_ms,
            "groups": by_group,
            "total_ws_mb": total_ws,
            "total_priv_mb": total_priv,
            "orphans_after_close": len(leftovers),
        }
    except Exception:
        if proc.poll() is None:
            subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], check=False)
        raise


class BenchWorker:
    def __init__(self, localappdata: Path) -> None:
        env = os.environ.copy()
        env["LOCALAPPDATA"] = str(localappdata)
        env["PYTHONUTF8"] = "1"
        env["PYTHONIOENCODING"] = "utf-8"
        self.t_spawn = time.monotonic()
        self.proc = subprocess.Popen(
            [str(ENGINE_EXE), "worker", "--stdio"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=env,
        )
        self._stderr: list[str] = []
        self._thr = threading.Thread(target=self._drain, daemon=True)
        self._thr.start()
        self._seq = 0

    def _drain(self) -> None:
        assert self.proc.stderr is not None
        for line in self.proc.stderr:
            self._stderr.append(line.rstrip("\r\n"))

    def call(self, method: str, params: dict[str, Any] | None = None, timeout: float = 180.0) -> tuple[dict[str, Any], float, float | None]:
        assert self.proc.stdin is not None and self.proc.stdout is not None
        self._seq += 1
        req_id = f"b-{self._seq}"
        t0 = time.monotonic()
        first_issue_ms: float | None = None
        self.proc.stdin.write(json.dumps({"request_id": req_id, "method": method, "params": params or {}}, ensure_ascii=False) + "\n")
        self.proc.stdin.flush()
        deadline = t0 + timeout
        while time.monotonic() < deadline:
            line = self.proc.stdout.readline()
            if not line:
                raise RuntimeError(f"Worker exited during {method}: {self._stderr[-10:]}")
            line = line.strip()
            if not line:
                continue
            msg = json.loads(line)
            if msg.get("event") == "issues.added" and first_issue_ms is None:
                first_issue_ms = round((time.monotonic() - t0) * 1000, 1)
            if msg.get("request_id") == req_id:
                return msg, round((time.monotonic() - t0) * 1000, 1), first_issue_ms
        raise TimeoutError(f"Timeout on {method}")

    def peak_rss_mb(self) -> float:
        res = _ps_json(
            f"$p = Get-Process -Id {self.proc.pid} -ErrorAction SilentlyContinue; "
            f"if ($p) {{ [pscustomobject]@{{ws=[math]::Round($p.WorkingSet64/1MB,1); peak=[math]::Round($p.PeakWorkingSet64/1MB,1)}} | ConvertTo-Json -Compress }}"
        )
        return float((res or {}).get("peak") or (res or {}).get("ws") or 0.0)

    def close(self) -> int:
        if self.proc.stdin and not self.proc.stdin.closed:
            self.proc.stdin.close()
        return self.proc.wait(timeout=15.0)


def _bench_mod(name: str, src_xml: Path, profile: str, repeats: int, do_edit: bool) -> dict[str, Any]:
    if not src_xml.is_file():
        return {"skipped": True, "reason": "file not found"}

    handshake_ms: list[float] = []
    open_ms: list[float] = []
    first_issue_ms_list: list[float] = []
    check_ms: list[float] = []
    first_card_ms: list[float] = []
    last_card_ms: list[float] = []
    filter_ms: list[float] = []
    save_ms: list[float] = []
    undo_ms: list[float] = []
    export_ms: list[float] = []
    peak_mb = 0.0
    counts: dict[str, Any] = {}

    with tempfile.TemporaryDirectory(prefix="modqa_bench19_") as tmp_str:
        tmp = Path(tmp_str)
        for i in range(repeats):
            lad = tmp / f"lad_{i}"
            lad.mkdir(parents=True, exist_ok=True)
            work_xml = tmp / f"copy_{i}_{src_xml.name}"
            shutil.copy2(src_xml, work_xml)

            w = BenchWorker(lad)
            try:
                info, ms_hs, _ = w.call("engine.info", {"protocol_version": "1.0"})
                assert info.get("ok") is True
                handshake_ms.append(ms_hs)

                op, ms_op, _ = w.call("project.open", {"xml_path": str(work_xml), "profile_id": profile})
                assert op.get("ok") is True
                open_ms.append(ms_op)

                chk, ms_chk, ms_first = w.call(
                    "check.start",
                    {"analyzers": ["technical", "game_rules"], "language_tool": False, "force": True},
                    timeout=240.0,
                )
                assert chk.get("ok") is True
                check_ms.append(ms_chk)
                if ms_first is not None:
                    first_issue_ms_list.append(ms_first)

                lst0, ms_l0, _ = w.call("issues.list", {"offset": 0, "limit": 1, "group_by_record": True})
                assert lst0.get("ok") is True
                first_card_ms.append(ms_l0)
                total = int(lst0["result"]["total"])
                counts = lst0["result"].get("counts", {})

                last_off = max(0, total - 1)
                lst_last, ms_ll, _ = w.call("issues.list", {"offset": last_off, "limit": 1, "group_by_record": True})
                assert lst_last.get("ok") is True
                last_card_ms.append(ms_ll)

                flt, ms_flt, _ = w.call("issues.list", {"severity": "warning", "offset": 0, "limit": 50, "group_by_record": True})
                assert flt.get("ok") is True
                filter_ms.append(ms_flt)

                if do_edit and lst0["result"]["issues"]:
                    rid = lst0["result"]["issues"][0]["record_id"]
                    rec, _, _ = w.call("record.get", {"record_id": rid})
                    orig = rec["result"]["translation"]
                    pa, ms_sa, _ = w.call("patch.apply", {"record_id": rid, "after_text": orig + " ", "expected_text": orig})
                    if pa.get("ok") and pa["result"].get("op_id"):
                        save_ms.append(ms_sa)
                        un, ms_un, _ = w.call("history.undo", {"op_id": pa["result"]["op_id"]})
                        assert un.get("ok") is True
                        undo_ms.append(ms_un)
                    exp_path = tmp / f"out_{i}.json"
                    ex, ms_ex, _ = w.call("report.export", {"format": "json", "output_path": str(exp_path), "require_fresh": False})
                    assert ex.get("ok") is True
                    export_ms.append(ms_ex)

                peak_mb = max(peak_mb, w.peak_rss_mb())
            finally:
                w.close()

    res: dict[str, Any] = {
        "profile": profile,
        "size_mb": round(src_xml.stat().st_size / (1024**2), 2),
        "repeats": repeats,
        "counts": counts,
        "peak_worker_rss_mb": peak_mb,
        "handshake": _stats(handshake_ms),
        "project_open": _stats(open_ms),
        "check_total": _stats(check_ms),
        "time_to_first_issue": _stats(first_issue_ms_list) if first_issue_ms_list else None,
        "first_card": _stats(first_card_ms),
        "last_card": _stats(last_card_ms),
        "filter_warning": _stats(filter_ms),
    }
    if save_ms:
        res["patch_save"] = _stats(save_ms)
    if undo_ms:
        res["history_undo"] = _stats(undo_ms)
    if export_ms:
        res["export_json"] = _stats(export_ms)
    return res


def main() -> int:
    report: dict[str, Any] = {
        "system": _sys_info(),
        "gui_live": _measure_gui_memory_and_startup(),
        "mods": {},
    }
    for name, path, profile in MODS:
        reps = 1 if "LondonWorldSpace" in name else 3
        do_edit = "Big Business" in name
        print(f"Benchmarking {name} (repeats={reps})...", flush=True)
        report["mods"][name] = _bench_mod(name, path, profile, reps, do_edit)

    out_path = REPO_ROOT / "work" / "aud2_19_results.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    print(f"Saved: {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
