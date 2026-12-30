from __future__ import annotations

import io
import json
from pathlib import Path

import pytest

from mod_translation_qa.services.safety import sha256_file
from mod_translation_qa.worker import WorkerServer

_XML = (
    '<?xml version="1.0" encoding="utf-8"?>\n'
    "<DocumentElement>"
    "<ESP><GRUP>INFO</GRUP><ID>00000001</ID><EDID>R1</EDID><CHAMP>NAM1</CHAMP><INDEX>0</INDEX><STATUS>50</STATUS>"
    "<ORIGINAL>Hello</ORIGINAL><TRADUIT>Привет</TRADUIT></ESP>"
    "</DocumentElement>\n"
)

_XML_NO_TRANSLATED_RECORDS = (
    '<?xml version="1.0" encoding="utf-8"?>\n'
    "<DocumentElement>"
    "<ESP><GRUP>INFO</GRUP><ID>00000001</ID><EDID>R1</EDID><CHAMP>NAM1</CHAMP><INDEX>0</INDEX><STATUS>0</STATUS>"
    "<ORIGINAL>Hello</ORIGINAL><TRADUIT/></ESP>"
    "</DocumentElement>\n"
)


def _send(server: WorkerServer, out: io.StringIO, request_id: str, method: str, params: dict) -> dict:
    before = out.tell()
    server.handle_line(json.dumps({"request_id": request_id, "method": method, "params": params}))
    out.seek(before)
    result = next(
        message
        for line in out.read().splitlines()
        if line.strip()
        for message in [json.loads(line)]
        if message.get("request_id") == request_id
    )
    out.seek(0, io.SEEK_END)
    return result


def _checked_report(tmp_path: Path, profile_id: str = "oblivion") -> tuple[Path, Path, dict]:
    xml = tmp_path / "checked.xml"
    xml.write_text(_XML, encoding="utf-8")
    report = tmp_path / "checked_report.json"
    out = io.StringIO()
    server = WorkerServer(stdin=io.StringIO(), stdout=out, stderr=io.StringIO())
    assert _send(server, out, "open", "project.open", {
        "xml_path": str(xml), "profile_id": profile_id,
    })["ok"] is True
    checked = _send(server, out, "check", "check.start", {
        "analyzers": ["technical", "game_rules"],
        "language_tool": False,
        "force": True,
    })
    assert checked["ok"] is True, checked
    direct = _send(server, out, "direct", "release.preflight", {})["result"]
    exported = _send(server, out, "export", "report.export", {
        "format": "json", "output_path": str(report), "require_fresh": True,
    })
    assert exported["ok"] is True, exported
    return xml, report, direct


def test_incomplete_legacy_report_cannot_confirm_release_ready(tmp_path: Path) -> None:
    xml = tmp_path / "oblivion.xml"
    xml.write_text(_XML, encoding="utf-8")
    report = tmp_path / "legacy_report.json"
    report.write_text(json.dumps({
        "run_id": "legacy-empty",
        "profile_id": "skyrim",
        "file_sha256": sha256_file(xml),
        "summary": {"total": 0, "records_checked": 0},
        "issues": [],
    }), encoding="utf-8")

    out = io.StringIO()
    server = WorkerServer(stdin=io.StringIO(), stdout=out, stderr=io.StringIO())
    assert _send(server, out, "open", "project.open", {
        "xml_path": str(xml), "profile_id": "oblivion",
    })["ok"] is True
    imported = _send(server, out, "import", "report.import_json", {"report_path": str(report)})
    assert imported["ok"] is True, imported
    assert "schema_version_missing" in imported["result"]["validation_errors"]

    preflight = _send(server, out, "preflight", "release.preflight", {})["result"]
    assert preflight["ready"] is False
    assert preflight["status"] != "ready"
    assert preflight["validation_errors"]


