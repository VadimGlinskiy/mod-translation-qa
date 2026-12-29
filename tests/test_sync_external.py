from __future__ import annotations

import io
import json
from pathlib import Path

from mod_translation_qa.worker import WorkerServer

_SAMPLE_XML = (
    '<?xml version="1.0" encoding="utf-8"?>\n'
    "<DocumentElement>\n"
    "  <ESP><GRUP>INFO</GRUP><ID>00000001</ID><EDID>LineA</EDID>"
    "<CHAMP>NAM1</CHAMP><INDEX>0</INDEX><STATUS>50</STATUS>"
    "<ORIGINAL>Hello %PCName!</ORIGINAL><TRADUIT>Привет !</TRADUIT></ESP>\n"
    "  <ESP><GRUP>INFO</GRUP><ID>00000002</ID><EDID>LineB</EDID>"
    "<CHAMP>NAM1</CHAMP><INDEX>0</INDEX><STATUS>50</STATUS>"
    "<ORIGINAL>Safe travels, %PCName.</ORIGINAL><TRADUIT>Доброго пути .</TRADUIT></ESP>\n"
    "</DocumentElement>\n"
)


def _send(srv: WorkerServer, out: io.StringIO, req_id: str, method: str, params: dict) -> dict:
    before = out.tell()
    srv.handle_line(json.dumps({"request_id": req_id, "method": method, "params": params}))
    out.seek(before)
    msgs = [json.loads(line) for line in out.read().splitlines() if line.strip()]
    out.seek(0, io.SEEK_END)
    return next(m for m in msgs if m.get("request_id") == req_id)


def test_project_sync_external_removes_agent_fixed_issue(tmp_path: Path) -> None:
    xml = tmp_path / "sync.xml"
    xml.write_text(_SAMPLE_XML, encoding="utf-8")

    out = io.StringIO()
    srv = WorkerServer(stdin=io.StringIO(), stdout=out, stderr=io.StringIO())
    assert _send(srv, out, "o", "project.open", {"xml_path": str(xml), "profile_id": "skyrim"})["ok"] is True
    c = _send(srv, out, "c", "check.start", {"analyzers": ["technical"], "language_tool": False})
    total_before = c["result"]["summary"]["total"]
    assert total_before >= 2

    # Simulate an AI agent fixing LineA externally
    xml.write_text(_SAMPLE_XML.replace("Привет !", "Привет, %PCName!"), encoding="utf-8")

    s = _send(srv, out, "s", "project.sync_external", {})
    assert s["ok"] is True
    assert s["result"]["changed"] is True
    assert s["result"]["synced"] is True
    assert len(s["result"]["modified_ids"]) == 1
    assert "LineA" in s["result"]["modified_ids"][0]
    assert s["result"]["total"] < total_before

    # Second sync with no further edits is a no-op
    s2 = _send(srv, out, "s2", "project.sync_external", {})
    assert s2["result"]["changed"] is False
