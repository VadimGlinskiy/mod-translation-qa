from __future__ import annotations

import io
import json
from pathlib import Path

from mod_translation_qa.worker import WorkerServer

_SAMPLE_XML = (
    '<?xml version="1.0" encoding="utf-8"?>\n'
    "<DocumentElement>\n"
    "  <ESP><GRUP>INFO</GRUP><ID>00000001</ID><EDID>ExtLine</EDID>"
    "<CHAMP>NAM1</CHAMP><INDEX>0</INDEX><STATUS>50</STATUS>"
    "<ORIGINAL>Hello</ORIGINAL><TRADUIT>Привет</TRADUIT></ESP>\n"
    "</DocumentElement>\n"
)


def test_worker_detects_external_xml_change(tmp_path: Path) -> None:
    xml = tmp_path / "ext.xml"
    xml.write_text(_SAMPLE_XML, encoding="utf-8")

    out1 = io.StringIO()
    srv = WorkerServer(stdin=io.StringIO(), stdout=out1, stderr=io.StringIO())
    srv.handle_line(json.dumps({"request_id": "o", "method": "project.open", "params": {"xml_path": str(xml), "profile_id": "skyrim"}}))
    srv.handle_line(json.dumps({"request_id": "c", "method": "check.start", "params": {"language_tool": False}}))
    srv.handle_line(json.dumps({"request_id": "v1", "method": "project.check_version", "params": {}}))

    # Modify XML externally (e.g. by agent or another editor)
    xml.write_text(_SAMPLE_XML.replace("Привет", "Здравствуй"), encoding="utf-8")
    srv.handle_line(json.dumps({"request_id": "v2", "method": "project.check_version", "params": {}}))

    by_id = {m["request_id"]: m for m in (json.loads(l) for l in out1.getvalue().splitlines() if l.strip()) if m.get("request_id")}
    assert by_id["v1"]["result"]["stale"] is False
    assert by_id["v2"]["result"]["stale"] is True
    assert by_id["v2"]["result"]["current_sha256"] != by_id["v1"]["result"]["current_sha256"]
    ds = by_id["v2"]["result"]["diff_summary"]
    assert ds is not None
    assert ds["modified_count"] == 1
    assert ds["added_count"] == 0
    assert ds["removed_count"] == 0
