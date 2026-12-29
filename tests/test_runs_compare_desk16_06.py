from __future__ import annotations

import io
import json
from pathlib import Path

from mod_translation_qa.worker import WorkerServer

_SAMPLE_XML = (
    '<?xml version="1.0" encoding="utf-8"?>\n'
    "<DocumentElement>\n"
    "  <ESP><GRUP>INFO</GRUP><ID>00000001</ID><EDID>CmpLine</EDID>"
    "<CHAMP>NAM1</CHAMP><INDEX>0</INDEX><STATUS>50</STATUS>"
    "<ORIGINAL>Hello %PCName!</ORIGINAL><TRADUIT>Привет !</TRADUIT></ESP>\n"
    "</DocumentElement>\n"
)


def _send(srv: WorkerServer, out: io.StringIO, req_id: str, method: str, params: dict) -> dict:
    before = out.tell()
    srv.handle_line(json.dumps({"request_id": req_id, "method": method, "params": params}))
    out.seek(before)
    msgs = [json.loads(line) for line in out.read().splitlines() if line.strip()]
    out.seek(0, io.SEEK_END)
    return next(m for m in msgs if m.get("request_id") == req_id)


def test_runs_compare_detects_resolved_issues(tmp_path: Path) -> None:
    xml = tmp_path / "cmp.xml"
    xml.write_text(_SAMPLE_XML, encoding="utf-8")

    out = io.StringIO()
    srv = WorkerServer(stdin=io.StringIO(), stdout=out, stderr=io.StringIO())
    assert _send(srv, out, "o", "project.open", {"xml_path": str(xml), "profile_id": "skyrim"})["ok"] is True

    r1 = _send(srv, out, "c1", "check.start", {"analyzers": ["technical"], "language_tool": False})
    run1 = r1["result"]["run_id"]
    assert r1["result"]["summary"]["total"] >= 1

    # Fix the translation and re-run
    xml.write_text(_SAMPLE_XML.replace("Привет !", "Привет, %PCName!"), encoding="utf-8")
    r2 = _send(srv, out, "c2", "check.start", {"analyzers": ["technical"], "language_tool": False})
    run2 = r2["result"]["run_id"]

    runs = _send(srv, out, "rl", "runs.list", {})
    assert len(runs["result"]["runs"]) == 2

    cmp_res = _send(srv, out, "rc", "runs.compare", {"old_run_id": run1, "new_run_id": run2})
    assert cmp_res["ok"] is True
    assert cmp_res["result"]["resolved_count"] >= 1
    assert cmp_res["result"]["new_count"] == 0
