"""Regression tests for P1 audit stabilization items (AUD-11..AUD-15)."""
from __future__ import annotations

import io
import json
from pathlib import Path

from mod_translation_qa.parsers.eet_parser import EetParser
from mod_translation_qa.services import EditingService
from mod_translation_qa.worker import WorkerServer

_SAMPLE_XML = (
    '<?xml version="1.0" encoding="utf-8"?>\n'
    "<DocumentElement>\n"
    "  <ESP><GRUP>INFO</GRUP><ID>00000001</ID><EDID>R1</EDID><CHAMP>NAM1</CHAMP><INDEX>0</INDEX><STATUS>50</STATUS>"
    "<ORIGINAL>Hello %PCName</ORIGINAL><TRADUIT>Привет !</TRADUIT></ESP>\n"
    "  <ESP><GRUP>INFO</GRUP><ID>00000002</ID><EDID>R2</EDID><CHAMP>NAM1</CHAMP><INDEX>0</INDEX><STATUS>50</STATUS>"
    "<ORIGINAL>Bye %PCName</ORIGINAL><TRADUIT>Пока !</TRADUIT></ESP>\n"
    "  <ESP><GRUP>INFO</GRUP><ID>00000003</ID><EDID>R3</EDID><CHAMP>NAM1</CHAMP><INDEX>0</INDEX><STATUS>50</STATUS>"
    "<ORIGINAL>Wait %PCName</ORIGINAL><TRADUIT>Стой !</TRADUIT></ESP>\n"
    "</DocumentElement>\n"
)


def _send(srv: WorkerServer, out: io.StringIO, req_id: str, method: str, params: dict) -> dict:
    before = out.tell()
    srv.handle_line(json.dumps({"request_id": req_id, "method": method, "params": params}))
    out.seek(before)
    msgs = [json.loads(line) for line in out.read().splitlines() if line.strip()]
    out.seek(0, io.SEEK_END)
    return next(m for m in msgs if m.get("request_id") == req_id)


def test_aud11_record_index_reused_and_invalidated_on_write(tmp_path: Path, monkeypatch) -> None:
    xml = tmp_path / "idx.xml"
    xml.write_text(_SAMPLE_XML, encoding="utf-8")
    recs = list(EetParser().iter_records(xml))
    editor = EditingService(xml, profile_id="skyrim")

    calls = 0
    real_iter = EetParser.iter_records

    def counting_iter(self, path):
        nonlocal calls
        calls += 1
        return real_iter(self, path)

    monkeypatch.setattr(EetParser, "iter_records", counting_iter)
    assert editor.get_record(recs[0].record_id)["translation"] == "Привет !"
    assert editor.get_record(recs[1].record_id)["translation"] == "Пока !"
    assert editor.get_record(recs[2].record_id)["translation"] == "Стой !"
    assert calls == 1  # Only ONE full XML scan across 3 lookups

    editor.apply_single_edit(recs[0].record_id, "Привет, %PCName!", recheck=False)
    assert editor.get_record(recs[0].record_id)["translation"] == "Привет, %PCName!"
    assert calls == 2  # Re-indexed once after write


def test_aud12_snapshot_detects_original_and_metadata_changes(tmp_path: Path) -> None:
    xml = tmp_path / "meta.xml"
    xml.write_text(_SAMPLE_XML, encoding="utf-8")
    out = io.StringIO()
    srv = WorkerServer(stdin=io.StringIO(), stdout=out, stderr=io.StringIO())
    snap1 = srv._snapshot_translations(xml)

    # Change ONLY ORIGINAL (Russian translation stays identical)
    xml.write_text(_SAMPLE_XML.replace("Hello %PCName", "Greetings %PCName"), encoding="utf-8")
    snap2 = srv._snapshot_translations(xml)
    modified = [k for k in snap1 if snap1[k] != snap2[k]]
    assert len(modified) == 1

    # Change ONLY STATUS metadata
    xml.write_text(
        _SAMPLE_XML.replace("Hello %PCName", "Greetings %PCName").replace("<STATUS>50</STATUS>", "<STATUS>10</STATUS>", 1),
        encoding="utf-8",
    )
    snap3 = srv._snapshot_translations(xml)
    modified_meta = [k for k in snap2 if snap2[k] != snap3[k]]
    assert len(modified_meta) == 1


