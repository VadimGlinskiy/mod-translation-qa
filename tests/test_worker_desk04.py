from __future__ import annotations

import io
import json
import subprocess
import sys
from pathlib import Path

from mod_translation_qa.parsers.eet_parser import EetParser
from mod_translation_qa.worker import PROTOCOL_VERSION, WorkerServer

_SAMPLE_XML = (
    '<?xml version="1.0" encoding="utf-8"?>\n'
    '<DocumentElement>\n'
    '  <ESP><GRUP>INFO</GRUP><ID>00000001</ID><EDID>Greet</EDID>'
    '<CHAMP>NAM1</CHAMP><INDEX>0</INDEX><STATUS>50</STATUS>'
    '<ORIGINAL>Hello %PCName!</ORIGINAL>'
    '<TRADUIT>Привет !</TRADUIT></ESP>\n'
    '  <ESP><GRUP>SCPT</GRUP><ID>00000002</ID><EDID>GuardScript</EDID>'
    '<CHAMP>SCTX</CHAMP><INDEX>1</INDEX><STATUS>50</STATUS>'
    '<ORIGINAL>MessageBox "Привет"</ORIGINAL>'
    '<TRADUIT>MessageBox "Привет"</TRADUIT></ESP>\n'
    '</DocumentElement>\n'
)


def _run_session(requests: list[str]) -> tuple[list[dict], str]:
    stdin = io.StringIO("\n".join(requests) + "\n")
    stdout = io.StringIO()
    stderr = io.StringIO()
    server = WorkerServer(stdin=stdin, stdout=stdout, stderr=stderr)
    rc = server.serve_forever()
    assert rc == 0
    messages = [json.loads(line) for line in stdout.getvalue().splitlines() if line.strip()]
    return messages, stderr.getvalue()


def test_worker_full_contract_flow(tmp_path: Path) -> None:
    xml_path = tmp_path / "worker_mod.xml"
    xml_path.write_text(_SAMPLE_XML, encoding="utf-8")
    recs = list(EetParser().iter_records(xml_path))
    greet_id = recs[0].record_id
    out_json = tmp_path / "export.json"
    out_html = tmp_path / "export.html"

    reqs = [
        "{not valid json",
        json.dumps({"request_id": "1", "method": "engine.info", "params": {"protocol_version": PROTOCOL_VERSION}}),
        json.dumps({"request_id": "bad_ver", "method": "engine.info", "params": {"protocol_version": "99.0"}}),
        json.dumps({"request_id": "unk", "method": "nonexistent.method", "params": {}}),
        json.dumps({"request_id": "2", "method": "profiles.list", "params": {}}),
        json.dumps({"request_id": "3", "method": "analyzers.list", "params": {}}),
        json.dumps({"request_id": "4", "method": "project.open", "params": {"xml_path": str(xml_path), "profile_id": "skyrim"}}),
        json.dumps({"request_id": "5", "method": "check.start", "params": {"language_tool": False}}),
        json.dumps({"request_id": "6", "method": "issues.list", "params": {"offset": 0, "limit": 10}}),
        json.dumps({"request_id": "7", "method": "issues.get", "params": {"index": 0}}),
        json.dumps({"request_id": "8", "method": "record.get", "params": {"record_id": greet_id}}),
        json.dumps({"request_id": "9", "method": "patch.apply", "params": {"record_id": greet_id, "after_text": "Привет, %PCName!", "expected_text": "Привет !"}}),
        json.dumps({"request_id": "10", "method": "history.list", "params": {}}),
        json.dumps({"request_id": "11", "method": "report.export", "params": {"format": "json", "output_path": str(out_json)}}),
        json.dumps({"request_id": "12", "method": "report.export", "params": {"format": "html", "output_path": str(out_html)}}),
        json.dumps({"request_id": "13", "method": "decision.save", "params": {"record_id": greet_id, "rule_id": "space_before_punct", "scope": "record"}}),
        json.dumps({"request_id": "14", "method": "project.close", "params": {}}),
    ]

    msgs, err_log = _run_session(reqs)
    by_id = {m["request_id"]: m for m in msgs if m.get("request_id") is not None}
    events = [m for m in msgs if "event" in m]

    # Malformed JSON did not crash the worker
    assert any(m.get("error", {}).get("code") == "bad_request" for m in msgs if m.get("request_id") is None)
    assert by_id["1"]["ok"] is True
    assert by_id["1"]["result"]["protocol_version"] == PROTOCOL_VERSION
    assert by_id["bad_ver"]["ok"] is False
    assert by_id["unk"]["error"]["code"] == "method_not_found"
    assert len(by_id["2"]["result"]["profiles"]) >= 6
    assert by_id["3"]["result"]["analyzers"]
    assert by_id["4"]["result"]["project"]["project_id"].startswith("prj_")
    assert by_id["5"]["ok"] is True, by_id["5"]
    assert any(e["event"] == "check.progress" for e in events)
    assert any(e["event"] == "issues.added" for e in events)
    assert by_id["6"]["result"]["total"] >= 1
    assert by_id["7"]["ok"] is True
    assert by_id["8"]["result"]["translation"] == "Привет !"
    assert by_id["9"]["ok"] is True
    assert by_id["10"]["result"]["operations"]
    assert out_json.is_file()
    assert out_html.is_file()
    assert by_id["13"]["ok"] is True
    assert by_id["14"]["result"]["closed"] is True
    # No user text leaked into stderr diagnostics
    assert "Привет, %PCName!" not in err_log


def test_worker_cli_stdio_subprocess() -> None:
    payload = (
        json.dumps({"request_id": "sub1", "method": "engine.info", "params": {"protocol_version": PROTOCOL_VERSION}})
        + "\n"
        + json.dumps({"request_id": "sub2", "method": "engine.health", "params": {}})
        + "\n"
    )
    proc = subprocess.run(
        [sys.executable, "-m", "mod_translation_qa", "worker", "--stdio"],
        input=payload,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=20,
    )
    assert proc.returncode == 0, proc.stderr
    lines = [json.loads(line) for line in proc.stdout.splitlines() if line.strip()]
    assert len(lines) == 2
    assert lines[0]["request_id"] == "sub1" and lines[0]["ok"] is True
    assert lines[1]["request_id"] == "sub2" and lines[1]["result"]["status"] == "ok"
