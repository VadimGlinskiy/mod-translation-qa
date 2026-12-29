"""Read-only worker smoke check on LondonWorldSpace, Guards, and Big Business (DESK-19.02..04)."""
from __future__ import annotations

import io
import json
import time
from pathlib import Path

from mod_translation_qa.worker import WorkerServer

MODS = [
    ("fallout4", r"D:\Projects\ESP\fallout4\LondonWorldSpace_AC4EA662.xml"),
    ("oblivion", r"D:\Projects\ESP\oblivion\Guards_84C20E98.xml"),
    ("oblivion", r"D:\Projects\ESP\oblivion\Big Business_CEC8BC70_ru.xml"),
]


def _send(srv: WorkerServer, out: io.StringIO, req_id: str, method: str, params: dict) -> dict:
    before = out.tell()
    srv.handle_line(json.dumps({"request_id": req_id, "method": method, "params": params}))
    out.seek(before)
    msgs = [json.loads(line) for line in out.read().splitlines() if line.strip()]
    out.seek(0, io.SEEK_END)
    return next(m for m in msgs if m.get("request_id") == req_id)


def main() -> None:
    for profile, raw_path in MODS:
        p = Path(raw_path)
        out = io.StringIO()
        srv = WorkerServer(stdin=io.StringIO(), stdout=out, stderr=io.StringIO())
        t0 = time.perf_counter()
        insp = _send(srv, out, "i", "project.inspect", {"xml_path": str(p)})
        t_insp = (time.perf_counter() - t0) * 1000
        if not insp["ok"]:
            print(f"FAIL inspect {p.name}: {insp['error']}")
            continue
        info = insp["result"]
        op = _send(srv, out, "o", "project.open", {"xml_path": str(p), "profile_id": profile, "read_only": True})
        assert op["ok"], op
        t1 = time.perf_counter()
        chk = _send(srv, out, "c", "check.start", {"analyzers": ["technical", "game_rules"], "language_tool": False})
        t_chk = (time.perf_counter() - t1) * 1000
        assert chk["ok"], chk
        lst = _send(srv, out, "l", "issues.list", {"offset": 0, "limit": 5, "group_by_record": True})
        assert lst["ok"], lst
        counts = lst["result"]["counts"]
        print(
            f"OK {p.name} ({profile}) | {info['size_bytes']/1024/1024:.2f} MB | {info['encoding']} | "
            f"records={info['record_count']} (trans={info['translated_count']}) | "
            f"suggested={info['suggested_profile']} | inspect={t_insp:.0f}ms | fast_check={t_chk:.0f}ms | "
            f"signals={counts['total_signals']} | unique_recs={counts['unique_records']} | "
            f"err={counts['by_severity']['error']} warn={counts['by_severity']['warning']} info={counts['by_severity']['info']}"
        )
        _send(srv, out, "x", "project.close", {})


if __name__ == "__main__":
    main()
