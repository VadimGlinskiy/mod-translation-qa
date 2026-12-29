from __future__ import annotations

import io
import json
from pathlib import Path

from mod_translation_qa.worker import WorkerServer

_SAMPLE_XML = (
    '<?xml version="1.0" encoding="utf-8"?>\n'
    "<DocumentElement>\n"
    "  <ESP><GRUP>MISC</GRUP><ID>00000001</ID><EDID>Handle1</EDID>"
    "<CHAMP>FULL</CHAMP><INDEX>0</INDEX><STATUS>50</STATUS>"
    "<ORIGINAL>Wood Handle</ORIGINAL><TRADUIT>Деревянная ручка</TRADUIT></ESP>\n"
    "  <ESP><GRUP>INFO</GRUP><ID>00000002</ID><EDID>Handle2</EDID>"
    "<CHAMP>NAM1</CHAMP><INDEX>0</INDEX><STATUS>50</STATUS>"
    "<ORIGINAL>Bring me the wood handle.</ORIGINAL><TRADUIT>Принеси деревянную рукоять.</TRADUIT></ESP>\n"
    "  <ESP><GRUP>INFO</GRUP><ID>00000003</ID><EDID>Other</EDID>"
    "<CHAMP>NAM1</CHAMP><INDEX>0</INDEX><STATUS>50</STATUS>"
    "<ORIGINAL>Hello there</ORIGINAL><TRADUIT>Привет</TRADUIT></ESP>\n"
    "</DocumentElement>\n"
)


def test_worker_terms_search(tmp_path: Path) -> None:
    xml = tmp_path / "terms.xml"
    xml.write_text(_SAMPLE_XML, encoding="utf-8")

    reqs = [
        json.dumps({"request_id": "o", "method": "project.open", "params": {"xml_path": str(xml), "profile_id": "skyrim"}}),
        json.dumps({"request_id": "t1", "method": "terms.search", "params": {"query": "wood handle"}}),
        json.dumps({"request_id": "t2", "method": "terms.search", "params": {"query": "рукоять"}}),
    ]
    out = io.StringIO()
    WorkerServer(stdin=io.StringIO("\n".join(reqs) + "\n"), stdout=out, stderr=io.StringIO()).serve_forever()
    by_id = {m["request_id"]: m for m in (json.loads(l) for l in out.getvalue().splitlines() if l.strip())}

    assert by_id["t1"]["ok"] is True
    assert by_id["t1"]["result"]["total"] == 2
    assert by_id["t2"]["ok"] is True
    assert by_id["t2"]["result"]["total"] == 1
