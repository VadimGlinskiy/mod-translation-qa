from __future__ import annotations

import io
import json
import subprocess
import sys
from pathlib import Path

from mod_translation_qa.core.models import sha256_bytes
from mod_translation_qa.parsers.eet_parser import EetParser
from mod_translation_qa.storage.project_store import ProjectStore
from mod_translation_qa.worker import PROTOCOL_VERSION, WorkerServer

_SAMPLE_XML = (
    '<?xml version="1.0" encoding="utf-8"?>\n'
    "<DocumentElement>\n"
    + "".join(
        f'  <ESP><GRUP>INFO</GRUP><ID>{i:08X}</ID><EDID>S{i}</EDID>'
        f"<CHAMP>NAM1</CHAMP><INDEX>0</INDEX><STATUS>50</STATUS>"
        f"<ORIGINAL>Hello %PCName {i}</ORIGINAL><TRADUIT>Привет {i} !</TRADUIT></ESP>\n"
        for i in range(20)
    )
    + "</DocumentElement>\n"
)


def _send(srv: WorkerServer, out: io.StringIO, req_id: str, method: str, params: dict) -> dict:
    before = out.tell()
    srv.handle_line(json.dumps({"request_id": req_id, "method": method, "params": params}))
    out.seek(before)
    msgs = [json.loads(line) for line in out.read().splitlines() if line.strip()]
    out.seek(0, io.SEEK_END)
    return next(m for m in msgs if m.get("request_id") == req_id)


def test_desk19_09_repeated_open_cancel_close_cycles(tmp_path: Path) -> None:
    xml = tmp_path / "stress.xml"
    xml.write_text(_SAMPLE_XML, encoding="utf-8")

    out = io.StringIO()
    srv = WorkerServer(stdin=io.StringIO(), stdout=out, stderr=io.StringIO())
    for cycle in range(10):
        assert _send(srv, out, f"o{cycle}", "project.open", {"xml_path": str(xml), "profile_id": "skyrim"})["ok"] is True
        chk = _send(srv, out, f"c{cycle}", "check.start", {"analyzers": ["technical"], "language_tool": False})
        assert chk["ok"] is True
        assert _send(srv, out, f"x{cycle}", "check.cancel", {})["ok"] is True
        assert _send(srv, out, f"cl{cycle}", "project.close", {})["ok"] is True
        assert srv.project is None
        assert srv.last_result is None


def test_desk19_10_worker_subprocess_clean_exit_and_stability(tmp_path: Path) -> None:
    xml = tmp_path / "leak.xml"
    xml.write_text(_SAMPLE_XML, encoding="utf-8")

    reqs = [
        {"request_id": "hi", "method": "engine.info", "params": {"protocol_version": PROTOCOL_VERSION}},
    ]
    for i in range(5):
        reqs.append({"request_id": f"o{i}", "method": "project.open", "params": {"xml_path": str(xml), "profile_id": "skyrim"}})
        reqs.append({"request_id": f"c{i}", "method": "check.start", "params": {"analyzers": ["technical"], "language_tool": False}})
        reqs.append({"request_id": f"cl{i}", "method": "project.close", "params": {}})
    payload = "\n".join(json.dumps(r) for r in reqs) + "\n"

    proc = subprocess.run(
        [sys.executable, "-m", "mod_translation_qa", "worker", "--stdio"],
        input=payload,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
    )
    assert proc.returncode == 0, proc.stderr
    lines = [json.loads(l) for l in proc.stdout.splitlines() if l.strip()]
    by_id = {m["request_id"]: m for m in lines if m.get("request_id")}
    assert by_id["hi"]["ok"] is True
    for i in range(5):
        assert by_id[f"o{i}"]["ok"] is True
        assert by_id[f"c{i}"]["ok"] is True
        assert by_id[f"cl{i}"]["ok"] is True


def test_desk19_11_crash_recovery_reconciles_prepared_ops(tmp_path: Path) -> None:
    xml = tmp_path / "crash.xml"
    before_bytes = _SAMPLE_XML.encode("utf-8")
    after_bytes = _SAMPLE_XML.replace("Привет 0 !", "Привет, %PCName 0!").encode("utf-8")
    before_sha = sha256_bytes(before_bytes)
    after_sha = sha256_bytes(after_bytes)

    db_path = tmp_path / "crash_proj.sqlite"
    store = ProjectStore(db_path)
    store.upsert_project(project_id="prj_crash", xml_path=str(xml), profile_id="skyrim")

    # Scenario A: crash AFTER os.replace (XML has after_sha), DB still says 'prepared'
    xml.write_bytes(after_bytes)
    store.record_operation(
        op_id="op_after_replace",
        project_id="prj_crash",
        kind="single",
        edits=[{"record_id": "R0", "before_text": "old", "after_text": "new"}],
        before_file_sha256=before_sha,
        after_file_sha256=after_sha,
        status="prepared",
    )
    res_a = store.reconcile_interrupted_operations("prj_crash", sha256_bytes(xml.read_bytes()))
    assert res_a == [{"op_id": "op_after_replace", "status": "applied"}]
    assert len(list(EetParser().iter_records(xml))) == 20

    # Scenario B: crash BEFORE os.replace (XML still has before_sha), DB still says 'prepared'
    xml.write_bytes(before_bytes)
    store.record_operation(
        op_id="op_before_replace",
        project_id="prj_crash",
        kind="single",
        edits=[{"record_id": "R1", "before_text": "old", "after_text": "new"}],
        before_file_sha256=before_sha,
        after_file_sha256=after_sha,
        status="prepared",
    )
    res_b = store.reconcile_interrupted_operations("prj_crash", sha256_bytes(xml.read_bytes()))
    assert res_b == [{"op_id": "op_before_replace", "status": "rolled_back"}]
    assert len(list(EetParser().iter_records(xml))) == 20
