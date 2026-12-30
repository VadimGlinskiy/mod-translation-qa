from __future__ import annotations

import io
import json
from pathlib import Path

from mod_translation_qa.worker.server import WorkerServer


def _call_last(srv: WorkerServer, out: io.StringIO, rid: str, method: str, params: dict) -> dict:
    out.seek(0)
    out.truncate()
    srv.handle_line(json.dumps({"request_id": rid, "method": method, "params": params}))
    lines = [line for line in out.getvalue().splitlines() if line.strip()]
    return json.loads(lines[-1])


def test_check_start_rejects_unknown_analyzer(tmp_path: Path) -> None:
    xml = tmp_path / "m.xml"
    xml.write_text(
        '<?xml version="1.0" encoding="utf-8"?>'
        "<DocumentElement><ESP><GRUP>INFO</GRUP><ID>0001</ID><CHAMP>NAM1</CHAMP>"
        "<INDEX>0</INDEX><STATUS>0</STATUS><ORIGINAL>Hi</ORIGINAL><TRADUIT>Привет</TRADUIT></ESP></DocumentElement>",
        encoding="utf-8",
    )
    out = io.StringIO()
    srv = WorkerServer(stdin=io.StringIO(), stdout=out, stderr=io.StringIO())
    assert _call_last(srv, out, "o1", "project.open", {"xml_path": str(xml), "profile_id": "skyrim", "read_only": True})["ok"]
    res = _call_last(srv, out, "c1", "check.start", {"analyzers": ["no_such_analyzer"]})
    assert not res["ok"]
    assert res["error"]["code"] == "bad_request"
    assert "no_such_analyzer" in res["error"]["message"]
