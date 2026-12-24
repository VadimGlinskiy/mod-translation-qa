from __future__ import annotations

import argparse
import ctypes
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from ctypes import wintypes

from mod_translation_qa.config import QaConfig
from mod_translation_qa.context.models import ProjectContext
from mod_translation_qa.core.engine import QAEngine

_ANALYZERS = {"technical", "game_rules", "syntax", "style", "semantic", "context_plot"}


class _MemoryCounters(ctypes.Structure):
    _fields_ = [
        ("cb", wintypes.DWORD),
        ("PageFaultCount", wintypes.DWORD),
        ("PeakWorkingSetSize", ctypes.c_size_t),
        ("WorkingSetSize", ctypes.c_size_t),
        ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
        ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
        ("PagefileUsage", ctypes.c_size_t),
        ("PeakPagefileUsage", ctypes.c_size_t),
        ("PrivateUsage", ctypes.c_size_t),
    ]


def _peak_memory() -> dict[str, int]:
    if os.name != "nt":
        raise RuntimeError("peak working-set measurement currently requires Windows")
    counters = _MemoryCounters()
    counters.cb = ctypes.sizeof(counters)
    psapi = ctypes.WinDLL("psapi")
    kernel32 = ctypes.WinDLL("kernel32")
    kernel32.GetCurrentProcess.restype = wintypes.HANDLE
    psapi.GetProcessMemoryInfo.argtypes = [
        wintypes.HANDLE,
        ctypes.POINTER(_MemoryCounters),
        wintypes.DWORD,
    ]
    psapi.GetProcessMemoryInfo.restype = wintypes.BOOL
    if not psapi.GetProcessMemoryInfo(kernel32.GetCurrentProcess(), ctypes.byref(counters), counters.cb):
        raise ctypes.WinError()
    return {
        "peak_working_set_bytes": int(counters.PeakWorkingSetSize),
        "peak_pagefile_bytes": int(counters.PeakPagefileUsage),
    }


def _write_corpus(path: Path, count: int) -> None:
    with path.open("w", encoding="utf-8", newline="\n") as output:
        output.write('<?xml version="1.0" encoding="utf-8"?>\n<DocumentElement>\n')
        for index in range(count):
            record_id = f"{index:08X}"
            output.write(
                f"<ESP><GRUP>INFO</GRUP><ID>{record_id}</ID>"
                f"<EDID>Bench{record_id}</EDID><CHAMP>NAME</CHAMP>"
                "<ORIGINAL>Welcome %s.</ORIGINAL>"
                "<TRADUIT>Добро пожаловать %s.</TRADUIT>"
                "<INDEX>-1</INDEX><STATUS>50</STATUS></ESP>\n"
            )
        output.write("</DocumentElement>\n")


def _run_worker(
    path: Path,
    workers: int,
    *,
    full: bool,
    hunspell_dict: Path | None,
) -> dict[str, object]:
    started = time.perf_counter()
    result = QAEngine(
        "morrowind",
        QaConfig(
            language_tool=full,
            hunspell_dict=hunspell_dict,
            analyzer_workers=workers,
            progress_every=0,
        ),
    ).check_file(
        path,
        analyzers=None if full else _ANALYZERS,
        only_translated=True,
        progress=False,
        context=ProjectContext(),
    )
    elapsed = time.perf_counter() - started
    return {
        "records": result.summary.records_checked,
        "workers": workers,
        "mode": "full" if full else "lightweight",
        "analyzers": result.options["analyzers"],
        "analyzer_status": result.analyzer_status,
        "pipeline_seconds": result.duration_seconds,
        "end_to_end_seconds": round(elapsed, 3),
        "records_per_second": round(result.summary.records_checked / max(elapsed, 0.001), 1),
        "issues": len(result.issues),
        **_peak_memory(),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Benchmark bounded analyzer parallelism on generated EET/XML.")
    parser.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--file", type=Path, help=argparse.SUPPRESS)
    parser.add_argument("--workers", type=int, nargs="+", default=[1, 4])
    parser.add_argument("--records", type=int, nargs="+", default=[25_000, 100_000, 125_000])
    parser.add_argument(
        "--full",
        action="store_true",
        help="Run all enabled profile analyzers and enable local LanguageTool.",
    )
    parser.add_argument(
        "--hunspell-dict",
        type=Path,
        help="Optional path to the Hunspell .aff or .dic dictionary.",
    )
    args = parser.parse_args()
    if args.worker:
        if args.file is None or len(args.workers) != 1:
            parser.error("worker mode needs --file and exactly one --workers value")
        print(
            json.dumps(
                _run_worker(
                    args.file,
                    args.workers[0],
                    full=args.full,
                    hunspell_dict=args.hunspell_dict,
                )
            )
        )
        return

    results: list[dict[str, object]] = []
    with tempfile.TemporaryDirectory(prefix="modqa-benchmark-") as temp_dir:
        for count in args.records:
            source = Path(temp_dir) / f"generated-{count}.xml"
            _write_corpus(source, count)
            for worker_count in args.workers:
                worker_args = [
                    sys.executable,
                    "-X",
                    "utf8",
                    str(Path(__file__).resolve()),
                    "--worker",
                    "--file",
                    str(source),
                    "--workers",
                    str(worker_count),
                ]
                if args.full:
                    worker_args.append("--full")
                if args.hunspell_dict is not None:
                    worker_args.extend(["--hunspell-dict", str(args.hunspell_dict)])
                completed = subprocess.run(
                    worker_args,
                    check=False,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                )
                if completed.returncode != 0:
                    raise RuntimeError(completed.stderr.strip() or "benchmark worker failed")
                measurement = json.loads(completed.stdout)
                measurement["xml_bytes"] = source.stat().st_size
                results.append(measurement)
    print(json.dumps(results, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
