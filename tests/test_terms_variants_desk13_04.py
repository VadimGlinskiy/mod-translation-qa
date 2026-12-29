from __future__ import annotations

import io
import json
from pathlib import Path

from mod_translation_qa.worker import WorkerServer

_SAMPLE_XML = (
    '<?xml version="1.0" encoding="utf-8"?>\n'
    "<DocumentElement>\n"
    "  <ESP><GRUP>MISC</GRUP><ID>00000001</ID><EDID>H1</EDID>"
    "<CHAMP>FULL</CHAMP><INDEX>0</INDEX><STATUS>50</STATUS>"
    "<ORIGINAL>Wood Handle</ORIGINAL><TRADUIT>Деревянная ручка</TRADUIT></ESP>\n"
    "  <ESP><GRUP>INFO</GRUP><ID>00000002</ID><EDID>H2</EDID>"
    "<CHAMP>NAM1</CHAMP><INDEX>0</INDEX><STATUS>50</STATUS>"
    "<ORIGINAL>Wood Handle</ORIGINAL><TRADUIT>Деревянная рукоять</TRADUIT></ESP>\n"
    "</DocumentElement>\n"
)


def test_worker_terms_variants_shows_sources_and_counts(tmp_path: Path) -> None:
    xml = tmp_path / "vars.xml"
    xml.write_text(_SAMPLE_XML, encoding="utf-8")

    reqs = [
        json.dumps({"request_id": "o", "method": "project.open", "params": {"xml_path": str(xml), "profile_id": "skyrim"}}),
        json.dumps({"request_id": "v", "method": "terms.variants", "params": {"query": "Wood Handle"}}),
    ]
    out = io.StringIO()
    WorkerServer(stdin=io.StringIO("\n".join(reqs) + "\n"), stdout=out, stderr=io.StringIO()).serve_forever()
    by_id = {m["request_id"]: m for m in (json.loads(l) for l in out.getvalue().splitlines() if l.strip())}

    assert by_id["v"]["ok"] is True
    variants = by_id["v"]["result"]["variants"]
    assert len(variants) == 2
    assert {v["source"] for v in variants} == {"xml"}
    assert {v["target"] for v in variants} == {"Деревянная ручка", "Деревянная рукоять"}
    assert all(v["status_label"] == "В моде (1)" for v in variants)
