"""Regression tests for P0 audit stabilization items (AUD-01..AUD-08)."""
from __future__ import annotations

import io
import json
import shutil
from pathlib import Path

import pytest

from mod_translation_qa.config import QaConfig
from mod_translation_qa.parsers.eet_parser import EetParser
from mod_translation_qa.services import EditingService, ServiceError
from mod_translation_qa.services.safety import sha256_file
from mod_translation_qa.worker import WorkerServer

_FIXTURE_MINI = Path(__file__).parent / "fixtures" / "mini_mod.xml"


def _send(srv: WorkerServer, out: io.StringIO, req_id: str, method: str, params: dict) -> dict:
    before = out.tell()
    srv.handle_line(json.dumps({"request_id": req_id, "method": method, "params": params}))
    out.seek(before)
    msgs = [json.loads(line) for line in out.read().splitlines() if line.strip()]
    out.seek(0, io.SEEK_END)
    return next(m for m in msgs if m.get("request_id") == req_id)


def test_aud01_unchanged_edit_does_not_resolve_or_write(tmp_path: Path) -> None:
    xml = tmp_path / "mini_mod.xml"
    shutil.copy2(_FIXTURE_MINI, xml)
    recs = {r.record_id: r for r in EetParser().iter_records(xml)}
    target_id = "BOOK:1003:book_placeholder_lost:TEXT:-1"
    if target_id not in recs:
        target_id = next(iter(recs))
    orig_text = recs[target_id].translation
    sha_before = sha256_file(xml)

    editor = EditingService(xml, profile_id="skyrim")
    res = editor.apply_single_edit(target_id, orig_text, expected_text=orig_text)
    assert res["unchanged"] is True
    assert res["saved"] is False
    assert res["recheck_status"] == "unchanged"
    assert res["remaining_issues"] is None
    assert sha256_file(xml) == sha_before
    assert editor.applied_count == 0
    assert len(editor.operations) == 0


def test_aud02_recheck_failure_is_reported_and_edit_kept(tmp_path: Path, monkeypatch) -> None:
    xml = tmp_path / "mini_mod.xml"
    shutil.copy2(_FIXTURE_MINI, xml)
    rec = next(iter(EetParser().iter_records(xml)))
    editor = EditingService(xml, profile_id="skyrim")

    class BoomEngine:
        def check_file(self, *args, **kwargs):
            raise RuntimeError("boom analyzer")

    monkeypatch.setattr(editor, "_get_recheck_engine", lambda: BoomEngine())
    res = editor.apply_single_edit(rec.record_id, rec.translation + "!", expected_text=rec.translation, recheck=True)
    assert res["saved"] is True
    assert res["verification_complete"] is False
    assert res["recheck_status"] == "failed"
    assert "boom analyzer" in res["recheck_error"]
    assert res["remaining_issues"] is None
    assert len(editor.operations) == 1

    res_skip = editor.apply_single_edit(rec.record_id, rec.translation + "!!", recheck=False)
    assert res_skip["saved"] is True
    assert res_skip["recheck_status"] == "skipped"
    assert res_skip["verification_complete"] is False


def test_aud03_recheck_uses_configured_run_snapshot(tmp_path: Path) -> None:
    xml = tmp_path / "mini_mod.xml"
    shutil.copy2(_FIXTURE_MINI, xml)
    editor = EditingService(xml, profile_id="skyrim")
    editor.configure_recheck(analyzers={"technical"}, language_tool=False, only_translated=False)
    assert editor._run_config["analyzers"] == {"technical"}
    assert editor._run_config["language_tool"] is False
    rec = next(iter(EetParser().iter_records(xml)))
    detail = editor.recheck_record_detailed(rec.record_id)
    assert "analyzer_status" in detail
    assert "verification_complete" in detail


