from __future__ import annotations

import io
import json
from pathlib import Path

from mod_translation_qa.parsers.eet_parser import EetParser
from mod_translation_qa.worker import WorkerServer

_SAMPLE_XML = (
    '<?xml version="1.0" encoding="utf-8"?>\n'
    "<DocumentElement>\n"
    "  <ESP><GRUP>INFO</GRUP><ID>00000001</ID><EDID>DecLine</EDID>"
    "<CHAMP>NAM1</CHAMP><INDEX>0</INDEX><STATUS>50</STATUS>"
    "<ORIGINAL>Hello there</ORIGINAL><TRADUIT>Привет</TRADUIT></ESP>\n"
    "</DocumentElement>\n"
)


def test_decisions_export_contract_v1(tmp_path: Path) -> None:
    xml = tmp_path / "dec_mod.xml"
    xml.write_text(_SAMPLE_XML, encoding="utf-8")
    rec_id = next(iter(EetParser().iter_records(xml))).record_id
    out_file = tmp_path / "dec_export.json"

    reqs = [
        json.dumps({"request_id": "o", "method": "project.open", "params": {"xml_path": str(xml), "profile_id": "skyrim"}}),
        json.dumps({"request_id": "s", "method": "decision.save", "params": {"record_id": rec_id, "rule_id": "style_hint", "scope": "record", "verdict": "false_positive"}}),
        json.dumps({"request_id": "e", "method": "decisions.export", "params": {"output_path": str(out_file)}}),
    ]
    out = io.StringIO()
    WorkerServer(stdin=io.StringIO("\n".join(reqs) + "\n"), stdout=out, stderr=io.StringIO()).serve_forever()
    by_id = {m["request_id"]: m for m in (json.loads(l) for l in out.getvalue().splitlines() if l.strip())}

    assert by_id["e"]["ok"] is True
    assert by_id["e"]["result"]["count"] == 1
    assert out_file.is_file()
    data = json.loads(out_file.read_text(encoding="utf-8"))
    assert data["schema_version"] == "1.0"
    assert data["profile_id"] == "skyrim"
    assert data["mod_scope"] == "dec_mod"
    assert len(data["file_sha256"]) == 64
    assert len(data["decisions"]) == 1
    assert data["decisions"][0]["rule_id"] == "style_hint"
