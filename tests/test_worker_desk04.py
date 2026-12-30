from __future__ import annotations

import io
import hashlib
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


def test_worker_readonly_blocks_single_bulk_and_undo_writes(tmp_path: Path) -> None:
    xml_path = tmp_path / "readonly_worker.xml"
    xml_path.write_text(_SAMPLE_XML, encoding="utf-8")
    rec = next(iter(EetParser().iter_records(xml_path)))
    stdout = io.StringIO()
    server = WorkerServer(stdin=io.StringIO(), stdout=stdout, stderr=io.StringIO())
    sequence = 0

    def call(method: str, params: dict) -> dict:
        nonlocal sequence
        sequence += 1
        server.handle_line(json.dumps({"request_id": str(sequence), "method": method, "params": params}))
        response = json.loads(stdout.getvalue().splitlines()[-1])
        assert response["request_id"] == str(sequence)
        return response

    opened = call("project.open", {"xml_path": str(xml_path), "profile_id": "skyrim"})
    assert opened["ok"] is True
    edited = call("patch.apply", {
        "record_id": rec.record_id,
        "after_text": "Привет, %PCName!",
        "expected_text": "Привет !",
        "recheck": False,
    })
    assert edited["ok"] is True
    op_id = edited["result"]["op_id"]

    reopened = call("project.open", {
        "xml_path": str(xml_path),
        "profile_id": "skyrim",
        "read_only": True,
    })
    assert reopened["ok"] is True
    assert reopened["result"]["project"]["read_only"] is True
    before_sha = hashlib.sha256(xml_path.read_bytes()).hexdigest()

    single = call("patch.apply", {
        "record_id": rec.record_id,
        "after_text": "Другой текст",
        "expected_text": "Привет, %PCName!",
        "recheck": False,
    })
    bulk = call("patch.bulk_replace", {
        "find": "Привет",
        "replace": "Пока",
        "dry_run": False,
    })
    undo = call("history.undo", {"op_id": op_id})

    for response in (single, bulk, undo):
        assert response["ok"] is False
        assert response["error"]["code"] == "forbidden"
    assert hashlib.sha256(xml_path.read_bytes()).hexdigest() == before_sha


def test_worker_rejects_report_for_different_opened_xml(tmp_path: Path) -> None:
    source_path = tmp_path / "source.xml"
    working_path = tmp_path / "source_qa_copy.xml"
    source_path.write_text(_SAMPLE_XML, encoding="utf-8")
    working_path.write_text(_SAMPLE_XML.replace("Привет !", "Привет, %PCName!"), encoding="utf-8")
    source_sha = hashlib.sha256(source_path.read_bytes()).hexdigest()
    working_sha = hashlib.sha256(working_path.read_bytes()).hexdigest()
    rec = next(iter(EetParser().iter_records(source_path)))
    report_path = tmp_path / "source_report.json"
    report_path.write_text(json.dumps({
        "run_id": "source-run",
        "profile_id": "skyrim",
        "file_sha256": source_sha,
        "summary": {"total": 1, "records_checked": 2},
        "issues": [{
            "record_id": rec.record_id,
            "record_ordinal": rec.ordinal,
            "rule_id": "space_before_punct",
            "message": "source report issue",
            "original_text": rec.original,
            "translated_text": "Привет !",
        }],
    }, ensure_ascii=False), encoding="utf-8")

    stdout = io.StringIO()
    server = WorkerServer(stdin=io.StringIO(), stdout=stdout, stderr=io.StringIO())
    server.handle_line(json.dumps({
        "request_id": "open",
        "method": "project.open",
        "params": {"xml_path": str(working_path), "profile_id": "skyrim"},
    }))
    opened = json.loads(stdout.getvalue().splitlines()[-1])
    assert opened["ok"] is True
    server.handle_line(json.dumps({
        "request_id": "import",
        "method": "report.import_json",
        "params": {"report_path": str(report_path)},
    }))
    imported = json.loads(stdout.getvalue().splitlines()[-1])

    assert imported["ok"] is False
    assert imported["error"]["code"] == "conflict"
    assert server.last_result is None
    assert server.last_run_id == ""
    assert hashlib.sha256(working_path.read_bytes()).hexdigest() == working_sha


