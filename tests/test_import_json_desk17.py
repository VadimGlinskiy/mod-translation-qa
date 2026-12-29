from __future__ import annotations

import io
import json
from pathlib import Path

from mod_translation_qa.core.models import sha256_bytes
from mod_translation_qa.worker import WorkerServer

_SAMPLE_XML = (
    '<?xml version="1.0" encoding="utf-8"?>\n'
    "<DocumentElement>\n"
    "  <ESP><GRUP>INFO</GRUP><ID>00000001</ID><EDID>ImpLine</EDID>"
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


def test_import_cli_json_snapshot_without_rerun(tmp_path: Path) -> None:
    xml = tmp_path / "imp.xml"
    raw = _SAMPLE_XML.encode("utf-8")
    xml.write_bytes(raw)
    sha = sha256_bytes(raw)

    rep = tmp_path / "cli_report.json"
    rep.write_text(
        json.dumps({
            "run_id": "cli_run_42",
            "profile_id": "skyrim",
            "file_sha256": sha,
            "summary": {"total": 1, "records_checked": 1},
            "issues": [{
                "record_id": "INFO:00000001:ImpLine:NAM1:1",
                "rule_id": "space_before_punctuation",
                "severity": "warning",
                "category": "technical",
                "analyzer": "technical",
                "message": "Лишний пробел перед знаком",
            }],
        }, ensure_ascii=False),
        encoding="utf-8",
    )

    out = io.StringIO()
    srv = WorkerServer(stdin=io.StringIO(), stdout=out, stderr=io.StringIO())
    assert _send(srv, out, "o", "project.open", {"xml_path": str(xml), "profile_id": "skyrim"})["ok"] is True

    imp = _send(srv, out, "i", "report.import_json", {"report_path": str(rep)})
    assert imp["ok"] is True, imp
    assert imp["result"]["run_id"] == "cli_run_42"
    assert imp["result"]["stale"] is False
    assert imp["result"]["imported_issues"] == 1

    lst = _send(srv, out, "l", "issues.list", {"offset": 0, "limit": 10})
    assert lst["result"]["total"] == 1
    assert lst["result"]["issues"][0]["rule_id"] == "space_before_punctuation"
