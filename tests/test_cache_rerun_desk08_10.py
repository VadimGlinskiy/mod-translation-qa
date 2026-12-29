from __future__ import annotations

import io
import json
from pathlib import Path

from mod_translation_qa.worker import WorkerServer

_SAMPLE_XML = (
    '<?xml version="1.0" encoding="utf-8"?>\n'
    "<DocumentElement>\n"
    "  <ESP><GRUP>INFO</GRUP><ID>00000001</ID><EDID>CacheLine</EDID>"
    "<CHAMP>NAM1</CHAMP><INDEX>0</INDEX><STATUS>50</STATUS>"
    "<ORIGINAL>Hello %PCName!</ORIGINAL>"
    "<TRADUIT>Привет !</TRADUIT></ESP>\n"
    "</DocumentElement>\n"
)


def _send(srv: WorkerServer, out: io.StringIO, req_id: str, method: str, params: dict) -> dict:
    before = out.tell()
    srv.handle_line(json.dumps({"request_id": req_id, "method": method, "params": params}))
    out.seek(before)
    msgs = [json.loads(line) for line in out.read().splitlines() if line.strip()]
    out.seek(0, io.SEEK_END)
    return next(m for m in msgs if m.get("request_id") == req_id)


def test_fast_rerun_cache_hit_and_invalidation(tmp_path: Path) -> None:
    xml = tmp_path / "cache_test.xml"
    xml.write_text(_SAMPLE_XML, encoding="utf-8")

    out = io.StringIO()
    srv = WorkerServer(stdin=io.StringIO(), stdout=out, stderr=io.StringIO())
    assert _send(srv, out, "o", "project.open", {"xml_path": str(xml), "profile_id": "skyrim"})["ok"] is True

    # 1. Cold run
    r1 = _send(srv, out, "c1", "check.start", {"analyzers": ["technical"], "language_tool": False})
    assert r1["ok"] is True
    assert r1["result"]["cache_hit"] is False
    run_id_1 = r1["result"]["run_id"]

    # 2. Identical rerun -> instant cache hit with same run_id
    r2 = _send(srv, out, "c2", "check.start", {"analyzers": ["technical"], "language_tool": False})
    assert r2["ok"] is True
    assert r2["result"]["cache_hit"] is True
    assert r2["result"]["run_id"] == run_id_1

    # 3. Changed analyzer list -> cache miss
    r3 = _send(srv, out, "c3", "check.start", {"analyzers": ["technical", "game_rules"], "language_tool": False})
    assert r3["ok"] is True
    assert r3["result"]["cache_hit"] is False
    assert r3["result"]["run_id"] != run_id_1

    # 4. Explicit force=True -> cache miss
    r4 = _send(srv, out, "c4", "check.start", {"analyzers": ["technical", "game_rules"], "language_tool": False, "force": True})
    assert r4["ok"] is True
    assert r4["result"]["cache_hit"] is False

    # 5. Modified XML file -> cache miss
    xml.write_text(_SAMPLE_XML.replace("Привет !", "Привет, %PCName!"), encoding="utf-8")
    r5 = _send(srv, out, "c5", "check.start", {"analyzers": ["technical", "game_rules"], "language_tool": False})
    assert r5["ok"] is True
    assert r5["result"]["cache_hit"] is False