def test_worker_copy_open_import_and_edit_leave_source_unchanged(tmp_path: Path) -> None:
    source_path = tmp_path / "source.xml"
    working_path = tmp_path / "source_qa_copy.xml"
    raw_source = _SAMPLE_XML.encode("utf-8")
    source_path.write_bytes(raw_source)
    working_path.write_bytes(raw_source)
    before_source_sha = hashlib.sha256(source_path.read_bytes()).hexdigest()
    rec = next(iter(EetParser().iter_records(source_path)))
    report_path = tmp_path / "source_report.json"
    report_path.write_text(json.dumps({
        "run_id": "source-run",
        "profile_id": "skyrim",
        "file_sha256": before_source_sha,
        "summary": {"total": 1, "records_checked": 2},
        "issues": [{"record_id": rec.record_id, "rule_id": "space_before_punctuation"}],
    }), encoding="utf-8")

    stdout = io.StringIO()
    server = WorkerServer(stdin=io.StringIO(), stdout=stdout, stderr=io.StringIO())

    def call(request_id: str, method: str, params: dict) -> dict:
        server.handle_line(json.dumps({"request_id": request_id, "method": method, "params": params}))
        return json.loads(stdout.getvalue().splitlines()[-1])

    opened = call("open", "project.open", {
        "xml_path": str(working_path),
        "profile_id": "skyrim",
        "read_only": False,
    })
    assert opened["ok"] is True
    assert opened["result"]["project"]["xml_path"] == str(working_path.resolve())
    imported = call("import", "report.import_json", {"report_path": str(report_path)})
    assert imported["ok"] is True
    assert imported["result"]["stale"] is False

    edited = call("patch", "patch.apply", {
        "record_id": rec.record_id,
        "after_text": "Привет, %PCName!",
        "expected_text": "Привет !",
        "recheck": False,
    })
    assert edited["ok"] is True
    single_op_id = edited["result"]["op_id"]
    after_single_sha = hashlib.sha256(working_path.read_bytes()).hexdigest()
    assert after_single_sha != before_source_sha

    preview = call("bulk_preview", "patch.bulk_replace", {
        "find": "Привет",
        "replace": "Пока",
        "dry_run": True,
    })
    assert preview["ok"] is True
    bulk = call("bulk_apply", "patch.bulk_replace", {
        "find": "Привет",
        "replace": "Пока",
        "dry_run": False,
        "preview_id": preview["result"]["preview_id"],
        "preview_sha256": preview["result"]["preview_sha256"],
    })
    assert bulk["ok"] is True
    bulk_op_id = bulk["result"]["op_id"]
    after_bulk_sha = hashlib.sha256(working_path.read_bytes()).hexdigest()
    assert after_bulk_sha != after_single_sha
    assert _sha256_for_worker_test(source_path) == before_source_sha

    undo_bulk = call("undo_bulk", "history.undo", {"op_id": bulk_op_id})
    assert undo_bulk["ok"] is True
    assert hashlib.sha256(working_path.read_bytes()).hexdigest() != after_bulk_sha
    undo_single = call("undo_single", "history.undo", {"op_id": single_op_id})
    assert undo_single["ok"] is True
    assert hashlib.sha256(source_path.read_bytes()).hexdigest() == before_source_sha