def test_preflight_exposes_total_and_checked_records_before_a_run(tmp_path: Path) -> None:
    xml = tmp_path / "oblivion.xml"
    xml.write_text(_XML, encoding="utf-8")
    out = io.StringIO()
    server = WorkerServer(stdin=io.StringIO(), stdout=out, stderr=io.StringIO())
    assert _send(server, out, "open", "project.open", {
        "xml_path": str(xml), "profile_id": "oblivion",
    })["ok"] is True

    assessment = _send(server, out, "preflight", "release.preflight", {})["result"]
    assert assessment["status"] == "not_checked"
    assert assessment["records_total"] == 1
    assert assessment["records_checked"] == 0


def test_full_worker_report_import_has_same_release_assessment(tmp_path: Path) -> None:
    xml, report, direct = _checked_report(tmp_path)
    out = io.StringIO()
    server = WorkerServer(stdin=io.StringIO(), stdout=out, stderr=io.StringIO())
    assert _send(server, out, "open", "project.open", {
        "xml_path": str(xml), "profile_id": "oblivion",
    })["ok"] is True
    imported = _send(server, out, "import", "report.import_json", {"report_path": str(report)})
    assert imported["ok"] is True, imported
    from_report = _send(server, out, "preflight", "release.preflight", {})["result"]
    assert direct["ready"] is True
    assert from_report["ready"] is True
    assert from_report["records_total"] == from_report["records_checked"] == 1
    assert from_report["drafts_available"] is True
    assert from_report["optional_limitations"] == []
    assert from_report["status"] == direct["status"]
    assert from_report["validation_errors"] == direct["validation_errors"] == []
    assert from_report["missing_mandatory_analyzers"] == direct["missing_mandatory_analyzers"] == []

    xml.write_text(_XML.replace("Привет", "Пока"), encoding="utf-8")
    stale = _send(server, out, "stale", "release.preflight", {})["result"]
    assert stale["ready"] is False
    assert stale["status"] == "stale"


@pytest.mark.parametrize("variant", [
    "wrong_profile",
    "unsupported_schema",
    "missing_status",
    "missing_mandatory",
    "skipped_mandatory",
    "unknown_status",
    "zero_coverage",
    "wrong_sha",
])
def test_release_preflight_rejects_incomplete_or_incompatible_reports(tmp_path: Path, variant: str) -> None:
    xml, source_report, _direct = _checked_report(tmp_path)
    data = json.loads(source_report.read_text(encoding="utf-8"))
    if variant == "wrong_profile":
        data["profile_id"] = "skyrim"
    elif variant == "unsupported_schema":
        data["schema_version"] = "99.0"
    elif variant == "missing_status":
        data["analyzer_status"] = {}
    elif variant == "missing_mandatory":
        data["options"]["analyzers"].remove("game_rules")
    elif variant == "skipped_mandatory":
        data["analyzer_status"]["game_rules"] = "skipped"
        data["coverage"]["analyzers"]["game_rules"]["status"] = "skipped"
        data["skipped_analyzers"] = ["game_rules"]
    elif variant == "unknown_status":
        data["analyzer_status"]["game_rules"] = "finished"
        data["coverage"]["analyzers"]["game_rules"]["status"] = "finished"
    elif variant == "zero_coverage":
        data["summary"]["records_checked"] = 0
        data["coverage"]["files"][0]["records_checked"] = 0
        data["coverage"]["analyzers"]["technical"]["records_checked"] = 0
        data["coverage"]["analyzers"]["game_rules"]["records_checked"] = 0
        data["coverage"]["scope"] = "empty"
        data["coverage"]["complete_check"] = False
        data["coverage"]["limitations"] = ["zero_records_checked"]
    elif variant == "wrong_sha":
        data["file_sha256"] = "0" * 64

    report = tmp_path / f"{variant}.json"
    report.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    out = io.StringIO()
    server = WorkerServer(stdin=io.StringIO(), stdout=out, stderr=io.StringIO())
    assert _send(server, out, "open", "project.open", {
        "xml_path": str(xml), "profile_id": "oblivion",
    })["ok"] is True
    imported = _send(server, out, "import", "report.import_json", {"report_path": str(report)})
    if variant == "wrong_sha":
        assert imported["ok"] is False
        assert imported["error"]["code"] == "conflict"
        assert server.last_result is None
        return
    assert imported["ok"] is True, imported
    preflight = _send(server, out, "preflight", "release.preflight", {})["result"]
    assert preflight["ready"] is False
    assert preflight["validation_errors"], preflight


