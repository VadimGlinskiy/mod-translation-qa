"""Regression tests for P2 release readiness and project isolation (AUD-21/AUD-22)."""
from __future__ import annotations

import io
import json
from pathlib import Path

from mod_translation_qa.parsers.eet_parser import EetParser
from mod_translation_qa.worker import WorkerServer

_CLEAN_XML = (
    '<?xml version="1.0" encoding="utf-8"?>\n'
    "<DocumentElement>\n"
    "  <ESP><GRUP>INFO</GRUP><ID>00000001</ID><EDID>R1</EDID><CHAMP>NAM1</CHAMP><INDEX>0</INDEX><STATUS>50</STATUS>"
    "<ORIGINAL>Hello</ORIGINAL><TRADUIT>Привет</TRADUIT></ESP>\n"
    "</DocumentElement>\n"
)

_BROKEN_XML = (
    '<?xml version="1.0" encoding="utf-8"?>\n'
    "<DocumentElement>\n"
    "  <ESP><GRUP>INFO</GRUP><ID>00000001</ID><EDID>R1</EDID><CHAMP>NAM1</CHAMP><INDEX>0</INDEX><STATUS>50</STATUS>"
    "<ORIGINAL>Hello %PCName</ORIGINAL><TRADUIT>Привет</TRADUIT></ESP>\n"
    "</DocumentElement>\n"
)


def _send(srv: WorkerServer, out: io.StringIO, req_id: str, method: str, params: dict) -> dict:
    before = out.tell()
    srv.handle_line(json.dumps({"request_id": req_id, "method": method, "params": params}))
    out.seek(before)
    msgs = [json.loads(line) for line in out.read().splitlines() if line.strip()]
    out.seek(0, io.SEEK_END)
    return next(m for m in msgs if m.get("request_id") == req_id)


def test_aud21_release_preflight_states(tmp_path: Path) -> None:
    xml = tmp_path / "rel.xml"
    xml.write_text(_CLEAN_XML, encoding="utf-8")
    rec = next(iter(EetParser().iter_records(xml)))
    out = io.StringIO()
    srv = WorkerServer(stdin=io.StringIO(), stdout=out, stderr=io.StringIO())
    assert _send(srv, out, "o1", "project.open", {"xml_path": str(xml), "profile_id": "skyrim"})["ok"]

    # Before check -> not_checked
    r0 = _send(srv, out, "r0", "release.preflight", {})["result"]
    assert r0["status"] == "not_checked" and r0["ready"] is False

    # After full clean check -> ready
    assert _send(srv, out, "c1", "check.start", {"analyzers": ["technical", "game_rules"], "language_tool": False})["ok"]
    r1 = _send(srv, out, "r1", "release.preflight", {"mandatory_analyzers": ["technical", "game_rules"]})["result"]
    assert r1["status"] == "ready" and r1["ready"] is True

    # Missing mandatory analyzer -> partial (NOT ready even with 0 errors!)
    assert _send(srv, out, "c2", "check.start", {"analyzers": ["technical"], "language_tool": False, "force": True})["ok"]
    r2 = _send(srv, out, "r2", "release.preflight", {"mandatory_analyzers": ["technical", "game_rules"]})["result"]
    assert r2["status"] == "partial" and r2["ready"] is False
    assert "game_rules" in r2["missing_mandatory_analyzers"]

    # Draft saved -> pending_drafts
    assert _send(srv, out, "d1", "draft.save", {"record_id": rec.record_id, "base_text": rec.translation, "draft_text": "Черновик", "revision": 1})["ok"]
    r3 = _send(srv, out, "r3", "release.preflight", {"mandatory_analyzers": ["technical"]})["result"]
    assert r3["status"] == "pending_drafts" and r3["ready"] is False
    assert _send(srv, out, "d2", "draft.delete", {"record_id": rec.record_id})["ok"]

    # External XML modification -> stale
    xml.write_text(_BROKEN_XML, encoding="utf-8")
    r4 = _send(srv, out, "r4", "release.preflight", {"mandatory_analyzers": ["technical"]})["result"]
    assert r4["status"] == "stale" and r4["ready"] is False

    # Re-check broken XML -> blocked
    assert _send(srv, out, "c3", "check.start", {"analyzers": ["technical"], "language_tool": False, "force": True})["ok"]
    r5 = _send(srv, out, "r5", "release.preflight", {"mandatory_analyzers": ["technical"]})["result"]
    assert r5["status"] == "blocked" and r5["ready"] is False and r5["blocking_errors"] >= 1


def test_aud22_same_named_mods_in_different_dirs_are_isolated(tmp_path: Path) -> None:
    dir_a = tmp_path / "mod_a"
    dir_b = tmp_path / "mod_b"
    dir_a.mkdir()
    dir_b.mkdir()
    xml_a = dir_a / "same_name.xml"
    xml_b = dir_b / "same_name.xml"
    xml_a.write_text(_CLEAN_XML, encoding="utf-8")
    xml_b.write_text(_CLEAN_XML, encoding="utf-8")
    rec_id = next(iter(EetParser().iter_records(xml_a))).record_id

    out_a = io.StringIO()
    srv_a = WorkerServer(stdin=io.StringIO(), stdout=out_a, stderr=io.StringIO())
    assert _send(srv_a, out_a, "oa", "project.open", {"xml_path": str(xml_a), "profile_id": "skyrim"})["ok"]
    assert _send(srv_a, out_a, "da", "draft.save", {"record_id": rec_id, "base_text": "Привет", "draft_text": "Черновик A", "revision": 1})["ok"]

    out_b = io.StringIO()
    srv_b = WorkerServer(stdin=io.StringIO(), stdout=out_b, stderr=io.StringIO())
    assert _send(srv_b, out_b, "ob", "project.open", {"xml_path": str(xml_b), "profile_id": "skyrim"})["ok"]
    assert _send(srv_b, out_b, "db", "draft.list", {})["result"]["drafts"] == []