def test_aud04_and_aud05_worker_stale_export_and_sqlite_drafts(tmp_path: Path) -> None:
    xml = tmp_path / "mini_mod.xml"
    shutil.copy2(_FIXTURE_MINI, xml)
    out = io.StringIO()
    srv = WorkerServer(stdin=io.StringIO(), stdout=out, stderr=io.StringIO())
    assert _send(srv, out, "o1", "project.open", {"xml_path": str(xml), "profile_id": "skyrim"})["ok"]
    assert _send(srv, out, "c1", "check.start", {"analyzers": ["technical"], "language_tool": False})["ok"]

    rec = next(iter(EetParser().iter_records(xml)))
    # Save draft to SQLite (AUD-05) without touching XML
    sha0 = sha256_file(xml)
    assert _send(srv, out, "d1", "draft.save", {"record_id": rec.record_id, "base_text": rec.translation, "draft_text": "Черновик", "revision": 2})["ok"]
    assert sha256_file(xml) == sha0
    drafts = _send(srv, out, "d2", "draft.list", {})["result"]["drafts"]
    assert len(drafts) == 1 and drafts[0]["draft_text"] == "Черновик"

    # Apply edit without recheck -> snapshot becomes stale; require_fresh blocks export (AUD-04)
    pa = _send(srv, out, "p1", "patch.apply", {"record_id": rec.record_id, "after_text": rec.translation + " (ok)", "recheck": False})
    assert pa["ok"] and pa["result"]["stale"] is True
    # Draft cleared after apply
    assert _send(srv, out, "d3", "draft.list", {})["result"]["drafts"] == []
    exp_bad = _send(srv, out, "e1", "report.export", {"format": "json", "output_path": str(tmp_path / "r.json"), "require_fresh": True})
    assert exp_bad["ok"] is False and exp_bad["error"]["code"] == "conflict"


def test_aud07_bulk_replace_requires_valid_preview_id(tmp_path: Path) -> None:
    xml = tmp_path / "bulk.xml"
    xml.write_text(
        '<?xml version="1.0" encoding="utf-8"?>\n<DocumentElement>\n'
        '  <ESP><GRUP>INFO</GRUP><ID>00000001</ID><EDID>R1</EDID><CHAMP>NAM1</CHAMP><INDEX>0</INDEX><STATUS>50</STATUS><ORIGINAL>Hello</ORIGINAL><TRADUIT>Привет 1</TRADUIT></ESP>\n'
        '  <ESP><GRUP>INFO</GRUP><ID>00000002</ID><EDID>R2</EDID><CHAMP>NAM1</CHAMP><INDEX>0</INDEX><STATUS>50</STATUS><ORIGINAL>Hello</ORIGINAL><TRADUIT>Привет 2</TRADUIT></ESP>\n'
        '</DocumentElement>\n',
        encoding="utf-8",
    )
    recs = list(EetParser().iter_records(xml))
    editor = EditingService(xml, profile_id="skyrim")
    prev = editor.preview_or_apply_bulk_replace("Привет", "Здравствуй", dry_run=True, exclude_record_ids=[recs[1].record_id])
    assert prev["preview_id"]

    # Missing preview_id must be rejected
    with pytest.raises(ServiceError):
        editor.preview_or_apply_bulk_replace("Привет", "Здравствуй", dry_run=False, preview_sha256=prev["preview_sha256"])

    # Changing replace text invalidates preview_id
    with pytest.raises(ServiceError):
        editor.preview_or_apply_bulk_replace("Привет", "Хай", dry_run=False, preview_sha256=prev["preview_sha256"], preview_id=prev["preview_id"])

    # Empty filtered scope must NOT expand to all records
    empty_prev = editor.preview_or_apply_bulk_replace("Привет", "Здравствуй", dry_run=True, scope="filtered", record_ids=[])
    assert empty_prev["matched_records"] == 0

    # Valid apply works once, replay fails
    applied = editor.preview_or_apply_bulk_replace(
        "Привет",
        "Здравствуй",
        dry_run=False,
        exclude_record_ids=[recs[1].record_id],
        preview_sha256=prev["preview_sha256"],
        preview_id=prev["preview_id"],
    )
    assert applied["applied_records"] == 1
    with pytest.raises(ServiceError):
        editor.preview_or_apply_bulk_replace(
            "Привет",
            "Здравствуй",
            dry_run=False,
            exclude_record_ids=[recs[1].record_id],
            preview_sha256=prev["preview_sha256"],
            preview_id=prev["preview_id"],
        )


def test_aud08_language_tool_default_false() -> None:
    assert QaConfig().language_tool is False