def test_empty_xml_scope_is_reported_as_nothing_to_check(tmp_path: Path) -> None:
    xml = tmp_path / "empty.xml"
    xml.write_text(_XML_NO_TRANSLATED_RECORDS, encoding="utf-8")
    out = io.StringIO()
    server = WorkerServer(stdin=io.StringIO(), stdout=out, stderr=io.StringIO())
    assert _send(server, out, "open", "project.open", {
        "xml_path": str(xml), "profile_id": "oblivion",
    })["ok"] is True
    checked = _send(server, out, "check", "check.start", {
        "analyzers": ["technical", "game_rules"], "language_tool": False, "force": True,
    })
    assert checked["ok"] is True, checked
    preflight = _send(server, out, "preflight", "release.preflight", {})["result"]
    assert preflight["ready"] is False
    assert preflight["status"] == "unverified"
    assert "scope_empty" in preflight["validation_errors"]
    assert any("проверять нечего" in message for message in preflight["validation_messages"])


def test_optional_analyzer_limitations_are_reported_separately(tmp_path: Path) -> None:
    xml, source_report, _direct = _checked_report(tmp_path)
    data = json.loads(source_report.read_text(encoding="utf-8"))
    data["options"]["analyzers"].append("spelling")
    data["analyzer_status"]["spelling"] = "unavailable"
    data["coverage"]["analyzers"]["spelling"] = {
        "status": "unavailable", "records_checked": 0, "skipped_records": 0, "error_count": 0,
    }
    data["coverage"]["scope"] = "partial"
    data["coverage"]["complete_check"] = False
    data["coverage"]["limitations"] = ["analyzer_unavailable:spelling"]
    report = tmp_path / "optional-limitation.json"
    report.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

    out = io.StringIO()
    server = WorkerServer(stdin=io.StringIO(), stdout=out, stderr=io.StringIO())
    assert _send(server, out, "open", "project.open", {
        "xml_path": str(xml), "profile_id": "oblivion",
    })["ok"] is True
    assert _send(server, out, "import", "report.import_json", {"report_path": str(report)})["ok"] is True
    preflight = _send(server, out, "preflight", "release.preflight", {})["result"]
    assert preflight["ready"] is True
    assert preflight["status"] == "ready_with_warnings"
    assert preflight["optional_limitations"]


def test_draft_read_failure_prevents_readiness(tmp_path: Path) -> None:
    xml = tmp_path / "draft_error.xml"
    xml.write_text(_XML, encoding="utf-8")
    out = io.StringIO()
    server = WorkerServer(stdin=io.StringIO(), stdout=out, stderr=io.StringIO())
    assert _send(server, out, "open", "project.open", {
        "xml_path": str(xml), "profile_id": "oblivion",
    })["ok"] is True
    checked = _send(server, out, "check", "check.start", {
        "analyzers": ["technical", "game_rules"], "language_tool": False, "force": True,
    })
    assert checked["ok"] is True, checked

    def fail_draft_read(_params: dict) -> dict:
        raise OSError("draft database unavailable")

    server._draft_list = fail_draft_read  # type: ignore[method-assign]
    preflight = _send(server, out, "preflight", "release.preflight", {})["result"]
    assert preflight["ready"] is False
    assert preflight["status"] == "unverified"
    assert "drafts_unavailable" in preflight["validation_errors"]
