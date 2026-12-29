from __future__ import annotations

import csv
import io
import json
from pathlib import Path

from mod_translation_qa.worker import WorkerServer

_SAMPLE_XML = (
    '<?xml version="1.0" encoding="utf-8"?>\n'
    "<DocumentElement>\n"
    "  <ESP><GRUP>INFO</GRUP><ID>00000001</ID><EDID>ExpLine</EDID>"
    "<CHAMP>NAM1</CHAMP><INDEX>0</INDEX><STATUS>50</STATUS>"
    "<ORIGINAL>Hello %PCName!</ORIGINAL>"
    "<TRADUIT>=SUM(A1:A2) !</TRADUIT></ESP>\n"
    "</DocumentElement>\n"
)


def test_export_html_json_and_formula_safe_csv(tmp_path: Path) -> None:
    xml = tmp_path / "exp.xml"
    xml.write_text(_SAMPLE_XML, encoding="utf-8")
    out_html = tmp_path / "rep.html"
    out_json = tmp_path / "rep.json"
    out_csv = tmp_path / "rep.csv"

    reqs = [
        json.dumps({"request_id": "o", "method": "project.open", "params": {"xml_path": str(xml), "profile_id": "skyrim"}}),
        json.dumps({"request_id": "c", "method": "check.start", "params": {"language_tool": False}}),
        json.dumps({"request_id": "eh", "method": "report.export", "params": {"format": "html", "output_path": str(out_html)}}),
        json.dumps({"request_id": "ej", "method": "report.export", "params": {"format": "json", "output_path": str(out_json)}}),
        json.dumps({"request_id": "ec", "method": "report.export", "params": {"format": "csv", "output_path": str(out_csv)}}),
    ]
    out = io.StringIO()
    WorkerServer(stdin=io.StringIO("\n".join(reqs) + "\n"), stdout=out, stderr=io.StringIO()).serve_forever()
    by_id = {m["request_id"]: m for m in (json.loads(l) for l in out.getvalue().splitlines() if l.strip()) if m.get("request_id")}

    run_id = by_id["c"]["result"]["run_id"]
    assert by_id["eh"]["result"]["run_id"] == run_id
    assert by_id["ej"]["result"]["run_id"] == run_id
    assert by_id["ec"]["result"]["run_id"] == run_id
    assert out_html.is_file()
    assert out_json.is_file()
    assert out_csv.is_file()

    with out_csv.open("r", encoding="utf-8-sig", newline="") as fh:
        rows = list(csv.reader(fh))
    assert rows[0][0] == "severity"
    assert len(rows) >= 2
    # Ensure no cell begins with raw spreadsheet formula character
    for row in rows[1:]:
        for cell in row:
            assert not (cell and cell[0] in ("=", "+", "-", "@"))
