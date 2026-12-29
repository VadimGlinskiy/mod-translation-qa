"""Regression tests for AUD2 P0 fixes (AUD2-04 staleness across export/preflight, AUD2-08 metadata preservation)."""
from __future__ import annotations

import io
import json
from pathlib import Path

from mod_translation_qa.parsers.eet_parser import EetParser
from mod_translation_qa.worker import WorkerServer

_CLEAN = (
    '<?xml version="1.0" encoding="utf-8"?>\n'
    "<DocumentElement>\n"
    "  <ESP><GRUP>INFO</GRUP><ID>00000001</ID><EDID>R1</EDID><CHAMP>NAM1</CHAMP><INDEX>0</INDEX><STATUS>50</STATUS>"
    "<ORIGINAL>Hello %PCName</ORIGINAL><TRADUIT>Привет %PCName</TRADUIT></ESP>\n"
    "</DocumentElement>\n"
)

_BROKEN = _CLEAN.replace("<TRADUIT>Привет %PCName</TRADUIT>", "<TRADUIT>Привет</TRADUIT>")


def _send(srv: WorkerServer, out: io.StringIO, req_id: str, method: str, params: dict) -> dict:
    before = out.tell()
    srv.handle_line(json.dumps({"request_id": req_id, "method": method, "params": params}))
    out.seek(before)
    msgs = [json.loads(line) for line in out.read().splitlines() if line.strip()]
    out.seek(0, io.SEEK_END)
    return next(m for m in msgs if m.get("request_id") == req_id)


def test_aud2_04_external_edit_blocks_all_fresh_exports_and_marks_preflight_stale(tmp_path: Path) -> None:
    xml = tmp_path / "mod.xml"
    xml.write_text(_CLEAN, encoding="utf-8")
    out = io.StringIO()
    srv = WorkerServer(stdin=io.StringIO(), stdout=out, stderr=io.StringIO())
    assert _send(srv, out, "o1", "project.open", {"xml_path": str(xml), "profile_id": "skyrim"})["ok"]
    assert _send(srv, out, "c1", "check.start", {"analyzers": ["technical"], "language_tool": False})["ok"]

    # Create valid prior reports
    prev = {}
    for fmt in ("html", "json", "csv"):
        p = tmp_path / f"r.{fmt}"
        assert _send(srv, out, f"ok_{fmt}", "report.export", {"format": fmt, "output_path": str(p), "require_fresh": True})["ok"]
        prev[fmt] = p.read_bytes()

    # Externally corrupt XML (remove %PCName) WITHOUT running background poll
    xml.write_text(_BROKEN, encoding="utf-8")

    # ALL 3 fresh exports must refuse and leave prior report files untouched!
    for fmt in ("html", "json", "csv"):
        p = tmp_path / f"r.{fmt}"
        bad = _send(srv, out, f"bad_{fmt}", "report.export", {"format": fmt, "output_path": str(p), "require_fresh": True})
        assert bad["ok"] is False and bad["error"]["code"] == "conflict"
        assert p.read_bytes() == prev[fmt]

    pf = _send(srv, out, "pf1", "release.preflight", {"mandatory_analyzers": ["technical"]})["result"]
    assert pf["status"] == "stale" and pf["ready"] is False

    # After re-check, defect is visible
    assert _send(srv, out, "c2", "check.start", {"analyzers": ["technical"], "language_tool": False, "force": True})["ok"]
    pf2 = _send(srv, out, "pf2", "release.preflight", {"mandatory_analyzers": ["technical"]})["result"]
    assert pf2["status"] == "blocked" and pf2["blocking_errors"] >= 1


def test_aud2_08_recheck_preserves_original_category_and_analyzer(tmp_path: Path) -> None:
    xml = tmp_path / "meta.xml"
    xml.write_text(_CLEAN, encoding="utf-8")
    rec = next(iter(EetParser().iter_records(xml)))
    out = io.StringIO()
    srv = WorkerServer(stdin=io.StringIO(), stdout=out, stderr=io.StringIO())
    assert _send(srv, out, "o1", "project.open", {"xml_path": str(xml), "profile_id": "skyrim"})["ok"]
    assert _send(srv, out, "c1", "check.start", {"analyzers": ["technical", "game_rules"], "language_tool": False})["ok"]
    pa = _send(srv, out, "p1", "patch.apply", {"record_id": rec.record_id, "after_text": "Привет", "recheck": True})
    assert pa["ok"]
    rem = pa["result"]["remaining_issues"]
    assert rem and all(i["analyzer"] != "recheck" for i in rem)
