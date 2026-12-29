"""Regression test for AUD2-17: A -> B -> A isolation of identically named mods."""
from __future__ import annotations

import io
import json
from pathlib import Path

from mod_translation_qa.parsers.eet_parser import EetParser
from mod_translation_qa.worker import WorkerServer

_XML_A = (
    '<?xml version="1.0" encoding="utf-8"?>\n<DocumentElement>\n'
    '  <ESP><GRUP>INFO</GRUP><ID>00000001</ID><EDID>R1</EDID><CHAMP>NAM1</CHAMP><INDEX>0</INDEX><STATUS>50</STATUS>'
    '<ORIGINAL>Hello</ORIGINAL><TRADUIT>Привет A</TRADUIT></ESP>\n</DocumentElement>\n'
)
_XML_B = _XML_A.replace("Привет A", "Привет B")


def _send(srv: WorkerServer, out: io.StringIO, req_id: str, method: str, params: dict) -> dict:
    before = out.tell()
    srv.handle_line(json.dumps({"request_id": req_id, "method": method, "params": params}))
    out.seek(before)
    msgs = [json.loads(line) for line in out.read().splitlines() if line.strip()]
    out.seek(0, io.SEEK_END)
    return next(m for m in msgs if m.get("request_id") == req_id)


def test_aud2_17_simultaneous_mod_isolation_a_b_a(tmp_path: Path) -> None:
    da, db = tmp_path / "dir_a", tmp_path / "dir_b"
    da.mkdir()
    db.mkdir()
    xa, xb = da / "same.xml", db / "same.xml"
    xa.write_text(_XML_A, encoding="utf-8")
    xb.write_text(_XML_B, encoding="utf-8")
    rec_id = next(iter(EetParser().iter_records(xa))).record_id

    out = io.StringIO()
    srv = WorkerServer(stdin=io.StringIO(), stdout=out, stderr=io.StringIO())

    # Open A, save draft and apply edit
    assert _send(srv, out, "oa1", "project.open", {"xml_path": str(xa), "profile_id": "skyrim"})["ok"]
    assert _send(srv, out, "da1", "draft.save", {"record_id": rec_id, "base_text": "Привет A", "draft_text": "Черновик A", "revision": 1})["ok"]
    assert _send(srv, out, "pa1", "patch.apply", {"record_id": rec_id, "after_text": "Правка A", "recheck": False})["ok"]
    assert _send(srv, out, "da2", "draft.save", {"record_id": rec_id, "base_text": "Правка A", "draft_text": "Черновик A2", "revision": 2})["ok"]

    # Switch to B (same filename & same record_id) -> must see ZERO drafts or history from A
    assert _send(srv, out, "ob1", "project.open", {"xml_path": str(xb), "profile_id": "skyrim"})["ok"]
    assert _send(srv, out, "db1", "draft.list", {})["result"]["drafts"] == []
    assert _send(srv, out, "hb1", "history.list", {})["result"]["operations"] == []
    assert {r.record_id: r.translation for r in EetParser().iter_records(xb)}[rec_id] == "Привет B"

    # Switch back to A -> draft and history MUST be restored intact
    assert _send(srv, out, "oa2", "project.open", {"xml_path": str(xa), "profile_id": "skyrim"})["ok"]
    drafts_a = _send(srv, out, "da3", "draft.list", {})["result"]["drafts"]
    assert len(drafts_a) == 1 and drafts_a[0]["draft_text"] == "Черновик A2"
    hist_a = _send(srv, out, "ha2", "history.list", {})["result"]["operations"]
    assert len(hist_a) == 1
