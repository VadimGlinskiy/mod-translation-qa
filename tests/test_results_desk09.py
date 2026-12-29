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
    "<ORIGINAL>Hello %PCName!</ORIGINAL>"
    "<TRADUIT>Привет !</TRADUIT></ESP>\n"
    "  <ESP><GRUP>INFO</GRUP><ID>00000002</ID><EDID>LineB</EDID>"
    "<CHAMP>NAM1</CHAMP><INDEX>1</INDEX><STATUS>50</STATUS>"
    "<ORIGINAL>Welcome home, %PCName.</ORIGINAL>"
    "<TRADUIT>Добро пожаловать домой .</TRADUIT></ESP>\n"
    "</DocumentElement>\n"
)


def test_issues_list_search_grouping_counts_and_pagination(tmp_path: Path) -> None:
    xml = tmp_path / "desk09.xml"
    xml.write_text(_SAMPLE_XML, encoding="utf-8")

    reqs = [
        json.dumps({"request_id": "o", "method": "project.open", "params": {"xml_path": str(xml), "profile_id": "skyrim"}}),
        json.dumps({"request_id": "c", "method": "check.start", "params": {"language_tool": False}}),
        json.dumps({"request_id": "all", "method": "issues.list", "params": {"offset": 0, "limit": 50}}),
        json.dumps({"request_id": "grp", "method": "issues.list", "params": {"offset": 0, "limit": 50, "group_by_record": True}}),
        json.dumps({"request_id": "flt", "method": "issues.list", "params": {"offset": 0, "limit": 50, "q": "LineA"}}),
        json.dumps({"request_id": "pg", "method": "issues.list", "params": {"offset": 0, "limit": 1}}),
    ]
    out = io.StringIO()
    WorkerServer(stdin=io.StringIO("\n".join(reqs) + "\n"), stdout=out, stderr=io.StringIO()).serve_forever()
    by_id = {m["request_id"]: m for m in (json.loads(l) for l in out.getvalue().splitlines() if l.strip()) if m.get("request_id")}

    assert by_id["all"]["ok"] is True
    counts = by_id["all"]["result"]["counts"]
    assert counts["total_signals"] == by_id["all"]["result"]["total"]
    assert counts["unique_records"] >= 1
    assert by_id["grp"]["result"]["total"] <= by_id["all"]["result"]["total"]
    assert all("issue_count" in item for item in by_id["grp"]["result"]["issues"])
    assert by_id["flt"]["result"]["total"] >= 1
    assert all("LineA" in item["record_id"] for item in by_id["flt"]["result"]["issues"])
    assert len(by_id["pg"]["result"]["issues"]) == 1
