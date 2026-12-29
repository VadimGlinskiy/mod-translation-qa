"""End-to-end automated Desktop worker scenario suite (AUD-20)."""
from __future__ import annotations

import io
import json
from pathlib import Path

from mod_translation_qa.parsers.eet_parser import EetParser
from mod_translation_qa.services.safety import sha256_file
from mod_translation_qa.worker import WorkerServer

_THREE_ERRORS_XML = (
    '<?xml version="1.0" encoding="utf-8"?>\n'
    "<DocumentElement>\n"
    "  <ESP><GRUP>INFO</GRUP><ID>00000001</ID><EDID>E1</EDID><CHAMP>NAM1</CHAMP><INDEX>0</INDEX><STATUS>50</STATUS>"
    "<ORIGINAL>Hello %PCName</ORIGINAL><TRADUIT>Привет</TRADUIT></ESP>\n"
    "  <ESP><GRUP>INFO</GRUP><ID>00000002</ID><EDID>E2</EDID><CHAMP>NAM1</CHAMP><INDEX>0</INDEX><STATUS>50</STATUS>"
    "<ORIGINAL>Bye %PCName</ORIGINAL><TRADUIT>Пока</TRADUIT></ESP>\n"
    "  <ESP><GRUP>INFO</GRUP><ID>00000003</ID><EDID>E3</EDID><CHAMP>NAM1</CHAMP><INDEX>0</INDEX><STATUS>50</STATUS>"
    "<ORIGINAL>Wait %PCName</ORIGINAL><TRADUIT>Стой</TRADUIT></ESP>\n"
    "</DocumentElement>\n"
)


def _send(srv: WorkerServer, out: io.StringIO, req_id: str, method: str, params: dict) -> dict:
    before = out.tell()
    srv.handle_line(json.dumps({"request_id": req_id, "method": method, "params": params}))
    out.seek(before)
    msgs = [json.loads(line) for line in out.read().splitlines() if line.strip()]
    out.seek(0, io.SEEK_END)
    return next(m for m in msgs if m.get("request_id") == req_id)


def test_aud20_full_desktop_user_journey(tmp_path: Path) -> None:
    xml = tmp_path / "journey.xml"
    xml.write_text(_THREE_ERRORS_XML, encoding="utf-8")
    recs = list(EetParser().iter_records(xml))

    out = io.StringIO()
    srv = WorkerServer(stdin=io.StringIO(), stdout=out, stderr=io.StringIO())
    assert _send(srv, out, "o1", "project.open", {"xml_path": str(xml), "profile_id": "skyrim"})["ok"]

    # 1. Empty analyzers rejected
    assert _send(srv, out, "c0", "check.start", {"analyzers": []})["ok"] is False

    # 2. Check with technical -> 3 placeholder errors
    c1 = _send(srv, out, "c1", "check.start", {"analyzers": ["technical"], "language_tool": False})
    assert c1["ok"]
    cnt1 = _send(srv, out, "l1", "issues.list", {"severity": "error", "group_by_record": True})["result"]["total"]
    assert cnt1 == 3

    # 3. Unchanged edit keeps error and does not touch XML
    sha0 = sha256_file(xml)
    u0 = _send(srv, out, "u0", "patch.apply", {"record_id": recs[0].record_id, "after_text": recs[0].translation})
    assert u0["ok"] and u0["result"]["unchanged"] is True and sha256_file(xml) == sha0

    # 4. Fix 1 of 3 errors -> 2 errors remain
    p1 = _send(srv, out, "p1", "patch.apply", {"record_id": recs[0].record_id, "after_text": "Привет %PCName", "expected_text": recs[0].translation})
    assert p1["ok"] and p1["result"]["saved"] is True
    op1 = p1["result"]["op_id"]
    cnt2 = _send(srv, out, "l2", "issues.list", {"severity": "error", "group_by_record": True})["result"]["total"]
    assert cnt2 == 2

    # 5. Save draft on E2, simulate restart, verify draft & history restored
    assert _send(srv, out, "d1", "draft.save", {"record_id": recs[1].record_id, "base_text": "Пока", "draft_text": "Пока %PCName", "revision": 1})["ok"]
    out2 = io.StringIO()
    srv2 = WorkerServer(stdin=io.StringIO(), stdout=out2, stderr=io.StringIO())
    assert _send(srv2, out2, "o2", "project.open", {"xml_path": str(xml), "profile_id": "skyrim"})["ok"]
    assert _send(srv2, out2, "dl", "draft.list", {})["result"]["drafts"][0]["draft_text"] == "Пока %PCName"

    # 6. Undo first edit across restart
    assert _send(srv2, out2, "un1", "history.undo", {"op_id": op1})["ok"]
    assert {r.record_id: r.translation for r in EetParser().iter_records(xml)}[recs[0].record_id] == "Привет"

    # 7. Export fresh HTML/JSON/CSV after recheck
    assert _send(srv2, out2, "c2", "check.start", {"analyzers": ["technical"], "language_tool": False, "force": True})["ok"]
    for fmt in ("html", "json", "csv"):
        target = tmp_path / f"out.{fmt}"
        exp = _send(srv2, out2, f"e_{fmt}", "report.export", {"format": fmt, "output_path": str(target), "require_fresh": True})
        assert exp["ok"] and target.is_file()