def _sha256_for_worker_test(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_worker_import_preserves_exact_issue_ids_and_reports_legacy_id_gap(tmp_path: Path) -> None:
    from mod_translation_qa.agent_api import agent_issue_id
    from mod_translation_qa.core.models import Issue

    xml_path = tmp_path / "issue_navigation.xml"
    xml_path.write_text(_SAMPLE_XML, encoding="utf-8")
    report_path = tmp_path / "issue_navigation.json"
    stdout = io.StringIO()
    server = WorkerServer(stdin=io.StringIO(), stdout=stdout, stderr=io.StringIO())
    sequence = 0

    def call(method: str, params: dict) -> dict:
        nonlocal sequence
        sequence += 1
        server.handle_line(json.dumps({"request_id": str(sequence), "method": method, "params": params}))
        response = json.loads(stdout.getvalue().splitlines()[-1])
        assert response["request_id"] == str(sequence)
        return response

    assert call("project.open", {"xml_path": str(xml_path), "profile_id": "skyrim"})["ok"]
    checked = call("check.start", {"language_tool": False, "analyzers": ["technical"]})
    assert checked["ok"] is True
    exported = call("report.export", {"format": "json", "output_path": str(report_path)})
    assert exported["ok"] is True
    payload = json.loads(report_path.read_text(encoding="utf-8"))
    assert payload["issues"]
    target_id = payload["issues"][0]["issue_id"]
    target_agent_id = agent_issue_id(Issue.model_validate(payload["issues"][0]), payload["file_sha256"])

    assert call("project.open", {"xml_path": str(xml_path), "profile_id": "skyrim"})["ok"]
    imported = call("report.import_json", {"report_path": str(report_path)})
    assert imported["ok"] is True
    exact = call("issues.list", {"issue_id": target_id, "limit": 1, "group_by_record": False})
    assert exact["result"]["total"] == 1
    assert exact["result"]["issues"][0]["issue_id"] == target_id
    agent_exact = call("issues.list", {"issue_id": target_agent_id, "limit": 1, "group_by_record": False})
    assert agent_exact["result"]["total"] == 1
    assert agent_exact["result"]["issues"][0]["agent_issue_id"] == target_agent_id
    near_match = call("issues.list", {"issue_id": target_id + "x", "limit": 1, "group_by_record": False})
    assert near_match["result"]["total"] == 0

    expanded_payload = dict(payload)
    expanded_issues = []
    base_issue = payload["issues"][0]
    for index in range(60):
        expanded_issues.append({
            **base_issue,
            "issue_id": f"deep-page-{index:02d}",
            "rule_id": f"test.deep_page_{index:02d}",
        })
    expanded_payload["issues"] = expanded_issues
    expanded_payload["summary"] = {**payload["summary"], "total": len(expanded_issues)}
    expanded_path = tmp_path / "expanded_issue_navigation.json"
    expanded_path.write_text(json.dumps(expanded_payload), encoding="utf-8")
    assert call("project.open", {"xml_path": str(xml_path), "profile_id": "skyrim"})["ok"]
    assert call("report.import_json", {"report_path": str(expanded_path)})["ok"]
    deep_target = call("issues.list", {
        "issue_id": "deep-page-57",
        "offset": 0,
        "limit": 1,
        "group_by_record": False,
    })
    assert deep_target["result"]["total"] == 1
    assert deep_target["result"]["issues"][0]["issue_id"] == "deep-page-57"
    grouped_target = call("issues.list", {
        "issue_id": "deep-page-57",
        "offset": 0,
        "limit": 1,
        "group_by_record": True,
    })
    assert grouped_target["result"]["total"] == 1
    assert grouped_target["result"]["issues"][0]["issue_id"] == "deep-page-57"

    legacy_report_path = tmp_path / "legacy_issue_navigation.json"
    for issue in payload["issues"]:
        issue.pop("issue_id", None)
    legacy_report_path.write_text(json.dumps(payload), encoding="utf-8")
    assert call("project.open", {"xml_path": str(xml_path), "profile_id": "skyrim"})["ok"]
    legacy_import = call("report.import_json", {"report_path": str(legacy_report_path)})
    assert legacy_import["ok"] is True
    assert legacy_import["result"]["issue_ids_missing"] == len(payload["issues"])
    legacy_rows = call("issues.list", {"limit": 20, "group_by_record": False})["result"]["issues"]
    assert all(row["issue_id"] == "" for row in legacy_rows)
