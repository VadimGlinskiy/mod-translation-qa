from __future__ import annotations

import io
import json
from pathlib import Path

from mod_translation_qa.parsers.eet_parser import EetParser
from mod_translation_qa.worker import WorkerServer

_SAMPLE_XML = (
    '<?xml version="1.0" encoding="utf-8"?>\n'
    "<DocumentElement>\n"
    "  <ESP><GRUP>INFO</GRUP><ID>00000001</ID><EDID>Line1</EDID>"
    "<CHAMP>NAM1</CHAMP><INDEX>0</INDEX><STATUS>50</STATUS><PERSO>Guards</PERSO>"
    "<ORIGINAL>Move along.</ORIGINAL><TRADUIT>Проходи.</TRADUIT></ESP>\n"
    "  <ESP><GRUP>BOOK</GRUP><ID>00000002</ID><EDID>Book1</EDID>"
    "<CHAMP>DESC</CHAMP><INDEX>0</INDEX><STATUS>50</STATUS>"
    "<ORIGINAL>Chapter 1 [pagebreak] End.</ORIGINAL><TRADUIT>Глава 1 [pagebreak] Конец.</TRADUIT></ESP>\n"
    "  <ESP><GRUP>INFO</GRUP><ID>00000003</ID><EDID>LineDup</EDID>"
    "<CHAMP>NAM1</CHAMP><INDEX>0</INDEX><STATUS>50</STATUS>"
    "<ORIGINAL>Move along.</ORIGINAL><TRADUIT>Иди своей дорогой.</TRADUIT></ESP>\n"
    "  <ESP><GRUP>SCPT</GRUP><ID>00000004</ID><EDID>Scr1</EDID>"
    "<CHAMP>SCTX</CHAMP><INDEX>0</INDEX><STATUS>50</STATUS>"
    '<ORIGINAL>MessageBox "Hi"</ORIGINAL><TRADUIT>MessageBox "Привет"</TRADUIT></ESP>\n'
    "</DocumentElement>\n"
)


def test_worker_record_context_neighbors_book_script_and_dups(tmp_path: Path) -> None:
    xml = tmp_path / "ctx_desk12.xml"
    xml.write_text(_SAMPLE_XML, encoding="utf-8")
    recs = list(EetParser().iter_records(xml))
    r_line1, r_book, _r_dup, r_script = recs

    reqs = [
        json.dumps({"request_id": "o", "method": "project.open", "params": {"xml_path": str(xml), "profile_id": "skyrim"}}),
        json.dumps({"request_id": "c1", "method": "record.context", "params": {"record_id": r_line1.record_id}}),
        json.dumps({"request_id": "c2", "method": "record.context", "params": {"record_id": r_book.record_id}}),
        json.dumps({"request_id": "c3", "method": "record.context", "params": {"record_id": r_script.record_id}}),
    ]
    out = io.StringIO()
    WorkerServer(stdin=io.StringIO("\n".join(reqs) + "\n"), stdout=out, stderr=io.StringIO()).serve_forever()
    by_id = {m["request_id"]: m for m in (json.loads(l) for l in out.getvalue().splitlines() if l.strip())}

    c1 = by_id["c1"]["result"]
    assert c1["dialogue_meta"]["speaker"] == "Guards"
    assert all(n["relation"] == "xml_neighbor" for n in c1["neighbors"])
    assert len(c1["same_original"]) == 1
    assert c1["same_original"][0]["relation"] == "same_original"

    c2 = by_id["c2"]["result"]
    assert c2["is_book"] is True
    assert c2["is_script"] is False

    c3 = by_id["c3"]["result"]
    assert c3["is_script"] is True