def test_aud13_history_persists_in_sqlite_across_restart(tmp_path: Path) -> None:
    xml = tmp_path / "hist.xml"
    xml.write_text(_SAMPLE_XML, encoding="utf-8")
    recs = list(EetParser().iter_records(xml))

    out1 = io.StringIO()
    srv1 = WorkerServer(stdin=io.StringIO(), stdout=out1, stderr=io.StringIO())
    assert _send(srv1, out1, "o1", "project.open", {"xml_path": str(xml), "profile_id": "skyrim"})["ok"]
    pa = _send(srv1, out1, "p1", "patch.apply", {"record_id": recs[0].record_id, "after_text": "Привет, %PCName!", "recheck": False})
    assert pa["ok"]
    op_id = pa["result"]["op_id"]

    # Simulate app/worker restart
    out2 = io.StringIO()
    srv2 = WorkerServer(stdin=io.StringIO(), stdout=out2, stderr=io.StringIO())
    assert _send(srv2, out2, "o2", "project.open", {"xml_path": str(xml), "profile_id": "skyrim"})["ok"]
    hist = _send(srv2, out2, "h1", "history.list", {})["result"]["operations"]
    assert any(op["op_id"] == op_id for op in hist)

    # Undo restored operation across restart!
    un = _send(srv2, out2, "u1", "history.undo", {"op_id": op_id})
    assert un["ok"]
    after = {r.record_id: r.translation for r in EetParser().iter_records(xml)}
    assert after[recs[0].record_id] == "Привет !"


def test_aud14_filter_only_record_ids_before_pagination(tmp_path: Path) -> None:
    xml = tmp_path / "page.xml"
    xml.write_text(_SAMPLE_XML, encoding="utf-8")
    recs = list(EetParser().iter_records(xml))
    out = io.StringIO()
    srv = WorkerServer(stdin=io.StringIO(), stdout=out, stderr=io.StringIO())
    assert _send(srv, out, "o1", "project.open", {"xml_path": str(xml), "profile_id": "skyrim"})["ok"]
    assert _send(srv, out, "c1", "check.start", {"analyzers": ["technical"], "language_tool": False})["ok"]

    res = _send(srv, out, "l1", "issues.list", {
        "offset": 0,
        "limit": 1,
        "group_by_record": True,
        "only_record_ids": [recs[2].record_id],
    })
    assert res["ok"]
    assert res["result"]["total"] == 1
    assert res["result"]["issues"][0]["record_id"] == recs[2].record_id


def test_aud15_empty_analyzers_list_is_rejected(tmp_path: Path) -> None:
    xml = tmp_path / "empty_an.xml"
    xml.write_text(_SAMPLE_XML, encoding="utf-8")
    out = io.StringIO()
    srv = WorkerServer(stdin=io.StringIO(), stdout=out, stderr=io.StringIO())
    assert _send(srv, out, "o1", "project.open", {"xml_path": str(xml), "profile_id": "skyrim"})["ok"]
    res = _send(srv, out, "c1", "check.start", {"analyzers": [], "language_tool": False})
    assert res["ok"] is False
    assert res["error"]["code"] == "bad_request"


def test_aud09_and_aud10_pipeline_streaming_and_cooperative_cancel(tmp_path: Path) -> None:
    import threading
    from mod_translation_qa.core.engine import QAEngine

    xml = tmp_path / "stream.xml"
    xml.write_text(_SAMPLE_XML, encoding="utf-8")
    streamed: list[str] = []
    cancel_ev = threading.Event()

    def on_issue(issue) -> None:
        streamed.append(issue.record_id)
        if len(streamed) == 1:
            cancel_ev.set()  # Cancel cooperatively right after first live issue

    eng = QAEngine("skyrim")
    res = eng.check_file(
        xml,
        analyzers={"technical"},
        only_translated=False,
        progress=False,
        issue_callback=on_issue,
        cancel_event=cancel_ev,
    )
    assert len(streamed) >= 1
    assert res.summary.total < 6  # Stopped before scanning all 3 records (each has 2 issues)

